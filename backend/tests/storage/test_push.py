import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select

from bagpipe.library.edit import update_tune
from bagpipe.library.models import StorageFolder, Tune
from bagpipe.storage.base import Unreachable, Uploaded
from bagpipe.storage.push import PushReport, push
from tests.library.outputs import load
from tests.storage.outputs import Library, make_library

TOP = "Bagpipe Music Browser"


@pytest.fixture
def library(fresh_database: str, tmp_path: Path) -> Iterator[Library]:
    made = make_library(fresh_database, tmp_path)
    yield made
    made.engine.dispose()


def run(library: Library, sources: bool = True) -> PushReport:
    return push(
        library.session, library.user_id, library.fake, [library.sources] if sources else []
    )


def test_push_uploads_sources_pages_and_tunes_in_the_layout(library: Library) -> None:
    report = run(library)
    assert (report.uploaded, report.unchanged) == (6, 0)
    assert (report.missing_sources, report.failed) == ([], [])
    first, second = library.pages()
    march, reel = library.tunes()
    assert library.path_of(first.image_file_id or "") == f"{TOP}/Loose Sheets/pages/{first.id}.jpg"
    assert library.path_of(march.pdf_file_id or "") == (
        f"{TOP}/Loose Sheets/tunes/{march.id} - A March.pdf"
    )
    assert (
        reel.pdf_md5 == hashlib.md5((library.out / (reel.file_path or "")).read_bytes()).hexdigest()
    )
    assert second.image_md5
    assert [library.path_of(c.file_id) for c in library.copies()] == [
        f"{TOP}/Sources/page1.jpg",
        f"{TOP}/Sources/page2.jpg",
    ]


def test_second_push_uploads_nothing(library: Library) -> None:
    run(library)
    before = library.every_path()
    report = run(library)
    assert (report.uploaded, report.unchanged) == (0, 6)
    assert library.every_path() == before


@pytest.mark.parametrize("after", [0, 1, 3, 5])
@pytest.mark.parametrize("answer_lost", [False, True])
def test_interrupted_push_resumes_without_duplicates(
    library: Library, monkeypatch: pytest.MonkeyPatch, after: int, answer_lost: bool
) -> None:
    real = library.fake.upload
    done: list[int] = []

    def flaky(path: Path, name: str, parent: str | None, file_id: str | None = None) -> Uploaded:
        if len(done) == after:
            if answer_lost:
                real(path, name, parent, file_id)
            raise Unreachable("offline")
        done.append(1)
        return real(path, name, parent, file_id)

    monkeypatch.setattr(library.fake, "upload", flaky)
    with pytest.raises(Unreachable):
        run(library)
    monkeypatch.setattr(library.fake, "upload", real)
    run(library)
    paths = library.every_path()
    assert len(paths) == len(set(paths))
    assert run(library).uploaded == 0


def test_reports_missing_source_and_uploads_the_rest(library: Library) -> None:
    (library.sources / "more" / "renamed.jpg").unlink()
    report = run(library)
    assert report.missing_sources == ["page2.jpg"]
    assert report.uploaded == 5
    assert run(library, sources=False).missing_sources == ["page2.jpg"]


def test_a_file_gone_from_this_computer_is_reported(library: Library) -> None:
    march = library.tunes()[0]
    (library.out / (march.file_path or "")).unlink()
    report = run(library)
    assert report.failed == ["tune: A March"]
    assert report.uploaded == 5


def test_existing_folders_are_adopted_and_trashed_ones_remade(library: Library) -> None:
    mine = library.fake.create_folder(TOP, None)
    run(library)
    assert [f.file_id for f in library.fake.find(TOP, None)] == [mine]
    library.fake.trash(mine)
    (library.sources / "page1.jpg").touch()
    run(library)
    with library.session() as session:
        top = session.scalar(select(StorageFolder.file_id).where(StorageFolder.path == TOP))
    assert top != mine
    assert library.copies()[0].file_id in [
        f.file_id for f in library.fake.find("page1.jpg", folder_id(library, f"{TOP}/Sources"))
    ]


def folder_id(library: Library, path: str) -> str:
    with library.session() as session:
        found = session.scalar(select(StorageFolder.file_id).where(StorageFolder.path == path))
    assert found
    return found


def test_edits_survive_push(library: Library) -> None:
    march = library.tunes()[0]
    with library.session() as session, session.begin():
        update_tune(session, library.user_id, march.id, {"title": "My March", "parts": 4})
    run(library)
    after = library.tunes()[0]
    assert (after.title, after.parts, sorted(after.edited_fields)) == (
        "My March",
        4,
        ["parts", "title"],
    )
    assert "My March" in library.path_of(after.pdf_file_id or "")


def test_reload_with_new_content_marks_out_of_date_and_push_replaces(library: Library) -> None:
    run(library)
    first = library.pages()[0]
    march = library.tunes()[0]
    image = library.out / ".work" / "pages" / "0001.jpg"
    image.write_bytes(image.read_bytes() + b"changed")
    with library.session() as session:
        load(session, library.user_id, library.out)
    stale = library.pages()[0]
    assert (stale.image_file_id, stale.image_md5) == (first.image_file_id, None)
    assert library.pages()[1].image_md5
    report = run(library)
    assert report.uploaded == 1
    assert library.pages()[0].image_file_id == first.image_file_id
    with library.session() as session:
        assert session.get(Tune, march.id).pdf_file_id == march.pdf_file_id  # type: ignore[union-attr]
