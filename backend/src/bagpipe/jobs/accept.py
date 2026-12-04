"""Take a new reading into the library, or leave it.

New files are uploaded beside the old ones, the library is switched to them in
one transaction, and only then are the old ones put in Drive's trash. So at
every moment the library points at complete files.
"""

import logging
import shutil
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from bagpipe.extraction.books import is_partial
from bagpipe.extraction.split import safe_name, tune_pdf
from bagpipe.extraction.types import PageAnalysis
from bagpipe.extraction.types import Tune as ReadTune
from bagpipe.jobs import reread
from bagpipe.jobs.state import Context
from bagpipe.jobs.work import work_dir
from bagpipe.library.compare import Comparison, compare
from bagpipe.library.identity import link_tune
from bagpipe.library.load import MISSING, apply_reading, delete_unused
from bagpipe.library.models import Book, Flag, Page, Proposal, Reading, Segment, Tune
from bagpipe.storage.base import Storage, StorageError, Uploaded
from bagpipe.storage.hashes import md5_of
from bagpipe.storage.layout import Folders, music_folder
from bagpipe.storage.rebuild import fetch_source, prepare_again

_log = logging.getLogger(__name__)


class Stale(Exception):
    """The proposal can no longer be accepted."""


def own(session: Session, user_id: int, proposal_id: int) -> Proposal:
    found = session.get(Proposal, proposal_id)
    if found is None or found.user_id != user_id:
        raise LookupError(f"no proposal {proposal_id}")
    return found


def pages_of(session: Session, proposal: Proposal) -> list[Page]:
    """The proposal's pages, if the library still has them as one group."""
    ids = set(proposal.page_ids)
    pages = list(
        session.scalars(
            select(Page)
            .where(Page.user_id == proposal.user_id, Page.id.in_(ids))
            .order_by(Page.import_id, Page.seq)
        )
    )
    joined = reread.groups(session, proposal.user_id, ids)
    if len(pages) != len(ids) or any(set(group) - ids for group in joined):
        raise Stale("these pages have changed since they were read; discard and read again")
    return pages


def new_reading(
    session: Session, proposal: Proposal
) -> tuple[list[Page], list[ReadTune], Comparison]:
    """What the proposal would do to the library as it is now."""
    pages = pages_of(session, proposal)
    tunes = reread.new_tunes(session, proposal.user_id, proposal.version, proposal.page_ids)
    if tunes is None:
        raise Stale("the reading of these pages is no longer held")
    return pages, tunes, compare(session, proposal.user_id, proposal.page_ids, tunes)


def _folder(proposal_id: int) -> Path:
    return work_dir() / "proposals" / str(proposal_id)


def page_images(context: Context, session: Session, proposal: Proposal) -> dict[int, Path]:
    """The pages prepared as they are now, made from the source copies if need be."""
    folder = _folder(proposal.id)
    folder.mkdir(parents=True, exist_ok=True)
    images = {}
    for page in pages_of(session, proposal):
        target = folder / f"{page.id}.jpg"
        if not target.is_file():
            source = fetch_source(session, proposal.user_id, context.storage(session), page, folder)
            partial = folder / f"{page.id}.part.jpg"
            prepare_again(source, page, partial)
            partial.replace(target)
        images[page.id] = target
    return images


def _upload(storage: Storage, path: Path, name: str, folder: str, keep: set[str]) -> Uploaded:
    """Upload under a name only this proposal uses, over what a failed try left."""
    earlier = [f.file_id for f in storage.find(name, folder) if f.file_id not in keep]
    return storage.upload(path, name, folder, earlier[0] if earlier else None)


def _needs_pdf(comparison: Comparison, tunes: list[ReadTune]) -> list[ReadTune]:
    wanted = {t.id for t in comparison.added} | {new.id for _, new in comparison.changed}
    return [t for t in tunes if t.id in wanted]


def _books(session: Session, pages: list[Page]) -> dict[str, Book]:
    found = [session.get(Book, p.book_id) for p in pages if p.book_id]
    return {b.key: b for b in found if b}


def _held_files(session: Session, user_id: int) -> set[str]:
    pages = session.scalars(select(Page.image_file_id).where(Page.user_id == user_id))
    tunes = session.scalars(select(Tune.pdf_file_id).where(Tune.user_id == user_id))
    return {f for f in [*pages, *tunes] if f}


