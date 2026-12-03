from typing import Any

import pytest

from bagpipe.extraction.assemble import assemble_tunes
from bagpipe.extraction.types import Attribution, Confidence, TuneRegion, TuneType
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
        ["check_parts"],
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


def test_continuation_joins_even_if_the_earlier_page_did_not_look_cut_off() -> None:
    # A page that ends on a finished line gives no sign that the tune goes on.
    [tune] = assemble_tunes(
        [page(1, tunes=[region("Highland Wedding")]), page(2, tunes=[region(None, from_prev=True)])]
    )
    assert [s.page_seq for s in tune.segments] == [1, 2]
    assert tune.flags == ["check_parts"]


@pytest.mark.parametrize(
    "later", ["Mrs McPherson - continued", "Mrs McPherson (continued)", "MRS McPHERSON (cont'd)"]
)
def test_continued_suffix_is_the_same_title(later: str) -> None:
    [tune] = assemble_tunes(
        [
            page(1, tunes=[region("Mrs McPherson")]),
            page(2, tunes=[region(later, from_prev=True)]),
        ]
    )
    assert tune.title == "Mrs McPherson"


def test_only_the_last_tune_on_a_page_can_be_continued() -> None:
    tunes = assemble_tunes(
        [
            page(1, tunes=[region("Upper", y=0.1), region("Lower", y=0.6)]),
            page(2, tunes=[region("Upper", from_prev=True)]),
        ]
    )
    assert [len(t.segments) for t in tunes] == [1, 1, 1]


def piob(title: str | None, **kwargs: Any) -> TuneRegion:
    return region(title, **kwargs).model_copy(update={"tune_type": TuneType.PIOBAIREACHD})


@pytest.mark.parametrize(
    "heading", ["Taorludh and Crunluath", "Crunluath a Mach", "Variation 2", "Siubhal"]
)
def test_a_movement_heading_is_not_a_new_piobaireachd(heading: str) -> None:
    [tune] = assemble_tunes(
        [page(1, tunes=[piob("MacCrimmon's Lament")]), page(2, tunes=[piob(heading)])]
    )
    assert [s.page_seq for s in tune.segments] == [1, 2]


@pytest.mark.parametrize(
    "first,second",
    [
        (region("A March"), region("Doubling")),  # not after a piobaireachd
        (piob("Lament"), piob("The Ground of Glenfinnan")),  # a real title
        (piob("Lament"), piob("Variation 2", composer="Someone")),
    ],
)
def test_other_titles_still_start_a_new_tune(first: TuneRegion, second: TuneRegion) -> None:
    assert len(assemble_tunes([page(1, tunes=[first]), page(2, tunes=[second])])) == 2


def test_untitled_music_at_the_top_of_the_next_page_continues_the_tune() -> None:
    [tune] = assemble_tunes(
        [page(1, tunes=[region("Highland Wedding")]), page(2, tunes=[region(None)])]
    )
    assert [s.page_seq for s in tune.segments] == [1, 2]
    assert tune.flags == ["assumed_continuation", "check_parts"]


def test_untitled_music_of_another_type_is_not_joined() -> None:
    march = region("A March").model_copy(update={"tune_type": TuneType.MARCH})
    reel = region(None).model_copy(update={"tune_type": TuneType.REEL})
    assert len(assemble_tunes([page(1, tunes=[march]), page(2, tunes=[reel])])) == 2


def test_untitled_music_with_a_composer_is_its_own_tune() -> None:
    pages = [page(1, tunes=[region("A")]), page(2, tunes=[region(None, composer="B")])]
    assert len(assemble_tunes(pages)) == 2


def counted(title: str | None, parts: int | None, tune_type: TuneType = TuneType.MARCH) -> Any:
    return region(title).model_copy(update={"parts": parts, "tune_type": tune_type})


def test_parts_add_up_across_pages() -> None:
    [tune] = assemble_tunes(
        [page(1, tunes=[counted("Highland Wedding", 3)]), page(2, tunes=[counted(None, 3)])]
    )
    assert tune.parts == 6
    assert "check_parts" not in tune.flags


def test_a_page_with_no_part_count_leaves_the_total_unknown() -> None:
    [tune] = assemble_tunes(
        [page(1, tunes=[counted("A", 3)]), page(2, tunes=[counted(None, None)])]
    )
    assert tune.parts is None
    assert "check_parts" in tune.flags


def test_multi_page_piobaireachd_parts_are_not_guessed() -> None:
    # A movement can straddle pages, so per-page counts cannot simply be added.
    piobaireachd = TuneType.PIOBAIREACHD
    [tune] = assemble_tunes(
        [
            page(1, tunes=[counted("Lament", 2, piobaireachd)]),
            page(2, tunes=[counted(None, 3, piobaireachd)]),
        ]
    )
    assert tune.parts is None
    assert "check_parts" in tune.flags


def test_a_guessed_type_does_not_split_a_tune_with_the_same_time_signature() -> None:
    def tune(title: str | None, tune_type: TuneType) -> Any:
        return region(title).model_copy(update={"tune_type": tune_type, "time_signature": "2/4"})

    [joined] = assemble_tunes(
        [
            page(1, tunes=[tune("Highland Wedding", TuneType.MARCH)]),
            page(2, tunes=[tune(None, TuneType.REEL)]),
        ]
    )
    assert joined.tune_type is TuneType.MARCH
