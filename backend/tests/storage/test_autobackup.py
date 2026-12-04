import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.library.db import local_user, make_engine, migrate
from bagpipe.storage.autobackup import AutoBackup, SeveralLibraries, latest_backup, save_backup
from bagpipe.storage.base import Storage, Unreachable
from bagpipe.storage.cache import Cache
from bagpipe.storage.connection import NotConnected
from bagpipe.storage.fake import FakeStorage
from bagpipe.storage.layout import BACKUPS, TOP, Folders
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


def names(library: Library) -> list[str]:
    return [f.name for f in library.fake.search("library-")]


def seed(library: Library, tmp_path: Path, when: datetime, lineage: str) -> str:
    """A backup as made at another time, or by another library."""
    name = f"library-{when:%Y%m%dT%H%M%S%f}Z-{lineage}.json"
    (tmp_path / "old.json").write_text('{"version": 1}')
    with library.session() as session:
        folder = Folders(session, library.user_id, library.fake).get(BACKUPS)
    library.fake.upload(tmp_path / "old.json", name, folder)
    return name


def own_id(library: Library) -> str:
    save(library)
    return names(library)[0].removesuffix(".json").rsplit("-", 1)[1]


def test_keeps_recent_and_daily_backups_and_only_trashes(library: Library, tmp_path: Path) -> None:
    mine = own_id(library)
    now = datetime.now(UTC)
    recent = [seed(library, tmp_path, now - timedelta(minutes=n), mine) for n in range(1, 13)]
    days = [seed(library, tmp_path, now - timedelta(days=n), mine) for n in (2, 3, 40, 41)]
    other = [
        seed(library, tmp_path, now - timedelta(days=90, minutes=n), "ffffffff") for n in range(3)
    ]
    save(library)
    held = names(library)
    assert set(recent[:8]) <= set(held)
    assert set(days[:2]) <= set(held)  # one a day for a month
    assert not set(days[2:]) & set(held)
    assert set(other) <= set(held)  # another library's are never touched
    # Nothing is destroyed: what rotated out is in the trash, where it can be got back.
    assert len(list(library.fake.root.glob("*.json"))) >= len(held) + 2
    assert library.fake._meta(
        next(
            p.stem
            for p in library.fake.root.glob("*.json")
            if library.fake._meta(p.stem)["name"] == days[3]
        )
    )["trashed"]


def test_an_empty_library_is_never_backed_up(fresh_database: str, tmp_path: Path) -> None:
    migrate(fresh_database)
    engine = make_engine(fresh_database)
    fake = FakeStorage(tmp_path / "drive")
    with Session(engine) as session:
        user = local_user(session)
        session.commit()
        assert save_backup(session, user, fake) is False
    assert fake.search("library-") == []
    engine.dispose()


def test_latest_backup_is_found_after_the_user_moves_the_folders(
    library: Library, tmp_path: Path
) -> None:
    save(library)
    save(library)
    newest = max(names(library))
    for top in library.fake.find(TOP, None):
        library.fake._write(top.file_id, {**library.fake._meta(top.file_id), "name": "Piping"})
    target = tmp_path / "found.json"
    assert latest_backup(library.fake, target) == newest
    assert json.loads(target.read_text())["version"] == 1


def test_will_not_guess_between_two_libraries(library: Library, tmp_path: Path) -> None:
    save(library)
    other = seed(library, tmp_path, datetime.now(UTC) - timedelta(days=3), "ffffffff")
    with pytest.raises(SeveralLibraries, match=other):
        latest_backup(library.fake, tmp_path / "x")
    assert latest_backup(library.fake, tmp_path / "x", name=other) == other
    assert latest_backup(library.fake, tmp_path / "x", name="nope") is None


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
        assert len(names(library)) == 1
    assert library.tunes()[0].parts == 3
