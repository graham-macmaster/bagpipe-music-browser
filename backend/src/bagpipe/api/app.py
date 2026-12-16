"""HTTP API and web app. Open beyond this computer only with a passcode."""

import io
import mimetypes
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from bagpipe.api import schemas
from bagpipe.api.adds import add_adds
from bagpipe.api.auth import add_auth
from bagpipe.api.drive import add_drive
from bagpipe.api.flags import add_flags
from bagpipe.api.lists import add_lists
from bagpipe.api.local import add_origin_guard
from bagpipe.api.proposals import add_proposals
from bagpipe.api.web import DEFAULT_WEB_DIR, add_web
from bagpipe.extraction.ingest import IngestError
from bagpipe.extraction.reader import Reader
from bagpipe.extraction.split import crop_rect
from bagpipe.extraction.types import Box
from bagpipe.jobs.queue import Queue
from bagpipe.jobs.state import Context
from bagpipe.library import flags, shelf
from bagpipe.library import search as library_search
from bagpipe.library.db import local_user
from bagpipe.library.edit import update_tune
from bagpipe.library.files import Files
from bagpipe.library.identity import dismiss_suggestion, own_tune, set_identity
from bagpipe.library.models import (
    IdentitySuggestion,
    Page,
    Segment,
    SourceFile,
    Tune,
    TuneIdentity,
)
from bagpipe.library.turn import turn_box, turned
from bagpipe.storage.autobackup import AutoBackup, save_backup
from bagpipe.storage.base import AuthLapsed, Missing, Storage, StorageError
from bagpipe.storage.cache import Cache, default_cache
from bagpipe.storage.connection import Connector, NotConnected
from bagpipe.storage.rebuild import SourceGone, rebuild

LOCAL_HOSTS = ("localhost", "127.0.0.1")
Problem = Literal["missing", "reconnect", "offline"]
Id = Annotated[int, PathParam(ge=1, le=schemas.MAX_ID)]
BookId = Annotated[str, PathParam(pattern=schemas.BOOK_ID)]


def _problem(error: StorageError) -> Problem:
    if isinstance(error, Missing):
        return "missing"
    return "reconnect" if isinstance(error, AuthLapsed) else "offline"


def _segments(
    session: Session, files: Files, tune: Tune
) -> tuple[list[schemas.SegmentOut], Problem | None]:
    segments: list[schemas.SegmentOut] = []
    problem: Problem | None = None
    for segment in tune.segments:
        rotation = segment.page.rotation
        box = turn_box((segment.x0, segment.y0, segment.x1, segment.y1), rotation)
        crop: tuple[float, float, float, float] | None = None
        size: tuple[int, int] | None = None
        # Once storage is out of reach, do not wait on it again for every page.
        if problem in (None, "missing"):
            try:
                path = files.page_image(session, segment.page)
                try:
                    with Image.open(path) as opened:
                        image = turned(opened, rotation)
                        width, height = size = image.size
                        left, top, right, bottom = crop_rect(
                            image, Box(x0=box[0], y0=box[1], x1=box[2], y1=box[3])
                        )
                    crop = (left / width, top / height, right / width, bottom / height)
                except (OSError, ValueError):
                    size, problem = None, "missing"
                finally:
                    files.done(path)
            except StorageError as error:
                problem = _problem(error)
        segments.append(
            schemas.SegmentOut(
                page_id=segment.page_id, box=box, crop=crop, size=size, rotation=rotation
            )
        )
    return segments, problem


def _rebuildable(session: Session, user_id: int, tune: Tune) -> bool:
    wanted = {s.page.source_sha256 for s in tune.segments}
    held = session.scalars(
        select(SourceFile.sha256).where(
            SourceFile.user_id == user_id, SourceFile.sha256.in_(wanted)
        )
    )
    return bool(wanted) and wanted == set(held)


