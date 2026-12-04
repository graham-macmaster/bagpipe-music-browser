"""Turn source PDFs and photos into one upright RGB image per page."""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pypdfium2 as pdfium
from natsort import natsorted, ns
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from bagpipe.extraction.types import Page

register_heif_opener()

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
SUPPORTED_SUFFIXES = IMAGE_SUFFIXES | {".pdf"}
PDF_DPI = 300
# Well above what is sent to the model, but bounds memory: some PDFs made from
# photos declare pages several feet across.
MAX_PAGE_EDGE = 5000


class IngestError(Exception):
    pass


def _expand(sources: list[Path]) -> list[Path]:
    files: list[Path] = []
    for source in sources:
        if source.is_dir():
            found = natsorted(
                (
                    p
                    for p in source.iterdir()
                    if p.is_file()
                    and not p.name.startswith(".")
                    and p.suffix.lower() in SUPPORTED_SUFFIXES
                ),
                key=lambda p: p.name,
                alg=ns.IGNORECASE,
            )
            if not found:
                raise IngestError(f"{source}: no PDF or image files in directory")
            files.extend(found)
        elif not source.is_file():
            raise IngestError(f"{source}: no such file")
        elif source.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise IngestError(f"{source}: unsupported file type")
        else:
            files.append(source)
    return files


@contextmanager
def _reading(path: Path) -> Iterator[None]:
    try:
        yield
    except (
        OSError,
        ValueError,
        SyntaxError,
        pdfium.PdfiumError,
        Image.DecompressionBombError,
    ) as e:
        raise IngestError(f"{path}: cannot read ({e})") from e


def count_pages(sources: list[Path]) -> int:
    total = 0
    for path in _expand(sources):
        with _reading(path):
            if path.suffix.lower() == ".pdf":
                with pdfium.PdfDocument(path) as pdf:
                    total += len(pdf)
            else:
                with Image.open(path) as image:
                    image.verify()
                total += 1
    return total


def _load_image(path: Path) -> Image.Image:
    with Image.open(path) as opened:
        upright = ImageOps.exif_transpose(opened)
        if upright.has_transparency_data:
            rgba = upright.convert("RGBA")
            white = Image.new("RGBA", rgba.size, "white")
            return Image.alpha_composite(white, rgba).convert("RGB")
        return upright.convert("RGB")


def _capped(image: Image.Image) -> Image.Image:
    image.thumbnail((MAX_PAGE_EDGE, MAX_PAGE_EDGE), Image.Resampling.LANCZOS)
    return image


def _render_pdf_page(page: pdfium.PdfPage) -> Image.Image:
    scale = min(PDF_DPI / 72, MAX_PAGE_EDGE / max(page.get_size()))
    return _capped(page.render(scale=scale).to_pil().convert("RGB"))


def render_page(path: Path, source_page: int) -> Image.Image:
    """One page of a source, as `ingest` renders it. Pages count from 1."""
    with _reading(path):
        if path.suffix.lower() != ".pdf":
            return _capped(_load_image(path))
        with pdfium.PdfDocument(path) as pdf:
            if not 1 <= source_page <= len(pdf):
                raise IngestError(f"{path}: no page {source_page}")
            return _render_pdf_page(pdf[source_page - 1])


def _render(path: Path) -> Iterator[Image.Image]:
    if path.suffix.lower() != ".pdf":
        yield _capped(_load_image(path))
        return
    with pdfium.PdfDocument(path) as pdf:
        for page in pdf:
            yield _render_pdf_page(page)


def ingest(sources: list[Path], out_dir: Path) -> list[Page]:
    files = _expand(sources)
    out_dir.mkdir(parents=True, exist_ok=True)
    pages: list[Page] = []
    for path in files:
        with _reading(path):
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            for source_page, image in enumerate(_render(path), start=1):
                seq = len(pages) + 1
                image_path = out_dir / f"{seq:04d}.png"
                image.save(image_path)
                pages.append(
                    Page(
                        seq=seq,
                        source_name=path.name,
                        source_page=source_page,
                        image_path=image_path,
                        source_sha256=digest,
                    )
                )
    return pages
