import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from bagpipe.api.app import create_app
from bagpipe.extraction.reader import Unavailable
from bagpipe.library.access import set_passcode
from bagpipe.library.models import Job, StorageConnection
from bagpipe.storage.vault import seal
from tests.jobs.support import World, make_pdf, make_world


@dataclass
class Setup:
    world: World
    client: TestClient

    def pick(self, name: str = "Reels.pdf", pages: int = 2) -> str:
        path = self.world.folder / name
        self.world.folder.mkdir(exist_ok=True)
        if not path.is_file():
            make_pdf(path, pages)
        return self.world.fake.upload(path, name, None).file_id

    def inspect(self, *ids: str) -> list[dict[str, Any]]:
        answer = self.client.post("/api/adds/inspect", json={"file_ids": list(ids)})
        assert answer.status_code == 200, answer.text
        files: list[dict[str, Any]] = answer.json()["files"]
        return files

    def start(self, files: list[dict[str, Any]], limit: float = 10) -> httpx.Response:
        wanted = [{"file_id": f["file_id"], "sha256": f["sha256"], "hint": "loose"} for f in files]
        return self.client.post("/api/runs", json={"limit_usd": limit, "files": wanted})

    def jobs(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self.client.get("/api/jobs").json()
        return found


@pytest.fixture
def setup(fresh_database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setenv("BAGPIPE_CONFIG_DIR", str(config))
    (config / "google.json").write_text(
        json.dumps({"client_id": "i", "client_secret": "s", "api_key": "key", "app_id": "123"})
    )
    world = make_world(fresh_database, tmp_path)
    with world.session() as session, session.begin():
        session.add(
            StorageConnection(
                user_id=world.user_id, provider="google", refresh_token=seal("refresh")
            )
        )
    google = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"access_token": "short", "expires_in": 3600})
        )
    )
    app = create_app(
        world.engine, storage=lambda s: world.fake, reader=world.reader, config_http=google
    )
    # Not entered as a context manager: no worker runs, so jobs stay waiting.
    client = TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 5000))
    yield Setup(world, client)
    world.engine.dispose()


def test_picker_gets_a_short_lived_token_only(setup: Setup) -> None:
    answer = setup.client.get("/api/drive/picker")
    assert answer.json() == {"token": "short", "api_key": "key", "app_id": "123"}
    assert answer.headers["cache-control"] == "no-store"


def test_inspect_counts_pages_and_spots_added_files(setup: Setup) -> None:
    picked = setup.pick()
    (found,) = setup.inspect(picked)
    assert (found["name"], found["pages"], found["already"]) == ("Reels.pdf", 2, False)
    assert found["problem"] is None
    assert setup.start([found]).status_code == 200
    job = setup.jobs()[0]
    setup.world.run(job["id"])
    (again,) = setup.inspect(picked)
    assert again["already"] is True
    (job,) = setup.jobs()
    assert (job["state"], job["done_pages"], job["total_pages"], job["tunes"]) == ("done", 2, 2, 2)
    assert job["spent_usd"] == pytest.approx(0.08)
    assert job["limit_usd"] == 10


def test_same_file_twice_in_one_run_is_one_job(setup: Setup) -> None:
    first = setup.pick()
    path = setup.world.folder / "Reels.pdf"
    second = setup.world.fake.upload(path, "Copy.pdf", None).file_id
    found = setup.inspect(first, second)
    assert setup.start(found).status_code == 200
    assert len(setup.jobs()) == 1


def test_file_with_unfinished_job_is_already(setup: Setup) -> None:
    picked = setup.pick()
    found = setup.inspect(picked)
    setup.start(found)
    (again,) = setup.inspect(picked)
    assert again["already"] is True
    refused = setup.start(found)
    assert refused.status_code == 409
    assert len(setup.jobs()) == 1


