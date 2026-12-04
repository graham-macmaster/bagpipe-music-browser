"""'This is wrong': marks on tunes, and the pages they point at."""

from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from bagpipe.library.identity import own_tune
from bagpipe.library.models import Flag, Page, Segment, SourceFile, Tune


@dataclass(frozen=True)
class Flagged:
    id: int
    title: str
    note: str


@dataclass(frozen=True)
class FlaggedPage:
    page_id: int
    source_name: str
    source_page: int
    rereadable: bool  # a copy of the source file is in storage
    tunes: list[Flagged]


def note_on(session: Session, tune_id: int) -> str | None:
    return session.scalar(select(Flag.note).where(Flag.tune_id == tune_id))


def put(session: Session, user_id: int, tune_id: int, note: str) -> None:
    tune = own_tune(session, user_id, tune_id)
    row = session.scalar(select(Flag).where(Flag.tune_id == tune.id))
    if row is None:
        session.add(Flag(user_id=user_id, tune_id=tune.id, note=note))
    else:
        row.note = note


def remove(session: Session, user_id: int, tune_id: int) -> None:
    tune = own_tune(session, user_id, tune_id)
    session.execute(delete(Flag).where(Flag.tune_id == tune.id))


def pages(session: Session, user_id: int) -> list[FlaggedPage]:
    """Every page holding part of a flagged tune."""
    rows = session.execute(
        select(Page, Tune.id, Tune.title, Flag.note)
        .join(Segment, Segment.page_id == Page.id)
        .join(Tune, Tune.id == Segment.tune_id)
        .join(Flag, Flag.tune_id == Tune.id)
        .where(Page.user_id == user_id)
        .order_by(Page.source_name, Page.source_page, Page.id, Segment.y0, Tune.id)
    )
    held = set(session.scalars(select(SourceFile.sha256).where(SourceFile.user_id == user_id)))
    found: dict[int, FlaggedPage] = {}
    for page, tune_id, title, note in rows:
        entry = found.setdefault(
            page.id,
            FlaggedPage(
                page.id, page.source_name, page.source_page, page.source_sha256 in held, []
            ),
        )
        # A tune with two parts on one page is listed once.
        if all(t.id != tune_id for t in entry.tunes):
            entry.tunes.append(Flagged(tune_id, title, note))
    return list(found.values())
