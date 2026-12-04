"""Backups of the library's details in storage."""

import json
import logging
import re
import tempfile
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from bagpipe.library.backup import export
from bagpipe.storage.base import Storage
from bagpipe.storage.layout import BACKUPS, Folders

KEPT = 10
_NAME = re.compile(r"library-\d{8}T\d{12}Z\.json")
_log = logging.getLogger(__name__)


def _ours(storage: Storage, folder: str) -> list[tuple[str, str]]:
    """(name, id) of the app's backups, oldest first."""
    return sorted((f.name, f.file_id) for f in storage.list(folder) if _NAME.fullmatch(f.name))


def save_backup(session: Session, user_id: int, storage: Storage) -> None:
    folder = Folders(session, user_id, storage).get(BACKUPS)
    name = f"library-{datetime.now(UTC):%Y%m%dT%H%M%S%f}Z.json"
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / name
        path.write_text(json.dumps(export(session, user_id)), encoding="utf-8")
        storage.upload(path, name, folder)
    for _, file_id in _ours(storage, folder)[:-KEPT]:
        storage.delete(file_id)


def latest_backup(storage: Storage, target: Path) -> str | None:
    """Download the newest backup, finding it by name, as on a new computer."""
    parent: str | None = None
    for part in BACKUPS.split("/"):
        found = [f for f in storage.find(part, parent) if not f.md5]
        if not found:
            return None
        parent = found[0].file_id
    assert parent
    backups = _ours(storage, parent)
    if not backups:
        return None
    name, file_id = backups[-1]
    storage.download(file_id, target)
    return name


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
