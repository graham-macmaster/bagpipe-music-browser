"""Move one job one step.

All of a job's state is in the database or can be remade, and every step is safe
to repeat, so a job survives the process dying anywhere.
"""

import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from bagpipe.extraction.analyze import AnalysisError
from bagpipe.extraction.books import SourceHint
from bagpipe.extraction.cost import estimate_cost
from bagpipe.extraction.ingest import IngestError
from bagpipe.extraction.pipeline import build_index, prepare
from bagpipe.extraction.reader import Reader, Unavailable
from bagpipe.extraction.split import safe_name, write_outputs
from bagpipe.extraction.types import Page, PageAnalysis
from bagpipe.jobs.work import job_dir, staged
from bagpipe.library import models
from bagpipe.library.load import load_output
from bagpipe.library.models import Job, Reading, Run, SourceFile
from bagpipe.storage.base import AuthLapsed, Full, Missing, Storage, StorageError
from bagpipe.storage.hashes import md5_of, sha256_of
from bagpipe.storage.layout import SOURCES, Folders
from bagpipe.storage.push import push

ACTIVE = ("waiting", "reading", "sending", "batch")
_PAGES = TypeAdapter(list[Page])
_log = logging.getLogger(__name__)


class Failed(Exception):
    """The job cannot be done as it stands."""


@dataclass(frozen=True)
class Context:
    sessions: Callable[[], Session]
    user_id: int
    storage: Callable[[Session], Storage]
    reader: Reader


def run_of(session: Session, job_id: int) -> Run:
    return session.get_one(Run, session.get_one(Job, job_id).run_id)


def spent(session: Session, run_id: int) -> float:
    total = session.scalar(select(func.sum(Reading.cost_usd)).where(Reading.run_id == run_id))
    return float(total or 0)


def readings(session: Session, job: Job, version: str) -> dict[int, Reading]:
    """What is held for the job's pages, by source page."""
    found = session.scalars(
        select(Reading).where(
            Reading.user_id == job.user_id,
            Reading.source_sha256 == job.source_sha256,
            Reading.version == version,
            Reading.source_page.in_(job.pages),
        )
    )
    return {r.source_page: r for r in found}


def finished(reading: Reading | None) -> bool:
    return reading is not None and (reading.analysis is not None or reading.error is not None)


def move(context: Context, job_id: int, froms: tuple[str, ...], **values: object) -> bool:
    """Change a job's state, unless someone else has meanwhile (such as by stopping it)."""
    with context.sessions() as session, session.begin():
        changed = session.execute(
            update(Job)
            .where(Job.id == job_id, Job.user_id == context.user_id, Job.state.in_(froms))
            .values(**values)
            .returning(Job.id)
        )
        return changed.first() is not None


def _source(context: Context, session: Session, job: Job) -> Path:
    """The job's source file, here, under its own name."""
    name = safe_name(Path(job.name).stem) + Path(job.name).suffix.lower()
    target = job_dir(job.id) / "source" / name
    if target.is_file() and sha256_of(target) == job.source_sha256:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    held = staged(job.source_sha256, target.suffix)
    copy = _copy_row(session, job)
    if held.is_file():
        shutil.copyfile(held, target)
    else:
        file_id = copy.file_id if copy else job.drive_file_id
        if file_id is None:
            raise Failed("there is no copy of this file; add it again")
        try:
            context.storage(session).download(file_id, target)
        except Missing:
            raise Failed("the file is no longer in Drive; add it again") from None
    if sha256_of(target) != job.source_sha256:
        raise Failed("the file has changed since it was chosen; add it again")
    return target


def _copy_row(session: Session, job: Job) -> SourceFile | None:
    return session.scalar(
        select(SourceFile).where(
            SourceFile.user_id == job.user_id, SourceFile.sha256 == job.source_sha256
        )
    )


def _copy(context: Context, session: Session, job: Job, source: Path) -> None:
    """Keep the app's own copy in Sources/."""
    row = _copy_row(session, job)
    storage = context.storage(session)
    if row:
        try:
            storage.info(row.file_id)
            return
        except Missing:
            pass
    folder = Folders(session, job.user_id, storage).get(SOURCES)
    md5 = md5_of(source)
    # A run that lost the answer may have uploaded it already.
    same = [f.file_id for f in storage.find(job.name, folder) if f.md5 == md5]
    file_id = same[0] if same else storage.upload(source, job.name, folder).file_id
    if row is None:
        row = SourceFile(user_id=job.user_id, sha256=job.source_sha256, name=job.name)
        session.add(row)
    row.file_id = file_id
    session.commit()


def _prepare(job_id: int, source: Path) -> list[Page]:
    record = job_dir(job_id) / "pages.json"
    if record.is_file():
        pages = _PAGES.validate_json(record.read_bytes())
        if all(p.image_path.is_file() for p in pages):
            return pages
    pages = prepare([source], job_dir(job_id) / ".work")
    partial = record.with_suffix(".tmp")
    partial.write_bytes(_PAGES.dump_json(pages))
    partial.replace(record)
    return pages


