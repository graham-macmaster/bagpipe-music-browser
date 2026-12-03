from bagpipe.extraction.assemble import assemble_tunes
from bagpipe.extraction.types import Attribution, Confidence
from tests.builders import page, region


def test_tune_spanning_two_pages_is_one_tune() -> None:
    tunes = assemble_tunes(
        [
            page(1, tunes=[region("Lament", on_next=True, confidence=Confidence.HIGH)]),
            page(
                2,
                tunes=[
                    region(None, from_prev=True, composer="MacKay", confidence=Confidence.MEDIUM)
                ],
            ),
        ]
    )
    assert [(t.title, [s.page_seq for s in t.segments]) for t in tunes] == [("Lament", [1, 2])]
    assert (tunes[0].composer, tunes[0].confidence, tunes[0].flags) == (
        "MacKay",
        Confidence.MEDIUM,
        [],
    )


def test_ids_follow_page_then_vertical_order() -> None:
    tunes = assemble_tunes([page(1, tunes=[region("Lower", y=0.6), region("Upper", y=0.1)])])
    assert [(t.id, t.title) for t in tunes] == [("t0001", "Upper"), ("t0002", "Lower")]


def test_orphan_continuation_is_flagged() -> None:
    [tune] = assemble_tunes([page(3, tunes=[region(None, from_prev=True)])])
    assert tune.title == "Untitled (page 3)"
    assert tune.flags == ["orphan_continuation", "untitled"]


def test_failed_page_between_breaks_the_chain() -> None:
    tunes = assemble_tunes(
        [
            page(1, tunes=[region("Lament", on_next=True)]),
            page(2, error="boom"),
            page(3, tunes=[region(None, from_prev=True)]),
        ]
    )
    assert len(tunes) == 2
    assert "incomplete" in tunes[0].flags


def test_conflicting_title_or_book_is_not_stitched() -> None:
    by_title = assemble_tunes(
        [
            page(1, tunes=[region("A", on_next=True)]),
            page(2, tunes=[region("B", from_prev=True)]),
        ]
    )
    by_book = assemble_tunes(
        [
            page(1, tunes=[region("A", on_next=True)], attribution=Attribution.BOOK, book_key="x"),
            page(2, tunes=[region(None, from_prev=True)]),
        ]
    )
    assert len(by_title) == len(by_book) == 2


def test_page_flags_reach_its_tunes() -> None:
    [tune] = assemble_tunes([page(1, tunes=[region()], flags=["needs_review"])])
    assert tune.flags == ["needs_review"]
