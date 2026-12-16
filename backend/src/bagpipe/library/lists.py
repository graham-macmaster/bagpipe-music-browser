"""Named, ordered lists of tunes. Nothing here commits: the caller does."""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bagpipe.library.identity import own_tune
from bagpipe.library.models import ListTune, Tune, TuneList

FAVORITES = "Favorites"
MAX_NAME = 100


@dataclass(frozen=True)
class ListOut:
    id: int
    name: str
    tunes: int


@dataclass(frozen=True)
class ListedTune:
    id: int
    title: str
    composer: str | None
    tune_type: str | None


@dataclass(frozen=True)
class ListDetail:
    id: int
    name: str
    tunes: list[ListedTune]


@dataclass(frozen=True)
class Membership:
    id: int
    name: str
    member: bool


def _clean(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("a list needs a name")
    if len(name) > MAX_NAME or "\x00" in name:
        raise ValueError(f"a list name is at most {MAX_NAME} characters, without NUL")
    return name


def _own(session: Session, user_id: int, list_id: int) -> TuneList:
    row = session.get(TuneList, list_id)
    if row is None or row.user_id != user_id:
        raise LookupError(f"no list {list_id}")
    return row


def _taken(session: Session, user_id: int, name: str, *, besides: int | None = None) -> bool:
    found = select(TuneList.id).where(TuneList.user_id == user_id, TuneList.name == name)
    return any(i != besides for i in session.scalars(found))


def _links(session: Session, list_id: int) -> list[ListTune]:
    found = select(ListTune).where(ListTune.list_id == list_id).order_by(ListTune.position)
    return list(session.scalars(found))


def _renumber(session: Session, links: list[ListTune]) -> None:
    for position, link in enumerate(links):
        if link.position != position:
            link.position = position
    session.flush()


def all_lists(session: Session, user_id: int) -> list[ListOut]:
    count = select(ListTune.list_id, func.count().label("n")).group_by(ListTune.list_id).subquery()
    found = (
        select(TuneList.id, TuneList.name, func.coalesce(count.c.n, 0))
        .outerjoin(count, count.c.list_id == TuneList.id)
        .where(TuneList.user_id == user_id)
        .order_by(func.lower(TuneList.name), TuneList.id)
    )
    return [ListOut(i, name, n) for i, name, n in session.execute(found)]


def create(session: Session, user_id: int, name: str) -> ListOut:
    name = _clean(name)
    if _taken(session, user_id, name):
        raise ValueError(f"there is already a list called {name}")
    row = TuneList(user_id=user_id, name=name)
    session.add(row)
    session.flush()
    return ListOut(row.id, row.name, 0)


def rename(session: Session, user_id: int, list_id: int, name: str) -> None:
    row = _own(session, user_id, list_id)
    name = _clean(name)
    if _taken(session, user_id, name, besides=row.id):
        raise ValueError(f"there is already a list called {name}")
    row.name = name
    session.flush()


def delete(session: Session, user_id: int, list_id: int) -> None:
    session.delete(_own(session, user_id, list_id))
    session.flush()


def detail(session: Session, user_id: int, list_id: int) -> ListDetail:
    row = _own(session, user_id, list_id)
    found = (
        select(Tune.id, Tune.title, Tune.composer, Tune.tune_type)
        .join(ListTune, ListTune.tune_id == Tune.id)
        .where(ListTune.list_id == row.id)
        .order_by(ListTune.position)
    )
    return ListDetail(row.id, row.name, [ListedTune(*r) for r in session.execute(found)])


def put_tune(
    session: Session, user_id: int, list_id: int, tune_id: int, position: int | None
) -> None:
    """Adds a tune at the end, or at `position`; moves it there if it is already in."""
    row = _own(session, user_id, list_id)
    tune = own_tune(session, user_id, tune_id)
    links = _links(session, row.id)
    here = next((link for link in links if link.tune_id == tune.id), None)
    if here is None:
        here = ListTune(user_id=user_id, list_id=row.id, tune_id=tune.id, position=len(links))
        session.add(here)
        links.append(here)
    elif position is None:
        return
    if position is not None:
        links.remove(here)
        links.insert(max(0, min(position, len(links))), here)
    _renumber(session, links)


def remove_tune(session: Session, user_id: int, list_id: int, tune_id: int) -> None:
    row = _own(session, user_id, list_id)
    own_tune(session, user_id, tune_id)
    links = _links(session, row.id)
    for link in links:
        if link.tune_id == tune_id:
            session.delete(link)
    session.flush()
    _renumber(session, [link for link in links if link.tune_id != tune_id])


def memberships(session: Session, user_id: int, tune_id: int) -> list[Membership]:
    own_tune(session, user_id, tune_id)
    held = set(session.scalars(select(ListTune.list_id).where(ListTune.tune_id == tune_id)))
    return [Membership(x.id, x.name, x.id in held) for x in all_lists(session, user_id)]


def set_favorite(session: Session, user_id: int, tune_id: int, on: bool) -> None:
    own_tune(session, user_id, tune_id)
    row = session.scalar(
        select(TuneList).where(TuneList.user_id == user_id, TuneList.name == FAVORITES)
    )
    if on:
        list_id = row.id if row else create(session, user_id, FAVORITES).id
        put_tune(session, user_id, list_id, tune_id, None)
    elif row:
        remove_tune(session, user_id, row.id, tune_id)
