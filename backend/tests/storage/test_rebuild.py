"""Rebuilding files lost from storage out of the copy of the source."""

import hashlib
import json
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageChops, ImageDraw
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.extraction.ingest import ingest
from bagpipe.extraction.normalize import normalize_page
from bagpipe.library.db import local_user, make_engine, migrate
from bagpipe.storage.base import Storage
from bagpipe.storage.cache import Cache
from bagpipe.storage.fake import FakeStorage
from bagpipe.storage.push import push
from bagpipe.storage.rebuild import SourceGone, rebuild
from tests.library.outputs import T, load, make_output
from tests.storage.outputs import Library


def drawing(size: tuple[int, int], offset: int) -> Image.Image:
    image = Image.new("RGB", size, "white")
    pen = ImageDraw.Draw(image)
    for line in range(6):
        y = 40 + offset + line * 25
        pen.line((20, y, size[0] - 20, y + 3), fill="black", width=3)
    return image


@dataclass
class Setup:
    library: Library
    originals: dict[int, Image.Image]

    def rebuild(self, number: int = 0) -> None:
        tune = self.library.tunes()[number]
        with self.library.session() as session:
            rebuild(session, self.library.user_id, tune.id, self.library.fake)

    def stored(self, file_id: str | None, to: Path) -> Path:
        self.library.fake.download(file_id or "", to)
        return to


@pytest.fixture(params=["pdf", "rotated jpeg"])
def setup(request: pytest.FixtureRequest, fresh_database: str, tmp_path: Path) -> Iterator[Setup]:
    """A library whose page images really were made from its sources."""
    sources = tmp_path / "scans"
    sources.mkdir()
    if request.param == "pdf":
        files = [sources / "book.pdf"]
        drawing((600, 800), 0).save(
            files[0], save_all=True, append_images=[drawing((600, 800), 90)]
        )
    else:
        files = [sources / "a.jpg", sources / "b.jpg"]
        exif = Image.Exif()
        exif[0x0112] = 6
        for path, offset in zip(files, (0, 90), strict=True):
            drawing((800, 600), offset).save(path, exif=exif)
    made = [normalize_page(p, tmp_path / "made") for p in ingest(files, tmp_path / "raw")]

    out = make_output(tmp_path / "out", [T("A March", page=1), T("A Reel", page=2)])
    data = json.loads((out / "index.json").read_text())
    originals = {}
    for result, page in zip(data["pages"], made, strict=True):
        image = out / ".work" / "pages" / f"{page.seq:04d}.jpg"
        shutil.copyfile(page.image_path, image)
        originals[page.seq] = Image.open(image).convert("RGB")
        result["page"]["source_sha256"] = page.source_sha256
        result["page"]["source_page"] = page.source_page
        result["page"]["source_name"] = page.source_name
    (out / "index.json").write_text(json.dumps(data))

    migrate(fresh_database)
    engine = make_engine(fresh_database)
    with Session(engine) as session:
        user_id = local_user(session)
        load(session, user_id, out)
    library = Library(engine, user_id, out, sources, FakeStorage(tmp_path / "drive"))
    report = push(library.session, user_id, library.fake, [sources])
    assert not report.missing_sources
    shutil.rmtree(out)
    yield Setup(library, originals)
    engine.dispose()


def test_rebuilds_a_missing_page_identical_to_the_original(setup: Setup, tmp_path: Path) -> None:
    for number, seq in ((0, 1), (1, 2)):
        old = setup.library.pages()[number].image_file_id
        setup.library.fake.trash(old or "")
        setup.rebuild(number)
        page = setup.library.pages()[number]
        assert page.image_file_id != old
        with Image.open(setup.stored(page.image_file_id, tmp_path / f"{seq}.jpg")) as rebuilt:
            assert rebuilt.size == setup.originals[seq].size
            difference = ImageChops.difference(rebuilt.convert("RGB"), setup.originals[seq])
            assert difference.getbbox() is None
        assert "Loose Sheets/pages" in setup.library.path_of(page.image_file_id or "")


def test_rebuilds_a_missing_tune_pdf(setup: Setup, tmp_path: Path) -> None:
    old = setup.library.tunes()[0].pdf_file_id
    setup.library.fake.delete(old or "")
    setup.rebuild()
    tune = setup.library.tunes()[0]
    assert tune.pdf_file_id != old
    data = setup.stored(tune.pdf_file_id, tmp_path / "t.pdf").read_bytes()
    assert data.startswith(b"%PDF")
    assert tune.pdf_md5 == hashlib.md5(data).hexdigest()


def test_missing_source_is_named_and_nothing_changes(setup: Setup) -> None:
    page = setup.library.pages()[0]
    tune = setup.library.tunes()[0]
    setup.library.fake.trash(page.image_file_id or "")
    setup.library.fake.trash(tune.pdf_file_id or "")
    for copy in setup.library.copies():
        setup.library.fake.trash(copy.file_id)
    before = setup.library.every_path()
    with pytest.raises(SourceGone, match=page.source_name):
        setup.rebuild()
    assert setup.library.every_path() == before
    assert setup.library.pages()[0].image_file_id == page.image_file_id


def test_present_files_are_not_touched(setup: Setup) -> None:
    uploads = setup.library.fake.uploads
    setup.rebuild()
    assert setup.library.fake.uploads == uploads


def test_over_http(setup: Setup, tmp_path: Path) -> None:
    library = setup.library

    def storage(session: Session) -> Storage:
        return library.fake

    app = create_app(
        library.engine,
        web_dir=tmp_path,
        storage=storage,
        cache=Cache(tmp_path / "cache", 10_000_000),
    )
    tune = library.tunes()[0]
    library.fake.trash(library.pages()[0].image_file_id or "")
    library.fake.trash(tune.pdf_file_id or "")
    with TestClient(app, base_url="http://localhost") as client:
        assert client.get(f"/api/tunes/{tune.id}").json()["problem"] == "missing"
        answer = client.post(f"/api/tunes/{tune.id}/rebuild")
        assert (answer.status_code, answer.json()["problem"]) == (200, None)
        # A lost PDF alone needs only the pages, so it is remade when asked for.
        library.fake.trash(library.tunes()[0].pdf_file_id or "")
        shutil.rmtree(tmp_path / "cache")
        assert client.get(f"/api/tunes/{tune.id}/pdf").content.startswith(b"%PDF")
        for copy in library.copies():
            library.fake.trash(copy.file_id)
        library.fake.trash(library.pages()[0].image_file_id or "")
        answer = client.post(f"/api/tunes/{tune.id}/rebuild")
        assert answer.status_code == 409
        assert library.pages()[0].source_name in answer.json()["detail"]
