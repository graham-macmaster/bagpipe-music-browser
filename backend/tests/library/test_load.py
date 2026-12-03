import json
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bagpipe.library.load import LoadError, load_output
from bagpipe.library.models import Book, Page, Segment, Tune, TuneIdentity, User
from tests.library.outputs import T, load, make_output, rows


def test_load_creates_books_pages_and_tunes(session: Session, user_id: int, tmp_path: Path) -> None:
    out = make_output(tmp_path / "o", [T("A"), T("B", y=0.5)], book="guards")
    report = load(session, user_id, out)
    assert (report.added, report.updated, report.kept, report.removed) == (2, 0, 0, 0)
    first = rows(session, user_id)[0]
    assert first.file_path == "Books/guards/tunes/t0001 - A.pdf"
    assert first.segments[0].page.image_path == ".work/pages/0001.jpg"
    assert first.segments[0].page.parent.root_path == str(out.resolve())
    assert first.book is not None and first.book.title == "guards"


def test_loading_twice_changes_nothing(session: Session, user_id: int, tmp_path: Path) -> None:
    out = make_output(tmp_path / "o", [T("A"), T("B", y=0.5)])
    load(session, user_id, out)
    before = [(t.id, t.title, t.identity_id) for t in rows(session, user_id)]
    report = load(session, user_id, out)
    assert (report.added, report.removed) == (0, 0)
    assert [(t.id, t.title, t.identity_id) for t in rows(session, user_id)] == before
    for table in (Page, Segment, TuneIdentity):
        assert session.scalar(select(func.count()).select_from(table)) in (1, 2)


def test_reload_keeps_what_a_person_changed(session: Session, user_id: int, tmp_path: Path) -> None:
    out = make_output(tmp_path / "o", [T("Misread", composer="Old")])
    load(session, user_id, out)
    [tune] = rows(session, user_id)
    tune.title, tune.parts, tune.edited_fields = "Corrected", 6, ["title", "parts"]
    session.commit()
    load(session, user_id, make_output(tmp_path / "o", [T("Misread", composer="New Reading")]))
    [tune] = rows(session, user_id)
    assert (tune.title, tune.parts, tune.composer) == ("Corrected", 6, "New Reading")
    assert tune.search_text == "corrected"


def test_reviewed_tune_keeps_everything(session: Session, user_id: int, tmp_path: Path) -> None:
    load(session, user_id, make_output(tmp_path / "o", [T("A", composer="Old")]))
    rows(session, user_id)[0].reviewed = True
    session.commit()
    load(session, user_id, make_output(tmp_path / "o", [T("A", composer="New")]))
    assert rows(session, user_id)[0].composer == "Old"


