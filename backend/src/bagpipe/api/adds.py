"""Add music from Drive: look at what was picked, confirm, and watch the jobs."""

import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, Self

import httpx
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi import Path as PathParam
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Engine, or_, select
from sqlalchemy.orm import Session

from bagpipe.api import schemas
from bagpipe.api.local import require_here
from bagpipe.extraction.books import SourceHint
from bagpipe.extraction.cost import estimate
from bagpipe.extraction.ingest import SUPPORTED_SUFFIXES, IngestError, count_pages
from bagpipe.extraction.reader import Unavailable
from bagpipe.jobs import advance, reread
from bagpipe.jobs.queue import Queue
from bagpipe.jobs.state import ACTIVE, Context, finished, spent
from bagpipe.jobs.work import staged, work_dir
from bagpipe.library.models import Job, Page, Reading, Run
from bagpipe.storage.base import Storage, StorageError
from bagpipe.storage.config import google_client
from bagpipe.storage.connection import connected_tokens
from bagpipe.storage.hashes import sha256_of

_STALE_SECONDS = 24 * 3600
_UNFINISHED = (*ACTIVE, "paused")
JobId = Annotated[int, PathParam(ge=1, le=schemas.MAX_ID)]


class PickerSettings(BaseModel):
    token: str
    api_key: str
    app_id: str


class Inspect(schemas.Request):
    file_ids: list[schemas.Text] = Field(min_length=1, max_length=50)


class Inspected(BaseModel):
    file_id: str
    name: str = ""
    sha256: str = ""
    pages: int = 0
    already: bool = False
    problem: str | None = None


class Inspection(BaseModel):
    files: list[Inspected]
    can_read: bool


class Chosen(schemas.Request):
    file_id: schemas.Text
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    hint: Literal["book", "auto", "loose"] = "auto"
    book_title: schemas.Text | None = None


class NewRun(schemas.Request):
    limit_usd: float = Field(gt=0, le=1000)
    files: list[Chosen] = Field(max_length=50)


class RunOut(BaseModel):
    run_id: int


class Pages(schemas.Request):
    pages: int = Field(ge=0, le=100_000)


class Estimate(BaseModel):
    cost_usd: float
    batch: bool


class Resume(schemas.Request):
    limit_usd: float | None = Field(None, gt=0, le=1000)


class PageSelection(schemas.Request):
    """Exactly one way of saying which pages."""

    page_ids: list[Annotated[int, Field(ge=1, le=schemas.MAX_ID)]] | None = Field(
        None, min_length=1, max_length=10_000
    )
    flagged: Literal[True] | None = None
    book_id: int | None = Field(None, ge=1, le=schemas.MAX_ID)
    job_id: int | None = Field(None, ge=1, le=schemas.MAX_ID)
    older: Literal[True] | None = None

    @model_validator(mode="after")
    def one(self) -> Self:
        chosen = (self.page_ids, self.flagged, self.book_id, self.job_id, self.older)
        if sum(value is not None for value in chosen) != 1:
            raise ValueError("say which pages in exactly one way")
        return self


class NewReread(PageSelection):
    limit_usd: float = Field(gt=0, le=1000)


class Plan(BaseModel):
    pages: int
    to_pay: int
    cost_usd: float
    batch: bool
    no_source: list[str]
    can_read: bool


class JobOut(BaseModel):
    id: int
    name: str
    kind: str
    state: str
    reason: str | None
    done_pages: int
    total_pages: int
    tunes: int
    failed: list[int]
    spent_usd: float
    limit_usd: float


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def _forget_old_staged() -> None:
    for old in (work_dir() / "staged").glob("*"):
        if time.time() - old.stat().st_mtime > _STALE_SECONDS:
            old.unlink(missing_ok=True)


def _staged_file(sha256: str) -> Path | None:
    for suffix in SUPPORTED_SUFFIXES:
        if (path := staged(sha256, suffix)).is_file():
            return path
    return None


