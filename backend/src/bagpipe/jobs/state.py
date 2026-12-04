"""What jobs hold in the database, shared by the ways of reading."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from bagpipe.extraction.reader import Reader
from bagpipe.library.models import Job, Reading, Run
from bagpipe.storage.base import Storage

ACTIVE = ("waiting", "reading", "sending", "batch")


@dataclass(frozen=True)
class Context:
    sessions: Callable[[], Session]
    user_id: int
    storage: Callable[[Session], Storage]
    reader: Reader
    # Told after each step, so that what was paid for gets backed up.
    changed: Callable[[], None] = lambda: None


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
