"""Write one PDF per tune, plus the index."""

import json
import re
import unicodedata
from pathlib import Path

from PIL import Image

from bagpipe.extraction.types import Attribution, Box, Index, Tune

PADDING = 0.01
DPI = 300
# How far a crop edge may move to avoid slicing through neighbouring print.
REACH = 0.015
_INK = 160
_SPECKS = 0.003
_MAX_NAME = 80


def safe_name(text: str) -> str:
    name = unicodedata.normalize("NFC", text)
    name = re.sub(r'[/\\:*?"<>|\x00-\x1f\x7f]', "-", name)
    return name.lstrip(". ")[:_MAX_NAME].rstrip(". ") or "untitled"


def _blank_row_near(band: Image.Image, row: int, reach: int) -> int:
    """The closest row to `row` that cuts through no ink, or `row` if none is near."""
    for distance in range(reach + 1):
        for candidate in (row - distance, row + distance):
            if 0 <= candidate < band.height:
                line = band.crop((0, candidate, band.width, candidate + 1)).tobytes()
                if sum(v < _INK for v in line) <= len(line) * _SPECKS:
                    return candidate
    return row


def crop_rect(image: Image.Image, box: Box) -> tuple[int, int, int, int]:
    """The pixels (left, top, right, bottom) that show the tune in `box`."""
    width, height = image.size
    left = round(max(0.0, box.x0 - PADDING) * width)
    right = round(min(1.0, box.x1 + PADDING) * width)
    top = round(max(0.0, box.y0 - PADDING) * height)
    bottom = round(min(1.0, box.y1 + PADDING) * height)
    band = image.crop((left, 0, right, height)).convert("L")
    reach = round(REACH * height)
    top = _blank_row_near(band, top, reach)
    bottom = _blank_row_near(band, bottom - 1, reach) + 1
    return left, top, right, bottom


def _crop(image_path: Path, box: Box) -> Image.Image:
    with Image.open(image_path) as image:
        return image.crop(crop_rect(image, box)).convert("RGB")


def tune_pdf(pieces: list[tuple[Path, Box]], target: Path) -> None:
    """One PDF page for each piece of a page image, in order."""
    first, *rest = [_crop(image, box) for image, box in pieces]
    first.save(target, save_all=True, append_images=rest, resolution=DPI)


def _folder(tune: Tune, index: Index) -> Path:
    if tune.attribution is Attribution.LOOSE:
        return Path("Loose Sheets")
    book = next((b for b in index.books if b.key == tune.book_key), None)
    if book is None:
        return Path("Unknown")
    name = f"{book.title} - Vol {book.volume}" if book.volume else book.title
    return Path("Books") / safe_name(name)


def _previous_files(out_dir: Path) -> set[str]:
    """Files listed by an earlier run, whatever version of the index it wrote."""
    try:
        previous = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
        return {t["file"] for t in previous["tunes"] if isinstance(t.get("file"), str)}
    except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def _remove_stale(out_dir: Path, stale: set[str]) -> None:
    """Delete tune PDFs an earlier run listed, and the folders that leaves empty."""
    root = out_dir.resolve()
    for relative in stale:
        target = (root / relative).resolve()
        if not target.is_relative_to(root) or target.suffix != ".pdf":
            continue
        target.unlink(missing_ok=True)
        for folder in target.parents:
            if folder == root or not folder.is_dir() or any(folder.iterdir()):
                break
            folder.rmdir()


def write_outputs(index: Index, out_dir: Path) -> Index:
    images = {r.page.seq: r.page.image_path for r in index.pages}
    previous = _previous_files(out_dir)
    tunes: list[Tune] = []
    for tune in index.tunes:
        relative = _folder(tune, index) / "tunes" / f"{tune.id} - {safe_name(tune.title)}.pdf"
        target = out_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        tune_pdf([(images[s.page_seq], s.box) for s in tune.segments], target)
        tunes.append(tune.model_copy(update={"file": relative.as_posix()}))
    result = index.model_copy(update={"tunes": tunes})
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    _remove_stale(out_dir, previous - {t.file for t in tunes if t.file})
    return result
