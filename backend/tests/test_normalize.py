from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from bagpipe.extraction.ingest import IngestError
from bagpipe.extraction.normalize import estimate_skew, normalize, normalize_page
from bagpipe.extraction.types import Page


def staff_page(size: tuple[int, int] = (1000, 1400), border_box: bool = False) -> Image.Image:
    page = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(page)
    width, height = size
    draw.rectangle((width // 3, 60, 2 * width // 3, 100), fill="black")
    for top in range(200, height - 200, 160):
        for line in range(5):
            draw.line((80, top + line * 14, width - 80, top + line * 14), fill="black", width=2)
    if border_box:
        draw.rectangle((40, 40, width - 40, height - 40), outline="black", width=6)
    return page


def on_dark_table(page: Image.Image) -> Image.Image:
    width, height = page.size
    source = np.array([(0, 0), (width, 0), (width, height), (0, height)], dtype=np.float32)
    target = np.array([(130, 90), (1090, 120), (1110, 1490), (100, 1470)], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(source, target)
    warped = cv2.warpPerspective(np.array(page), matrix, (1200, 1600), borderValue=(40, 30, 20))
    return Image.fromarray(warped)


def test_rotated_page_is_deskewed() -> None:
    tilted = staff_page().rotate(4, expand=True, fillcolor="white")
    assert abs(estimate_skew(tilted)) > 3
    assert abs(estimate_skew(normalize(tilted))) < 0.5


def test_photographed_page_is_cropped_to_the_paper() -> None:
    out = normalize(on_dark_table(staff_page()))
    assert abs(out.width / out.height - 1000 / 1400) < 0.05


def test_flat_scan_with_boxed_content_is_not_cropped() -> None:
    page = staff_page(border_box=True)
    assert normalize(page).size == page.size


def test_blank_page_survives() -> None:
    assert normalize(Image.new("RGB", (800, 1000), "white")).size == (800, 1000)


def test_uneven_lighting_is_flattened() -> None:
    shade = np.linspace(1.0, 0.6, 1000)[None, :, None]
    shaded = Image.fromarray((np.array(staff_page()) * shade).astype(np.uint8))
    out = np.array(normalize(shaded).convert("L"))
    assert out[130, 950] > 235


def test_dark_cover_is_not_washed_out() -> None:
    cover = Image.new("RGB", (800, 1000), (20, 40, 90))
    assert np.array(normalize(cover).convert("L")).mean() < 100


def test_normalize_page_keeps_seq_and_writes_jpeg(tmp_path: Path) -> None:
    staff_page().save(tmp_path / "raw.png")
    page = Page(seq=7, source_name="a.pdf", source_page=1, image_path=tmp_path / "raw.png")
    out = normalize_page(page, tmp_path / "pages")
    assert (out.seq, out.image_path.name) == (7, "0007.jpg")
    assert out.image_path.is_file()


@pytest.mark.parametrize("footer", [False, True])
def test_flat_scan_with_dark_banner_keeps_the_banner(footer: bool) -> None:
    page = staff_page()
    draw = ImageDraw.Draw(page)
    draw.rectangle((0, 0, 999, 250), fill=(20, 20, 20))
    draw.rectangle((300, 100, 700, 150), fill="white")
    if footer:
        draw.rectangle((0, 1250, 999, 1399), fill=(20, 20, 20))
    assert normalize(page).size == page.size


def test_undecodable_page_names_the_source(tmp_path: Path) -> None:
    (tmp_path / "raw.png").write_bytes(b"broken")
    page = Page(seq=1, source_name="scan.pdf", source_page=1, image_path=tmp_path / "raw.png")
    with pytest.raises(IngestError, match=r"scan\.pdf"):
        normalize_page(page, tmp_path / "pages")


@pytest.mark.parametrize("tilt", [-8, -3, -0.5, 1, 4])
def test_skew_is_measured_accurately(tilt: float) -> None:
    tilted = staff_page().rotate(tilt, expand=True, fillcolor="white")
    # PIL rotates anticlockwise; estimate_skew reports clockwise as positive.
    assert estimate_skew(tilted) == pytest.approx(-tilt, abs=0.25)


def test_solid_dark_areas_do_not_cause_rotation() -> None:
    page = staff_page()
    ImageDraw.Draw(page).rectangle((0, 0, 999, 250), fill=(20, 20, 20))
    assert abs(estimate_skew(page)) < 0.2


def test_no_sliver_of_table_is_left_around_the_page() -> None:
    photo = on_dark_table(staff_page()).rotate(3, fillcolor=(40, 30, 20))
    out = np.array(normalize(photo).convert("L"))
    for edge in (out[0], out[-1], out[:, 0], out[:, -1]):
        assert (edge < 200).mean() < 0.01


def test_warm_shadow_does_not_turn_yellow() -> None:
    # Paper colour sampled in the shaded corner of a phone photo.
    shade = np.linspace(0.0, 1.0, 1400)[:, None, None]
    colour = np.array((120, 115, 99)) * (1 - shade) + np.array((205, 202, 197)) * shade
    page = np.array(staff_page()) / 255 * colour
    out = np.array(normalize(Image.fromarray(page.astype(np.uint8)))).astype(int)
    patch = out[20:120, 100:200].reshape(-1, 3).mean(axis=0)
    assert patch.max() - patch.min() < 8
    assert patch.min() > 235
