import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.storage.autobackup import AutoBackup, latest_backup, save_backup
from bagpipe.storage.base import Storage, Unreachable
from bagpipe.storage.cache import Cache
from bagpipe.storage.connection import NotConnected
from bagpipe.storage.layout import BACKUPS, Folders
from tests.storage.outputs import Library, make_library


@pytest.fixture
def library(fresh_database: str, tmp_path: Path) -> Iterator[Library]:
    made = make_library(fresh_database, tmp_path)
    yield made
    made.engine.dispose()


def backups(library: Library) -> list[str]:
    with library.session() as session:
        folder = Folders(session, library.user_id, library.fake).get(BACKUPS)
    return sorted(f.name for f in library.fake.list(folder))


def save(library: Library) -> None:
    with library.session() as session:
        save_backup(session, library.user_id, library.fake)


def test_keeps_ten_backups_and_leaves_other_files(library: Library, tmp_path: Path) -> None:
    save(library)
    with library.session() as session:
        folder = Folders(session, library.user_id, library.fake).get(BACKUPS)
    (tmp_path / "mine").write_text("keep")
    library.fake.upload(tmp_path / "mine", "notes.txt", folder)
    first = backups(library)[0]
    for _ in range(11):
        save(library)
    names = backups(library)
    assert len(names) == 11
    assert "notes.txt" in names
    assert first not in names


def test_latest_backup_is_found_without_the_recorded_folders(
    library: Library, tmp_path: Path
) -> None:
    save(library)
    save(library)
    newest = backups(library)[-1]
    target = tmp_path / "found.json"
    assert latest_backup(library.fake, target) == newest
    assert json.loads(target.read_text())["version"] == 1


def test_no_backup_to_find(library: Library, tmp_path: Path) -> None:
    assert latest_backup(library.fake, tmp_path / "x") is None


def wait_for(done: object) -> None:
    for _ in range(200):
        if done():  # type: ignore[operator]
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_many_edits_make_one_backup() -> None:
    made: list[int] = []
    auto = AutoBackup(lambda: made.append(1), delay=0.05)
    for _ in range(5):
        auto.changed()
    wait_for(lambda: made)
    time.sleep(0.1)
    auto.close()
    assert made == [1]


def test_closing_saves_what_is_waiting_and_only_that() -> None:
    made: list[int] = []
    auto = AutoBackup(lambda: made.append(1), delay=60)
    auto.close()
    assert made == []
    auto.changed()
    auto.close()
    assert made == [1]


def test_a_failure_is_retried_at_the_next_change(caplog: pytest.LogCaptureFixture) -> None:
    tries: list[int] = []

    def save() -> None:
        tries.append(1)
        raise Unreachable("offline")

    auto = AutoBackup(save, delay=0.01)
    auto.changed()
    wait_for(lambda: tries)
    auto.close()  # still not saved, so tries once more
    assert len(tries) == 2
    assert "offline" in caplog.text


@pytest.mark.parametrize("trouble", [None, Unreachable("offline"), NotConnected("no")])
def test_edits_are_backed_up_and_never_fail_for_it(
    library: Library, tmp_path: Path, trouble: Exception | None
) -> None:
    def storage(session: Session) -> Storage:
        if trouble:
            raise trouble
        return library.fake

    app = create_app(
        library.engine, web_dir=tmp_path, storage=storage, cache=Cache(tmp_path / "c", 0)
    )
    march = library.tunes()[0]
    with TestClient(app, base_url="http://localhost") as client:
        assert client.patch(f"/api/tunes/{march.id}", json={"parts": 3}).status_code == 200
    if not trouble:
        assert len(backups(library)) == 1
    assert library.tunes()[0].parts == 3
