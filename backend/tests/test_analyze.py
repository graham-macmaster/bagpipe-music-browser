import base64
import io
import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from PIL import Image

from bagpipe.extraction.analyze import AnalysisError, PageAnalyzer
from bagpipe.extraction.types import Box


def reply(
    box: tuple[float, float, float, float] = (100, 200, 900, 1000),
    confidence: str = "high",
    stop: str = "end_turn",
    text: str | None = None,
    model: str = "claude-sonnet-5-5",
) -> SimpleNamespace:
    region = {
        "box": dict(zip(("x0", "y0", "x1", "y1"), box, strict=True)),
        "title": "The Barren Rocks of Aden",
        "alt_titles": [],
        "composer": None,
        "arranger": None,
        "tune_type": "march",
        "time_signature": "2/4",
        "continues_from_previous": False,
        "continues_on_next": False,
        "confidence": confidence,
    }
    payload = {"kind": "music", "printed_page_number": "12", "book_hint": None, "tunes": [region]}
    return SimpleNamespace(
        model=model,
        stop_reason=stop,
        usage=SimpleNamespace(input_tokens=5000, output_tokens=1000),
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=json.dumps(payload) if text is None else text),
        ],
    )


class FakeClient:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        result = self.replies.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def analyzer(client: FakeClient) -> PageAnalyzer:
    return PageAnalyzer(client)  # type: ignore[arg-type]


def sent_size(call: dict[str, Any]) -> tuple[int, int]:
    data = call["messages"][0]["content"][0]["source"]["data"]
    with Image.open(io.BytesIO(base64.b64decode(data))) as image:
        return image.size


@pytest.fixture
def page_jpeg(tmp_path: Path) -> Path:
    path = tmp_path / "page.jpg"
    Image.new("RGB", (1000, 2000), "white").save(path)
    return path


def test_pixel_boxes_become_fractions(page_jpeg: Path) -> None:
    client = FakeClient([reply()])
    analysis, spent = analyzer(client).analyze(page_jpeg)
    assert analysis.tunes[0].box == Box(x0=0.1, y0=0.1, x1=0.9, y1=0.5)
    assert len(client.calls) == 1
    assert spent == pytest.approx(0.02)


def test_request_shape(page_jpeg: Path) -> None:
    client = FakeClient([reply()])
    analyzer(client).analyze(page_jpeg)
    call = client.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["fallbacks"] == "default"
    assert call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "tool_choice" not in call
    # Part counts proved unreliable, so they are not asked for.
    assert "parts" not in json.dumps(call["output_config"]["format"]["schema"])
    assert "parts:" not in call["messages"][0]["content"][1]["text"]
    assert "1000 x 2000" in call["messages"][0]["content"][1]["text"]


@pytest.mark.parametrize("size", [(2000, 4000), (3000, 3300)])
def test_large_image_is_downscaled(tmp_path: Path, size: tuple[int, int]) -> None:
    Image.new("RGB", size, "white").save(tmp_path / "big.jpg")
    probe = FakeClient([reply()])
    analyzer(probe).analyze(tmp_path / "big.jpg")
    width, height = sent_size(probe.calls[0])
    assert max(width, height) <= 2576
    # Beyond this the API resizes again and pixel coordinates stop matching.
    assert math.ceil(width / 28) * math.ceil(height / 28) <= 4784
    half = FakeClient([reply(box=(0, 0, width / 2, height / 2))])
    box = analyzer(half).analyze(tmp_path / "big.jpg")[0].tunes[0].box
    assert (box.x1, box.y1) == pytest.approx((0.5, 0.5))


def test_low_confidence_escalates(page_jpeg: Path) -> None:
    client = FakeClient([reply(confidence="low"), reply(model="claude-opus-5-5")])
    analysis, spent = analyzer(client).analyze(page_jpeg)
    assert client.calls[1]["model"] == "claude-opus-5-5"
    assert analysis.flags == []
    assert spent == pytest.approx(0.02 + 0.04)


def test_still_low_after_escalation_is_flagged(page_jpeg: Path) -> None:
    client = FakeClient([reply(confidence="low"), reply(confidence="low")])
    assert "needs_review" in analyzer(client).analyze(page_jpeg)[0].flags


def test_bad_boxes_are_clamped_or_dropped(page_jpeg: Path) -> None:
    client = FakeClient([reply(box=(-50, 0, 5000, 1000))])
    assert analyzer(client).analyze(page_jpeg)[0].tunes[0].box.x1 == 1.0
    inverted = reply(box=(900, 900, 100, 100))
    analysis, _ = analyzer(FakeClient([inverted, inverted])).analyze(page_jpeg)
    assert analysis.tunes == []
    assert "invalid_box" in analysis.flags


@pytest.mark.parametrize(
    "bad", [reply(stop="refusal", text=""), reply(stop="max_tokens"), reply(text="{not json")]
)
def test_unusable_reply_twice_raises_with_cost(page_jpeg: Path, bad: SimpleNamespace) -> None:
    with pytest.raises(AnalysisError) as error:
        analyzer(FakeClient([bad, bad])).analyze(page_jpeg)
    assert error.value.cost_usd > 0


def api_error(cls: type[anthropic.APIStatusError], status: int) -> anthropic.APIStatusError:
    response = httpx2.Response(status, request=httpx2.Request("POST", "http://test"))
    return cls("boom", response=response, body=None)


def test_failed_escalation_keeps_the_usable_first_pass(page_jpeg: Path) -> None:
    client = FakeClient([reply(confidence="low"), api_error(anthropic.InternalServerError, 500)])
    analysis, spent = analyzer(client).analyze(page_jpeg)
    assert len(analysis.tunes) == 1
    assert "needs_review" in analysis.flags
    assert spent == pytest.approx(0.02)


def test_page_level_api_error_becomes_analysis_error(page_jpeg: Path) -> None:
    client = FakeClient([api_error(anthropic.InternalServerError, 500)])
    with pytest.raises(AnalysisError):
        analyzer(client).analyze(page_jpeg)


def test_bad_credentials_are_not_treated_as_a_bad_page(page_jpeg: Path) -> None:
    client = FakeClient([api_error(anthropic.AuthenticationError, 401)])
    with pytest.raises(anthropic.AuthenticationError):
        analyzer(client).analyze(page_jpeg)


def test_schema_asks_for_alternate_titles(page_jpeg: Path) -> None:
    client = FakeClient([reply()])
    analyzer(client).analyze(page_jpeg)
    call = client.calls[0]
    schema = call["output_config"]["format"]["schema"]
    assert "alt_titles" in schema["$defs"]["_WireRegion"]["required"]
    assert "alt_titles:" in call["messages"][0]["content"][1]["text"]
