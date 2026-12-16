from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.library import lists
from bagpipe.library.models import ListTune, Tune, TuneList, User
from tests.library.outputs import T, load, make_output, rows


@pytest.fixture
def tunes(session: Session, user_id: int, tmp_path: Path) -> list[Tune]:
    titles = [T("Alpha", composer="Ann Gray", tune_type="march"), T("Bravo"), T("Charlie")]
    for number, tune in enumerate(titles):
        out = make_output(tmp_path / str(number), [tune], sources={1: f"{number}.jpg"})
        load(session, user_id, out)
    return rows(session, user_id)


def order(session: Session, user_id: int, list_id: int) -> list[str]:
    return [t.title for t in lists.detail(session, user_id, list_id).tunes]


def positions(session: Session, list_id: int) -> list[int]:
    found = select(ListTune.position).where(ListTune.list_id == list_id).order_by(ListTune.position)
    return list(session.scalars(found))


def filled(session: Session, user_id: int, tunes: list[Tune], name: str = "Set") -> int:
    made = lists.create(session, user_id, name)
    for tune in tunes:
        lists.put_tune(session, user_id, made.id, tune.id, None)
    return made.id


def test_a_tune_can_be_in_several_lists(session: Session, user_id: int, tunes: list[Tune]) -> None:
    one = filled(session, user_id, tunes[:1], "One")
    two = filled(session, user_id, tunes[:1], "Two")
    other = lists.create(session, user_id, "Other").id
    found = lists.memberships(session, user_id, tunes[0].id)
    assert [(m.id, m.name, m.member) for m in found] == [
        (one, "One", True),
        (other, "Other", False),
        (two, "Two", True),
    ]
    assert [(x.name, x.tunes) for x in lists.all_lists(session, user_id)] == [
        ("One", 1),
        ("Other", 0),
        ("Two", 1),
    ]


def test_new_tunes_go_at_the_end_and_move_keeps_positions_dense(
    session: Session, user_id: int, tunes: list[Tune]
) -> None:
    a, b, c = tunes
    made = filled(session, user_id, tunes)
    assert order(session, user_id, made) == ["Alpha", "Bravo", "Charlie"]
    for tune, position, expected in (
        (c, 0, ["Charlie", "Alpha", "Bravo"]),
        (c, 99, ["Alpha", "Bravo", "Charlie"]),
        (b, 1, ["Alpha", "Bravo", "Charlie"]),
        (a, 2, ["Bravo", "Charlie", "Alpha"]),
    ):
        lists.put_tune(session, user_id, made, tune.id, position)
        assert order(session, user_id, made) == expected
        assert positions(session, made) == [0, 1, 2]


def test_a_new_tune_can_be_put_at_a_place(
    session: Session, user_id: int, tunes: list[Tune]
) -> None:
    made = filled(session, user_id, tunes[:2])
    lists.put_tune(session, user_id, made, tunes[2].id, 0)
    assert order(session, user_id, made) == ["Charlie", "Alpha", "Bravo"]
    assert positions(session, made) == [0, 1, 2]


def test_adding_a_tune_twice_keeps_its_place(
    session: Session, user_id: int, tunes: list[Tune]
) -> None:
    made = filled(session, user_id, tunes[:2])
    lists.put_tune(session, user_id, made, tunes[0].id, None)
    assert order(session, user_id, made) == ["Alpha", "Bravo"]
    assert positions(session, made) == [0, 1]


def test_remove_closes_the_gap_and_missing_is_fine(
    session: Session, user_id: int, tunes: list[Tune]
) -> None:
    made = filled(session, user_id, tunes)
    lists.remove_tune(session, user_id, made, tunes[0].id)
    lists.remove_tune(session, user_id, made, tunes[0].id)
    assert order(session, user_id, made) == ["Bravo", "Charlie"]
    assert positions(session, made) == [0, 1]


def test_listed_tunes_say_what_they_are(session: Session, user_id: int, tunes: list[Tune]) -> None:
    made = filled(session, user_id, tunes[:2])
    first, second = lists.detail(session, user_id, made).tunes
    assert (first.id, first.title, first.composer, first.tune_type) == (
        tunes[0].id,
        "Alpha",
        "Ann Gray",
        "march",
    )
    assert (second.composer, second.tune_type) == (None, None)


