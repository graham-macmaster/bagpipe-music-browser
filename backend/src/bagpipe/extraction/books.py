"""Decide which book, if any, each page belongs to."""

from collections import defaultdict
from enum import StrEnum
from itertools import pairwise

from bagpipe.extraction.text import conflicting_titles, in_reading_order, normalized
from bagpipe.extraction.types import Attribution, Book, BookHint, PageResult

# A book whose first printed page number is above this is missing its beginning.
_LATEST_NORMAL_START = 5


class SourceHint(StrEnum):
    AUTO = "auto"
    BOOK = "book"
    PAGES = "pages"
    LOOSE = "loose"


def _key(title: str, volume: str | None) -> str:
    return f"{normalized(title)}|{normalized(volume or '')}"


def _hint_of(result: PageResult) -> BookHint | None:
    hint = result.analysis.book_hint if result.analysis else None
    return hint if hint and hint.title and normalized(hint.title) else None


def is_partial(printed_numbers: list[str | None]) -> bool:
    """Whether the printed page numbers show that pages of a book are missing."""
    numbers = {
        int(number)
        for printed in printed_numbers
        if (number := (printed or "").strip()).isascii() and number.isdigit()
    }
    if not numbers:
        return False
    return min(numbers) > _LATEST_NORMAL_START or max(numbers) - min(numbers) + 1 > len(numbers)


def _hinted_books(results: list[PageResult]) -> tuple[dict[int, str], dict[str, BookHint]]:
    """Map page seq to book key for pages that show which book they are from."""
    hints = {r.page.seq: hint for r in results if (hint := _hint_of(r))}
    volumes: defaultdict[str, set[str]] = defaultdict(set)
    for hint in hints.values():
        if hint.volume:
            volumes[normalized(hint.title or "")].add(hint.volume)

    keys: dict[int, str] = {}
    found: dict[str, BookHint] = {}
    for seq, hint in hints.items():
        title = hint.title or ""
        known = volumes[normalized(title)]
        # Running headers often omit the volume; use it if only one was seen.
        volume = hint.volume or (next(iter(known)) if len(known) == 1 else None)
        key = _key(title, volume)
        keys[seq] = key
        book = found.setdefault(key, BookHint(title=title, editor=hint.editor, volume=volume))
        book.editor = book.editor or hint.editor
    return keys, found


def _carries_over(before: PageResult, after: PageResult) -> bool:
    """True if the first tune on `after` carries on the last tune on `before`."""
    if not (before.analysis and before.analysis.tunes and after.analysis and after.analysis.tunes):
        return False
    if after.page.seq != before.page.seq + 1:
        return False
    last = in_reading_order(before.analysis.tunes)[-1]
    first = in_reading_order(after.analysis.tunes)[0]
    untitled = first.title is None and first.composer is None
    return (first.continues_from_previous or untitled) and not conflicting_titles(
        last.title, first.title
    )


def _follow_continuations(results: list[PageResult], keys: dict[int, str]) -> None:
    """A tune running across two pages shows they belong to the same book."""
    ordered = sorted(results, key=lambda r: r.page.seq)
    pairs = [
        (before.page.seq, after.page.seq)
        for before, after in pairwise(ordered)
        if _carries_over(before, after)
    ]
    for before_seq, after_seq in pairs:
        if before_seq in keys:
            keys.setdefault(after_seq, keys[before_seq])
    for before_seq, after_seq in reversed(pairs):
        if after_seq in keys:
            keys.setdefault(before_seq, keys[after_seq])


def attribute_books(
    results: list[PageResult],
    hint: SourceHint = SourceHint.AUTO,
    book_title: str | None = None,
) -> tuple[list[PageResult], list[Book]]:
    keys: dict[int, str] = {}
    found: dict[str, BookHint] = {}
    if book_title:
        key = _key(book_title, None)
        keys = {r.page.seq: key for r in results}
        found = {key: BookHint(title=book_title, editor=None, volume=None)}
    elif hint is not SourceHint.LOOSE:
        keys, found = _hinted_books(results)
        by_pdf: defaultdict[str, set[str]] = defaultdict(set)
        for r in results:
            if r.page.seq in keys and r.page.source_name.lower().endswith(".pdf"):
                by_pdf[r.page.source_name].add(keys[r.page.seq])
        for r in results:
            if r.page.seq in keys:
                continue
            candidates = by_pdf.get(r.page.source_name, set())
            if not candidates and hint is SourceHint.BOOK:
                candidates = set(found)
            if len(candidates) == 1:
                keys[r.page.seq] = next(iter(candidates))
        _follow_continuations(results, keys)

    unattributed = Attribution.LOOSE if hint is SourceHint.LOOSE else Attribution.UNKNOWN
    updated = [
        r.model_copy(
            update={
                "book_key": keys.get(r.page.seq),
                "attribution": Attribution.BOOK if r.page.seq in keys else unattributed,
            }
        )
        for r in results
    ]
    books = [
        Book(
            key=key,
            title=book.title or "",
            editor=book.editor,
            volume=book.volume,
            is_partial=hint is SourceHint.PAGES
            or is_partial(
                [
                    r.analysis.printed_page_number
                    for r in updated
                    if r.book_key == key and r.analysis
                ]
            ),
        )
        for key, book in found.items()
    ]
    return updated, books
