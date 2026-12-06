"""Search the library, one result per tune however many settings it has."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, func, literal, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session, selectinload

from bagpipe.library.matching import title_key
from bagpipe.library.models import Page, Segment, Tune, TuneIdentity
from bagpipe.library.shelf import shelf

_SIMILAR = 0.45


@dataclass
class Query:
    q: str = ""
    composer: str | None = None  # any part of the name
    composer_exact: str | None = None
    tune_type: str | None = None
    time_signature: str | None = None
    parts: int | None = None
    book_id: str | None = None  # a book on the shelf
    source: str | None = None  # "book" or "loose"
    reviewed: bool | None = None
    limit: int = 50
    offset: int = 0


@dataclass
class Group:
    identity: TuneIdentity
    settings: list[Tune]
    setting_count: int


def _filters(session: Session, user_id: int, query: Query) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = [Tune.user_id == user_id]
    if query.composer:
        found.append(Tune.composer.icontains(query.composer, autoescape=True))
    exact: Iterable[tuple[InstrumentedAttribute[Any], object]] = (
        (Tune.composer, query.composer_exact),
        (Tune.tune_type, query.tune_type),
        (Tune.time_signature, query.time_signature),
        (Tune.parts, query.parts),
        (Tune.reviewed, query.reviewed),
    )
    found += [column == value for column, value in exact if value is not None and value != ""]
    on = select(Segment.tune_id).join(Page, Page.id == Segment.page_id)
    on = on.where(Page.user_id == user_id)
    if query.book_id:
        found.append(Tune.id.in_(on.where(Page.source_sha256 == query.book_id)))
    if query.source:
        # By the page a tune starts on, as its label is.
        booked = Tune.id.in_(
            on.where(Segment.position == 0, Page.source_sha256.in_(list(shelf(session, user_id))))
        )
        found.append(booked if query.source == "book" else ~booked)
    return found


def search(session: Session, user_id: int, query: Query) -> tuple[int, list[Group]]:
    """Total matching groups, and one page of them."""
    key = title_key(query.q)
    if query.q.strip() and not key:
        return 0, []
    filters = _filters(session, user_id, query)
    score: ColumnElement[float] = literal(0.0)
    if key:
        score = func.word_similarity(key, Tune.search_text)
        filters.append(or_(Tune.search_text.contains(key, autoescape=True), score >= _SIMILAR))

    matching = (
        select(Tune.identity_id, func.max(score).label("score"))
        .where(*filters)
        .group_by(Tune.identity_id)
        .subquery()
    )
    total = session.scalar(select(func.count()).select_from(matching)) or 0
    identities = list(
        session.scalars(
            select(TuneIdentity)
            .join(matching, matching.c.identity_id == TuneIdentity.id)
            .order_by(matching.c.score.desc(), TuneIdentity.search_title, TuneIdentity.id)
            .limit(query.limit)
            .offset(query.offset)
        )
    )
    ids = [i.id for i in identities]
    settings: dict[int, list[Tune]] = {i: [] for i in ids}
    for tune in session.scalars(
        select(Tune)
        .where(*filters, Tune.identity_id.in_(ids))
        .options(
            selectinload(Tune.segments).selectinload(Segment.page).selectinload(Page.parent),
        )
        .order_by(Tune.id)
    ):
        settings[tune.identity_id].append(tune)
    counted = session.execute(
        select(Tune.identity_id, func.count())
        .where(Tune.user_id == user_id, Tune.identity_id.in_(ids))
        .group_by(Tune.identity_id)
    )
    counts = {identity_id: number for identity_id, number in counted}
    return total, [Group(i, settings[i.id], counts[i.id]) for i in identities]


def facets(session: Session, user_id: int) -> dict[str, list[Any]]:
    """The values worth offering as filters."""
    columns: dict[str, InstrumentedAttribute[Any]] = {
        "composers": Tune.composer,
        "tune_types": Tune.tune_type,
        "time_signatures": Tune.time_signature,
        "parts": Tune.parts,
    }
    return {
        name: sorted(
            session.scalars(
                select(column).where(Tune.user_id == user_id, column.is_not(None)).distinct()
            )
        )
        for name, column in columns.items()
    }
