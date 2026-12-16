import pytest
from PIL import Image

from bagpipe.library.turn import turn_box, turned


def test_a_page_turned_clockwise_has_its_top_on_the_right() -> None:
    image = Image.new("RGB", (4, 2), "white")
    image.putpixel((0, 0), (255, 0, 0))  # top left
    assert turned(image, 90).size == (2, 4)
    assert turned(image, 90).getpixel((1, 0)) == (255, 0, 0)  # top right
    assert turned(image, 180).getpixel((3, 1)) == (255, 0, 0)  # bottom right
    assert turned(image, 270).getpixel((0, 3)) == (255, 0, 0)  # bottom left
    assert turned(image, 0) is image


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_box_follows_the_pixels_it_covers(rotation: int) -> None:
    image = Image.new("RGB", (40, 20), "white")
    for x in range(4, 12):
        for y in range(2, 6):
            image.putpixel((x, y), (0, 0, 0))
    box = turn_box((0.1, 0.1, 0.3, 0.3), rotation)
    after = turned(image, rotation)
    width, height = after.size
    left, top, right, bottom = (round(f * n) for f, n in zip(box, (width, height) * 2, strict=True))
    assert after.crop((left, top, right, bottom)).convert("L").getextrema() == (0, 0)
