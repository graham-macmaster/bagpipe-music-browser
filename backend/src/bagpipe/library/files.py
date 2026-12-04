"""A page image or tune PDF, wherever it is."""

from collections.abc import Callable
from pathlib import Path

from sqlalchemy.orm import Session

from bagpipe.library.models import Page, Tune
from bagpipe.storage.base import Missing, Storage
from bagpipe.storage.cache import Cache
from bagpipe.storage.layout import local_file


class Files:
    """Stored files come through the cache; others from the folder they were loaded from.

    Storage is only asked for when the cache lacks a file, so that cached music
    shows when offline or disconnected. Call `done` with each path after use.
    """

    def __init__(self, storage: Callable[[Session], Storage], cache: Cache) -> None:
        self._storage, self._cache = storage, cache

    def _stored(self, session: Session, file_id: str, md5: str) -> Path:
        return self._cache.get(
            file_id, md5, lambda to: self._storage(session).download(file_id, to)
        )

    def _find(
        self,
        session: Session,
        file_id: str | None,
        md5: str | None,
        root: str,
        relative: str | None,
    ) -> Path:
        if file_id and md5:
            return self._stored(session, file_id, md5)
        path = local_file(root, relative)
        if path is None:
            raise Missing("file is no longer available")
        return path

    def page_image(self, session: Session, page: Page) -> Path:
        return self._find(
            session, page.image_file_id, page.image_md5, page.parent.root_path, page.image_path
        )

    def tune_pdf(self, session: Session, tune: Tune) -> Path:
        return self._find(
            session, tune.pdf_file_id, tune.pdf_md5, tune.parent.root_path, tune.file_path
        )

    def has_pdf(self, tune: Tune) -> bool:
        """Without fetching it."""
        if tune.pdf_file_id and tune.pdf_md5:
            return True
        return local_file(tune.parent.root_path, tune.file_path) is not None

    def done(self, path: Path) -> None:
        if path.parent == self._cache.directory:
            self._cache.done(path)
