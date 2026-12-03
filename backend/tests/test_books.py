import pytest

from bagpipe.extraction.assemble import assemble_tunes
from bagpipe.extraction.books import SourceHint, attribute_books
from bagpipe.extraction.types import Attribution
from tests.builders import page, region


def test_same_pdf_pages_inherit_the_book() -> None:
    results, books = attribute_books([page(1, hint="Scots Guards"), page(2), page(3)])
    assert [b.title for b in books] == ["Scots Guards"]
    assert {(r.attribution, r.book_key) for r in results} == {(Attribution.BOOK, books[0].key)}


def test_bare_photo_is_unknown_not_guessed() -> None:
    results, _ = attribute_books([page(1, "IMG_1.jpg", hint="Scots Guards"), page(2, "IMG_2.jpg")])
    assert (results[1].attribution, results[1].book_key) == (Attribution.UNKNOWN, None)


def test_pdf_holding_two_books_does_not_guess_bare_pages() -> None:
    results, books = attribute_books([page(1, hint="One"), page(2), page(3, hint="Two")])
    assert len(books) == 2
    assert results[1].attribution is Attribution.UNKNOWN


def test_spelling_noise_and_missing_volume_do_not_split_a_book() -> None:
    _, books = attribute_books(
        [
            page(1, hint="Scots Guards", volume="1"),
            page(2, hint="SCOTS  GUARDS."),
        ]
    )
    assert [(b.title, b.volume) for b in books] == [("Scots Guards", "1")]


def test_different_volumes_stay_separate() -> None:
    _, books = attribute_books(
        [page(1, hint="Guards", volume="1"), page(2, hint="Guards", volume="2")]
    )
    assert len({b.key for b in books}) == 2


def test_loose_hint_ignores_book_evidence() -> None:
    results, books = attribute_books([page(1, hint="Guards"), page(2)], SourceHint.LOOSE)
    assert books == []
    assert {r.attribution for r in results} == {Attribution.LOOSE}


def test_given_title_applies_to_every_page() -> None:
    results, books = attribute_books(
        [page(1, "a.jpg"), page(2, "b.jpg", hint="Other")], book_title="My Book"
    )
    assert [b.title for b in books] == ["My Book"]
    assert {r.book_key for r in results} == {books[0].key}


def test_book_hint_shares_the_only_book_across_photos() -> None:
    results, _ = attribute_books(
        [page(1, "a.jpg", hint="Guards"), page(2, "b.jpg")], SourceHint.BOOK
    )
    assert results[1].attribution is Attribution.BOOK


def test_gap_in_page_numbers_marks_partial() -> None:
    def partial(*numbers: str, hint: SourceHint = SourceHint.AUTO) -> bool:
        pages = [page(i, hint="G", printed=n) for i, n in enumerate(numbers, 1)]
        return attribute_books(pages, hint)[1][0].is_partial

    assert partial("34", "36")
    assert partial("34", "35")
    assert not partial("1", "2", "3")
    assert not partial("iv", "1", "2")
    assert partial("1", "2", hint=SourceHint.PAGES)


@pytest.mark.parametrize("header_first", [True, False])
def test_continuation_carries_the_book_to_a_page_without_a_header(header_first: bool) -> None:
    results, _ = attribute_books(
        [
            page(
                1,
                "IMG_1.jpg",
                hint="Guards" if header_first else None,
                tunes=[region("Lament", on_next=True)],
            ),
            page(
                2,
                "IMG_2.jpg",
                hint=None if header_first else "Guards",
                tunes=[region(None, from_prev=True)],
            ),
        ]
    )
    assert {r.attribution for r in results} == {Attribution.BOOK}
    [tune] = assemble_tunes(results)
    assert (tune.title, tune.flags) == ("Lament", ["check_parts"])


def test_different_titles_do_not_carry_the_book() -> None:
    results, _ = attribute_books(
        [
            page(1, "a.jpg", hint="Guards", tunes=[region("A", on_next=True)]),
            page(2, "b.jpg", tunes=[region("B", from_prev=True)]),
        ]
    )
    assert results[1].attribution is Attribution.UNKNOWN


def test_bare_second_page_gets_the_book_without_a_cut_off_signal() -> None:
    results, _ = attribute_books(
        [
            page(1, "a.jpg", hint="Guards", tunes=[region("Lament")]),
            page(2, "b.jpg", tunes=[region(None, from_prev=True)]),
        ]
    )
    assert results[1].attribution is Attribution.BOOK
