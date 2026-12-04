"""Viewing a library whose files are in storage."""

import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.storage.base import AuthLapsed, Full, Storage, StorageError, Unreachable
from bagpipe.storage.cache import Cache
from bagpipe.storage.connection import NotConnected
from bagpipe.storage.push import push
from tests.storage.outputs import Library, make_library


@dataclass
class Viewer:
    library: Library
    client: TestClient
    cache: Cache
    connected: list[bool]

    def tune(self) -> dict[str, Any]:
        answer = self.client.get(f"/api/tunes/{self.library.tunes()[0].id}")
        assert answer.status_code == 200
        found: dict[str, Any] = answer.json()
        return found

    def image(self) -> Any:
        return self.client.get(f"/api/pages/{self.library.pages()[0].id}/image")

    def pdf(self) -> Any:
        return self.client.get(f"/api/tunes/{self.library.tunes()[0].id}/pdf")


@pytest.fixture
def viewer(fresh_database: str, tmp_path: Path) -> Iterator[Viewer]:
    library = make_library(fresh_database, tmp_path)
    push(library.session, library.user_id, library.fake, [library.sources])
    shutil.rmtree(library.out)  # only storage holds the files now
    cache = Cache(tmp_path / "cache", 10_000_000)
    connected = [True]

    def storage(session: Session) -> Storage:
        if not connected[0]:
            raise NotConnected("connect Google Drive first")
        return library.fake

    app = create_app(library.engine, web_dir=tmp_path, storage=storage, cache=cache)
    with TestClient(app, base_url="http://localhost") as client:
        yield Viewer(library, client, cache, connected)
    library.engine.dispose()


def test_serves_a_stored_tune(viewer: Viewer) -> None:
    detail = viewer.tune()
    assert detail["problem"] is None
    assert detail["pdf_available"] is True
    assert detail["segments"][0]["size"] == [200, 300]
    assert detail["segments"][0]["crop"]
    image = viewer.image()
    assert (image.status_code, image.headers["content-type"]) == (200, "image/jpeg")
    assert image.headers["cache-control"] == "private"
    pdf = viewer.pdf()
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")


def test_cached_pages_show_offline_and_disconnected(viewer: Viewer) -> None:
    viewer.tune()
    viewer.image()
    downloads = viewer.library.fake.downloads
    viewer.library.fake.fail_with = Unreachable("offline")
    assert viewer.image().status_code == 200
    viewer.connected[0] = False
    assert viewer.tune()["problem"] is None
    assert viewer.library.fake.downloads == downloads


@pytest.mark.parametrize(
    "failure,status,reason",
    [
        (Unreachable("offline"), 503, "offline"),
        (AuthLapsed("revoked"), 503, "reconnect"),
        (Full("full"), 503, "offline"),
        (StorageError("refused"), 503, "offline"),
    ],
)
def test_storage_trouble_has_its_own_reason(
    viewer: Viewer, failure: StorageError, status: int, reason: str
) -> None:
    viewer.library.fake.fail_with = failure
    for answer in (viewer.image(), viewer.pdf()):
        assert (answer.status_code, answer.json()["reason"]) == (status, reason)
    detail = viewer.tune()
    assert detail["problem"] == reason
    assert detail["title"] == "A March"
    assert detail["segments"][0]["crop"] is None


def test_not_connected_asks_to_reconnect_and_search_works(viewer: Viewer) -> None:
    viewer.connected[0] = False
    assert viewer.image().json()["reason"] == "reconnect"
    assert viewer.client.get("/api/search").json()["total"] == 2


def test_a_trashed_file_is_missing_and_can_be_rebuilt(viewer: Viewer) -> None:
    viewer.library.fake.trash(viewer.library.pages()[0].image_file_id or "")
    answer = viewer.image()
    assert (answer.status_code, answer.json()["reason"]) == (404, "missing")
    detail = viewer.tune()
    assert (detail["problem"], detail["rebuildable"]) == ("missing", True)


def test_nothing_is_kept_when_the_cache_is_off(viewer: Viewer) -> None:
    viewer.cache.limit = 0
    assert viewer.tune()["problem"] is None
    assert viewer.image().status_code == 200
    assert viewer.pdf().status_code == 200
    assert list(viewer.cache.directory.iterdir()) == []
