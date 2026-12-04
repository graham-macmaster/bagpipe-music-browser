"""What a new reading of some pages would change."""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.extraction import types
from bagpipe.library.load import READ_FIELDS, overlap, pair_tunes
from bagpipe.library.models import Page, Segment, Tune

_SAME_PLACE = 0.9


@dataclass
class Comparison:
    added: list[types.Tune] = field(default_factory=list)
    removed: list[Tune] = field(default_factory=list)
    changed: list[tuple[Tune, types.Tune]] = field(default_factory=list)
    # Not in the new reading, but a person has worked on them.
    kept_by_person: list[Tune] = field(default_factory=list)
    # Every new tune that is an old one, by the new one's id, changed or not.
    paired: dict[str, Tune] = field(default_factory=dict)

    @property
    def differs(self) -> bool:
        return bool(self.added or self.removed or self.changed or self.kept_by_person)


def touched(tune: Tune) -> bool:
    """Whether a person has edited or checked it."""
    return bool(tune.reviewed or tune.edited_fields or tune.identity_locked)


def tunes_on(session: Session, user_id: int, page_ids: list[int]) -> list[Tune]:
    """Tunes that start on one of these pages."""
    return list(
        session.scalars(
            select(Tune)
            .join(Segment)
            .where(Tune.user_id == user_id, Segment.position == 0, Segment.page_id.in_(page_ids))
            .order_by(Tune.id)
        )
    )


def _differs(old: Tune, new: types.Tune) -> bool:
    """Only what accepting would change: never what a person has set."""
    if len(old.segments) != len(new.segments):
        return True
    for segment, found in zip(old.segments, new.segments, strict=True):
        if segment.page_id != found.page_seq or overlap(found.box, segment) < _SAME_PLACE:
            return True
    if old.read_title != new.title:
        return True
    return not old.reviewed and any(
        getattr(old, name) != getattr(new, name)
        for name in READ_FIELDS
        if name != "title" and name not in (old.edited_fields or [])
    )


def compare(
    session: Session, user_id: int, page_ids: list[int], new: list[types.Tune]
) -> Comparison:
    """`new` holds each segment's page id as its page_seq."""
    pages = {
        p.id: p
        for p in session.scalars(select(Page).where(Page.user_id == user_id, Page.id.in_(page_ids)))
    }
    old = tunes_on(session, user_id, page_ids)
    pairs = pair_tunes(new, pages, old)
    found = Comparison(paired=pairs)
    for tune in new:
        match = pairs.get(tune.id)
        if match is None:
            found.added.append(tune)
        elif _differs(match, tune):
            found.changed.append((match, tune))
    paired = {t.id for t in pairs.values()}
    for gone in old:
        if gone.id not in paired:
            (found.kept_by_person if touched(gone) else found.removed).append(gone)
    return found
