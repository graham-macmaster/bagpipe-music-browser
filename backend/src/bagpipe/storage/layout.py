"""Where the app puts its files in the user's storage."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.extraction.split import safe_name
from bagpipe.extraction.types import Attribution
from bagpipe.library.models import Book, StorageFolder
from bagpipe.storage.base import Missing, Storage

TOP = "Bagpipe Music Browser"
SOURCES = f"{TOP}/Sources"
BACKUPS = f"{TOP}/Backups"


def music_folder(attribution: str, book: Book | None, kind: str) -> str:
    """`kind` is "pages" or "tunes"."""
    if attribution == Attribution.LOOSE:
        return f"{TOP}/Loose Sheets/{kind}"
    if book is None:
        return f"{TOP}/Unknown/{kind}"
    name = f"{book.title} - Vol {book.volume}" if book.volume else book.title
    return f"{TOP}/Books/{safe_name(name)}/{kind}"


class Folders:
    """The app's folders, remembered by id so that the user may move or rename them."""

    def __init__(self, session: Session, user_id: int, storage: Storage) -> None:
        self._session, self._user, self._storage = session, user_id, storage
        self._checked: dict[str, str] = {}

    def get(self, path: str) -> str:
        """The folder's id, making it if needed. Commits what it records."""
        if path in self._checked:
            return self._checked[path]
        above, _, name = path.rpartition("/")
        row = self._session.scalar(
            select(StorageFolder).where(
                StorageFolder.user_id == self._user, StorageFolder.path == path
            )
        )
        if row:
            try:
                self._storage.info(row.file_id)
                self._checked[path] = row.file_id
                return row.file_id
            except Missing:
                pass
        parent = self.get(above) if above else None
        # Adopt one made before, such as by a run that stopped before recording it.
        found = [f for f in self._storage.find(name, parent) if not f.md5]
        file_id = found[0].file_id if found else self._storage.create_folder(name, parent)
        if row is None:
            row = StorageFolder(user_id=self._user, path=path)
            self._session.add(row)
        row.file_id = file_id
        self._session.commit()
        self._checked[path] = file_id
        return file_id


def local_file(root: str, relative: str | None) -> Path | None:
    """A file that is really there, inside an import folder and never outside it."""
    if not relative:
        return None
    folder = Path(root).resolve()
    path = (folder / relative).resolve()
    return path if path.is_relative_to(folder) and path.is_file() else None
