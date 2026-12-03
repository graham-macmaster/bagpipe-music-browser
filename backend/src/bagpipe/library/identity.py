"""Group settings of the same tune.

Only equal titles with agreeing composer and type are grouped automatically;
anything merely similar is suggested for a person to decide.
"""

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.orm import Session

from bagpipe.library.matching import (
    composers_compatible,
    is_anyone,
    title_key,
    types_compatible,
)
from bagpipe.library.models import IdentitySuggestion, Tune, TuneIdentity

_SIMILAR = 0.6
_UNTITLED = "Untitled (page"


def nameless(title: str) -> bool:
    return title.startswith(_UNTITLED) or not title_key(title)


def _matches(session: Session, tune: Tune, identity: TuneIdentity) -> bool:
    """Agreement with every member: a vague one must not admit everyone."""
    if identity.search_title != title_key(tune.title):
        return False
    members = session.scalars(
        select(Tune).where(Tune.identity_id == identity.id, Tune.id.is_distinct_from(tune.id))
    )
    return all(
        composers_compatible(tune.composer, other.composer)
        and types_compatible(tune.tune_type, other.tune_type)
        for other in members
    )


def _new_identity(tune: Tune) -> TuneIdentity:
    return TuneIdentity(
        user_id=tune.user_id,
        title=tune.title,
        search_title=title_key(tune.title),
        composer=tune.composer,
        tune_type=tune.tune_type,
    )


def refresh_identity(session: Session, identity_id: int) -> None:
    """Describe an identity from its settings, or delete it if it has none."""
    identity = session.get_one(TuneIdentity, identity_id)
    members = list(
        session.scalars(select(Tune).where(Tune.identity_id == identity_id).order_by(Tune.id))
    )
    if not members:
        session.delete(identity)
    else:
        identity.title = members[0].title
        identity.search_title = title_key(members[0].title)
        composers = [t.composer for t in members if t.composer]
        named = (c for c in composers if not is_anyone(c))
        identity.composer = next(named, composers[0] if composers else None)
        identity.tune_type = next((t.tune_type for t in members if t.tune_type), None)
    session.flush()


def _shared(session: Session, tune: Tune) -> bool:
    return bool(
        session.scalar(
            select(exists().where(Tune.identity_id == tune.identity_id, Tune.id != tune.id))
        )
    )


def _similar(session: Session, tune: Tune) -> list[tuple[TuneIdentity, float]]:
    key = title_key(tune.title)
    score = func.similarity(TuneIdentity.search_title, key)
    query = (
        select(TuneIdentity, score)
        .where(
            TuneIdentity.user_id == tune.user_id,
            TuneIdentity.id != tune.identity_id,
            ~TuneIdentity.title.startswith(_UNTITLED),
            or_(TuneIdentity.search_title == key, score >= _SIMILAR),
        )
        .order_by(score.desc(), TuneIdentity.id)
    )
    return [(identity, value) for identity, value in session.execute(query)]


def _suggest(session: Session, tune: Tune) -> None:
    session.execute(
        delete(IdentitySuggestion).where(
            IdentitySuggestion.tune_id == tune.id, ~IdentitySuggestion.dismissed
        )
    )
    if nameless(tune.title):
        return
    dismissed = set(
        session.scalars(
            select(IdentitySuggestion.identity_id).where(IdentitySuggestion.tune_id == tune.id)
        )
    )
    session.add_all(
        IdentitySuggestion(
            user_id=tune.user_id, tune_id=tune.id, identity_id=identity.id, score=score
        )
        for identity, score in _similar(session, tune)
        if identity.id not in dismissed
    )
    session.flush()


def link_tune(session: Session, tune: Tune) -> None:
    """Put a new or changed tune in the right group. Safe to call repeatedly."""
    previous = tune.identity_id
    with session.no_autoflush:
        current = session.get(TuneIdentity, previous) if previous else None
        shared = current is not None and _shared(session, tune)
        target = current if current and shared and _matches(session, tune, current) else None
        if target is None and not nameless(tune.title):
            candidates = session.scalars(
                select(TuneIdentity)
                .where(
                    TuneIdentity.user_id == tune.user_id,
                    TuneIdentity.search_title == title_key(tune.title),
                )
                .order_by(TuneIdentity.id)
            )
            target = next(
                (i for i in candidates if i.id != previous and _matches(session, tune, i)), None
            )
    if target is None:
        # A group of one simply follows its tune.
        target = current if current and not shared else _new_identity(tune)
    tune.identity = target
    session.add(tune)
    session.flush()
    refresh_identity(session, target.id)
    if previous and previous != target.id:
        refresh_identity(session, previous)
    _suggest(session, tune)


def own_tune(session: Session, user_id: int, tune_id: int) -> Tune:
    tune = session.get(Tune, tune_id)
    if tune is None or tune.user_id != user_id:
        raise LookupError(f"no tune {tune_id}")
    return tune


def set_identity(session: Session, user_id: int, tune_id: int, identity_id: int | None) -> Tune:
    """A person's grouping decision: join `identity_id`, or None to stand alone."""
    tune = own_tune(session, user_id, tune_id)
    previous = tune.identity_id
    if identity_id is None:
        target = _new_identity(tune) if _shared(session, tune) else tune.identity
    else:
        found = session.get(TuneIdentity, identity_id)
        if found is None or found.user_id != user_id:
            raise LookupError(f"no tune group {identity_id}")
        target = found
    tune.identity = target
    tune.identity_locked = True
    session.flush()
    session.execute(
        delete(IdentitySuggestion).where(
            IdentitySuggestion.tune_id == tune.id, ~IdentitySuggestion.dismissed
        )
    )
    refresh_identity(session, target.id)
    if previous != target.id:
        refresh_identity(session, previous)
    return tune


def dismiss_suggestion(session: Session, user_id: int, suggestion_id: int) -> None:
    suggestion = session.get(IdentitySuggestion, suggestion_id)
    if suggestion is None or suggestion.user_id != user_id:
        raise LookupError(f"no suggestion {suggestion_id}")
    suggestion.dismissed = True
    session.flush()
