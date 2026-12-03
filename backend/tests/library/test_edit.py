from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from bagpipe.library.edit import update_tune
from bagpipe.library.identity import set_identity
from bagpipe.library.models import Tune
from bagpipe.library.search import Query, search
from tests.library.outputs import T, load, make_output, rows


def add(session: Session, user_id: int, tmp_path: Path, name: str, tune: T) -> Tune:
    out = make_output(tmp_path / name, [tune], sources={1: f"{name}.jpg"})
    load(session, user_id, out)
    return rows(session, user_id)[-1]


def test_edit_marks_fields_and_updates_search(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    tune = add(session, user_id, tmp_path, "a", T("Misread"))
    update_tune(session, user_id, tune.id, {"title": " Corrected ", "parts": 6, "composer": ""})
    assert (tune.title, tune.parts, tune.composer) == ("Corrected", 6, None)
    assert sorted(tune.edited_fields) == ["composer", "parts", "title"]
    assert search(session, user_id, Query(q="corrected"))[0] == 1
    assert search(session, user_id, Query(q="misread"))[0] == 0
    assert tune.identity.title == "Corrected"


def test_reviewed_alone_is_not_an_edit(session: Session, user_id: int, tmp_path: Path) -> None:
    tune = add(session, user_id, tmp_path, "a", T("A"))
    update_tune(session, user_id, tune.id, {"reviewed": True})
    assert (tune.reviewed, tune.edited_fields) == (True, [])


def test_correcting_a_title_regroups(session: Session, user_id: int, tmp_path: Path) -> None:
    first = add(session, user_id, tmp_path, "a", T("The Foxhunter"))
    second = add(session, user_id, tmp_path, "b", T("The Foxhunler"))
    update_tune(session, user_id, second.id, {"title": "The Foxhunter"})
    assert second.identity_id == first.identity_id


def test_a_person_s_grouping_survives_edits(session: Session, user_id: int, tmp_path: Path) -> None:
    add(session, user_id, tmp_path, "a", T("Reel"))
    second = add(session, user_id, tmp_path, "b", T("Reel"))
    split = set_identity(session, user_id, second.id, None).identity_id
    update_tune(session, user_id, second.id, {"title": "Another Reel"})
    assert second.identity_id == split
    assert second.identity.title == "Another Reel"


@pytest.mark.parametrize(
    "changes",
    [
        {"parts": 0},
        {"parts": 99},
        {"parts": True},
        {"title": "  "},
        {"title": None},
        {"tune_type": "polonaise"},
        {"alt_titles": None},
        {"reviewed": None},
        {"identity_id": 1},
        {"composer": "Fine", "parts": -1},
        {"title": "a\x00b"},
    ],
)
def test_bad_edits_are_refused(
    session: Session, user_id: int, tmp_path: Path, changes: dict[str, object]
) -> None:
    tune = add(session, user_id, tmp_path, "a", T("A"))
    with pytest.raises(ValueError):
        update_tune(session, user_id, tune.id, changes)
    assert (tune.title, tune.composer, tune.parts, tune.edited_fields) == ("A", None, None, [])


def test_editing_an_unknown_tune(session: Session, user_id: int) -> None:
    with pytest.raises(LookupError):
        update_tune(session, user_id, 12345, {"parts": 2})
