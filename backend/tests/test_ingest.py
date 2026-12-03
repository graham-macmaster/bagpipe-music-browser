import hashlib
from pathlib import Path

import pytest
from PIL import Image

from bagpipe.extraction.ingest import IngestError, count_pages, ingest


def load(path: Path) -> Image.Image:
    with Image.open(path) as image:
        image.load()
        return image


def test_pdf_pages_become_numbered_images(two_page_pdf: Path, tmp_path: Path) -> None:
    pages = ingest([two_page_pdf], tmp_path / "out")
    assert [(p.seq, p.source_page, p.image_path.name) for p in pages] == [
        (1, 1, "0001.png"),
        (2, 2, "0002.png"),
    ]
    assert count_pages([two_page_pdf]) == 2
    assert load(pages[0].image_path).mode == "RGB"


def test_exif_orientation_is_applied(sideways_jpeg: Path, tmp_path: Path) -> None:
    [page] = ingest([sideways_jpeg], tmp_path / "out")
    assert load(page.image_path).size == (100, 200)


def test_directory_uses_natural_order(tmp_path: Path) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    for name in ("IMG_10.jpg", "IMG_9.jpg"):
        Image.new("RGB", (10, 10), "white").save(photos / name)
    (photos / "notes.txt").write_text("ignored")
    (photos / "._IMG_9.jpg").write_bytes(b"macOS metadata")
    pages = ingest([photos], tmp_path / "out")
    assert [p.source_name for p in pages] == ["IMG_9.jpg", "IMG_10.jpg"]
    assert count_pages([photos]) == 2


def test_heic_is_decoded(heic_file: Path, tmp_path: Path) -> None:
    assert len(ingest([heic_file], tmp_path / "out")) == 1


def test_transparent_png_gets_a_white_background(tmp_path: Path) -> None:
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(tmp_path / "clear.png")
    [page] = ingest([tmp_path / "clear.png"], tmp_path / "out")
    assert load(page.image_path).getpixel((5, 5)) == (255, 255, 255)


@pytest.mark.parametrize("name,data", [("bad.pdf", b"nope"), ("bad.jpg", b""), ("a.docx", b"x")])
def test_unreadable_or_unsupported_input_names_the_file(
    tmp_path: Path, name: str, data: bytes
) -> None:
    (tmp_path / name).write_bytes(data)
    with pytest.raises(IngestError, match=name):
        ingest([tmp_path / name], tmp_path / "out")
    with pytest.raises(IngestError, match=name):
        count_pages([tmp_path / name])


def test_missing_file_and_empty_directory_are_errors(tmp_path: Path) -> None:
    with pytest.raises(IngestError, match=r"gone\.pdf"):
        count_pages([tmp_path / "gone.pdf"])
    (tmp_path / "empty").mkdir()
    with pytest.raises(IngestError, match="empty"):
        count_pages([tmp_path / "empty"])


@pytest.mark.parametrize("name", ["huge.pdf", "huge.png"])
def test_oversized_pages_are_capped(tmp_path: Path, name: str) -> None:
    # A phone photo saved as a 72 dpi PDF would otherwise render at over 200 MP.
    Image.new("RGB", (3024, 4032), "white").save(tmp_path / "photo.png")
    if name.endswith(".pdf"):
        Image.new("RGB", (3024, 4032), "white").save(tmp_path / name, resolution=72)
    else:
        Image.new("RGB", (4500, 6000), "white").save(tmp_path / name)
    [page] = ingest([tmp_path / name], tmp_path / "out")
    assert max(load(page.image_path).size) == 5000


def test_pages_record_which_file_they_came_from(two_page_pdf: Path, tmp_path: Path) -> None:
    pages = ingest([two_page_pdf], tmp_path / "out")
    digest = hashlib.sha256(two_page_pdf.read_bytes()).hexdigest()
    assert [p.source_sha256 for p in pages] == [digest, digest]
