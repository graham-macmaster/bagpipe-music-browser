import pytest
from pydantic import ValidationError

from bagpipe.extraction.types import Box, TuneType


def test_tune_types_match_spec() -> None:
    assert [t.value for t in TuneType] == [
        "march",
        "retreat_march",
        "strathspey",
        "reel",
        "jig",
        "hornpipe",
        "slow_air",
        "piobaireachd",
        "waltz",
        "polka",
        "other",
    ]


def test_models_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        Box.model_validate({"x0": 0, "y0": 0, "x1": 1, "y1": 1, "z": 1})
