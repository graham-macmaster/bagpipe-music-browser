"""A loaded library with real source files, for storage tests."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bagpipe.library.db import local_user, make_engine, migrate
from bagpipe.library.models import Page, SourceFile, Tune
from bagpipe.storage.fake import FakeStorage
from tests.library.outputs import T, load, make_output

TUNES = [T("A March", page=1), T("A Reel", page=2)]


@dataclass
class Library:
    engine: Engine
    user_id: int
    out: Path
    sources: Path
    fake: FakeStorage

    def session(self) -> Session:
        return Session(self.engine)

    def pages(self) -> list[Page]:
        with self.session() as session:
            return list(session.scalars(select(Page).order_by(Page.seq)))

    def tunes(self) -> list[Tune]:
        with self.session() as session:
            return list(session.scalars(select(Tune).order_by(Tune.id)))

    def copies(self) -> list[SourceFile]:
        with self.session() as session:
            return list(session.scalars(select(SourceFile).order_by(SourceFile.name)))

    def path_of(self, file_id: str) -> str:
        parts = []
        current: str | None = file_id
        while current:
            meta = self.fake._meta(current)
            parts.append(meta["name"])
            current = meta["parent"]
        return "/".join(reversed(parts))

    def every_path(self) -> list[str]:
        return sorted(self.path_of(p.stem) for p in self.fake.root.glob("*.json"))


def make_library(url: str, tmp_path: Path, change: Callable[[Path], None] | None = None) -> Library:
    """Two pages, two tunes, loaded; the sources are still in `sources`."""
    migrate(url)
    engine = make_engine(url)
    sources = tmp_path / "scans"
    (sources / "more").mkdir(parents=True)
    files = {"page1.jpg": sources / "page1.jpg", "page2.jpg": sources / "more" / "renamed.jpg"}
    for shade, path in enumerate(files.values()):
        Image.new("RGB", (200, 300), (250 - shade, 250, 250)).save(path)
    out = make_output(tmp_path / "out", TUNES)
    index = out / "index.json"
    text = index.read_text()
    for name, path in files.items():
        text = text.replace(f'"sha-{name}"', f'"{hashlib.sha256(path.read_bytes()).hexdigest()}"')
    index.write_text(text)
    if change:
        change(out)
    with Session(engine) as session:
        user_id = local_user(session)
        load(session, user_id, out)
    return Library(engine, user_id, out, sources, FakeStorage(tmp_path / "drive"))
