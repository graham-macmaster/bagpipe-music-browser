from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bagpipe.api.app import create_app
from bagpipe.api.network import lan_hosts
from bagpipe.library.db import make_engine, migrate


def client_for(url: str, web_dir: Path) -> Iterator[TestClient]:
    migrate(url)
    engine = make_engine(url)
    app = create_app(engine, web_dir=web_dir)
    with TestClient(app, base_url="http://localhost") as client:
        yield client
    engine.dispose()


@pytest.fixture
def built(fresh_database: str, tmp_path: Path) -> Iterator[TestClient]:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<title>app</title>")
    (web / "assets" / "main-abc.js").write_text("code")
    (tmp_path / "secret").write_text("secret")
    yield from client_for(fresh_database, web)


def test_web_serves_files_and_falls_back_to_index(built: TestClient) -> None:
    script = built.get("/assets/main-abc.js")
    assert script.text == "code"
    assert script.headers["cache-control"] == "max-age=31536000, immutable"
    for path in ("/", "/anything/deep", "/" + "x" * 5000, "/%00"):
        page = built.get(path)
        assert page.text == "<title>app</title>", path
        assert page.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/%2e%2e/secret", "/assets/%2e%2e/%2e%2e/secret", "//etc/hosts"])
def test_web_never_leaves_its_folder(built: TestClient, path: str) -> None:
    response = built.get("http://localhost" + path)
    assert response.text == "<title>app</title>"


@pytest.mark.parametrize("path", ["/api/nothing", "/api"])
def test_unknown_api_path_is_not_the_app(built: TestClient, path: str) -> None:
    response = built.get(path)
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"


def test_no_build_says_how_to_make_one(fresh_database: str, tmp_path: Path) -> None:
    for client in client_for(fresh_database, tmp_path / "missing"):
        response = client.get("/")
        assert response.status_code == 503
        assert "npm run build" in response.text


def test_lan_hosts_name_this_computer() -> None:
    preferred, hosts = lan_hosts()
    assert preferred.endswith(".local")
    assert {"localhost", "127.0.0.1", preferred} <= set(hosts)
    assert all(host == host.lower() and ":" not in host for host in hosts)
