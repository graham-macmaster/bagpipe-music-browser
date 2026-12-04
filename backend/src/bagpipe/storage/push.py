"""Copy a library loaded from local folders into the user's storage."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from bagpipe.extraction.ingest import SUPPORTED_SUFFIXES
from bagpipe.extraction.split import safe_name
from bagpipe.library.models import Book, Page, SourceFile, Tune
from bagpipe.storage.base import Missing, Storage, Uploaded
from bagpipe.storage.hashes import md5_of, sha256_of
from bagpipe.storage.layout import SOURCES, Folders, local_file, music_folder


@dataclass
class PushReport:
    uploaded: int = 0
    unchanged: int = 0
    missing_sources: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def _candidates(paths: list[Path]) -> Iterator[Path]:
    for path in paths:
        found = sorted(path.rglob("*")) if path.is_dir() else [path]
        for file in found:
            if file.is_file() and file.suffix.lower() in SUPPORTED_SUFFIXES:
                yield file


def _put(
    storage: Storage, path: Path, md5: str, name: str, folder: str, file_id: str | None
) -> Uploaded:
    if file_id is None:
        # A run that lost the answer may have uploaded this very file already.
        for found in storage.find(name, folder):
            if found.md5 == md5:
                return Uploaded(found.file_id, found.md5)
    return storage.upload(path, name, folder, file_id)


def _sources(
    session: Session,
    user_id: int,
    storage: Storage,
    folders: Folders,
    paths: list[Path],
    report: PushReport,
    import_id: int | None,
) -> None:
    """Pages do not record where their source file was, so it is found by content."""
    wanted = {
        sha: name
        for sha, name in session.execute(
            select(Page.source_sha256, Page.source_name)
            .where(
                Page.user_id == user_id,
                true() if import_id is None else Page.import_id == import_id,
            )
            .order_by(Page.id)
        )
    }
    copies = {
        c.sha256: c
        for c in session.scalars(select(SourceFile).where(SourceFile.user_id == user_id))
    }
    available: dict[str, Path] = {}
    for file in _candidates(paths):
        try:
            available.setdefault(sha256_of(file), file)
        except OSError:
            continue
    for sha, name in wanted.items():
        row = copies.get(sha)
        if row:
            try:
                storage.info(row.file_id)
                report.unchanged += 1
                continue
            except Missing:
                pass
        path = available.get(sha)
        if path is None:
            report.missing_sources.append(name)
            continue
        folder = folders.get(SOURCES)
        uploaded = _put(storage, path, md5_of(path), name, folder, None)
        if row is None:
            row = SourceFile(user_id=user_id, sha256=sha, name=name)
            session.add(row)
        row.file_id = uploaded.file_id
        session.commit()
        report.uploaded += 1


def push(
    session_factory: Callable[[], Session],
    user_id: int,
    storage: Storage,
    sources: list[Path],
    *,
    import_id: int | None = None,
) -> PushReport:
    """Upload what storage lacks, of one import or all. Commits file by file, so a rerun resumes."""
    report = PushReport()
    with session_factory() as session:
        folders = Folders(session, user_id, storage)
        _sources(session, user_id, storage, folders, sources, report, import_id)

        pages = session.scalars(
            select(Page)
            .where(
                Page.user_id == user_id,
                true() if import_id is None else Page.import_id == import_id,
            )
            .order_by(Page.id)
        )
        for page in list(pages):
            path = local_file(page.parent.root_path, page.image_path)
            if path is None:
                if page.image_md5:
                    report.unchanged += 1
                elif page.image_path:
                    report.failed.append(f"page: {page.source_name} p. {page.source_page}")
                continue
            md5 = md5_of(path)
            if page.image_file_id and page.image_md5 == md5:
                report.unchanged += 1
                continue
            folder = folders.get(
                music_folder(
                    page.attribution,
                    session.get(Book, page.book_id) if page.book_id else None,
                    "pages",
                )
            )
            done = _put(storage, path, md5, f"{page.id}{path.suffix}", folder, page.image_file_id)
            page.image_file_id, page.image_md5 = done.file_id, done.md5
            session.commit()
            report.uploaded += 1

        tunes = session.scalars(
            select(Tune)
            .where(
                Tune.user_id == user_id,
                true() if import_id is None else Tune.import_id == import_id,
            )
            .order_by(Tune.id)
        )
        for tune in list(tunes):
            path = local_file(tune.parent.root_path, tune.file_path)
            if path is None:
                if tune.pdf_md5:
                    report.unchanged += 1
                elif tune.file_path:
                    report.failed.append(f"tune: {tune.title}")
                continue
            md5 = md5_of(path)
            if tune.pdf_file_id and tune.pdf_md5 == md5:
                report.unchanged += 1
                continue
            folder = folders.get(music_folder(tune.attribution, tune.book, "tunes"))
            name = f"{tune.id} - {safe_name(tune.title)}.pdf"
            done = _put(storage, path, md5, name, folder, tune.pdf_file_id)
            tune.pdf_file_id, tune.pdf_md5 = done.file_id, done.md5
            session.commit()
            report.uploaded += 1
    return report
