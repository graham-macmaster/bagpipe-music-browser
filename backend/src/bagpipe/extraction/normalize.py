"""Straighten and clean a page image before it is read or cropped."""

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from bagpipe.extraction.types import Page

Pixels = NDArray[np.uint8]

MIN_PAPER_AREA = 0.5
MAX_PAPER_AREA = 0.98
MIN_PAPER_CONTRAST = 40
MIN_SKEW_DEGREES = 0.2
MAX_SKEW_DEGREES = 10.0
# Background estimates are never taken as darker than this, so that large dark
# areas (a printed cover) are not "corrected" into white.
MIN_BACKGROUND = 128


def _gray(pixels: Pixels) -> Pixels:
    return np.asarray(cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY), dtype=np.uint8)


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
    contrast = float(np.median(gray[inside > 0])) - float(np.median(gray[inside == 0]))
    return quad.reshape(4, 2).astype(np.float32) if contrast >= MIN_PAPER_CONTRAST else None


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
    return np.asarray(cv2.warpPerspective(pixels, matrix, (width, height)), dtype=np.uint8)


def _skew_of(pixels: Pixels) -> float:
    _, ink = cv2.threshold(_gray(pixels), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    width = pixels.shape[1]
    lines = cv2.HoughLinesP(
        ink, 1, np.pi / 1800, threshold=width // 5, minLineLength=width // 4, maxLineGap=10
    )
    if lines is None:
        return 0.0
    angles = [
        float(np.degrees(np.arctan2(y1 - y0 if x1 >= x0 else y0 - y1, abs(x1 - x0))))
        for x0, y0, x1, y1 in lines.reshape(-1, 4)
    ]
    level = [a for a in angles if abs(a) <= MAX_SKEW_DEGREES]
    return float(np.median(level)) if level else 0.0


def estimate_skew(image: Image.Image) -> float:
    """Degrees the long horizontal lines are tilted; positive means clockwise."""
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
    background = np.maximum(cv2.resize(paper, (width, height)), MIN_BACKGROUND)
    return np.asarray(cv2.divide(pixels, background, scale=255), dtype=np.uint8)


def normalize(image: Image.Image) -> Image.Image:
    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    return Image.fromarray(_flatten_lighting(_deskew(_crop_to_paper(pixels))))


def normalize_page(page: Page, out_dir: Path) -> Page:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{page.seq:04d}.jpg"
    with Image.open(page.image_path) as image:
        normalize(image).save(path, quality=92)
    return page.model_copy(update={"image_path": path})