def _already(session: Session, user_id: int, sha256: str) -> bool:
    """In the library, or being added."""
    page = select(Page.id).where(Page.user_id == user_id, Page.source_sha256 == sha256)
    job = select(Job.id).where(
        Job.user_id == user_id,
        Job.source_sha256 == sha256,
        Job.kind == "add",
        or_(Job.state.in_(_UNFINISHED), (Job.state == "stopped") & Job.batch_id.is_not(None)),
    )
    return bool(session.scalar(page.limit(1)) or session.scalar(job.limit(1)))


def _look(session: Session, user_id: int, storage: Storage, file_id: str) -> Inspected:
    """Fetch a picked file and count its pages. Reads nothing with Claude."""
    found = Inspected(file_id=file_id)
    try:
        found.name = storage.info(file_id).name
        if _suffix(found.name) not in SUPPORTED_SUFFIXES:
            found.problem = "not a PDF or a picture"
            return found
        (work_dir() / "staged").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work_dir()) as temporary:
            path = Path(temporary) / f"file{_suffix(found.name)}"
            storage.download(file_id, path)
            found.sha256 = sha256_of(path)
            found.pages = count_pages([path])
            path.replace(staged(found.sha256, path.suffix))
    except IngestError:
        found.problem = "cannot be read; is it damaged or protected?"
        return found
    except StorageError as error:
        if not found.name:
            found.problem = "not found in Drive"
            return found
        raise error
    found.already = _already(session, user_id, found.sha256)
    return found


