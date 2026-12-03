from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from bagpipe.library.models import User
from bagpipe.library.search import Query, facets, search
from tests.library.outputs import T, load, make_output


@pytest.fixture
def library(session: Session, user_id: int, tmp_path: Path) -> int:
    """Three tune groups; the Foxhunter has two settings."""
    first = make_output(
        tmp_path / "a",
        [
            T("Màiri's Wedding", composer="J. R. Bannerman", tune_type="march"),
            T("The Foxhunter", y=0.4, tune_type="reel", time_signature="2/4"),
            T("Cumha", y=0.7, alt=("Lament for Roderick",), tune_type="piobaireachd"),
        ],
        sources={1: "a.jpg"},
    )
    second = make_output(
        tmp_path / "b",
        [T("The Foxhunter", tune_type="reel", time_signature="2/2")],
        sources={1: "b.jpg"},
        book="guards",
    )
    load(session, user_id, first)
    load(session, user_id, second)
    return user_id


def titles(session: Session, user_id: int, **filters: object) -> list[str]:
    _, groups = search(session, user_id, Query(**filters))  # type: ignore[arg-type]
    return [g.identity.title for g in groups]


@pytest.mark.parametrize(
    "q,found",
    [
        ("mairi", "Màiri's Wedding"),
        ("Màiri\u2019s weding", "Màiri's Wedding"),
        ("Lament for Roderick", "Cumha"),
        ("foxhunt", "The Foxhunter"),
    ],
)
def test_fuzzy_and_alternate_titles(session: Session, library: int, q: str, found: str) -> None:
    assert titles(session, library, q=q) == [found]


def test_one_result_per_identity_with_count(session: Session, library: int) -> None:
    total, [group] = search(session, library, Query(q="foxhunter"))
    assert (total, group.setting_count, len(group.settings)) == (1, 2, 2)
    total, [group] = search(session, library, Query(q="foxhunter", time_signature="2/2"))
    assert (group.setting_count, len(group.settings)) == (2, 1)


@pytest.mark.parametrize(
    "q,total", [("%", 0), ("_", 0), ("'", 0), ("   ", 3), ("100%", 0), ("", 3), ("\\", 0)]
)
def test_awkward_search_text(session: Session, library: int, q: str, total: int) -> None:
    assert search(session, library, Query(q=q))[0] == total


@pytest.mark.parametrize(
    "composer,expected",
    [("banner", ["Màiri's Wedding"]), ("%", []), ("_", []), ("", None)],
)
def test_composer_filter(
    session: Session, library: int, composer: str, expected: list[str] | None
) -> None:
    found = titles(session, library, composer=composer)
    assert found == expected if expected is not None else len(found) == 3


def test_filters_combine_on_a_single_setting(session: Session, library: int) -> None:
    assert titles(session, library, tune_type="reel", time_signature="2/4") == ["The Foxhunter"]
    assert titles(session, library, tune_type="march", time_signature="2/4") == []


def test_source_book_and_reviewed_filters(session: Session, library: int) -> None:
    assert titles(session, library, source="book") == ["The Foxhunter"]
    _, [group] = search(session, library, Query(source="book"))
    book_id = group.settings[0].book_id
    assert titles(session, library, book_id=book_id) == ["The Foxhunter"]
    assert titles(session, library, reviewed=True) == []
    assert len(titles(session, library, reviewed=False)) == 3


def test_paging_counts_groups_not_settings(session: Session, library: int) -> None:
    total, groups = search(session, library, Query(limit=2))
    assert (total, [g.identity.title for g in groups]) == (3, ["Cumha", "The Foxhunter"])
    _, rest = search(session, library, Query(limit=2, offset=2))
    assert [g.identity.title for g in rest] == ["Màiri's Wedding"]


def test_facets_list_what_is_there(session: Session, library: int) -> None:
    assert facets(session, library) == {
        "composers": ["J. R. Bannerman"],
        "tune_types": ["march", "piobaireachd", "reel"],
        "time_signatures": ["2/2", "2/4"],
        "parts": [],
    }


def test_another_user_sees_nothing(session: Session, library: int) -> None:
    other = User(email="other@example.test")
    session.add(other)
    session.flush()
    assert search(session, other.id, Query()) == (0, [])
    assert facets(session, other.id)["composers"] == []
