"""Backups of the library's details in storage."""

import json
import logging
import re
import tempfile
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from bagpipe.library.backup import export
from bagpipe.library.models import Tune
from bagpipe.storage.base import Storage, StorageError
from bagpipe.storage.layout import BACKUPS, Folders

KEPT = 10  # the newest
KEPT_DAYS = 30  # and the last of each day this far back
_NAME = re.compile(r"library-(\d{8})T\d{12}Z-([0-9a-z]+)\.json")
_log = logging.getLogger(__name__)


class SeveralLibraries(StorageError):
    pass


def _backups(storage: Storage) -> list[tuple[str, str, str, str]]:
    """(name, id, day, library) of every backup, oldest first, wherever it is."""
    found = []
    for info in storage.search("library-"):
        if match := _NAME.fullmatch(info.name):
            found.append((info.name, info.file_id, match[1], match[2]))
    return sorted(found)


def _rotate(storage: Storage, library: str) -> None:
    """Trash this library's surplus backups. Never another's, and never for good."""
    mine = [b for b in _backups(storage) if b[3] == library]
    since = f"{datetime.now(UTC) - timedelta(days=KEPT_DAYS):%Y%m%d}"
    daily = {day: file_id for _, file_id, day, _ in mine if day >= since}
    kept = {file_id for _, file_id, _, _ in mine[-KEPT:]} | set(daily.values())
    for _, file_id, _, _ in mine:
        if file_id not in kept:
            storage.trash(file_id)


def save_backup(session: Session, user_id: int, storage: Storage) -> bool:
    """False, saving nothing, for a library with no tunes: it must not look newest."""
    if not session.scalar(select(exists().where(Tune.user_id == user_id))):
        return False
    folder = Folders(session, user_id, storage).get(BACKUPS)
    data = export(session, user_id)
    session.commit()  # keeps the library's key
    library = data["library"]
    name = f"library-{datetime.now(UTC):%Y%m%dT%H%M%S%f}Z-{library}.json"
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / name
        path.write_text(json.dumps(data), encoding="utf-8")
        storage.upload(path, name, folder)
    _rotate(storage, library)
    return True


def latest_backup(storage: Storage, target: Path, name: str | None = None) -> str | None:
    """Download the newest backup, or the named one. None if there is no such backup."""
    found = _backups(storage)
    if name is None:
        newest = {library: backup_name for backup_name, _, _, library in found}
        if len(newest) > 1:
            listed = ", ".join(sorted(newest.values()))
            raise SeveralLibraries(
                f"Drive holds backups of more than one library; choose with --name: {listed}"
            )
    else:
        found = [b for b in found if b[0] == name]
    if not found:
        return None
    chosen, file_id, _, _ = found[-1]
    storage.download(file_id, target)
    return chosen


class AutoBackup:
    """Saves once changes have stopped for a while. Never fails the change itself."""

    def __init__(self, save: Callable[[], None], delay: float = 60.0) -> None:
        self._save, self._delay = save, delay
        self._lock = threading.Lock()
        self._saving = threading.Lock()
        self._timer: threading.Timer | None = None
        self._waiting = False

    def changed(self) -> None:
        with self._lock:
            self._waiting = True
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(self._delay, self._run)
            self._timer.daemon = True
            self._timer.start()

    def _run(self) -> None:
        with self._saving:
            with self._lock:
                if not self._waiting:
                    return
                self._waiting = False
            try:
                self._save()
            except Exception as error:  # a backup must never take the server down
                _log.warning("could not back up the library: %s", error)
                with self._lock:
                    self._waiting = True

    def close(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
        self._run()
