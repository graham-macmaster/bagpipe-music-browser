"""Reading many pages as Message Batches: half price, but it may take hours."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from bagpipe.extraction.analyze import AnalysisError, Attempt, combine
from bagpipe.extraction.cost import (
    BATCH_DISCOUNT,
    ESCALATION_MODEL,
    FIRST_PASS_MODEL,
    escalation_cost,
    estimate_cost,
)
from bagpipe.extraction.types import Page, PageAnalysis
from bagpipe.jobs.state import ACTIVE, Context, finished, move, readings, spent
from bagpipe.library.models import Job, Reading, Run

POLL_SECONDS = 60
_PER_BATCH = 100  # well inside the API's size limit
_MARGIN = 1.5  # estimates are only estimates


def _custom_id(page: Page, second: bool) -> str:
    return f"p{page.source_page}-{2 if second else 1}"


def _held_attempt(draft: dict[str, object]) -> Attempt:
    analysis = draft["analysis"]
    return Attempt(
        PageAnalysis.model_validate(analysis) if analysis is not None else None,
        0.0,
        str(draft["problem"]),
    )


def _collect(context: Context, session: Session, job: Job, pages: list[Page]) -> None:
    assert job.batch_id
    images = {
        _custom_id(page, second): page.image_path for page in pages for second in (False, True)
    }
    found = context.reader.results(job.batch_id, images)
    held = readings(session, job, context.reader.version)
    for page in pages:
        row = held.get(page.source_page)
        second = row is not None and row.draft is not None
        attempt = found.get(_custom_id(page, second))
        # A cancelled request was neither read nor charged: leave the page unread.
        if attempt is None or finished(row) or attempt.problem == "batch request canceled":
            continue
        if row is None:
            row = Reading(
                user_id=job.user_id,
                source_sha256=job.source_sha256,
                source_page=page.source_page,
                version=context.reader.version,
                cost_usd=0,
            )
            session.add(row)
        row.cost_usd += attempt.cost_usd
        row.run_id = job.run_id
        if row.draft is None and attempt.doubtful and (attempt.analysis or attempt.cost_usd):
            row.draft = {
                "analysis": attempt.analysis and attempt.analysis.model_dump(mode="json"),
                "problem": attempt.problem,
            }
            continue
        try:
            if row.draft is None:
                analysis, _ = combine(attempt, None)
            else:
                analysis, _ = combine(_held_attempt(row.draft), attempt)
        except AnalysisError as failure:
            row.error = str(failure)
        else:
            row.analysis = analysis.model_dump(mode="json")
        row.draft = None
    job.batch_id, job.reserved_usd = None, 0
    # In the same commit: a job left "batch" with no batch could never send again.
    session.execute(
        update(Job).where(Job.id == job.id, Job.state == "batch").values(state="reading")
    )
    session.commit()


def _others_out(session: Session, job: Job) -> tuple[float, bool]:
    """What the run's other files have out, and whether any of it is still coming."""
    others = session.scalars(
        select(Job).where(Job.run_id == job.run_id, Job.id != job.id, Job.reserved_usd > 0)
    ).all()
    coming = any(o.state in ("sending", "batch", "stopped") for o in others)
    return sum(o.reserved_usd for o in others), coming


def step(context: Context, session: Session, job: Job, pages: list[Page]) -> float | None:
    """Send, wait for or collect a batch. None once every page is read."""
    wanted = [p for p in pages if p.source_page in job.pages]
    if job.batch_id:
        if not context.reader.ended(job.batch_id):
            return POLL_SECONDS
        _collect(context, session, job, wanted)
        return 0
    if job.state == "sending":
        # It may or may not have arrived, and sending again may pay twice.
        move(context, job.id, ("sending",), state="paused", reason="unsure")
        return 0
    if job.state == "stopped":
        return 0
    held = readings(session, job, context.reader.version)
    unread = [p for p in wanted if not finished(held.get(p.source_page))]
    if not unread:
        return None
    firsts = [p for p in unread if p.source_page not in held]
    second = not firsts
    group = (firsts or unread)[:_PER_BATCH]
    per_page = escalation_cost() if second else estimate_cost(1)
    reserve = per_page * BATCH_DISCOUNT * _MARGIN
    run = session.get_one(Run, job.run_id)
    used = spent(session, run.id)
    out, coming = _others_out(session, job)
    # Only as many pages as the limit surely covers; the rest wait to see what these cost.
    group = group[: max(0, int((run.limit_usd - used - out) / reserve))]
    needed = len(group) * reserve
    if not group:
        # What is out often costs less than reserved, so there may be room later.
        if coming and used + reserve <= run.limit_usd:
            return POLL_SECONDS
        move(context, job.id, ACTIVE, state="paused", reason="limit")
        return 0
    model = ESCALATION_MODEL if second else FIRST_PASS_MODEL
    items = [(_custom_id(p, second), p.image_path, model) for p in group]
    if not move(context, job.id, ("reading",), state="sending", reserved_usd=needed):
        return 0
    batch_id = context.reader.submit(items)
    # One change, so that no death leaves the id and the state disagreeing.
    if not move(context, job.id, ("sending",), state="batch", batch_id=batch_id):
        # Stopped meanwhile. Still recorded: what is paid for is collected.
        move(context, job.id, ("stopped",), batch_id=batch_id)
        context.reader.cancel(batch_id)
    return POLL_SECONDS
