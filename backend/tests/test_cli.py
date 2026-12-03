from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from bagpipe import cli
from bagpipe.extraction.types import PageAnalysis, PageKind
from tests.builders import region


class FakeAnalyzer:
    fingerprint = "fake"

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def analyze(self, image_path: Path) -> tuple[PageAnalysis, float]:
        if self.error:
            raise self.error
        analysis = PageAnalysis(
            kind=PageKind.MUSIC, printed_page_number=None, book_hint=None, tunes=[region()]
        )
        return analysis, 0.05


def use(monkeypatch: pytest.MonkeyPatch, analyzer: Any) -> None:
    monkeypatch.setattr(cli, "make_analyzer", lambda: analyzer)


def test_declining_makes_no_api_calls(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    two_page_pdf: Path,
    tmp_path: Path,
) -> None:
    def forbidden() -> None:
        raise AssertionError("client created")

    monkeypatch.setattr(cli, "make_analyzer", forbidden)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert cli.main(["extract", str(two_page_pdf), "--out", str(tmp_path / "o")]) == 1
    assert "2 pages, estimated cost $0.12" in capsys.readouterr().out
    assert not (tmp_path / "o").exists()


def test_successful_run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    two_page_pdf: Path,
    tmp_path: Path,
) -> None:
    use(monkeypatch, FakeAnalyzer())
    assert cli.main(["extract", str(two_page_pdf), "--out", str(tmp_path / "o"), "--yes"]) == 0
    assert (tmp_path / "o" / "index.json").is_file()
    assert "2 tunes, 0 pages failed, cost $0.10" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args,error,message",
    [
        (["--budget", "0.01"], None, "budget"),
        (
            [],
            TypeError("Could not resolve authentication method. Expected one of api_key"),
            "ant auth login",
        ),
    ],
)
def test_known_problems_are_one_line_and_exit_2(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    two_page_pdf: Path,
    tmp_path: Path,
    args: list[str],
    error: Exception | None,
    message: str,
) -> None:
    use(monkeypatch, FakeAnalyzer(error))
    argv = ["extract", str(two_page_pdf), "--out", str(tmp_path / "o"), "--yes", *args]
    assert cli.main(argv) == 2
    stderr = capsys.readouterr().err
    assert message in stderr
    assert stderr.count("\n") == 1


def test_missing_source_exits_2(tmp_path: Path) -> None:
    assert cli.main(["extract", str(tmp_path / "no.pdf"), "--out", str(tmp_path / "o")]) == 2


def test_failed_pages_exit_3(
    monkeypatch: pytest.MonkeyPatch, two_page_pdf: Path, tmp_path: Path
) -> None:
    from bagpipe.extraction.analyze import AnalysisError

    use(monkeypatch, FakeAnalyzer(AnalysisError("nope")))
    assert cli.main(["extract", str(two_page_pdf), "--out", str(tmp_path / "o"), "--yes"]) == 3


def test_single_page_and_tune_are_singular(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    Image.new("RGB", (100, 100), "white").save(tmp_path / "a.png")
    use(monkeypatch, FakeAnalyzer())
    argv = ["extract", str(tmp_path / "a.png"), "--out", str(tmp_path / "o"), "--yes"]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    assert "1 page, estimated" in out
    assert "1 tune, 0 pages failed" in out
