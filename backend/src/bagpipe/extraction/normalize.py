"""Straighten and clean a page image before it is read or cropped."""

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from bagpipe.extraction.ingest import IngestError
from bagpipe.extraction.types import Page

Pixels = NDArray[np.uint8]

# Change when pages are prepared differently, so that they count as an older version.
PREPARATION = "1"

MIN_PAPER_AREA = 0.5
MAX_PAPER_AREA = 0.98
MIN_PAPER_CONTRAST = 40
# A photographed page has table around it. A printed dark banner or footer on a
# flat scan darkens at most two edges of the frame.
MIN_DARK_FRAME_EDGES = 3
MIN_SKEW_DEGREES = 0.2
MAX_SKEW_DEGREES = 10.0
SKEW_SEARCH_EDGE = 1000
EDGE_TRIM = 0.005
# Paper, even in shadow, is brighter than DARK_AREA..LIT_AREA and is corrected
# channel by channel. Anything darker (a printed cover) gets one gain for all
# channels, limited so that it keeps its colour instead of turning white.
DARK_AREA = 70
LIT_AREA = 100
DARK_GAIN_FLOOR = 110


def _gray(pixels: Pixels) -> Pixels:
    return np.asarray(cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY), dtype=np.uint8)


def _dark_frame_edges(gray: NDArray[Any], paper: float) -> int:
    depth = max(2, min(gray.shape) // 100)
    strips = (gray[:depth], gray[-depth:], gray[:, :depth], gray[:, -depth:])
    return sum(paper - float(np.median(strip)) >= MIN_PAPER_CONTRAST for strip in strips)


def _paper_corners(pixels: Pixels) -> NDArray[Any] | None:
    gray = cv2.GaussianBlur(_gray(pixels), (5, 5), 0)
    _, bright = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    quad = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
    if len(quad) != 4 or not cv2.isContourConvex(quad):
        return None
    area = cv2.contourArea(quad) / gray.size
    if not MIN_PAPER_AREA <= area <= MAX_PAPER_AREA:
        return None
    inside = np.zeros(gray.shape, dtype=np.uint8)
    cv2.fillConvexPoly(inside, quad, 255)
    paper = float(np.median(gray[inside > 0]))
    contrast = paper - float(np.median(gray[inside == 0]))
    if contrast < MIN_PAPER_CONTRAST or _dark_frame_edges(gray, paper) < MIN_DARK_FRAME_EDGES:
        return None
    return quad.reshape(4, 2).astype(np.float32)


def _crop_to_paper(pixels: Pixels) -> Pixels:
    corners = _paper_corners(pixels)
    if corners is None:
        return pixels
    total = corners.sum(axis=1)
    difference = corners[:, 0] - corners[:, 1]
    top_left, bottom_right = corners[total.argmin()], corners[total.argmax()]
    top_right, bottom_left = corners[difference.argmax()], corners[difference.argmin()]
    ordered = np.array([top_left, top_right, bottom_right, bottom_left], dtype=np.float32)
    if len(np.unique(ordered, axis=0)) != 4:
        return pixels
    width = round(
        max(
            np.linalg.norm(top_right - top_left),
            np.linalg.norm(bottom_right - bottom_left),
        )
    )
    height = round(
        max(
            np.linalg.norm(bottom_left - top_left),
            np.linalg.norm(bottom_right - top_right),
        )
    )
    target = np.array([(0, 0), (width, 0), (width, height), (0, height)], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(ordered, target)
    paper = np.asarray(cv2.warpPerspective(pixels, matrix, (width, height)), dtype=np.uint8)
    # Corner estimates are only accurate to a few pixels; trim the table they let in.
    trim = max(2, round(min(width, height) * EDGE_TRIM))
    return paper[trim:-trim, trim:-trim]


def _row_sharpness(ink: NDArray[Any], angle: float) -> float:
    """How sharply ink separates into rows after rotating by `angle`."""
    height, width = ink.shape
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    rows = cv2.warpAffine(ink, matrix, (width, height)).sum(axis=1, dtype=np.float64)
    return float(np.square(np.diff(rows)).sum())


def _skew_of(pixels: Pixels) -> float:
    gray = _gray(pixels)
    scale = min(1.0, SKEW_SEARCH_EDGE / max(gray.shape))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ink = np.asarray(ink, dtype=np.uint8)

    def best(angles: NDArray[Any]) -> float:
        return float(max(angles, key=lambda a: _row_sharpness(ink, float(a))))

    coarse = best(np.arange(-MAX_SKEW_DEGREES, MAX_SKEW_DEGREES + 0.25, 0.5))
    angle = best(np.arange(coarse - 0.5, coarse + 0.55, 0.05))
    level = _row_sharpness(ink, 0.0)
    # Without clear rows (a picture, a blank page) there is nothing to straighten.
    if abs(angle) > MAX_SKEW_DEGREES or _row_sharpness(ink, angle) <= level * 1.05:
        return 0.0
    return round(angle, 2)


def estimate_skew(image: Image.Image) -> float:
    """Degrees the rows of the page are tilted; positive means clockwise."""
    return _skew_of(np.asarray(image.convert("RGB"), dtype=np.uint8))


def _deskew(pixels: Pixels) -> Pixels:
    angle = _skew_of(pixels)
    if abs(angle) <= MIN_SKEW_DEGREES:
        return pixels
    height, width = pixels.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_width, new_height = round(width * cos + height * sin), round(width * sin + height * cos)
    matrix[0, 2] += (new_width - width) / 2
    matrix[1, 2] += (new_height - height) / 2
    rotated = cv2.warpAffine(
        pixels,
        matrix,
        (new_width, new_height),
        flags=cv2.INTER_CUBIC,
        borderValue=(255, 255, 255),
    )
    return np.asarray(rotated, dtype=np.uint8)


def _flatten_lighting(pixels: Pixels) -> Pixels:
    height, width = pixels.shape[:2]
    scale = min(1.0, 500 / max(height, width))
    small = cv2.resize(pixels, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    paper = cv2.dilate(small, np.ones((7, 7), np.uint8))  # removes ink
    paper = cv2.medianBlur(paper, 21)
    background = cv2.resize(paper, (width, height)).astype(np.float32)
    brightness = _gray(background.astype(np.uint8)).astype(np.float32)
    lit = np.clip((brightness - DARK_AREA) / (LIT_AREA - DARK_AREA), 0, 1)[..., None]
    background = np.maximum(lit * background + (1 - lit) * DARK_GAIN_FLOOR, 1)
    flat = pixels.astype(np.float32) * 255 / background
    return np.asarray(np.clip(flat, 0, 255), dtype=np.uint8)


def normalize(image: Image.Image) -> Image.Image:
    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    return Image.fromarray(_flatten_lighting(_deskew(_crop_to_paper(pixels))))


def normalize_page(page: Page, out_dir: Path) -> Page:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Named by content: a later run into the same folder must not overwrite another page.
    digest = page.source_sha256[:16]
    name = f"{digest}-{page.source_page}" if digest else f"{page.seq:04d}"
    path = out_dir / f"{name}.jpg"
    try:
        with Image.open(page.image_path) as image:
            normalize(image).save(path, quality=92)
    except (OSError, ValueError, Image.DecompressionBombError, cv2.error) as error:
        raise IngestError(
            f"{page.source_name} page {page.source_page}: cannot process ({error})"
        ) from error
    return page.model_copy(update={"image_path": path})
