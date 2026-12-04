import pytest

from bagpipe.extraction.cost import estimate, estimate_cost, usage_cost


def test_cost() -> None:
    assert usage_cost("claude-sonnet-5-5", 1_000_000, 1_000_000) == 12.0
    assert usage_cost("claude-opus-5-5", 1_000_000, 1_000_000) == 24.0
    assert estimate_cost(100) == pytest.approx(1.98)


def test_the_estimate_is_near_what_a_real_batch_cost() -> None:
    # 69 pages of one book, read as a batch on 2026-12-03, cost $0.581.
    assert estimate(69) == (pytest.approx(0.581, rel=0.25), True)
