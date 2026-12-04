import stat
from pathlib import Path

import pytest

from bagpipe.storage.vault import VaultError, seal, unseal


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("BAGPIPE_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path / "config"


def test_seal_round_trips_and_hides_the_text(folder: Path) -> None:
    sealed = seal("refresh-token")
    assert b"refresh-token" not in sealed
    assert unseal(sealed) == "refresh-token"


def test_key_file_is_private(folder: Path) -> None:
    seal("x")
    assert stat.S_IMODE((folder / "key").stat().st_mode) == 0o600


def test_other_key_cannot_unseal(folder: Path) -> None:
    sealed = seal("x")
    (folder / "key").unlink()
    with pytest.raises(VaultError):
        unseal(sealed)


def test_damaged_key_is_reported(folder: Path) -> None:
    folder.mkdir()
    (folder / "key").write_text("nonsense")
    with pytest.raises(VaultError):
        seal("x")
