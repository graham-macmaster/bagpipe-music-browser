"""Read pages again. Nothing in the library changes until a person accepts."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from bagpipe.extraction.assemble import assemble_tunes
from bagpipe.extraction.cost import estimate
from bagpipe.extraction.text import in_reading_order
from bagpipe.extraction.types import (
    Attribution,
    PageAnalysis,
    PageResult,
)
from bagpipe.extraction.types import Page as PageImage
from bagpipe.extraction.types import Tune as ReadTune
from bagpipe.jobs.state import ACTIVE, Context, finished, move, readings
from bagpipe.library import flags
from bagpipe.library.compare import compare
from bagpipe.library.models import Book, Job, Page, Proposal, Reading, Run, Segment, SourceFile

_UNFINISHED = (*ACTIVE, "paused")


def groups(session: Session, user_id: int, page_ids: Iterable[int]) -> list[list[int]]:
    """The pages, with every page that shares a tune with them, grouped by sharing."""
    owned = select(Page.id).where(Page.user_id == user_id, Page.id.in_(list(page_ids)))
    waiting = set(session.scalars(owned))
    found: list[list[int]] = []
    while waiting:
        group = {waiting.pop()}
        while True:
            tunes = select(Segment.tune_id).where(Segment.page_id.in_(group))
            shared = set(session.scalars(select(Segment.page_id).where(Segment.tune_id.in_(tunes))))
            if shared <= group:
                break
            group |= shared
        waiting -= group
        found.append(sorted(group))
    return sorted(found)


def chosen(
    session: Session,
    user_id: int,
    version: str,
    *,
    page_ids: list[int] | None = None,
    flagged: bool = False,
    book_id: str | None = None,
    job_id: int | None = None,
    older: bool = False,
) -> list[int]:
    """The page ids a selection means."""
    query = select(Page.id).where(Page.user_id == user_id).order_by(Page.id)
    if page_ids is not None:
        query = query.where(Page.id.in_(page_ids))
    elif flagged:
        query = query.where(Page.id.in_([p.page_id for p in flags.pages(session, user_id)]))
    elif book_id is not None:
        query = query.where(Page.source_sha256 == book_id)
    elif job_id is not None:
        job = session.get(Job, job_id)
        if job is None or job.user_id != user_id:
            raise LookupError(f"no job {job_id}")
        query = query.where(Page.source_sha256 == job.source_sha256)
    elif older:
        query = query.where(or_(Page.reading_version.is_(None), Page.reading_version != version))
    else:
        return []
    return list(session.scalars(query))


def pending_pages(session: Session, user_id: int) -> set[int]:
    """Pages whose comparison is waiting for a person."""
    found = session.scalars(
        select(Proposal.page_ids).where(Proposal.user_id == user_id, Proposal.state == "pending")
    )
    return {page for pages in found for page in pages}


def _being_read(session: Session, user_id: int) -> set[int]:
    jobs = session.scalars(
        select(Job).where(
            Job.user_id == user_id,
            Job.kind == "reread",
            or_(Job.state.in_(_UNFINISHED), (Job.state == "stopped") & Job.batch_id.is_not(None)),
        )
    )
    found: set[int] = set()
    for job in jobs:
        found.update(
            session.scalars(
                select(Page.id).where(
                    Page.user_id == user_id,
                    Page.source_sha256 == job.source_sha256,
                    Page.source_page.in_(job.pages),
                )
            )
        )
    return found


@dataclass
class Selection:
    pages: int = 0
    to_pay: int = 0  # those the current method has not read
    no_source: list[str] = field(default_factory=list)
    # Source pages to read, by source hash.
    sources: dict[str, list[int]] = field(default_factory=dict)

    @property
    def cost_usd(self) -> float:
        return estimate(self.to_pay)[0]

    @property
    def batch(self) -> bool:
        return estimate(self.to_pay)[1]


def select_pages(session: Session, user_id: int, version: str, page_ids: list[int]) -> Selection:
    """What reading these pages again would involve."""
    busy = pending_pages(session, user_id) | _being_read(session, user_id)
    held = set(session.scalars(select(SourceFile.sha256).where(SourceFile.user_id == user_id)))
    read = {
        (r.source_sha256, r.source_page)
        for r in session.scalars(
            select(Reading).where(Reading.user_id == user_id, Reading.version == version)
        )
        if finished(r)
    }
    selection = Selection()
    missing: set[str] = set()
    for group in groups(session, user_id, page_ids):
        if busy.intersection(group):
            continue
        pages = list(session.scalars(select(Page).where(Page.id.in_(group)).order_by(Page.seq)))
        gone = {p.source_name for p in pages if p.source_sha256 not in held}
        if gone:
            missing |= gone
            continue
        for page in pages:
            selection.sources.setdefault(page.source_sha256, []).append(page.source_page)
            selection.pages += 1
            selection.to_pay += (page.source_sha256, page.source_page) not in read
    selection.no_source = sorted(missing)
    return selection


def start(session: Session, user_id: int, selection: Selection, limit_usd: float) -> list[int]:
    """One job for each source file, under one limit. The caller commits."""
    if not selection.sources:
        return []
    run = Run(user_id=user_id, limit_usd=limit_usd, batch=selection.batch)
    session.add(run)
    session.flush()
    jobs = []
    for sha256, pages in selection.sources.items():
        copy = session.scalars(
            select(SourceFile).where(SourceFile.user_id == user_id, SourceFile.sha256 == sha256)
        ).one()
        jobs.append(
            Job(
                user_id=user_id,
                run_id=run.id,
                kind="reread",
                name=copy.name,
                source_sha256=sha256,
                hint="auto",
                pages=sorted(pages),
                state="waiting",
            )
        )
    session.add_all(jobs)
    session.flush()
    return [job.id for job in jobs]


def _own_pages(session: Session, job: Job) -> list[Page]:
    return list(
        session.scalars(
            select(Page).where(
                Page.user_id == job.user_id,
                Page.source_sha256 == job.source_sha256,
                Page.source_page.in_(job.pages),
            )
        )
    )


def extend(context: Context, session: Session, job: Job) -> bool:
    """Add pages that a new reading says a tune carries on to. True if any were."""
    held = readings(session, job, context.reader.version)
    wanted: set[int] = set()
    for page in _own_pages(session, job):
        reading = held.get(page.source_page)
        if reading is None or reading.analysis is None:
            continue
        regions = in_reading_order(PageAnalysis.model_validate(reading.analysis).tunes)
        if not regions:
            continue
        steps = [-1] if regions[0].continues_from_previous else []
        if regions[-1].continues_on_next:
            steps.append(1)
        for step in steps:
            neighbour = session.scalar(
                select(Page).where(
                    Page.import_id == page.import_id,
                    Page.seq == page.seq + step,
                    # A job reads one file.
                    Page.source_sha256 == job.source_sha256,
                    Page.source_page.not_in(job.pages),
                )
            )
            if neighbour:
                wanted.add(neighbour.id)
    wanted -= pending_pages(session, job.user_id)
    more = {
        p.source_page
        for group in groups(session, job.user_id, wanted)
        for p in session.scalars(
            select(Page).where(Page.id.in_(group), Page.source_sha256 == job.source_sha256)
        )
    } - set(job.pages)
    if not more:
        return False
    job.pages = sorted({*job.pages, *more})
    session.commit()
    return True


def _joined(session: Session, job: Job, version: str) -> list[list[int]]:
    """The job's groups, with neighbours that a new tune runs on to."""
    own = _own_pages(session, job)
    found = groups(session, job.user_id, [p.id for p in own])
    by_seq = {
        (p.import_id, p.seq): p.id
        for p in session.scalars(select(Page).where(Page.id.in_([i for g in found for i in g])))
    }
    # Pages read together may now share a tune that they did not before.
    merged: list[list[int]] = []
    previous: Page | None = None
    for group in sorted(found, key=lambda g: _place(session, g[0])):
        first = session.get_one(Page, group[0])
        if (
            merged
            and previous
            and by_seq.get((first.import_id, first.seq - 1)) in merged[-1]
            and _carries_on(session, job.user_id, version, previous, first)
        ):
            merged[-1] += group
        else:
            merged.append(list(group))
        previous = session.get_one(Page, merged[-1][-1])
    return merged


