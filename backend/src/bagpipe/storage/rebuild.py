"""Remake files lost from storage. Nothing is read again by Claude."""

import tempfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.extraction.ingest import IngestError, render_page
from bagpipe.extraction.normalize import normalize
from bagpipe.extraction.split import safe_name, tune_pdf
from bagpipe.extraction.types import Box
from bagpipe.library.identity import own_tune
from bagpipe.library.models import Book, Page, SourceFile, Tune
from bagpipe.storage.base import Missing, Storage
from bagpipe.storage.hashes import sha256_of
from bagpipe.storage.layout import Folders, music_folder


class SourceGone(Exception):
    pass


def _gone(storage: Storage, file_id: str | None, md5: str | None) -> bool:
    if not (file_id and md5):
        return False  # never stored: nothing here to repair
    try:
        storage.info(file_id)
    except Missing:
        return True
    return False


def fetch_source(
    session: Session, user_id: int, storage: Storage, page: Page, folder: Path
) -> Path:
    gone = SourceGone(f"the copy of {page.source_name} is gone; add the file again")
    row = session.scalar(
        select(SourceFile).where(
            SourceFile.user_id == user_id, SourceFile.sha256 == page.source_sha256
        )
    )
    if row is None:
        raise gone
    target = folder / f"{page.source_sha256}{Path(row.name).suffix.lower()}"
    if not target.is_file():
        try:
            storage.download(row.file_id, target)
        except Missing:
            raise gone from None
        if sha256_of(target) != page.source_sha256:
            raise SourceGone(f"the copy of {page.source_name} has been changed")
    return target


def prepare_again(source: Path, page: Page, target: Path) -> None:
    """The same steps as when the page was first read, so that tune boxes still fit."""
    try:
        normalize(render_page(source, page.source_page)).save(target, quality=92)
    except (OSError, ValueError) as error:
        raise IngestError(f"{page.source_name}: cannot process ({error})") from error


def rebuild(session: Session, user_id: int, tune_id: int, storage: Storage) -> None:
    """Remake whatever storage has lost of this tune's pages and PDF. Commits."""
    tune: Tune = own_tune(session, user_id, tune_id)
    pages = list({s.page_id: s.page for s in tune.segments}.values())
    lost = [p for p in pages if _gone(storage, p.image_file_id, p.image_md5)]
    lost_pdf = _gone(storage, tune.pdf_file_id, tune.pdf_md5)
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        # Fetch every source before changing anything.
        sources = {p.id: fetch_source(session, user_id, storage, p, work) for p in lost}
        images: dict[int, Path] = {}
        for page in lost:
            images[page.id] = work / f"{page.id}.jpg"
            prepare_again(sources[page.id], page, images[page.id])
        folders = Folders(session, user_id, storage)
        for page in lost:
            book = session.get(Book, page.book_id) if page.book_id else None
            folder = folders.get(music_folder(page.attribution, book, "pages"))
            done = storage.upload(images[page.id], f"{page.id}.jpg", folder)
            page.image_file_id, page.image_md5 = done.file_id, done.md5
            session.commit()
        if not lost_pdf:
            return
        for page in pages:
            if page.id not in images:
                images[page.id] = work / f"{page.id}.jpg"
                if page.image_file_id and page.image_md5:
                    storage.download(page.image_file_id, images[page.id])
                else:
                    raise Missing(f"no page image for {page.source_name}")
        pdf = work / "tune.pdf"
        tune_pdf(
            [(images[s.page_id], Box(x0=s.x0, y0=s.y0, x1=s.x1, y1=s.y1)) for s in tune.segments],
            pdf,
        )
        folder = folders.get(music_folder(tune.attribution, tune.book, "tunes"))
        done = storage.upload(pdf, f"{tune.id} - {safe_name(tune.title)}.pdf", folder)
        tune.pdf_file_id, tune.pdf_md5 = done.file_id, done.md5
        session.commit()
