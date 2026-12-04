import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bagpipe.api import drive
from bagpipe.api.app import create_app
from bagpipe.library.db import make_engine, migrate
from bagpipe.library.models import StorageConnection
from bagpipe.storage.vault import unseal

CALLBACK = "/api/drive/callback"


@dataclass
class Google:
    exchange: httpx.Response = field(
        default_factory=lambda: httpx.Response(200, json={"refresh_token": "refresh"})
    )
    revoke: httpx.Response = field(default_factory=lambda: httpx.Response(200))
    revoked: list[str] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/revoke":
            self.revoked.append(request.content.decode())
            return self.revoke
        return self.exchange


@dataclass
class Setup:
    client: TestClient
    engine: Engine
    google: Google
    clock: list[float]

    def start(self) -> str:
        answer = self.client.post("/api/drive/connect")
        assert answer.status_code == 200, answer.text
        return parse_qs(urlsplit(answer.json()["url"]).query)["state"][0]

    def finish(self, state: str, code: str = "c") -> str:
        answer = self.client.get(
            CALLBACK, params={"state": state, "code": code}, follow_redirects=False
        )
        assert answer.status_code == 303
        return answer.headers["location"]

    def stored(self) -> list[bytes]:
        with Session(self.engine) as session:
            return [c.refresh_token for c in session.scalars(select(StorageConnection))]


@pytest.fixture
def setup(fresh_database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    monkeypatch.setenv("BAGPIPE_CONFIG_DIR", str(tmp_path / "config"))
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "google.json").write_text(
        json.dumps({"client_id": "id", "client_secret": "secret"})
    )
    clock = [1000.0]
    monkeypatch.setattr(drive, "_clock", lambda: clock[0])
    migrate(fresh_database)
    engine = make_engine(fresh_database)
    google = Google()
    app = create_app(
        engine,
        hosts=["localhost", "127.0.0.1", "mac.local"],
        web_dir=tmp_path,
        config_http=httpx.Client(transport=httpx.MockTransport(google)),
    )
    with TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 5000)) as client:
        yield Setup(client, engine, google, clock)
    engine.dispose()


def test_status_before_and_after_connecting(setup: Setup) -> None:
    before = {"configured": True, "connected": False, "can_manage": True}
    assert setup.client.get("/api/drive").json() == before
    assert setup.finish(setup.start()) == "/?drive=connected"
    assert setup.client.get("/api/drive").json() == {**before, "connected": True}


def test_connect_stores_an_encrypted_token(setup: Setup) -> None:
    setup.finish(setup.start())
    [sealed] = setup.stored()
    assert b"refresh" not in sealed
    assert unseal(sealed) == "refresh"


def test_redirects_back_to_this_server(setup: Setup) -> None:
    url = setup.client.post("/api/drive/connect").json()["url"]
    query = parse_qs(urlsplit(url).query)
    assert query["redirect_uri"] == ["http://localhost:8000/api/drive/callback"]


def test_connecting_again_replaces_the_token(setup: Setup) -> None:
    setup.finish(setup.start())
    setup.google.exchange = httpx.Response(200, json={"refresh_token": "second"})
    setup.finish(setup.start())
    [sealed] = setup.stored()
    assert unseal(sealed) == "second"


def test_callback_refuses_unknown_reused_or_expired_state(setup: Setup) -> None:
    state = setup.start()
    assert setup.finish("made-up") == "/?drive=failed"
    assert setup.finish(state) == "/?drive=connected"
    setup.client.cookies.set("bagpipe_connect", state)
    setup.google.exchange = httpx.Response(200, json={"refresh_token": "again"})
    assert setup.finish(state) == "/?drive=failed"
    state = setup.start()
    setup.clock[0] += 601
    assert setup.finish(state) == "/?drive=failed"
    assert unseal(setup.stored()[0]) == "refresh"


def test_callback_refuses_without_the_connect_cookie(setup: Setup) -> None:
    state = setup.start()
    setup.client.cookies.clear()
    assert setup.finish(state) == "/?drive=failed"
    assert setup.stored() == []


def test_connect_cookie_survives_the_return_from_google(setup: Setup) -> None:
    cookie = setup.client.post("/api/drive/connect").headers["set-cookie"].lower()
    assert "samesite=lax" in cookie
    assert "httponly" in cookie


@pytest.mark.parametrize(
    "answer",
    [httpx.Response(400, json={"error": "invalid_grant"}), httpx.Response(500)],
)
def test_google_refusal_redirects_to_failed(setup: Setup, answer: httpx.Response) -> None:
    setup.google.exchange = answer
    assert setup.finish(setup.start()) == "/?drive=failed"
    assert setup.stored() == []


def test_saying_no_at_google_redirects_to_failed(setup: Setup) -> None:
    state = setup.start()
    answer = setup.client.get(
        CALLBACK, params={"state": state, "error": "access_denied"}, follow_redirects=False
    )
    assert answer.headers["location"] == "/?drive=failed"


def test_other_devices_cannot_connect_or_disconnect(setup: Setup) -> None:
    state = setup.start()
    other = TestClient(setup.client.app, base_url="http://mac.local", client=("192.168.0.9", 1))
    assert other.get("/api/drive").json()["can_manage"] is False
    assert other.post("/api/drive/connect").status_code == 403
    assert other.delete("/api/drive").status_code == 403
    other.cookies.set("bagpipe_connect", state)
    answer = other.get(CALLBACK, params={"state": state, "code": "c"}, follow_redirects=False)
    assert answer.headers["location"] == "/?drive=failed"
    assert setup.stored() == []


def test_number_address_is_told_to_use_localhost(setup: Setup) -> None:
    numbered = TestClient(
        setup.client.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 1)
    )
    answer = numbered.post("/api/drive/connect")
    assert answer.status_code == 409
    assert "http://localhost:8000" in answer.json()["detail"]


def test_connect_without_setup_says_so(setup: Setup, tmp_path: Path) -> None:
    (tmp_path / "config" / "google.json").unlink()
    assert setup.client.get("/api/drive").json()["configured"] is False
    assert setup.client.post("/api/drive/connect").status_code == 409


@pytest.mark.parametrize("revoke", [httpx.Response(200), httpx.Response(500)])
def test_disconnect_forgets_even_if_revoke_fails(setup: Setup, revoke: httpx.Response) -> None:
    setup.finish(setup.start())
    setup.google.revoke = revoke
    assert setup.client.delete("/api/drive").status_code == 204
    assert setup.stored() == []
    assert setup.google.revoked == ["token=refresh"]