def add_adds(
    app: FastAPI,
    engine: Engine,
    user_id: int,
    *,
    storage: Callable[[Session], Storage],
    http: httpx.Client,
    context: Context | None,
    queue: Queue | None,
) -> None:
    # Two confirmations at once must not both add the same file.
    adding = threading.Lock()
    local = [Depends(require_here)]

    def jobs_context() -> Context:
        if context is None:
            raise HTTPException(409, "this server does not read music")
        return context

    def cannot_read() -> str | None:
        try:
            jobs_context().reader.check()
        except Unavailable as error:
            return str(error)
        return None

    def wake(job_id: int) -> None:
        if queue:
            queue.wake(job_id)

    @app.get("/api/drive/picker", dependencies=local)
    def picker(response: Response) -> PickerSettings:
        client = google_client()
        if client is None or not client.api_key or not client.app_id:
            raise HTTPException(409, "the picker needs api_key and app_id in google.json")
        with Session(engine) as session:
            token = connected_tokens(session, user_id, http).access()
        response.headers["Cache-Control"] = "no-store"
        return PickerSettings(token=token, api_key=client.api_key, app_id=client.app_id)

    @app.post("/api/adds/inspect", dependencies=local)
    def inspect(body: Inspect) -> Inspection:
        _forget_old_staged()
        with Session(engine) as session:
            drive = storage(session)
            files = [_look(session, user_id, drive, f) for f in dict.fromkeys(body.file_ids)]
        return Inspection(files=files, can_read=context is not None and cannot_read() is None)

    @app.post("/api/estimate")
    def cost(body: Pages) -> Estimate:
        cost_usd, batch = estimate(body.pages)
        return Estimate(cost_usd=cost_usd, batch=batch)

    @app.post("/api/runs", dependencies=local)
    def start(body: NewRun) -> RunOut:
        if problem := cannot_read():
            raise HTTPException(409, problem)
        with adding, Session(engine) as session:
            storage(session)  # refuses if Drive is not connected
            wanted: dict[str, tuple[Chosen, str, int]] = {}
            for chosen in body.files:
                if chosen.sha256 in wanted or _already(session, user_id, chosen.sha256):
                    continue
                path = _staged_file(chosen.sha256)
                if path is None:
                    raise HTTPException(409, "choose the files again")
                name = storage(session).info(chosen.file_id).name
                wanted[chosen.sha256] = (chosen, name, count_pages([path]))
            if not wanted:
                raise HTTPException(409, "there is nothing new to add")
            total = sum(pages for _, _, pages in wanted.values())
            run = Run(user_id=user_id, limit_usd=body.limit_usd, batch=estimate(total)[1])
            session.add(run)
            session.flush()
            made = [
                Job(
                    user_id=user_id,
                    run_id=run.id,
                    kind="add",
                    name=name,
                    drive_file_id=chosen.file_id,
                    source_sha256=sha256,
                    hint=SourceHint(chosen.hint).value,
                    book_title=chosen.book_title or None,
                    pages=list(range(1, pages + 1)),
                    state="waiting",
                )
                for sha256, (chosen, name, pages) in wanted.items()
            ]
            session.add_all(made)
            session.commit()
            run_id, job_ids = run.id, [job.id for job in made]
        for job_id in job_ids:
            wake(job_id)
        return RunOut(run_id=run_id)

    def selected(session: Session, body: PageSelection) -> reread.Selection:
        version = jobs_context().reader.version
        pages = reread.chosen(
            session,
            user_id,
            version,
            page_ids=body.page_ids,
            flagged=bool(body.flagged),
            book_id=body.book_id,
            job_id=body.job_id,
            older=bool(body.older),
        )
        return reread.select_pages(session, user_id, version, pages)

    @app.post("/api/rereads/plan")
    def plan(body: PageSelection) -> Plan:
        with Session(engine) as session:
            found = selected(session, body)
        return Plan(
            pages=found.pages,
            to_pay=found.to_pay,
            cost_usd=found.cost_usd,
            batch=found.batch,
            no_source=found.no_source,
            can_read=cannot_read() is None,
        )

    @app.post("/api/rereads", dependencies=local)
    def read_again(body: NewReread) -> RunOut:
        with adding, Session(engine) as session:
            storage(session)  # refuses if Drive is not connected
            found = selected(session, body)
            if found.to_pay and (problem := cannot_read()):
                raise HTTPException(409, problem)
            job_ids = reread.start(session, user_id, found, body.limit_usd)
            if not job_ids:
                raise HTTPException(409, "there is nothing to read again")
            run_id = session.get_one(Job, job_ids[0]).run_id
            session.commit()
        for job_id in job_ids:
            wake(job_id)
        return RunOut(run_id=run_id)

    @app.get("/api/jobs")
    def listed() -> list[JobOut]:
        with Session(engine) as session:
            found = []
            for job in session.scalars(
                select(Job).where(Job.user_id == user_id).order_by(Job.id.desc())
            ):
                query = select(Reading).where(
                    Reading.user_id == user_id,
                    Reading.source_sha256 == job.source_sha256,
                    Reading.source_page.in_(job.pages),
                )
                if context:
                    query = query.where(Reading.version == context.reader.version)
                held = [r for r in session.scalars(query) if finished(r)]
                run = session.get_one(Run, job.run_id)
                total = len(job.pages)
                found.append(
                    JobOut(
                        id=job.id,
                        name=job.name,
                        kind=job.kind,
                        state=job.state,
                        reason=job.reason,
                        done_pages=total
                        if job.state == "done"
                        else len({r.source_page for r in held}),
                        total_pages=total,
                        tunes=job.tunes,
                        failed=sorted({r.source_page for r in held if r.error is not None}),
                        spent_usd=spent(session, run.id),
                        limit_usd=run.limit_usd,
                    )
                )
            return found

    def own(job_id: int) -> Context:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            if job is None or job.user_id != user_id:
                raise LookupError(f"no job {job_id}")
        return jobs_context()

    @app.post("/api/jobs/{job_id}/stop", status_code=204, dependencies=local)
    def stop(job_id: JobId) -> Response:
        advance.stop(own(job_id), job_id)
        wake(job_id)
        return Response(status_code=204)

    @app.post("/api/jobs/{job_id}/resume", status_code=204, dependencies=local)
    def resume(job_id: JobId, body: Resume) -> Response:
        advance.resume(own(job_id), job_id, body.limit_usd)
        wake(job_id)
        return Response(status_code=204)

    @app.post("/api/jobs/{job_id}/retry", status_code=204, dependencies=local)
    def retry(job_id: JobId) -> Response:
        advance.retry_failed(own(job_id), job_id)
        wake(job_id)
        return Response(status_code=204)
