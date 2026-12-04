"""Import an extraction output folder into the library.

Reloading a folder updates what it created before, but never what a person has
changed.
"""

from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from bagpipe.extraction import types
from bagpipe.extraction.books import is_partial
from bagpipe.library.identity import link_tune, nameless
from bagpipe.library.matching import search_text, title_key
from bagpipe.library.models import Book, Import, Page, Segment, Tune, TuneIdentity
from bagpipe.storage.hashes import md5_of

READ_FIELDS = ("title", "alt_titles", "composer", "arranger", "tune_type", "time_signature")
_MIN_OVERLAP = 0.5
MISSING = "missing_from_reload"


class LoadError(Exception):
    pass


@dataclass
class LoadReport:
    added: int = 0
    updated: int = 0
    kept: int = 0
    removed: int = 0


def _inside(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise LoadError(f"{root}: file listed in index.json is missing: {relative}")
    return path


def _read(root: Path) -> tuple[types.Index, dict[int, str]]:
    """Read and check the whole folder before anything is written."""
    try:
        index = types.Index.model_validate_json((root / "index.json").read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise LoadError(f"{root}: no index.json; run `bagpipe extract` first") from error
    except (OSError, ValueError, ValidationError) as error:
        raise LoadError(f"{root}: index.json cannot be read") from error
    images: dict[int, str] = {}
    for result in index.pages:
        if not result.page.source_sha256:
            raise LoadError(f"{root}: made by an older version; run `bagpipe extract` again")
        images[result.page.seq] = f".work/pages/{result.page.image_path.name}"
        _inside(root, images[result.page.seq])
    for tune in index.tunes:
        if not tune.file or not tune.segments:
            raise LoadError(f"{root}: tune {tune.id} in index.json has no file or pages")
        if any(s.page_seq not in images for s in tune.segments):
            raise LoadError(f"{root}: tune {tune.id} refers to a page that is not listed")
        _inside(root, tune.file)
    return index, images


def _check_stored(root: Path, relative: str, md5: str | None) -> str | None:
    """The hash of the storage copy, or None if this local file now differs from it."""
    if md5 and md5_of(root / relative) != md5:
        return None
    return md5


def overlap(box: types.Box, segment: Segment) -> float:
    width = min(box.x1, segment.x1) - max(box.x0, segment.x0)
    height = min(box.y1, segment.y1) - max(box.y0, segment.y0)
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    union = (box.x1 - box.x0) * (box.y1 - box.y0)
    union += (segment.x1 - segment.x0) * (segment.y1 - segment.y0) - shared
    return shared / union


def pair_tunes(
    tunes: list[types.Tune], pages: dict[int, Page], candidates: list[Tune]
) -> dict[str, Tune]:
    """Which existing row each tune just read is, by place on the page first.

    Titles only choose between places, or find a tune whose box moved, and are
    compared as read, so that a person's renaming changes nothing.
    """
    options: list[tuple[tuple[bool, bool, float], str, Tune]] = []
    for new in tunes:
        first = pages.get(new.segments[0].page_seq)
        for tune in candidates:
            if first is None or tune.segments[0].page_id != first.id:
                continue
            shared = overlap(new.segments[0].box, tune.segments[0])
            same = not nameless(new.title) and title_key(tune.read_title) == title_key(new.title)
            if shared >= _MIN_OVERLAP or same:
                options.append(((shared >= _MIN_OVERLAP, same, shared), new.id, tune))
    pairs: dict[str, Tune] = {}
    taken: set[int] = set()
    for _, new_id, tune in sorted(options, key=lambda option: option[0], reverse=True):
        if new_id not in pairs and tune.id not in taken:
            pairs[new_id] = tune
            taken.add(tune.id)
    return pairs


def _books(session: Session, user_id: int, index: types.Index) -> dict[str, Book]:
    books: dict[str, Book] = {}
    for found in index.books:
        book = session.scalar(select(Book).where(Book.user_id == user_id, Book.key == found.key))
        if book is None:
            book = Book(
                user_id=user_id,
                key=found.key,
                title=found.title,
                is_partial=False,
                partial_by_hint=False,
            )
            session.add(book)
        book.editor = book.editor or found.editor
        book.volume = book.volume or found.volume
        numbers = [
            r.analysis.printed_page_number
            for r in index.pages
            if r.book_key == found.key and r.analysis
        ]
        # Partial for a reason the page numbers do not show means the user said so.
        book.partial_by_hint = book.partial_by_hint or (
            found.is_partial and not is_partial(numbers)
        )
        books[found.key] = book
    session.flush()
    return books


def _pages(
    session: Session,
    user_id: int,
    record: Import,
    index: types.Index,
    images: dict[int, str],
    books: dict[str, Book],
) -> dict[int, Page]:
    """Rows for the folder's pages by seq. A repeat of the same page is left out."""
    pages: dict[int, Page] = {}
    seen: set[tuple[str, int]] = set()
    for result in sorted(index.pages, key=lambda r: r.page.seq):
        source = result.page
        key = (source.source_sha256, source.source_page)
        if key in seen:
            continue
        seen.add(key)
        page = session.scalar(
            select(Page).where(
                Page.user_id == user_id,
                Page.source_sha256 == source.source_sha256,
                Page.source_page == source.source_page,
            )
        )
        if page is None:
            page = Page(user_id=user_id, source_sha256=key[0], source_page=key[1])
            session.add(page)
        if result.error and page.id is not None and page.import_id != record.id:
            pages[source.seq] = page  # another folder holds a good copy
            continue
        book = books.get(result.book_key or "")
        page.parent = record
        if not (result.error and page.attribution):
            page.book_id = book.id if book else None
            page.attribution = result.attribution.value
        page.source_name = source.source_name
        page.seq = source.seq
        page.image_path = images[source.seq]
        page.image_md5 = _check_stored(Path(record.root_path), page.image_path, page.image_md5)
        page.error = result.error
        if result.analysis:
            page.kind = result.analysis.kind.value
            page.printed_page_number = result.analysis.printed_page_number
        pages[source.seq] = page
    session.flush()
    return pages


def apply_reading(
    tune: Tune, new: types.Tune, pages: dict[int, Page], books: dict[str, Book]
) -> None:
    for name in READ_FIELDS:
        if not tune.reviewed and name not in (tune.edited_fields or []):
            setattr(tune, name, getattr(new, name))
    book = books.get(new.book_key or "")
    tune.book = book
    tune.read_title = new.title
    tune.attribution = new.attribution.value
    tune.confidence = new.confidence.value
    tune.flags = list(new.flags)
    tune.printed_page_number = new.printed_page_number
    tune.file_path = new.file
    tune.search_text = search_text(tune.title, tune.alt_titles)
    tune.segments = [
        Segment(
            user_id=tune.user_id,
            page_id=pages[s.page_seq].id,
            position=position,
            x0=s.box.x0,
            y0=s.box.y0,
            x1=s.box.x1,
            y1=s.box.y1,
        )
        for position, s in enumerate(new.segments)
        if s.page_seq in pages
    ]


def delete_unused(session: Session, user_id: int) -> None:
    for identity in session.scalars(
        select(TuneIdentity).where(
            TuneIdentity.user_id == user_id,
            ~exists().where(Tune.identity_id == TuneIdentity.id),
        )
    ):
        session.delete(identity)
    for book in session.scalars(
        select(Book).where(
            Book.user_id == user_id,
            ~exists().where(Page.book_id == Book.id),
            ~exists().where(Tune.book_id == Book.id),
        )
    ):
        session.delete(book)


def load_output(
    session: Session, user_id: int, out_dir: Path, *, replace: bool = False
) -> LoadReport:
    """Add or update the folder's contents. The caller commits, or rolls back on error.

    `replace` allows dropping the tunes of files that are no longer in the folder.
    """
    root = out_dir.resolve()
    index, images = _read(root)

    record = session.scalar(
        select(Import).where(Import.user_id == user_id, Import.root_path == str(root))
    )
    if record is None:
        record = Import(user_id=user_id, root_path=str(root), cost_usd=0)
        session.add(record)
    record.cost_usd = index.cost_usd
    session.flush()

    earlier = set(session.scalars(select(Page.id).where(Page.import_id == record.id)))
    books = _books(session, user_id, index)
    pages = _pages(session, user_id, record, index, images, books)
    current = {p.id for p in pages.values()}
    gone = earlier - current
    unread = {pages[r.page.seq].id for r in index.pages if r.error and r.page.seq in pages}
    if not replace and session.scalar(select(exists().where(Segment.page_id.in_(gone)))):
        raise LoadError(
            f"{root}: this folder was loaded before with files it no longer holds; "
            "use --replace to remove their tunes, or extract into a new folder"
        )

    candidates = list(
        session.scalars(
            select(Tune)
            .join(Segment)
            .where(
                Tune.user_id == user_id,
                Segment.position == 0,
                Segment.page_id.in_(current | gone),
            )
            .order_by(Tune.id)
        )
    )
    report = LoadReport()
    pairs = pair_tunes(index.tunes, pages, candidates)
    for new in index.tunes:
        first = pages.get(new.segments[0].page_seq)
        if first is None:
            continue  # a repeat of a page already handled
        tune = pairs.get(new.id)
        if tune:
            candidates.remove(tune)
            report.updated += 1
        else:
            tune = Tune(user_id=user_id, edited_fields=[], reviewed=False)
            report.added += 1
        tune.parent = record
        apply_reading(tune, new, pages, books)
        tune.pdf_md5 = _check_stored(root, new.file or "", tune.pdf_md5)
        if tune.identity_locked:
            session.flush()
        else:
            link_tune(session, tune)

    written = {t.file for t in index.tunes}
    for tune in candidates:
        # Its PDF was removed by the rerun, or the name now holds another tune.
        rewritten = tune.import_id == record.id and tune.file_path in written
        folder = Path(tune.parent.root_path)
        if rewritten or (tune.file_path and not (folder / tune.file_path).is_file()):
            tune.file_path = None
        page_id = tune.segments[0].page_id
        if page_id in unread:
            continue
        if tune.reviewed or tune.edited_fields or tune.identity_locked:
            tune.flags = sorted({*tune.flags, MISSING})
            report.kept += 1
        else:
            session.delete(tune)
            report.removed += 1

    # Pages no longer in the folder have had their images overwritten or removed.
    session.flush()
    for page in session.scalars(select(Page).where(Page.id.in_(gone))):
        if session.scalar(select(exists().where(Segment.page_id == page.id))):
            page.image_path = ""
        else:
            session.delete(page)
    session.flush()

    for book in books.values():
        numbers = list(
            session.scalars(select(Page.printed_page_number).where(Page.book_id == book.id))
        )
        book.is_partial = book.partial_by_hint or is_partial(numbers)
    delete_unused(session, user_id)
    session.flush()
    return report