def test_reviewed_tune_that_vanishes_is_kept_and_flagged(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    load(session, user_id, make_output(tmp_path / "o", [T("Keep"), T("Drop", y=0.5)]))
    rows(session, user_id)[0].reviewed = True
    session.commit()
    report = load(session, user_id, make_output(tmp_path / "o", [], pages=1))
    assert (report.kept, report.removed) == (1, 1)
    [tune] = rows(session, user_id)
    assert tune.title == "Keep"
    assert "missing_from_reload" in tune.flags
    assert tune.file_path is None  # the rerun removed its PDF


def test_failed_page_keeps_its_earlier_tunes(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    load(session, user_id, make_output(tmp_path / "o", [T("A"), T("B", page=2)]))
    report = load(session, user_id, make_output(tmp_path / "o", [T("A")], pages=2, failed=(2,)))
    assert report.removed == 0
    assert [t.title for t in rows(session, user_id)] == ["A", "B"]
    assert rows(session, user_id)[1].file_path is None


def test_a_renumbered_file_is_not_given_to_the_wrong_tune(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    load(session, user_id, make_output(tmp_path / "o", [T("Reel", page=2)], pages=2, failed=(1,)))
    load(session, user_id, make_output(tmp_path / "o", [T("Reel")], pages=2, failed=(2,)))
    old, new = rows(session, user_id)
    assert new.file_path is not None
    assert old.file_path is None  # same name, but it now holds the other tune


def test_reusing_a_folder_for_other_files_needs_replace(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    load(session, user_id, make_output(tmp_path / "o", [T("A")], sources={1: "a.jpg"}))
    other = make_output(tmp_path / "o", [T("B")], sources={1: "b.jpg"})
    with pytest.raises(LoadError, match="--replace"):
        load_output(session, user_id, other)
    session.rollback()
    assert [t.title for t in rows(session, user_id)] == ["A"]
    report = load_output(session, user_id, other, replace=True)
    assert (report.added, report.removed) == (1, 1)
    assert [t.title for t in rows(session, user_id)] == ["B"]


def test_failed_page_stays_in_its_book(session: Session, user_id: int, tmp_path: Path) -> None:
    load(session, user_id, make_output(tmp_path / "o", [T("A")], book="guards"))
    load(session, user_id, make_output(tmp_path / "o", [], pages=1, failed=(1,)))
    assert session.scalars(select(Page)).one().book_id is not None


def test_the_same_page_twice_in_one_folder_loads_once(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    out = make_output(
        tmp_path / "o", [T("A"), T("A", page=2)], sources={1: "same.jpg", 2: "same.jpg"}
    )
    assert load(session, user_id, out).added == 1


def test_more_pages_of_a_book_join_it_and_update_partial(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    first = make_output(
        tmp_path / "a", [T("A")], book="guards", printed={1: "9"}, sources={1: "p9.jpg"}
    )
    load(session, user_id, first)
    assert session.scalars(select(Book)).one().is_partial
    rest = make_output(
        tmp_path / "b",
        [T("B")],
        book="guards",
        pages=8,
        printed={n: str(n) for n in range(1, 9)},
        sources={n: f"p{n}.jpg" for n in range(1, 9)},
    )
    load(session, user_id, rest)
    assert not session.scalars(select(Book)).one().is_partial


def test_two_users_do_not_share_rows(session: Session, user_id: int, tmp_path: Path) -> None:
    other = User(email="other@example.test")
    session.add(other)
    session.flush()
    out = make_output(tmp_path / "o", [T("A")], book="guards")
    load(session, user_id, out)
    assert load(session, other.id, out).added == 1
    assert len(rows(session, user_id)) == len(rows(session, other.id)) == 1
    assert session.scalar(select(func.count()).select_from(Book)) == 2


@pytest.mark.parametrize("damage", ["no_index", "bad_json", "missing_pdf", "no_sha", "escape"])
def test_damaged_folder_loads_nothing(
    session: Session, user_id: int, tmp_path: Path, damage: str
) -> None:
    out = make_output(tmp_path / "o", [T("A"), T("B", y=0.5)])
    path = out / "index.json"
    data = json.loads(path.read_text())
    if damage == "no_index":
        path.unlink()
    elif damage == "bad_json":
        path.write_text('{"books": [')
    elif damage == "missing_pdf":
        (out / data["tunes"][1]["file"]).unlink()
    elif damage == "no_sha":
        data["pages"][0]["page"]["source_sha256"] = ""
        path.write_text(json.dumps(data))
    else:
        (tmp_path / "secret.pdf").write_text("x")
        data["tunes"][1]["file"] = "../secret.pdf"
        path.write_text(json.dumps(data))
    with pytest.raises(LoadError):
        load_output(session, user_id, out)
    assert session.scalar(select(func.count()).select_from(Tune)) == 0
    assert session.scalar(select(func.count()).select_from(Page)) == 0


def test_naming_an_untitled_tune_survives_reload(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    def reading() -> Path:
        tunes = [T("Untitled (page 1)"), T("Untitled (page 1)", y=0.5)]
        return make_output(tmp_path / "o", tunes)

    load(session, user_id, reading())
    top, bottom = rows(session, user_id)
    top.title, top.parts, top.edited_fields = "Real Name", 4, ["title", "parts"]
    session.commit()
    report = load(session, user_id, reading())
    assert (report.added, report.updated, report.kept) == (0, 2, 0)
    assert [t.id for t in rows(session, user_id)] == [top.id, bottom.id]
    assert (top.title, top.parts, top.segments[0].y0) == ("Real Name", 4, 0.1)
    assert top.file_path is not None and "t0001" in top.file_path


def test_a_corrected_title_still_matches_when_the_box_moves(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    load(session, user_id, make_output(tmp_path / "o", [T("Misread")]))
    [tune] = rows(session, user_id)
    tune.title, tune.edited_fields = "Corrected", ["title"]
    session.commit()
    report = load(session, user_id, make_output(tmp_path / "o", [T("Misread", y=0.6)]))
    assert (report.added, report.updated, report.kept) == (0, 1, 0)
    assert rows(session, user_id)[0].title == "Corrected"


def test_a_failed_read_elsewhere_leaves_the_good_copy_alone(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    source = {1: "x.jpg"}
    good = make_output(tmp_path / "a", [T("A")], sources=source)
    load(session, user_id, good)
    load(session, user_id, make_output(tmp_path / "b", [], pages=1, sources=source, failed=(1,)))
    [tune] = rows(session, user_id)
    assert tune.file_path is not None
    assert tune.parent.root_path == str(good.resolve())
    assert tune.segments[0].page.parent.root_path == str(good.resolve())


def test_an_edited_tune_missing_from_another_folder_keeps_its_file(
    session: Session, user_id: int, tmp_path: Path
) -> None:
    source = {1: "x.jpg"}
    good = make_output(tmp_path / "a", [T("A"), T("B", y=0.5)], sources=source)
    load(session, user_id, good)
    second = rows(session, user_id)[1]
    second.parts, second.edited_fields = 4, ["parts"]
    session.commit()
    load(session, user_id, make_output(tmp_path / "b", [T("A")], sources=source))
    first, second = rows(session, user_id)
    assert first.parent.root_path == str((tmp_path / "b").resolve())
    assert second.parent.root_path == str(good.resolve())
    assert second.file_path is not None and (good / second.file_path).is_file()
