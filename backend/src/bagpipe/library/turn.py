"""Pages whose scans came out sideways or upside down, turned upright for showing."""

from typing import Literal

from PIL import Image

Rotation = Literal[0, 90, 180, 270]
ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)

Box = tuple[float, float, float, float]

_TRANSPOSE = {
    90: Image.Transpose.ROTATE_270,  # Pillow turns counterclockwise
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def turned(image: Image.Image, rotation: int) -> Image.Image:
    """The image turned clockwise by `rotation` degrees."""
    return image.transpose(_TRANSPOSE[rotation]) if rotation else image


def _point(x: float, y: float, rotation: int) -> tuple[float, float]:
    if rotation == 90:
        return 1 - y, x
    if rotation == 180:
        return 1 - x, 1 - y
    if rotation == 270:
        return y, 1 - x
    return x, y


def turn_box(box: Box, rotation: int) -> Box:
    """Where a box, as fractions of the page, lies once the page is turned clockwise."""
    ax, ay = _point(box[0], box[1], rotation)
    bx, by = _point(box[2], box[3], rotation)
    return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)
