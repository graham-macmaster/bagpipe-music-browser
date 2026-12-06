"""The books on the shelf: each long PDF is one, whatever was read on its pages."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePath

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from bagpipe.library.models import Book, BookName, Page, Segment

BOOK_PAGES = 10


@dataclass(frozen=True)
class ShelfBook:
    id: str  # the SHA-256 of its file
    name: str
    pages: int
    tunes: int


def _long_pdfs(session: Session, user_id: int) -> dict[str, tuple[int, str]]:
    """By hash: the number of pages and the file's name."""
    found = session.execute(
        select(Page.source_sha256, func.count(), func.min(Page.source_name))
        .where(Page.user_id == user_id, func.lower(Page.source_name).endswith(".pdf"))
        .group_by(Page.source_sha256)
        .having(func.count() >= BOOK_PAGES)
    )
    return {sha: (pages, name) for sha, pages, name in found}


def _suggestions(session: Session, user_id: int) -> dict[str, str]:
    """The title most often read from each file's pages."""
    found = session.execute(
        select(Page.source_sha256, Book.id, Book.title)
        .join(Book, Book.id == Page.book_id)
        .where(Page.user_id == user_id)
        .order_by(Book.id)  # so that a tie goes to the first read
    )
    titles: dict[str, Counter[str]] = {}
    for sha, _, title in found:
        titles.setdefault(sha, Counter())[title] += 1
    return {sha: counted.most_common(1)[0][0] for sha, counted in titles.items()}


def shelf(session: Session, user_id: int) -> dict[str, ShelfBook]:
    """Every book by its id, in name order."""
    files = _long_pdfs(session, user_id)
    typed = {
        row.source_sha256: row.name
        for row in session.scalars(select(BookName).where(BookName.user_id == user_id))
    }
    suggested = _suggestions(session, user_id)
    counted = session.execute(
        select(Page.source_sha256, func.count(Segment.tune_id.distinct()))
        .join(Segment, Segment.page_id == Page.id)
        .where(Page.user_id == user_id)
        .group_by(Page.source_sha256)
    )
    tunes = {sha: number for sha, number in counted}
    books = [
        ShelfBook(
            sha,
            typed.get(sha) or suggested.get(sha) or PurePath(file_name).stem,
            pages,
            tunes.get(sha, 0),
        )
        for sha, (pages, file_name) in files.items()
    ]
    return {b.id: b for b in sorted(books, key=lambda b: (b.name.casefold(), b.id))}


def pages_of(session: Session, user_id: int, book_id: str) -> Sequence[Page]:
    """A book's pages as they come in its file."""
    if book_id not in _long_pdfs(session, user_id):
        raise LookupError("there is no such book")
    return session.scalars(
        select(Page)
        .where(Page.user_id == user_id, Page.source_sha256 == book_id)
        .order_by(Page.source_page)
    ).all()


def rename(session: Session, user_id: int, book_id: str, name: str) -> None:
    """A blank name goes back to the suggested one. The caller commits."""
    if book_id not in _long_pdfs(session, user_id):
        raise LookupError("there is no such book")
    session.execute(
        delete(BookName).where(BookName.user_id == user_id, BookName.source_sha256 == book_id)
    )
    if name := name.strip():
        session.add(BookName(user_id=user_id, source_sha256=book_id, name=name))
    session.flush()