def test_names_are_trimmed_unique_and_limited(session: Session, user_id: int) -> None:
    assert lists.create(session, user_id, "  Reels ").name == "Reels"
    for bad in ("Reels", " Reels  ", "", "   ", "x" * 101, "a\x00"):
        with pytest.raises(ValueError):
            lists.create(session, user_id, bad)
    assert lists.create(session, user_id, "x" * 100).name == "x" * 100
    jigs = lists.create(session, user_id, "Jigs").id
    lists.rename(session, user_id, jigs, " Jigs ")
    lists.rename(session, user_id, jigs, "Slow airs")
    with pytest.raises(ValueError):
        lists.rename(session, user_id, jigs, "Reels")
    assert [x.name for x in lists.all_lists(session, user_id)] == ["Reels", "Slow airs", "x" * 100]


def test_other_users_lists_and_tunes_are_not_found(
    session: Session, user_id: int, tunes: list[Tune]
) -> None:
    mine = filled(session, user_id, tunes[:1])
    stranger = User(email="other@example.test")
    session.add(stranger)
    session.flush()
    theirs = lists.create(session, stranger.id, "Theirs").id
    calls = [
        lambda: lists.detail(session, user_id, theirs),
        lambda: lists.rename(session, user_id, theirs, "Mine now"),
        lambda: lists.delete(session, user_id, theirs),
        lambda: lists.put_tune(session, user_id, theirs, tunes[1].id, None),
        lambda: lists.remove_tune(session, user_id, theirs, tunes[1].id),
        lambda: lists.put_tune(session, stranger.id, mine, tunes[1].id, None),
        lambda: lists.put_tune(session, stranger.id, theirs, tunes[1].id, None),
        lambda: lists.memberships(session, stranger.id, tunes[0].id),
        lambda: lists.set_favorite(session, stranger.id, tunes[0].id, True),
        lambda: lists.detail(session, user_id, 99999),
        lambda: lists.put_tune(session, user_id, mine, 99999, None),
    ]
    for call in calls:
        with pytest.raises(LookupError):
            call()
    assert order(session, user_id, mine) == ["Alpha"]
    assert lists.detail(session, stranger.id, theirs).tunes == []
    assert [x.name for x in lists.all_lists(session, stranger.id)] == ["Theirs"]


def test_deleting_a_tune_or_a_list_leaves_no_rows(
    session: Session, user_id: int, tunes: list[Tune]
) -> None:
    made = filled(session, user_id, tunes)
    session.delete(tunes[1])
    session.flush()
    assert order(session, user_id, made) == ["Alpha", "Charlie"]
    lists.delete(session, user_id, made)
    session.flush()
    assert list(session.scalars(select(ListTune))) == []
    assert list(session.scalars(select(TuneList))) == []


def test_favorites_is_made_on_first_use_and_again_after_it_is_renamed(
    session: Session, user_id: int, tunes: list[Tune]
) -> None:
    lists.set_favorite(session, user_id, tunes[0].id, False)
    assert lists.all_lists(session, user_id) == []
    lists.set_favorite(session, user_id, tunes[0].id, True)
    lists.set_favorite(session, user_id, tunes[0].id, True)
    (favorites,) = lists.all_lists(session, user_id)
    assert (favorites.name, favorites.tunes) == (lists.FAVORITES, 1)
    lists.rename(session, user_id, favorites.id, "Best")
    lists.set_favorite(session, user_id, tunes[1].id, True)
    assert [(x.name, x.tunes) for x in lists.all_lists(session, user_id)] == [
        ("Best", 1),
        (lists.FAVORITES, 1),
    ]
    assert order(session, user_id, favorites.id) == ["Alpha"]
    lists.set_favorite(session, user_id, tunes[1].id, False)
    assert [(x.name, x.tunes) for x in lists.all_lists(session, user_id)] == [
        ("Best", 1),
        (lists.FAVORITES, 0),
    ]