def accept(context: Context, proposal_id: int, remove_tune_ids: list[int]) -> None:
    """Apply the new reading. Nothing a person has set is overwritten."""
    user_id = context.user_id
    with context.sessions() as session:
        proposal = own(session, user_id, proposal_id)
        if proposal.state != "pending":
            raise Stale(f"already {proposal.state}")
        pages, tunes, comparison = new_reading(session, proposal)
        images = page_images(context, session, proposal)
        storage = context.storage(session)
        held = _held_files(session, user_id)
        folders = Folders(session, user_id, storage)
        books = _books(session, pages)
        stored_pages: dict[int, Uploaded] = {}
        for page in pages:
            if md5_of(images[page.id]) == page.image_md5:
                continue
            book = session.get(Book, page.book_id) if page.book_id else None
            folder = folders.get(music_folder(page.attribution, book, "pages"))
            name = f"{page.id} (reading {proposal.id}).jpg"
            stored_pages[page.id] = _upload(storage, images[page.id], name, folder, held)
        stored_pdfs: dict[str, Uploaded] = {}
        for number, new in enumerate(_needs_pdf(comparison, tunes), 1):
            pdf = _folder(proposal.id) / f"{number}.pdf"
            tune_pdf([(images[s.page_seq], s.box) for s in new.segments], pdf)
            book = books.get(new.book_key or "")
            folder = folders.get(music_folder(new.attribution.value, book, "tunes"))
            name = f"{safe_name(new.title)} (reading {proposal.id}-{number}).pdf"
            stored_pdfs[new.id] = _upload(storage, pdf, name, folder, held)

    with context.sessions() as session:
        with session.begin():
            old = _switch(session, user_id, proposal_id, remove_tune_ids, stored_pages, stored_pdfs)
        old -= _held_files(session, user_id)
        storage = context.storage(session)
        for file_id in old:
            try:
                storage.trash(file_id)
            except StorageError as error:  # left in Drive; harmless
                _log.warning("could not remove a replaced file: %s", error)
    shutil.rmtree(_folder(proposal_id), ignore_errors=True)


def _switch(
    session: Session,
    user_id: int,
    proposal_id: int,
    remove_tune_ids: list[int],
    stored_pages: dict[int, Uploaded],
    stored_pdfs: dict[str, Uploaded],
) -> set[str]:
    """Point the library at the new reading. Returns the files it no longer uses."""
    proposal = session.scalars(
        select(Proposal).where(Proposal.id == proposal_id).with_for_update()
    ).one()
    if proposal.state != "pending":
        raise Stale(f"already {proposal.state}")
    # Compared again: the person may have edited meanwhile.
    pages, tunes, comparison = new_reading(session, proposal)
    if any(t.id not in stored_pdfs for t in _needs_pdf(comparison, tunes)):
        raise Stale("the library changed while saving; try again")
    by_id = {p.id: p for p in pages}
    books = _books(session, pages)
    old: set[str] = set()
    on_pages = select(Segment.tune_id).where(Segment.page_id.in_(by_id))
    session.execute(delete(Flag).where(Flag.tune_id.in_(on_pages)))

    for new in _needs_pdf(comparison, tunes):
        tune = comparison.paired.get(new.id)
        if tune is None:
            tune = Tune(user_id=user_id, edited_fields=[], reviewed=False)
            tune.import_id = by_id[new.segments[0].page_seq].import_id
        elif tune.pdf_file_id:
            old.add(tune.pdf_file_id)
        apply_reading(tune, new, by_id, books)
        done = stored_pdfs[new.id]
        tune.pdf_file_id, tune.pdf_md5 = done.file_id, done.md5
        session.add(tune)
        if tune.identity_locked:
            session.flush()
        else:
            link_tune(session, tune)

    for tune in [*comparison.removed, *comparison.kept_by_person]:
        if tune in comparison.removed or tune.id in remove_tune_ids:
            if tune.pdf_file_id:
                old.add(tune.pdf_file_id)
            session.delete(tune)
        else:
            tune.flags = sorted({*tune.flags, MISSING})

    for page in pages:
        reading = session.scalars(
            select(Reading).where(
                Reading.user_id == user_id,
                Reading.source_sha256 == page.source_sha256,
                Reading.source_page == page.source_page,
                Reading.version == proposal.version,
            )
        ).one()
        analysis = PageAnalysis.model_validate(reading.analysis)
        page.kind = analysis.kind.value
        page.printed_page_number = analysis.printed_page_number
        page.reading_version = proposal.version
        page.error = None
        if done_page := stored_pages.get(page.id):
            if page.image_file_id:
                old.add(page.image_file_id)
            page.image_file_id, page.image_md5 = done_page.file_id, done_page.md5
            # No such local file, so that `drive push` never puts the old one back.
            page.image_path = f"reading-{proposal.id}/{page.id}.jpg"
    proposal.state = "accepted"
    session.flush()
    for book in books.values():
        numbers = list(
            session.scalars(select(Page.printed_page_number).where(Page.book_id == book.id))
        )
        book.is_partial = book.partial_by_hint or is_partial(numbers)
    delete_unused(session, user_id)
    return old


def discard(context: Context, proposal_id: int) -> None:
    """Leave the library as it is. The paid reading is kept."""
    with context.sessions() as session, session.begin():
        proposal = own(session, context.user_id, proposal_id)
        if proposal.state == "accepted":
            raise Stale("already accepted")
        proposal.state = "discarded"
    shutil.rmtree(_folder(proposal_id), ignore_errors=True)
