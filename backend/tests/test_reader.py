from collections.abc import Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from PIL import Image

from bagpipe.extraction import normalize
from bagpipe.extraction.analyze import AnalysisError, Attempt, PageAnalyzer, combine
from bagpipe.extraction.cost import estimate, estimate_cost
from bagpipe.extraction.pipeline import build_index, prepare, run_pipeline
from bagpipe.extraction.reader import ClaudeReader, Unavailable, reading_version
from bagpipe.extraction.types import PageAnalysis, PageKind
from tests.builders import region
from tests.test_analyze import FakeClient, reply
from tests.test_pipeline import FakeAnalyzer


@pytest.fixture
def image(tmp_path: Path) -> Path:
    path = tmp_path / "page.jpg"
    Image.new("RGB", (1000, 2000), "white").save(path)
    return path


def analysis(title: str = "Reel") -> PageAnalysis:
    return PageAnalysis(
        kind=PageKind.MUSIC, printed_page_number=None, book_hint=None, tunes=[region(title)]
    )


class Batches:
    def __init__(self, found: Iterable[Any] = (), status: str = "ended") -> None:
        self.found, self.status = list(found), status
        self.sent: list[Any] = []
        self.cancelled: list[str] = []

    def create(self, requests: list[Any]) -> Any:
        self.sent = requests
        return SimpleNamespace(id="batch_1")

    def retrieve(self, batch_id: str) -> Any:
        return SimpleNamespace(processing_status=self.status)

    def results(self, batch_id: str) -> Any:
        return iter(self.found)

    def cancel(self, batch_id: str) -> None:
        self.cancelled.append(batch_id)


def batch_client(batches: Batches) -> Any:
    return SimpleNamespace(messages=SimpleNamespace(batches=batches))


def succeeded(custom_id: str, **kwargs: Any) -> Any:
    return SimpleNamespace(
        custom_id=custom_id,
        result=SimpleNamespace(type="succeeded", message=reply(**kwargs)),
    )


def test_batch_params_omit_beta_fields(image: Path) -> None:
    batches = Batches()
    reader = ClaudeReader(batch_client(batches))
    assert reader.submit([("p1-1", image, "claude-sonnet-5-5")]) == "batch_1"
    (request,) = batches.sent
    assert request["custom_id"] == "p1-1"
    params = request["params"]
    assert not {"betas", "fallbacks", "stream"} & set(params)
    assert params["model"] == "claude-sonnet-5-5"
    assert params["output_config"]["format"]["type"] == "json_schema"


def test_batch_cost_is_half(image: Path) -> None:
    reader = ClaudeReader(batch_client(Batches([succeeded("p1-1")])))
    found = reader.results("batch_1", {"p1-1": image})["p1-1"]
    assert found.analysis is not None
    assert found.cost_usd == pytest.approx(0.01)


@pytest.mark.parametrize("kind", ["errored", "canceled", "expired"])
def test_expired_result_is_a_free_failed_attempt(image: Path, kind: str) -> None:
    result = SimpleNamespace(custom_id="p1-1", result=SimpleNamespace(type=kind))
    reader = ClaudeReader(batch_client(Batches([result])))
    found = reader.results("batch_1", {"p1-1": image})["p1-1"]
    assert (found.analysis, found.cost_usd) == (None, 0.0)
    assert found.problem and kind in found.problem


def test_ended_and_cancel() -> None:
    batches = Batches(status="in_progress")
    reader = ClaudeReader(batch_client(batches))
    assert reader.ended("batch_1") is False
    batches.status = "ended"
    assert reader.ended("batch_1") is True
    reader.cancel("batch_1")
    assert batches.cancelled == ["batch_1"]


def test_combine_prefers_second_and_flags_doubt() -> None:
    doubtful = analysis().model_copy(update={"flags": ["invalid_box"]})
    first = Attempt(analysis("First"), 0.01)
    second = Attempt(doubtful, 0.03)
    found, spent = combine(first, second)
    assert found.flags == ["invalid_box", "needs_review"]
    assert spent == pytest.approx(0.04)
    assert combine(first, None) == (first.analysis, 0.01)
    with pytest.raises(AnalysisError) as failure:
        combine(Attempt(None, 0.01, "a"), Attempt(None, 0.02, "b"))
    assert str(failure.value) == "b"
    assert failure.value.cost_usd == pytest.approx(0.03)


def connection_error() -> anthropic.APIConnectionError:
    return anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.test"))


def test_offline_is_unavailable_not_a_bad_page(image: Path) -> None:
    client: Any = FakeClient([connection_error()])
    with pytest.raises(Unavailable):
        ClaudeReader(client).read(image)


def test_a_paid_first_reading_survives_a_lost_second(image: Path) -> None:
    client: Any = FakeClient([reply(confidence="low"), connection_error()])
    found, spent = ClaudeReader(client).read(image)
    assert found.tunes and spent == pytest.approx(0.02)


def test_the_command_line_still_records_an_api_error(image: Path) -> None:
    client: Any = FakeClient([connection_error()])
    with pytest.raises(AnalysisError):
        PageAnalyzer(client).analyze(image)


def test_missing_credentials_are_unavailable() -> None:
    def retrieve(model: str) -> None:
        raise TypeError("Could not resolve authentication method. Expected ...")

    client: Any = SimpleNamespace(models=SimpleNamespace(retrieve=retrieve))
    with pytest.raises(Unavailable, match="credentials"):
        ClaudeReader(client).check()


def test_version_changes_with_preparation_and_instructions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = reading_version("a")
    assert len(first) == 12
    assert reading_version("b") != first
    monkeypatch.setattr(normalize, "PREPARATION", "2")
    assert reading_version("a") != first


def test_build_index_matches_run_pipeline(two_page_pdf: Path, tmp_path: Path) -> None:
    expected = run_pipeline([two_page_pdf], tmp_path / "a", FakeAnalyzer())
    pages = prepare([two_page_pdf], tmp_path / "a")
    analyses: dict[int, PageAnalysis | str] = {
        r.page.seq: r.analysis for r in expected.pages if r.analysis
    }
    built = build_index(pages, analyses, cost_usd=expected.cost_usd)
    assert built == expected
    failed = build_index(pages, {1: "unreadable", 2: analyses[2]}, cost_usd=0)
    assert [r.error for r in failed.pages] == ["unreadable", None]


def test_estimate_halves_above_twenty() -> None:
    assert estimate(20) == (pytest.approx(estimate_cost(20)), False)
    assert estimate(21) == (pytest.approx(estimate_cost(21) / 2), True)
