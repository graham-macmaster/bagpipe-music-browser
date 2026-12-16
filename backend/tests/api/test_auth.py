import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.library.access import set_passcode
from bagpipe.library.db import local_user, make_engine, migrate

ROUTES = [
    ("GET", "/api/search"),
    ("GET", "/api/facets"),
    ("GET", "/api/books"),
    ("GET", "/api/books/" + "a" * 64),
    ("PUT", "/api/books/" + "a" * 64 + "/name"),
    ("GET", "/api/tunes/1"),
    ("PATCH", "/api/tunes/1"),
    ("PUT", "/api/tunes/1/identity"),
    ("DELETE", "/api/suggestions/1"),
    ("GET", "/api/tunes/1/pdf"),
    ("POST", "/api/tunes/1/rebuild"),
    ("GET", "/api/pages/1/image"),
    ("PUT", "/api/pages/1/rotation"),
    ("GET", "/api/drive"),
    ("POST", "/api/drive/connect"),
    ("DELETE", "/api/drive"),
    ("GET", "/api/drive/picker"),
    ("POST", "/api/adds/inspect"),
    ("POST", "/api/estimate"),
    ("POST", "/api/runs"),
    ("GET", "/api/jobs"),
    ("POST", "/api/jobs/1/stop"),
    ("POST", "/api/jobs/1/resume"),
    ("POST", "/api/jobs/1/retry"),
    ("PUT", "/api/tunes/1/flag"),
    ("DELETE", "/api/tunes/1/flag"),
    ("GET", "/api/flags"),
    ("GET", "/api/lists"),
    ("POST", "/api/lists"),
    ("GET", "/api/lists/1"),
    ("PUT", "/api/lists/1/name"),
    ("DELETE", "/api/lists/1"),
    ("PUT", "/api/lists/1/tunes/1"),
    ("DELETE", "/api/lists/1/tunes/1"),
    ("GET", "/api/tunes/1/lists"),
    ("PUT", "/api/tunes/1/favorite"),
    ("DELETE", "/api/tunes/1/favorite"),
    ("POST", "/api/rereads/plan"),
    ("POST", "/api/rereads"),
    ("GET", "/api/proposals"),
    ("GET", "/api/proposals/1"),
    ("GET", "/api/proposals/1/pages/1/image"),
    ("POST", "/api/proposals/1/accept"),
    ("POST", "/api/proposals/1/discard"),
    ("GET", "/api/nothing"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
]


@dataclass
class Locked:
    client: TestClient
    engine: Engine

    def sign_in(self, passcode: str = "open sesame") -> int:
        return self.client.post("/api/session", json={"passcode": passcode}).status_code


def passcode(engine: Engine, value: str) -> None:
    with Session(engine) as session, session.begin():
        set_passcode(session, local_user(session), value)


@pytest.fixture
def locked(fresh_database: str, tmp_path: Path) -> Iterator[Locked]:
    migrate(fresh_database)
    engine = make_engine(fresh_database)
    passcode(engine, "open sesame")
    app = create_app(
        engine, require_passcode=True, hosts=["localhost", "Mac.local"], web_dir=tmp_path
    )
    with TestClient(app, base_url="http://localhost") as client:
        yield Locked(client, engine)
    engine.dispose()


@pytest.mark.parametrize("method,path", ROUTES)
def test_everything_is_closed_without_a_session(locked: Locked, method: str, path: str) -> None:
    assert locked.client.request(method, path).status_code == 401


def test_routes_are_all_covered(locked: Locked) -> None:
    """A new route must be added to ROUTES, or be deliberately public."""
    public = {"/api/session", "/api/drive/callback", "/{path:path}"}
    tested = {re.sub(r"/(\d+|a{64})(?=/|$)", "/{id}", path) for _, path in ROUTES}
    found = {
        re.sub(r"\{[a-z_]+_id\}", "{id}", route.path)  # type: ignore[attr-defined]
        for route in locked.client.app.routes  # type: ignore[attr-defined]
    }
    assert found - public - tested == set()
    assert len(found) > 8


def test_sign_in_sets_a_strict_http_only_cookie(locked: Locked) -> None:
    assert locked.client.get("/api/session").json() == {"required": True, "signed_in": False}
    response = locked.client.post("/api/session", json={"passcode": "open sesame"})
    assert response.status_code == 204
    cookie = response.headers["set-cookie"].lower()
    for wanted in ("bagpipe_session=", "httponly", "samesite=strict", "path=/", "max-age=7776000"):
        assert wanted in cookie
    assert locked.client.get("/api/search").status_code == 200
    assert locked.client.get("/api/session").json()["signed_in"] is True


def test_wrong_passcode_is_401_then_429(locked: Locked) -> None:
    assert [locked.sign_in("nope") for _ in range(5)] == [401] * 5
    response = locked.client.post("/api/session", json={"passcode": "open sesame"})
    assert response.status_code == 429
    assert 0 < int(response.headers["retry-after"]) <= 30


@pytest.mark.parametrize("body", [{}, {"passcode": 5}, {"passcode": "x" * 1000}])
def test_nonsense_sign_in_is_refused(locked: Locked, body: dict[str, object]) -> None:
    assert locked.client.post("/api/session", json=body).status_code == 422


def test_sign_out_and_passcode_change_close_it_again(locked: Locked) -> None:
    assert locked.sign_in() == 204
    assert locked.client.delete("/api/session").status_code == 204
    assert locked.client.get("/api/search").status_code == 401
    assert locked.sign_in() == 204
    passcode(locked.engine, "something new")
    assert locked.client.get("/api/search").status_code == 401


def test_a_forged_cookie_is_refused(locked: Locked) -> None:
    locked.client.cookies.set("bagpipe_session", "9999999999.abcdef")
    assert locked.client.get("/api/search").status_code == 401


def test_lan_hosts_are_accepted_and_others_refused(locked: Locked) -> None:
    def status(host: str) -> int:
        return locked.client.get("/api/session", headers={"Host": host}).status_code

    assert status("mac.local:8000") == 200
    assert status("evil.example") == 400


def test_without_lan_nothing_is_asked(fresh_database: str) -> None:
    migrate(fresh_database)
    engine = make_engine(fresh_database)
    with TestClient(create_app(engine), base_url="http://localhost") as client:
        assert client.get("/api/session").json() == {"required": False, "signed_in": True}
        assert client.get("/api/search").status_code == 200
    engine.dispose()
