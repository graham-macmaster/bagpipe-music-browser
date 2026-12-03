from pathlib import Path

import pytest

from bagpipe.cli import main
from tests.library.outputs import T, make_output


def test_load_reports_what_it_did(
    fresh_database: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = make_output(tmp_path / "o", [T("A")])
    assert main(["load", str(out)]) == 0
    assert "1 added, 0 updated, 0 kept, 0 removed" in capsys.readouterr().out
    assert main(["load", str(out)]) == 0
    assert "0 added, 1 updated" in capsys.readouterr().out


def test_load_explains_a_missing_folder(
    fresh_database: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["load", str(tmp_path / "nothing")]) == 2
    assert "no index.json" in capsys.readouterr().err


def test_load_explains_an_unreachable_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BAGPIPE_DATABASE_URL", "postgresql+psycopg://a:b@127.0.0.1:1/c")
    assert main(["load", str(tmp_path)]) == 2
    error = capsys.readouterr().err
    assert "cannot reach the database" in error and error.count("\n") == 1


def test_serve_listens_only_on_this_machine(
    fresh_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: dict[str, object] = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **options: started.update(options))
    assert main(["serve", "--port", "8123"]) == 0
    assert started == {"host": "127.0.0.1", "port": 8123}


def test_lan_needs_a_passcode(
    fresh_database: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    started: dict[str, object] = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **options: started.update(options))
    assert main(["serve", "--lan"]) == 2
    assert "bagpipe passcode" in capsys.readouterr().err and not started
    monkeypatch.setattr("getpass.getpass", lambda prompt: "open sesame")
    assert main(["passcode"]) == 0
    assert main(["serve", "--lan", "--port", "8124"]) == 0
    assert started == {"host": "0.0.0.0", "port": 8124}
    assert ".local:8124" in capsys.readouterr().out
