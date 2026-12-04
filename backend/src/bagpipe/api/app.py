"""HTTP API and web app. Open beyond this computer only with a passcode."""

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bagpipe.api import schemas
from bagpipe.api.auth import add_auth
from bagpipe.api.drive import add_drive
from bagpipe.api.web import DEFAULT_WEB_DIR, add_web
from bagpipe.extraction.split import crop_rect
from bagpipe.extraction.types import Box
from bagpipe.library import search as library_search
from bagpipe.library.db import local_user
from bagpipe.library.edit import update_tune
from bagpipe.library.identity import dismiss_suggestion, own_tune, set_identity
from bagpipe.library.models import (
    Book,
    IdentitySuggestion,
    Page,
    Segment,
    Tune,
    TuneIdentity,
)

LOCAL_HOSTS = ("localhost", "127.0.0.1")
Id = Annotated[int, PathParam(ge=1, le=schemas.MAX_ID)]


def _within(root: str, relative: str | None) -> Path | None:
    """A file that is really there, inside an import folder and never outside it."""
    if not relative:
        return None
    folder = Path(root).resolve()
    path = (folder / relative).resolve()
    return path if path.is_relative_to(folder) and path.is_file() else None


def _served(root: str, relative: str | None, **headers: Any) -> FileResponse:
    path = _within(root, relative)
    if path is None:
        raise HTTPException(404, "file is no longer available")
    return FileResponse(path, headers={"Cache-Control": "private"}, **headers)


def _segment(segment: Segment) -> schemas.SegmentOut:
    box = (segment.x0, segment.y0, segment.x1, segment.y1)
    path = _within(segment.page.parent.root_path, segment.page.image_path)
    crop: tuple[float, float, float, float] | None = None
    size: tuple[int, int] | None = None
    if path:
        try:
            with Image.open(path) as image:
                width, height = size = image.size
                left, top, right, bottom = crop_rect(
                    image, Box(x0=box[0], y0=box[1], x1=box[2], y1=box[3])
                )
            crop = (left / width, top / height, right / width, bottom / height)
        except (OSError, ValueError):
            size = None
    return schemas.SegmentOut(page_id=segment.page_id, box=box, crop=crop, size=size)


def create_app(
    engine: Engine,
    *,
    require_passcode: bool = False,
    hosts: Sequence[str] = LOCAL_HOSTS,
    web_dir: Path = DEFAULT_WEB_DIR,
    config_http: httpx.Client | None = None,
) -> FastAPI:
    with Session(engine) as session, session.begin():
        user_id = local_user(session)

    app = FastAPI(title="Bagpipe Music Browser")
    add_auth(app, engine, user_id, required=require_passcode)
    add_drive(app, engine, user_id, config_http or httpx.Client(timeout=30))
    # Refusing other host names stops web pages reaching this API by DNS rebinding.
    # Added last so that it runs first.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h.lower() for h in hosts])

    @app.exception_handler(LookupError)
    def not_found(request: Request, error: LookupError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(ValueError)
    def invalid(request: Request, error: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=422)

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
        return schemas.TuneDetail(
            **schemas.Setting.of(tune).model_dump(),
            segments=[_segment(s) for s in tune.segments],
            settings=[
                schemas.Setting.of(t)
                for t in session.scalars(
                    select(Tune)
                    .where(Tune.user_id == user_id, Tune.identity_id == tune.identity_id)
                    .order_by(Tune.id)
                )
            ],
            pdf_available=_within(tune.parent.root_path, tune.file_path) is not None,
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
        return schemas.Results(
            total=total,
            results=[
                schemas.Result(
                    identity_id=g.identity.id,
                    title=g.identity.title,
                    composer=g.identity.composer,
                    tune_type=g.identity.tune_type,
                    setting_count=g.setting_count,
                    settings=[schemas.Setting.of(t) for t in g.settings],
                )
                for g in groups
            ],
        )

    @app.get("/api/facets")
    def facets(session: Db) -> dict[str, list[Any]]:
        return library_search.facets(session, user_id)

    @app.get("/api/books")
    def books(session: Db) -> list[schemas.BookOut]:
        found = session.scalars(
            select(Book).where(Book.user_id == user_id).order_by(Book.title, Book.volume, Book.id)
        )
        result = []
        for book in found:
            numbers = session.scalars(
                select(Page.printed_page_number).where(Page.book_id == book.id)
            )
            held = sorted({n for n in numbers if n}, key=lambda n: (len(n), n))
            result.append(
                schemas.BookOut(
                    id=book.id,
                    title=book.title,
                    editor=book.editor,
                    volume=book.volume,
                    is_partial=book.is_partial,
                    pages=held,
                )
            )
        return result

    @app.get("/api/tunes/{tune_id}")
    def tune(session: Db, tune_id: Id) -> schemas.TuneDetail:
        return detail(session, tune_id)

    @app.patch("/api/tunes/{tune_id}")
    def patch(session: Db, tune_id: Id, changes: schemas.TunePatch) -> schemas.TuneDetail:
        update_tune(session, user_id, tune_id, changes.model_dump(exclude_unset=True))
        session.commit()
        return detail(session, tune_id)

    @app.put("/api/tunes/{tune_id}/identity")
    def group(session: Db, tune_id: Id, choice: schemas.IdentityChoice) -> schemas.TuneDetail:
        set_identity(session, user_id, tune_id, choice.identity_id)
        session.commit()
        return detail(session, tune_id)

    @app.delete("/api/suggestions/{suggestion_id}", status_code=204)
    def dismiss(session: Db, suggestion_id: Id) -> Response:
        dismiss_suggestion(session, user_id, suggestion_id)
        session.commit()
        return Response(status_code=204)

    @app.get("/api/tunes/{tune_id}/pdf")
    def pdf(session: Db, tune_id: Id) -> FileResponse:
        found = own_tune(session, user_id, tune_id)
        return _served(
            found.parent.root_path,
            found.file_path,
            media_type="application/pdf",
            filename=f"{found.title}.pdf",
            content_disposition_type="inline",
        )

    @app.get("/api/pages/{page_id}/image")
    def page_image(session: Db, page_id: Id) -> FileResponse:
        page = session.get(Page, page_id)
        if page is None or page.user_id != user_id:
            raise LookupError(f"no page {page_id}")
        return _served(page.parent.root_path, page.image_path)

    add_web(app, web_dir)
    return app
