import json
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

from bagpipe.extraction.split import _crop, crop_rect, safe_name, write_outputs
from bagpipe.extraction.types import (
    Attribution,
    Book,
    Box,
    Confidence,
    Index,
    Segment,
    Tune,
)
from tests.builders import page


def make_index(tmp_path: Path, titles: list[str], pages: int = 1, book: str = "..") -> Index:
    image = tmp_path / "page.jpg"
    Image.new("RGB", (400, 600), "white").save(image)
    tunes = [
        Tune(
            id=f"t{n:04d}",
            segments=[
                Segment(page_seq=s, box=Box(x0=0, y0=0.1, x1=1, y1=0.5))
                for s in range(1, pages + 1)
            ],
            title=title,
            composer=None,
            arranger=None,
            tune_type=None,
            time_signature=None,
            parts=None,
            confidence=Confidence.HIGH,
            attribution=Attribution.BOOK,
            book_key="k",
            printed_page_number=None,
            flags=[],
        )
        for n, title in enumerate(titles, 1)
    ]
    return Index(
        books=[Book(key="k", title=book, editor=None, volume=None, is_partial=False)],
        pages=[page(s, image_path=image) for s in range(1, pages + 1)],
        tunes=tunes,
        cost_usd=0.0,
    )


def test_safe_name() -> None:
    assert safe_name("The 74th's / Farewell: slow?") == "The 74th's - Farewell- slow-"
    assert safe_name("..") == "untitled"
    assert safe_name("a\x00b\nc") == "a-b-c"
    assert len(safe_name("x" * 500)) == 80
    assert safe_name("Màiri") == "Màiri"


def test_hostile_and_duplicate_titles(tmp_path: Path) -> None:
    index = make_index(tmp_path, titles=["../../etc: A/B", "Màiri", "Màiri"])
    out = write_outputs(index, tmp_path / "out")
    root = (tmp_path / "out").resolve()
    files = [(root / str(t.file)).resolve() for t in out.tunes]
    assert len(set(files)) == 3
    assert all(f.is_relative_to(root / "Books") and f.is_file() for f in files)
    saved = json.loads((root / "index.json").read_text())
    assert saved["tunes"][0]["file"] == out.tunes[0].file


def test_multi_page_tune_gives_multi_page_pdf(tmp_path: Path) -> None:
    out = write_outputs(make_index(tmp_path, ["Long"], pages=2), tmp_path / "out")
    with pdfium.PdfDocument(tmp_path / "out" / str(out.tunes[0].file)) as pdf:
        assert len(pdf) == 2
        width, height = pdf[0].get_size()
    # Full width, 40% of the height plus 1% padding each side, at 300 dpi.
    assert (round(width), round(height)) == (96, 60)


def test_stale_files_are_removed_even_if_the_old_index_has_another_shape(tmp_path: Path) -> None:
    out = tmp_path / "out"
    first = write_outputs(make_index(tmp_path, ["Old"]), out)
    old = json.loads((out / "index.json").read_text())
    old["pages"][0]["a_field_since_removed"] = 1
    (out / "index.json").write_text(json.dumps(old))
    write_outputs(make_index(tmp_path, ["New"]), out)
    assert not (out / str(first.tunes[0].file)).exists()


def test_loose_and_unknown_folders(tmp_path: Path) -> None:
    index = make_index(tmp_path, ["A", "B"])
    index.tunes[0].attribution, index.tunes[0].book_key = Attribution.LOOSE, None
    index.tunes[1].attribution, index.tunes[1].book_key = Attribution.UNKNOWN, None
    out = write_outputs(index, tmp_path / "out")
    assert [t.file for t in out.tunes] == [
        "Loose Sheets/tunes/t0001 - A.pdf",
        "Unknown/tunes/t0002 - B.pdf",
    ]


def test_rewriting_removes_only_its_own_stale_files(tmp_path: Path) -> None:
    out = tmp_path / "out"
    first = write_outputs(make_index(tmp_path, ["Old A", "Old B"], book="First"), out)
    mine = out / "Books" / "mine.pdf"
    mine.write_text("not ours")
    second = write_outputs(make_index(tmp_path, ["New"], book="Second"), out)
    assert not any((out / str(t.file)).exists() for t in first.tunes)
    assert not (out / "Books" / "First").exists()
    assert (out / str(second.tunes[0].file)).is_file()
    assert mine.read_text() == "not ours"


def test_old_index_cannot_make_it_delete_outside_the_output(tmp_path: Path) -> None:
    out = tmp_path / "out"
    index = write_outputs(make_index(tmp_path, ["A"]), out)
    outside = tmp_path / "keep.pdf"
    outside.write_text("keep")
    index.tunes[0].file = "../keep.pdf"
    (out / "index.json").write_text(index.model_dump_json())
    write_outputs(make_index(tmp_path, ["B"]), out)
    assert outside.exists()


def test_crop_does_not_slice_into_the_neighbouring_tune(tmp_path: Path) -> None:
    index = make_index(tmp_path, ["A"])
    image = Image.new("L", (400, 600), 255)
    image.paste(0, (50, 100, 350, 290))  # this tune, down to just above its box edge
    image.paste(0, (50, 303, 350, 340))  # the next title starts inside the padding
    image.paste(0, (50, 40, 350, 56))  # the previous footnote ends inside the padding
    image.save(index.pages[0].page.image_path, quality=100)
    out = write_outputs(index, tmp_path / "out")  # box covers rows 60..300
    with pdfium.PdfDocument(tmp_path / "out" / str(out.tunes[0].file)) as pdf:
        crop = pdf[0].render(scale=300 / 72).to_pil().convert("L")
    rows = [min(crop.crop((0, y, crop.width, y + 1)).tobytes()) for y in range(crop.height)]
    assert rows[0] > 200 and rows[-1] > 200
    assert sum(r < 100 for r in rows) == pytest.approx(190, abs=2)  # the tune, whole


def test_crop_rect_is_what_the_pdf_uses(tmp_path: Path) -> None:
    path = tmp_path / "page.png"
    image = Image.new("RGB", (400, 600), "white")
    image.paste("black", (0, 296, 400, 310))  # print just where the box ends
    image.save(path)
    box = Box(x0=0.1, y0=0.1, x1=0.9, y1=0.5)
    left, top, right, bottom = crop_rect(image, box)
    assert _crop(path, box).size == (right - left, bottom - top)
    assert (left, right) == (36, 364)
    assert bottom <= 296 or bottom >= 310
