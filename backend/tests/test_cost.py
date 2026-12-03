import pytest

from bagpipe.extraction.cost import estimate_cost, usage_cost


def test_cost() -> None:
    assert usage_cost("claude-sonnet-5-5", 1_000_000, 1_000_000) == 12.0
    assert usage_cost("claude-opus-5-5", 1_000_000, 1_000_000) == 24.0
    assert estimate_cost(100) == pytest.approx(6.16)
