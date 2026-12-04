import threading
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session

from bagpipe.library.models import StorageConnection
from bagpipe.storage.base import Missing
from bagpipe.storage.check import check_reading, serve_picker
from bagpipe.storage.config import ConfigError, GoogleClient
from bagpipe.storage.connection import NotConnected, connected_storage
from bagpipe.storage.fake import FakeStorage
from bagpipe.storage.google import GoogleDrive
from bagpipe.storage.vault import seal

CLIENT = GoogleClient("id", "secret", "key<>", "123")


def run(fake: FakeStorage, meanwhile: object = None) -> tuple[bool, list[str]]:
    said: list[str] = []

    def wait() -> None:
        if meanwhile:
            meanwhile()  # type: ignore[operator]

    return check_reading(fake, wait=wait, say=said.append), said


def names(fake: FakeStorage) -> list[str]:
    return [info.name for info in fake.find("bagpipe-check.txt", None)]


def test_passes_after_the_user_renames_the_file(tmp_path: Path) -> None:
    fake = FakeStorage(tmp_path)

    def rename() -> None:
        [info] = fake.find("bagpipe-check.txt", None)
        fake._write(info.file_id, {**fake._meta(info.file_id), "name": "other"})

    passed, said = run(fake, rename)
    assert passed
    assert any(line.startswith("PASS") for line in said)
    assert any("other" in line for line in said)
    assert list(tmp_path.iterdir()) == []


def test_warns_when_nothing_was_renamed(tmp_path: Path) -> None:
    passed, said = run(FakeStorage(tmp_path))
    assert not passed
    assert any("not renamed" in line for line in said)


def test_fails_when_the_file_cannot_be_read(tmp_path: Path) -> None:
    fake = FakeStorage(tmp_path)

    def break_it() -> None:
        fake.fail_with = Missing("gone")

    passed, said = run(fake, break_it)
    assert not passed
    assert any(line.startswith("FAIL") for line in said)


def test_removes_its_file_even_if_interrupted(tmp_path: Path) -> None:
    fake = FakeStorage(tmp_path)

    def interrupt() -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(fake, interrupt)
    assert names(fake) == []


def test_picker_page_is_private_and_reads_the_picked_file(tmp_path: Path) -> None:
    fake = FakeStorage(tmp_path / "drive")
    (tmp_path / "a").write_bytes(b"music")
    picked = fake.upload(tmp_path / "a", "mine.pdf", None).file_id
    address: list[str] = []
    ready = threading.Event()
    said: list[str] = []
    result: list[bool] = []

    def opened(url: str) -> None:
        address.append(url)
        ready.set()

    thread = threading.Thread(
        target=lambda: result.append(
            serve_picker(CLIENT, "access-token", fake, port=0, say=said.append, opened=opened)
        )
    )
    thread.start()
    assert ready.wait(5)
    url = httpx.URL(address[0])
    assert url.host == "localhost"
    base = f"http://127.0.0.1:{url.port}"
    host = {"Host": f"localhost:{url.port}"}
    assert httpx.get(f"{base}/", headers=host).status_code == 404
    assert httpx.get(f"{base}{url.path}", headers={"Host": "evil.example"}).status_code == 404
    page = httpx.get(f"{base}{url.path}", headers=host)
    assert "access-token" in page.text
    assert "secret" not in page.text
    assert "key<>" not in page.text  # escaped for the script
    assert httpx.post(f"{base}/", headers=host, content=picked).status_code == 404
    assert httpx.post(f"{base}{url.path}", headers=host, content=picked).status_code == 204
    thread.join(5)
    assert result == [True]
    assert any("mine.pdf" in line for line in said)


def test_picker_needs_the_api_key(tmp_path: Path) -> None:
    client = GoogleClient("id", "secret", None, None)
    with pytest.raises(ConfigError, match="api_key"):
        serve_picker(client, "t", FakeStorage(tmp_path), port=0, say=print, opened=print)


def test_connected_storage(session: Session, user_id: int, private_config: None) -> None:
    with pytest.raises(NotConnected, match="set up"):
        connected_storage(session, user_id)


def test_connected_storage_uses_the_stored_sign_in(session: Session, user_id: int) -> None:
    from bagpipe.storage.config import config_dir

    (config_dir() / "google.json").write_text('{"client_id": "i", "client_secret": "s"}')
    with pytest.raises(NotConnected, match="connect"):
        connected_storage(session, user_id)
    session.add(StorageConnection(user_id=user_id, provider="google", refresh_token=seal("r")))
    session.flush()
    assert isinstance(connected_storage(session, user_id), GoogleDrive)
