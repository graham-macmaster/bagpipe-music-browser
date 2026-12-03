import pytest

from bagpipe.library.matching import (
    composers_compatible,
    search_text,
    title_key,
    types_compatible,
)


@pytest.mark.parametrize(
    "a,b",
    [
        ("M\u00e0iri's Wedding", "MAIRIS WEDDING"),
        ("M\u00e0iri\u2019s Wedding", "Mairi's Wedding"),
        ("The Foxhunter", "FOXHUNTER"),
    ],
)
def test_same_tune_same_key(a: str, b: str) -> None:
    assert title_key(a) == title_key(b)


def test_a_title_that_is_only_the_is_kept() -> None:
    assert title_key("The") == "the"


@pytest.mark.parametrize(
    "a,b,same",
    [
        ("G.S. McLennan", "Pipe Major George S. McLennan", True),
        ("P/M G. S. McLennan", "McLennan", True),
        ("Traditional", "Ann Gray", True),
        (None, "Ann Gray", True),
        ("Trad.", "Ann Gray", True),
        ("M. MacFarlane", "MacFarlane", True),
        ("N. MacLean", "M. MacLean", False),
        ("Ann Gray", "Michael Grey", False),
        ("Pipe-Major G.S. McLennan", "G.S. McLennan", True),
        ("P.M. G.S. McLennan", "G.S. McLennan", True),
        ("Pipe Major G. S. McLennan, M.B.E.", "G.S. McLennan", True),
        ("G.S. McLennan (1883-1929)", "G.S. McLennan", True),
        ("Sgt. G. McLennan", "G.S. McLennan", True),
        ("Lt. Col. G. McLennan, BEM", "G.S. McLennan", True),
        ("arr. G.S. McLennan", "G.S. McLennan", True),
    ],
)
def test_composers(a: str | None, b: str | None, same: bool) -> None:
    assert composers_compatible(a, b) is same
    assert composers_compatible(b, a) is same


def test_types() -> None:
    assert types_compatible(None, "reel")
    assert types_compatible("reel", "reel")
    assert not types_compatible("march", "reel")


def test_search_text_holds_every_title() -> None:
    assert search_text("The Cumha", ["Lament for Roderick"]) == "cumha lament for roderick"
