"""Copies of stored files that have been viewed, kept on this computer."""

import hashlib
import os
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

_PART = ".part"
_DEFAULT_MB = 2048


class Cache:
    """Least recently used files go first. With a limit of 0 nothing is kept."""

    def __init__(self, directory: Path, limit: int) -> None:
        self.directory, self.limit = directory, limit
        self._lock = threading.Lock()
        self._fetching: dict[str, threading.Lock] = {}

    def _temporary(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory.chmod(0o700)
        handle, name = tempfile.mkstemp(dir=self.directory, suffix=_PART)
        os.close(handle)
        return Path(name)

    def get(self, file_id: str, md5: str, fetch: Callable[[Path], None]) -> Path:
        """The file's path; call `done` with it after use."""
        if self.limit <= 0:
            path = self._temporary()
            try:
                fetch(path)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
            return path
        name = hashlib.sha256(f"{file_id}\0{md5}".encode()).hexdigest()
        path = self.directory / name
        with self._lock:
            lock = self._fetching.setdefault(name, threading.Lock())
        with lock:
            try:
                os.utime(path)
                return path
            except FileNotFoundError:
                pass
            part = self._temporary()
            try:
                fetch(part)
                part.replace(path)
            finally:
                part.unlink(missing_ok=True)
        self._trim(keep=path)
        return path

    def done(self, path: Path) -> None:
        if self.limit <= 0:
            path.unlink(missing_ok=True)

    def _trim(self, keep: Path) -> None:
        with self._lock:
            held = []
            for path in self.directory.iterdir():
                if path.suffix != _PART:
                    stat = path.stat()
                    held.append((stat.st_mtime_ns, stat.st_size, path))
            total = sum(size for _, size, _ in held)
            for _, size, path in sorted(held):
                if total <= self.limit:
                    break
                if path != keep:
                    path.unlink(missing_ok=True)
                    total -= size


def default_cache() -> Cache:
    base = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache")
    directory = Path(os.environ.get("BAGPIPE_CACHE_DIR") or base / "bagpipe")
    megabytes = int(os.environ.get("BAGPIPE_CACHE_MB") or _DEFAULT_MB)
    return Cache(directory, megabytes * 1024 * 1024)