def _read_next(context: Context, session: Session, job: Job, pages: list[Page]) -> bool:
    """Read one page that is not yet read. False if none is left."""
    held = readings(session, job, context.reader.version)
    page = next(
        (p for p in pages if p.source_page in job.pages and not finished(held.get(p.source_page))),
        None,
    )
    if page is None:
        return False
    run = session.get_one(Run, job.run_id)
    if spent(session, run.id) + estimate_cost(1) > run.limit_usd:
        move(context, job.id, ACTIVE, state="paused", reason="limit")
        return True
    row = held.get(page.source_page) or Reading(
        user_id=job.user_id,
        source_sha256=job.source_sha256,
        source_page=page.source_page,
        version=context.reader.version,
        cost_usd=0,
    )
    try:
        analysis, cost = context.reader.read(page.image_path)
    except AnalysisError as failure:
        row.error, cost = str(failure), failure.cost_usd
    else:
        row.analysis = analysis.model_dump(mode="json")
    row.cost_usd, row.run_id = row.cost_usd + cost, run.id
    session.add(row)
    session.commit()
    return True


def _finish(context: Context, session: Session, job: Job, pages: list[Page]) -> None:
    """Everything is read: put it in the library and in Drive."""
    held = readings(session, job, context.reader.version)
    analyses: dict[int, PageAnalysis | str] = {}
    for page in pages:
        reading = held[page.source_page]
        analyses[page.seq] = (
            PageAnalysis.model_validate(reading.analysis)
            if reading.analysis is not None
            else reading.error or "not read"
        )
    folder = job_dir(job.id)
    index = build_index(
        pages,
        analyses,
        hint=SourceHint(job.hint),
        book_title=job.book_title,
        cost_usd=sum(r.cost_usd for r in held.values()),
    )
    index = write_outputs(index, folder)
    load_output(session, job.user_id, folder)
    record = session.scalar(
        select(models.Import).where(
            models.Import.user_id == job.user_id,
            models.Import.root_path == str(folder.resolve()),
        )
    )
    assert record is not None
    for row in session.scalars(select(models.Page).where(models.Page.import_id == record.id)):
        if row.error is None:
            row.reading_version = context.reader.version
    session.commit()
    storage = context.storage(session)
    report = push(context.sessions, job.user_id, storage, [], import_id=record.id)
    if report.failed:
        raise Failed(f"could not store {', '.join(report.failed)}")
    if move(context, job.id, ACTIVE, state="done", reason=None, tunes=len(index.tunes)):
        shutil.rmtree(folder, ignore_errors=True)


def _step(context: Context, session: Session, job: Job) -> float | None:
    source = _source(context, session, job)
    _copy(context, session, job, source)
    pages = _prepare(job.id, source)
    if _read_next(context, session, job, pages):
        return 0
    _finish(context, session, job, pages)
    return None


def advance(context: Context, job_id: int) -> float | None:
    """Do one step. Returns the seconds until the next, or None if there is none."""
    if not move(context, job_id, ("waiting", "reading"), state="reading"):
        return None
    reason: str
    state = "paused"
    try:
        with context.sessions() as session:
            delay = _step(context, session, session.get_one(Job, job_id))
        return delay if _state(context, job_id) in ACTIVE else None
    except AuthLapsed:
        reason = "reconnect"
    except Full:
        reason = "full"
    except StorageError:
        reason = "offline"
    except Unavailable:
        reason = "claude"
    except (Failed, IngestError) as error:
        state, reason = "failed", str(error)
    except Exception as error:
        _log.exception("job %s failed", job_id)
        state, reason = "failed", f"unexpected error: {error}"
    move(context, job_id, ACTIVE, state=state, reason=reason)
    return None


def _state(context: Context, job_id: int) -> str:
    with context.sessions() as session:
        return session.get_one(Job, job_id).state


def failed_pages(context: Context, job_id: int) -> list[int]:
    with context.sessions() as session:
        held = readings(session, session.get_one(Job, job_id), context.reader.version)
        return sorted(page for page, r in held.items() if r.error is not None)


def stop(context: Context, job_id: int) -> None:
    move(context, job_id, (*ACTIVE, "paused"), state="stopped", reason=None)


def resume(context: Context, job_id: int, limit_usd: float | None) -> None:
    if limit_usd is not None:
        with context.sessions() as session, session.begin():
            run_of(session, job_id).limit_usd = limit_usd
    move(context, job_id, ("paused", "stopped", "failed"), state="waiting", reason=None)


def retry_failed(context: Context, job_id: int) -> None:
    with context.sessions() as session, session.begin():
        job = session.get_one(Job, job_id)
        run = session.get_one(Run, job.run_id)
        for reading in readings(session, job, context.reader.version).values():
            if reading.error is None:
                continue
            if reading.run_id == run.id:
                # Deleting the record must not give back money already spent.
                run.limit_usd -= reading.cost_usd
            session.delete(reading)
    move(context, job_id, ("done", "paused", "failed", "stopped"), state="waiting", reason=None)
