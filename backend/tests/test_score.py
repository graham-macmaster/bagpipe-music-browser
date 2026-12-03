from typing import Any

import pytest

from bagpipe.extraction.types import (
    Attribution,
    Box,
    Confidence,
    Segment,
    Tune,
    TuneType,
)
from eval.score import score


def expected(title: str, **overrides: Any) -> dict[str, Any]:
    return {
        "title": title,
        "tune_type": "march",
        "time_signature": "2/4",
        "parts": 4,
        "pages": [1],
        **overrides,
    }


def actual(title: str, time_signature: str = "2/4", pages: tuple[int, ...] = (1,)) -> Tune:
    return Tune(
        id="t",
        segments=[Segment(page_seq=p, box=Box(x0=0, y0=0, x1=1, y1=1)) for p in pages],
        title=title,
        composer=None,
        arranger=None,
        tune_type=TuneType.MARCH,
        time_signature=time_signature,
        parts=None,
        confidence=Confidence.HIGH,
        attribution=Attribution.LOOSE,
        book_key=None,
        printed_page_number=None,
        flags=[],
    )


def test_perfect_match_scores_one() -> None:
    result = score([expected("Màiri's Wedding")], [actual("MAIRI'S WEDDING")])
    assert result["recall"] == result["precision"] == 1.0
    assert result["tune_type"] == result["time_signature"] == result["pages"] == 1.0
    assert result["title"] == 0.0  # matched, but the accent was lost


def test_missed_and_invented_tunes() -> None:
    result = score(
        [expected("The Brown Haired Maiden"), expected("Highland Cathedral")],
        [actual("The Brown Haired Maiden"), actual("Zzz Invented")],
    )
    assert (result["recall"], result["precision"]) == (0.5, 0.5)


def test_field_disagreements_are_counted() -> None:
    result = score(
        [expected("A Tune"), expected("Another One")],
        [actual("A Tune", time_signature="6/8"), actual("Another One", pages=(1, 2))],
    )
    assert (result["time_signature"], result["pages"]) == (0.5, 0.5)


def test_repeated_titles_match_one_to_one_by_page() -> None:
    result = score(
        [expected("Reel", pages=[1]), expected("Reel", pages=[2])],
        [actual("Reel", pages=(2,)), actual("Reel", pages=(1,))],
    )
    assert result["recall"] == result["pages"] == 1.0


@pytest.mark.parametrize("found,recall", [([expected("A")], 0.0), ([], 1.0)])
def test_empty_actual_does_not_divide_by_zero(found: list[dict[str, Any]], recall: float) -> None:
    assert score(found, [])["recall"] == recall


def test_a_field_left_out_of_the_label_is_not_scored() -> None:
    label = expected("A Tune")
    del label["time_signature"]
    result = score(
        [label, expected("Another One")], [actual("A Tune", "9/8"), actual("Another One")]
    )
    assert result["time_signature"] == 1.0
    assert "parts" not in result