def create_app(
    engine: Engine,
    *,
    require_passcode: bool = False,
    hosts: Sequence[str] = LOCAL_HOSTS,
    web_dir: Path = DEFAULT_WEB_DIR,
    config_http: httpx.Client | None = None,
    storage: Callable[[Session], Storage] | None = None,
    cache: Cache | None = None,
    reader: Reader | None = None,
) -> FastAPI:
    with Session(engine) as session, session.begin():
        user_id = local_user(session)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if queue:
            await queue.start()
        try:
            yield
        finally:
            if queue:
                await queue.close()
            await run_in_threadpool(auto.close)

    app = FastAPI(title="Bagpipe Music Browser", lifespan=lifespan)
    add_auth(app, engine, user_id, required=require_passcode)
    http = config_http or httpx.Client(timeout=30)
    add_drive(app, engine, user_id, http)
    connect = storage or Connector(http, user_id)
    files = Files(connect, cache or default_cache())

    def back_up() -> None:
        with Session(engine) as session:
            try:
                drive = connect(session)
            except NotConnected:
                return
            save_backup(session, user_id, drive)

    auto = AutoBackup(back_up)
    queue: Queue | None = None
    context: Context | None = None
    if reader:
        context = Context(lambda: Session(engine), user_id, connect, reader, auto.changed)
        queue = Queue(engine.url.render_as_string(hide_password=False), context)
    add_adds(app, engine, user_id, storage=connect, http=http, context=context, queue=queue)
    add_proposals(app, engine, user_id, context=context, changed=auto.changed)
    add_origin_guard(app)
    add_flags(app, engine, user_id, changed=auto.changed, detail=lambda s, t: detail(s, t))
    add_lists(app, engine, user_id, changed=auto.changed)
    # Refusing other host names stops web pages reaching this API by DNS rebinding.
    # Added last so that it runs first.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h.lower() for h in hosts])

    @app.exception_handler(LookupError)
    def not_found(request: Request, error: LookupError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(ValueError)
    def invalid(request: Request, error: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(StorageError)
    def unavailable(request: Request, error: StorageError) -> JSONResponse:
        # Not 401, which means that the passcode is needed.
        reason = _problem(error)
        status = 404 if reason == "missing" else 503
        return JSONResponse({"detail": str(error), "reason": reason}, status_code=status)

    def database() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    Db = Annotated[Session, Depends(database)]

    def detail(session: Session, tune_id: int) -> schemas.TuneDetail:
        tune = own_tune(session, user_id, tune_id)
        suggestions = session.execute(
            select(IdentitySuggestion, TuneIdentity)
            .join(TuneIdentity, TuneIdentity.id == IdentitySuggestion.identity_id)
            .where(IdentitySuggestion.tune_id == tune.id, ~IdentitySuggestion.dismissed)
            .order_by(IdentitySuggestion.score.desc(), IdentitySuggestion.id)
        )
        segments, problem = _segments(session, files, tune)
        books = shelf.shelf(session, user_id)
        return schemas.TuneDetail(
            **schemas.Setting.of(tune, books).model_dump(),
            segments=segments,
            problem=problem,
            rebuildable=_rebuildable(session, user_id, tune),
            settings=[
                schemas.Setting.of(t, books)
                for t in session.scalars(
                    select(Tune)
                    .where(Tune.user_id == user_id, Tune.identity_id == tune.identity_id)
                    .order_by(Tune.id)
                )
            ],
            pdf_available=files.has_pdf(tune),
            flag=flags.note_on(session, tune.id),
            suggestions=[
                schemas.Suggestion(
                    id=s.id,
                    identity_id=i.id,
                    title=i.title,
                    composer=i.composer,
                    score=s.score,
                )
                for s, i in suggestions
            ],
        )

    @app.get("/api/search")
    def search(session: Db, params: Annotated[schemas.SearchParams, Query()]) -> schemas.Results:
        total, groups = library_search.search(
            session, user_id, library_search.Query(**params.model_dump())
        )
        books = shelf.shelf(session, user_id)
        return schemas.Results(
            total=total,
            results=[
                schemas.Result(
                    identity_id=g.identity.id,
                    title=g.identity.title,
                    composer=g.identity.composer,
                    tune_type=g.identity.tune_type,
                    setting_count=g.setting_count,
                    settings=[schemas.Setting.of(t, books) for t in g.settings],
                )
                for g in groups
            ],
        )

    @app.get("/api/facets")
    def facets(session: Db) -> dict[str, list[Any]]:
        return library_search.facets(session, user_id)

    @app.get("/api/books")
    def books(session: Db) -> list[schemas.BookOut]:
        return [
            schemas.BookOut(id=b.id, name=b.name, pages=b.pages, tunes=b.tunes)
            for b in shelf.shelf(session, user_id).values()
        ]

    def opened(session: Session, book_id: str) -> schemas.BookDetail:
        pages = shelf.pages_of(session, user_id, book_id)
        found = session.execute(
            select(Segment, Tune)
            .join(Tune, Tune.id == Segment.tune_id)
            .where(Segment.page_id.in_([p.id for p in pages]))
            .order_by(Segment.y0, Segment.x0, Tune.id)
        )
        turns = {p.id: p.rotation for p in pages}
        tunes: dict[int, list[schemas.BookTune]] = {}
        for segment, tune in found:
            box = turn_box((segment.x0, segment.y0, segment.x1, segment.y1), turns[segment.page_id])
            tunes.setdefault(segment.page_id, []).append(
                schemas.BookTune(id=tune.id, title=tune.title, box=box)
            )
        return schemas.BookDetail(
            id=book_id,
            name=shelf.shelf(session, user_id)[book_id].name,
            pages=[
                schemas.BookPage(
                    page_id=p.id,
                    number=p.source_page,
                    printed=p.printed_page_number,
                    rotation=p.rotation,
                    tunes=tunes.get(p.id, []),
                )
                for p in pages
            ],
        )

    @app.get("/api/books/{book_id}")
    def book(session: Db, book_id: BookId) -> schemas.BookDetail:
        return opened(session, book_id)

    @app.put("/api/books/{book_id}/name")
    def name_book(session: Db, book_id: BookId, new: schemas.NewName) -> schemas.BookDetail:
        shelf.rename(session, user_id, book_id, new.name)
        session.commit()
        auto.changed()
        return opened(session, book_id)

    @app.get("/api/tunes/{tune_id}")
    def tune(session: Db, tune_id: Id) -> schemas.TuneDetail:
        return detail(session, tune_id)

    @app.patch("/api/tunes/{tune_id}")
    def patch(session: Db, tune_id: Id, changes: schemas.TunePatch) -> schemas.TuneDetail:
        update_tune(session, user_id, tune_id, changes.model_dump(exclude_unset=True))
        session.commit()
        auto.changed()
        return detail(session, tune_id)

    @app.put("/api/tunes/{tune_id}/identity")
    def group(session: Db, tune_id: Id, choice: schemas.IdentityChoice) -> schemas.TuneDetail:
        set_identity(session, user_id, tune_id, choice.identity_id)
        session.commit()
        auto.changed()
        return detail(session, tune_id)

    @app.delete("/api/suggestions/{suggestion_id}", status_code=204)
    def dismiss(session: Db, suggestion_id: Id) -> Response:
        dismiss_suggestion(session, user_id, suggestion_id)
        session.commit()
        auto.changed()
        return Response(status_code=204)

    def served(path: Path, **headers: Any) -> FileResponse:
        return FileResponse(
            path,
            headers={"Cache-Control": "private"},
            background=BackgroundTask(files.done, path),
            **headers,
        )

    @app.get("/api/tunes/{tune_id}/pdf")
    def pdf(session: Db, tune_id: Id) -> FileResponse:
        found = own_tune(session, user_id, tune_id)
        try:
            path = files.tune_pdf(session, found)
        except Missing:
            if not found.pdf_file_id:
                raise
            # A lost PDF is remade from the pages, which costs nothing.
            try:
                rebuild(session, user_id, tune_id, connect(session))
            except (SourceGone, IngestError) as error:
                raise Missing(str(error)) from error
            auto.changed()
            path = files.tune_pdf(session, found)
        return served(
            path,
            media_type="application/pdf",
            filename=f"{found.title}.pdf",
            content_disposition_type="inline",
        )

    @app.post("/api/tunes/{tune_id}/rebuild")
    def remake(session: Db, tune_id: Id) -> schemas.TuneDetail:
        try:
            rebuild(session, user_id, tune_id, connect(session))
        except (SourceGone, IngestError) as error:
            raise HTTPException(409, str(error)) from error
        auto.changed()
        return detail(session, tune_id)

    @app.get("/api/pages/{page_id}/image")
    def page_image(session: Db, page_id: Id) -> Response:
        page = session.get(Page, page_id)
        if page is None or page.user_id != user_id:
            raise LookupError(f"no page {page_id}")
        # Cached copies are named without a suffix, so say what the file is.
        media_type = mimetypes.guess_type(page.image_path)[0] or "image/jpeg"
        path = files.page_image(session, page)
        if not page.rotation:
            return served(path, media_type=media_type)
        try:
            with Image.open(path) as opened:
                kind = opened.format or "PNG"
                body = io.BytesIO()
                turned(opened, page.rotation).save(
                    body, kind, **({"quality": 92} if kind == "JPEG" else {})
                )
        finally:
            files.done(path)
        return Response(
            body.getvalue(),
            media_type=Image.MIME.get(kind, media_type),
            headers={"Cache-Control": "private"},
        )

    @app.put("/api/pages/{page_id}/rotation", status_code=204)
    def turn_page(session: Db, page_id: Id, new: schemas.NewRotation) -> Response:
        page = session.get(Page, page_id)
        if page is None or page.user_id != user_id:
            raise LookupError(f"no page {page_id}")
        page.rotation = new.rotation
        session.commit()
        auto.changed()
        return Response(status_code=204)

    add_web(app, web_dir)
    return app
