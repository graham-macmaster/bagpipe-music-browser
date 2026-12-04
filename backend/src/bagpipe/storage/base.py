"""Cloud storage as the app sees it, whoever provides it."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol


class StorageError(Exception):
    pass


class AuthLapsed(StorageError):
    """The sign-in no longer works; the user must connect again."""


class Unreachable(StorageError):
    """Offline, or the provider is not answering properly."""


class Missing(StorageError):
    """No such file, or the user has put it in the trash."""


class Full(StorageError):
    pass


@dataclass(frozen=True)
class Uploaded:
    file_id: str
    md5: str


@dataclass(frozen=True)
class Info:
    file_id: str
    name: str
    md5: str  # empty for folders
    modified: datetime


class Storage(Protocol):
    """A user's own cloud storage. A parent of None is the top of it."""

    def create_folder(self, name: str, parent: str | None) -> str: ...

    def upload(
        self, path: Path, name: str, parent: str | None, file_id: str | None = None
    ) -> Uploaded:
        """Replace `file_id`'s content, or create a file if it is gone or not given."""
        ...

    def find(self, name: str, parent: str | None) -> list[Info]: ...

    def list(self, parent: str) -> "list[Info]":
        """What is in a folder."""
        ...

    def info(self, file_id: str) -> Info: ...

    def download(self, file_id: str, to: Path) -> None: ...

    def delete(self, file_id: str) -> None: ...
