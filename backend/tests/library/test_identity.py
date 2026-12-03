from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.library.identity import dismiss_suggestion, set_identity
from bagpipe.library.models import IdentitySuggestion, TuneIdentity, User
from tests.library.outputs import T, load, make_output, rows


def add(session: Session, user_id: int, tmp_path: Path, name: str, *tunes: T) -> None:
    out = make_output(tmp_path / name, list(tunes), sources={1: f"{name}.jpg"})
    load(session, user_id, out)


def suggestions(session: Session, tune_id: int) -> list[IdentitySuggestion]:
    query = select(IdentitySuggestion).where(
        IdentitySuggestion.tune_id == tune_id, ~IdentitySuggestion.dismissed
    )
    return list(session.scalars(query))


def identities(session: Session) -> list[TuneIdentity]:
    return list(session.scalars(select(TuneIdentity).order_by(TuneIdentity.id)))


def test_same_tune_in_two_books_is_one_identity(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    add(session, user_id, tmp_path, "a", T("The Foxhunter"))
    add(session, user_id, tmp_path, "b", T("FOXHUNTER", composer="Ann Gray", tune_type="reel"))
    first, second = rows(session, user_id)
    assert first.identity_id == second.identity_id
    [identity] = identities(session)
    assert (identity.title, identity.composer, identity.tune_type) == (
        "The Foxhunter",
        "Ann Gray",
        "reel",
    )


@pytest.mark.parametrize(
    "other", [{"composer": "Michael Grey"}, {"composer": "Ann Gray", "tune_type": "jig"}]
)
def test_same_title_that_disagrees_is_only_suggested(
    session: Session, user_id: int, tmp_path: Path, other: dict[str, str]
) -> None:
    add(session, user_id, tmp_path, "a", T("Reel", composer="Ann Gray", tune_type="reel"))
    add(session, user_id, tmp_path, "b", T("Reel", **other))
    first, second = rows(session, user_id)
    assert first.identity_id != second.identity_id
    assert [s.identity_id for s in suggestions(session, second.id)] == [first.identity_id]


def test_near_spelling_is_suggested(session: Session, user_id: int, tmp_path: Path) -> None:
    add(session, user_id, tmp_path, "a", T("Pitnacree Ferryman"))
    add(session, user_id, tmp_path, "b", T("Pitnacree Ferrymen"))
    first, second = rows(session, user_id)
    assert first.identity_id != second.identity_id
    assert [s.identity_id for s in suggestions(session, second.id)] == [first.identity_id]


def test_untitled_tunes_are_never_grouped(session: Session, user_id: int, tmp_path: Path) -> None:
    add(session, user_id, tmp_path, "a", T("Untitled (page 1)"))
    add(session, user_id, tmp_path, "b", T("Untitled (page 1)"))
    assert len(identities(session)) == 2
    assert list(session.scalars(select(IdentitySuggestion))) == []


def test_reloading_keeps_groups_stable(session: Session, user_id: int, tmp_path: Path) -> None:
    add(session, user_id, tmp_path, "a", T("Reel"))
    add(session, user_id, tmp_path, "b", T("Reel"))
    before = [t.identity_id for t in rows(session, user_id)]
    add(session, user_id, tmp_path, "a", T("Reel"))
    add(session, user_id, tmp_path, "b", T("Reel"))
    assert [t.identity_id for t in rows(session, user_id)] == before
    assert len(identities(session)) == 1


def test_split_survives_reload(session: Session, user_id: int, tmp_path: Path) -> None:
    add(session, user_id, tmp_path, "a", T("Reel"))
    add(session, user_id, tmp_path, "b", T("Reel"))
    second = rows(session, user_id)[1]
    split = set_identity(session, user_id, second.id, None).identity_id
    session.commit()
    add(session, user_id, tmp_path, "b", T("Reel"))
    assert rows(session, user_id)[1].identity_id == split
    assert len(identities(session)) == 2


def test_accepting_a_suggestion_joins_and_cleans_up(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    add(session, user_id, tmp_path, "a", T("Pitnacree Ferryman"))
    add(session, user_id, tmp_path, "b", T("Pitnacree Ferrymen"))
    first, second = rows(session, user_id)
    set_identity(session, user_id, second.id, first.identity_id)
    assert len(identities(session)) == 1
    assert suggestions(session, second.id) == []


def test_dismissed_suggestion_stays_dismissed(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    add(session, user_id, tmp_path, "a", T("Pitnacree Ferryman"))
    add(session, user_id, tmp_path, "b", T("Pitnacree Ferrymen"))
    second = rows(session, user_id)[1]
    [suggestion] = suggestions(session, second.id)
    dismiss_suggestion(session, user_id, suggestion.id)
    session.commit()
    add(session, user_id, tmp_path, "b", T("Pitnacree Ferrymen"))
    assert suggestions(session, second.id) == []


def test_cannot_touch_another_users_rows(session: Session, user_id: int, tmp_path: Path) -> None:
    other = User(email="other@example.test")
    session.add(other)
    session.flush()
    add(session, user_id, tmp_path, "a", T("Pitnacree Ferryman"))
    add(session, user_id, tmp_path, "b", T("Pitnacree Ferrymen"))
    add(session, other.id, tmp_path, "c", T("Pitnacree Ferryman"))
    mine = rows(session, user_id)[1]
    [theirs] = rows(session, other.id)
    assert theirs.identity_id not in [t.identity_id for t in rows(session, user_id)]
    [suggestion] = suggestions(session, mine.id)
    with pytest.raises(LookupError):
        set_identity(session, user_id, mine.id, theirs.identity_id)
    with pytest.raises(LookupError):
        set_identity(session, other.id, mine.id, None)
    with pytest.raises(LookupError):
        dismiss_suggestion(session, other.id, suggestion.id)


@pytest.mark.parametrize(
    "composers,groups",
    [
        (["Traditional", "Ann Gray", "Michael Grey"], 2),
        (["MacLean", "N. MacLean", "M. MacLean"], 2),
    ],
)
def test_a_vague_first_composer_does_not_admit_everyone(
    session: Session, user_id: int, tmp_path: Path, composers: list[str], groups: int
) -> None:
    for n, composer in enumerate(composers):
        add(session, user_id, tmp_path, f"s{n}", T("Lament", composer=composer))
    ids = [t.identity_id for t in rows(session, user_id)]
    assert ids[0] == ids[1] != ids[2]
    assert len(identities(session)) == groups
    assert identities(session)[0].composer in ("Ann Gray", "MacLean")