def test_unreadable_file_reports_problem_not_500(setup: Setup, tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    picked = setup.world.fake.upload(bad, "bad.pdf", None).file_id
    other = setup.world.fake.upload(bad, "notes.txt", None).file_id
    found = setup.inspect(picked, other, "no-such-file")
    assert [bool(f["problem"]) for f in found] == [True, True, True]


def test_run_without_credentials_refused(setup: Setup) -> None:
    found = setup.inspect(setup.pick())
    setup.world.reader.raises = Unavailable("no Claude credentials")
    refused = setup.start(found)
    assert refused.status_code == 409
    assert "credentials" in refused.json()["detail"]
    assert setup.jobs() == []
    answer = setup.client.post("/api/adds/inspect", json={"file_ids": [setup.pick()]})
    assert answer.json()["can_read"] is False


def test_estimate(setup: Setup) -> None:
    assert setup.client.post("/api/estimate", json={"pages": 21}).json()["batch"] is True


def test_stop_resume_and_unknown_job(setup: Setup) -> None:
    setup.start(setup.inspect(setup.pick()))
    job = setup.jobs()[0]["id"]
    assert setup.client.post(f"/api/jobs/{job}/stop").status_code == 204
    assert setup.jobs()[0]["state"] == "stopped"
    assert setup.client.post(f"/api/jobs/{job}/resume", json={"limit_usd": 3}).status_code == 204
    assert (setup.jobs()[0]["state"], setup.jobs()[0]["limit_usd"]) == ("waiting", 3)
    assert setup.client.post(f"/api/jobs/{job}/retry").status_code == 204
    assert setup.client.post("/api/jobs/999/stop").status_code == 404


SPENDING = [
    ("/api/adds/inspect", {"file_ids": ["x"]}),
    ("/api/runs", {"limit_usd": 1, "files": []}),
    ("/api/jobs/1/stop", {}),
    ("/api/jobs/1/resume", {}),
    ("/api/jobs/1/retry", {}),
    ("/api/rereads", {"older": True, "limit_usd": 1}),
]


@pytest.mark.parametrize("path,body", SPENDING)
def test_spending_routes_refuse_lan_clients_and_foreign_origins(
    setup: Setup, path: str, body: dict[str, Any]
) -> None:
    lan = TestClient(setup.client.app, base_url="http://mac.local", client=("192.168.0.9", 1))
    assert lan.post(path, json=body).status_code in (400, 403)
    near = TestClient(setup.client.app, base_url="http://localhost:8000", client=("192.168.0.9", 1))
    assert near.post(path, json=body).status_code == 403
    for origin in ("https://evil.test", "http://localhost:9999", "null"):
        answer = setup.client.post(path, json=body, headers={"Origin": origin})
        assert answer.status_code == 403, origin
    assert setup.client.get("/api/drive/picker", headers={"Host": "mac.local"}).status_code >= 400


def test_own_origin_is_accepted(setup: Setup) -> None:
    answer = setup.client.post(
        "/api/estimate", json={"pages": 1}, headers={"Origin": "http://localhost:8000"}
    )
    assert answer.status_code == 200


def test_passcode_covers_the_new_routes(setup: Setup) -> None:
    with setup.world.session() as session, session.begin():
        set_passcode(session, setup.world.user_id, "open sesame")
    app = create_app(setup.world.engine, require_passcode=True, reader=setup.world.reader)
    client = TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 1))
    for path in ("/api/jobs", "/api/drive/picker"):
        assert client.get(path).status_code == 401
    for path, body in [*SPENDING, ("/api/estimate", {"pages": 1})]:
        assert client.post(path, json=body).status_code == 401


def test_reread_plan_and_start(setup: Setup) -> None:
    setup.start(setup.inspect(setup.pick()))
    added = setup.jobs()[0]["id"]
    setup.world.run(added)
    setup.world.reader.version = "v2"
    plan = setup.client.post("/api/rereads/plan", json={"job_id": added}).json()
    assert (plan["pages"], plan["to_pay"], plan["batch"], plan["no_source"]) == (2, 2, False, [])
    assert plan["cost_usd"] > 0
    assert len(setup.jobs()) == 1  # planning starts nothing
    answer = setup.client.post("/api/rereads", json={"older": True, "limit_usd": 5})
    assert answer.status_code == 200
    again = setup.jobs()[0]
    assert (again["kind"], again["total_pages"], again["limit_usd"]) == ("reread", 2, 5)
    assert (
        setup.client.post("/api/rereads", json={"older": True, "limit_usd": 5}).status_code == 409
    )


@pytest.mark.parametrize("body", [{}, {"older": True, "flagged": True}, {"page_ids": []}])
def test_reread_needs_one_selection(setup: Setup, body: dict[str, Any]) -> None:
    assert setup.client.post("/api/rereads/plan", json=body).status_code == 422


def test_a_stopped_file_with_a_batch_still_out_is_already(setup: Setup) -> None:
    picked = setup.pick()
    found = setup.inspect(picked)
    setup.start(found)
    job_id = setup.jobs()[0]["id"]
    with setup.world.session() as session, session.begin():
        job = session.get_one(Job, job_id)
        job.state, job.batch_id = "stopped", "batch_1"
    assert setup.inspect(picked)[0]["already"] is True
    assert setup.start(found).status_code == 409
