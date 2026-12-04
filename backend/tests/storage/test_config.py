import json
from pathlib import Path

import pytest

from bagpipe.storage.config import ConfigError, GoogleClient, config_dir, google_client


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("BAGPIPE_CONFIG_DIR", str(tmp_path))
    return tmp_path


def test_default_folder_is_under_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BAGPIPE_CONFIG_DIR", raising=False)
    assert config_dir() == Path.home() / ".config" / "bagpipe"


def test_no_config_file_means_not_configured(folder: Path) -> None:
    assert google_client() is None


def test_reads_the_client(folder: Path) -> None:
    (folder / "google.json").write_text(json.dumps({"client_id": "id", "client_secret": "s"}))
    assert google_client() == GoogleClient("id", "s", None, None)


@pytest.mark.parametrize(
    "content", ['{"client_id": "id"}', '{"client_id": "id", "client_secret": ""}']
)
def test_incomplete_config_names_the_missing_key(folder: Path, content: str) -> None:
    (folder / "google.json").write_text(content)
    with pytest.raises(ConfigError, match="client_secret"):
        google_client()


@pytest.mark.parametrize("content", ["not json", "[1]"])
def test_unreadable_config_is_reported(folder: Path, content: str) -> None:
    (folder / "google.json").write_text(content)
    with pytest.raises(ConfigError, match=r"google\.json"):
        google_client()