def _place(session: Session, page_id: int) -> tuple[int, int]:
    page = session.get_one(Page, page_id)
    return page.import_id, page.seq


def _reading(session: Session, user_id: int, version: str, page: Page) -> Reading | None:
    return session.scalar(
        select(Reading).where(
            Reading.user_id == user_id,
            Reading.source_sha256 == page.source_sha256,
            Reading.source_page == page.source_page,
            Reading.version == version,
        )
    )


def _carries_on(session: Session, user_id: int, version: str, last: Page, first: Page) -> bool:
    for page, end in ((last, True), (first, False)):
        reading = _reading(session, user_id, version, page)
        if reading is None or reading.analysis is None:
            continue
        regions = in_reading_order(PageAnalysis.model_validate(reading.analysis).tunes)
        if regions and (
            regions[-1].continues_on_next if end else regions[0].continues_from_previous
        ):
            return True
    return False


def new_tunes(
    session: Session, user_id: int, version: str, page_ids: list[int]
) -> list[ReadTune] | None:
    """The tunes this version finds on the pages, with page ids as each page_seq.

    None unless every page has been read. Each page keeps its book and attribution.
    """
    pages = list(
        session.scalars(
            select(Page)
            .where(Page.user_id == user_id, Page.id.in_(page_ids))
            .order_by(Page.import_id, Page.seq)
        )
    )
    imports: dict[int, list[PageResult]] = {}
    ids: dict[tuple[int, int], int] = {}
    for page in pages:
        reading = _reading(session, user_id, version, page)
        if reading is None or reading.analysis is None:
            return None
        analysis = PageAnalysis.model_validate(reading.analysis)
        book = session.get(Book, page.book_id) if page.book_id else None
        imports.setdefault(page.import_id, []).append(
            PageResult(
                page=PageImage(
                    seq=page.seq,
                    source_name=page.source_name,
                    source_page=page.source_page,
                    image_path=Path(page.image_path),
                ),
                analysis=analysis,
                error=None,
                attribution=Attribution(page.attribution),
                book_key=book.key if book else None,
            )
        )
        ids[page.import_id, page.seq] = page.id
    found: list[ReadTune] = []
    for import_id, results in imports.items():
        for tune in assemble_tunes(results):
            segments = [
                s.model_copy(update={"page_seq": ids[import_id, s.page_seq]}) for s in tune.segments
            ]
            found.append(
                tune.model_copy(update={"id": f"{import_id}-{tune.id}", "segments": segments})
            )
    return found


def finish(context: Context, session: Session, job: Job) -> None:
    """Everything is read: ask about what differs, and mark what does not."""
    version = context.reader.version
    for group in _joined(session, job, version):
        if pending_pages(session, job.user_id).intersection(group):
            continue
        tunes = new_tunes(session, job.user_id, version, group)
        if tunes is None:
            continue
        if compare(session, job.user_id, group, tunes).differs:
            session.add(
                Proposal(
                    user_id=job.user_id,
                    job_id=job.id,
                    page_ids=sorted(group),
                    version=version,
                    state="pending",
                )
            )
        else:
            for page in session.scalars(select(Page).where(Page.id.in_(group))):
                page.reading_version = version
        session.commit()
    asked = session.scalar(select(func.count()).where(Proposal.job_id == job.id))
    move(context, job.id, ACTIVE, state="done", reason=None, tunes=asked or 0)
