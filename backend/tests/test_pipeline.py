from pathlib import Path

import pytest
from PIL import Image

from bagpipe.extraction.analyze import AnalysisError
from bagpipe.extraction.pipeline import BudgetExceeded, run_pipeline
from bagpipe.extraction.types import PageAnalysis, PageKind
from tests.builders import region


class FakeAnalyzer:
    def __init__(self, fail_calls: tuple[int, ...] = (), fingerprint: str = "m1") -> None:
        self.calls = 0
        self.fail_calls = fail_calls
        self.fingerprint = fingerprint

    def analyze(self, image_path: Path) -> tuple[PageAnalysis, float]:
        self.calls += 1
        assert image_path.is_file()
        if self.calls in self.fail_calls:
            raise AnalysisError("unreadable", 0.02)
        analysis = PageAnalysis(
            kind=PageKind.MUSIC,
            printed_page_number=None,
            book_hint=None,
            tunes=[region("Reel")],
        )
        return analysis, 0.05


def test_rerun_uses_cache(two_page_pdf: Path, tmp_path: Path) -> None:
    first = run_pipeline([two_page_pdf], tmp_path / "w", FakeAnalyzer())
    again = FakeAnalyzer()
    second = run_pipeline([two_page_pdf], tmp_path / "w", again)
    assert again.calls == 0
    assert second.tunes == first.tunes
    assert second.cost_usd == pytest.approx(0.10)


def test_changing_the_model_ignores_old_results(two_page_pdf: Path, tmp_path: Path) -> None:
    run_pipeline([two_page_pdf], tmp_path / "w", FakeAnalyzer())
    other = FakeAnalyzer(fingerprint="m2")
    run_pipeline([two_page_pdf], tmp_path / "w", other)
    assert other.calls == 2


def test_one_bad_page_does_not_stop_the_rest(two_page_pdf: Path, tmp_path: Path) -> None:
    index = run_pipeline([two_page_pdf], tmp_path / "w", FakeAnalyzer(fail_calls=(1,)))
    assert [p.error for p in index.pages] == ["unreadable", None]
    assert len(index.tunes) == 1
    assert index.cost_usd == pytest.approx(0.07)
    retry = FakeAnalyzer()
    run_pipeline([two_page_pdf], tmp_path / "w", retry)
    assert retry.calls == 1


def test_budget_stops_and_rerun_resumes(two_page_pdf: Path, tmp_path: Path) -> None:
    first = FakeAnalyzer()
    with pytest.raises(BudgetExceeded):
        run_pipeline([two_page_pdf], tmp_path / "w", first, budget_usd=0.07)
    assert first.calls == 1
    second = FakeAnalyzer()
    run_pipeline([two_page_pdf], tmp_path / "w", second, budget_usd=1.0)
    assert second.calls == 1


def test_truncated_cache_file_is_analyzed_again(tmp_path: Path) -> None:
    Image.new("RGB", (100, 100), "white").save(tmp_path / "a.png")
    run_pipeline([tmp_path / "a.png"], tmp_path / "w", FakeAnalyzer())
    [cached] = (tmp_path / "w" / "cache").glob("*.json")
    cached.write_text('{"analysis":')
    again = FakeAnalyzer()
    run_pipeline([tmp_path / "a.png"], tmp_path / "w", again)
    assert again.calls == 1


def test_identical_pages_are_paid_for_once(tmp_path: Path) -> None:
    for name in ("a.png", "b.png"):
        Image.new("RGB", (100, 100), "white").save(tmp_path / name)
    analyzer = FakeAnalyzer()
    index = run_pipeline([tmp_path / "a.png", tmp_path / "b.png"], tmp_path / "w", analyzer)
    assert analyzer.calls == 1
    assert index.cost_usd == pytest.approx(0.05)


def test_page_images_are_named_by_content(tmp_path: Path) -> None:
    """A later run into the same folder must not overwrite another page's image."""
    for name, colour in (("a.png", "white"), ("b.png", "gray")):
        Image.new("RGB", (100, 100), colour).save(tmp_path / name)
    first = run_pipeline([tmp_path / "a.png"], tmp_path / "w", FakeAnalyzer())
    image = first.pages[0].page.image_path
    before = image.read_bytes()
    run_pipeline([tmp_path / "b.png", tmp_path / "a.png"], tmp_path / "w", FakeAnalyzer())
    assert image.read_bytes() == before
