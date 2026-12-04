"""A stand-in for Claude, and a job over a stand-in for Drive."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bagpipe.extraction.analyze import AnalysisError, Attempt
from bagpipe.extraction.types import PageAnalysis, PageKind
from bagpipe.jobs.advance import advance
from bagpipe.jobs.state import Context
from bagpipe.library.db import local_user, make_engine, migrate
from bagpipe.library.models import Job, Page, Reading, Run, SourceFile, Tune
from bagpipe.storage.fake import FakeStorage
from bagpipe.storage.hashes import sha256_of
from tests.builders import region


def page_of(image: Path) -> int:
    """Prepared pages are named <sha>-<source page>."""
    return int(image.stem.rsplit("-", 1)[1])


def analysis(title: str) -> PageAnalysis:
    return PageAnalysis(
        kind=PageKind.MUSIC, printed_page_number=None, book_hint=None, tunes=[region(title)]
    )


@dataclass
class FakeReader:
    version: str = "v1"
    cost: float = 0.04
    fail: set[int] = field(default_factory=set)
    reads: list[int] = field(default_factory=list)
    raises: Exception | None = None
    says: Callable[[int], PageAnalysis] = lambda page: analysis(f"Tune {page}")

    def check(self) -> None:
        if self.raises:
            raise self.raises

    def read(self, image: Path) -> tuple[PageAnalysis, float]:
        if self.raises:
            raise self.raises
        page = page_of(image)
        self.reads.append(page)
        if page in self.fail:
            raise AnalysisError("unreadable", self.cost)
        return self.says(page), self.cost

    # Batches are added where they are tested.
    def submit(self, items: list[tuple[str, Path, str]]) -> str:
        raise NotImplementedError

    def ended(self, batch_id: str) -> bool:
        raise NotImplementedError

    def results(self, batch_id: str, images: dict[str, Path]) -> dict[str, Attempt]:
        raise NotImplementedError

    def cancel(self, batch_id: str) -> None:
        raise NotImplementedError


def make_pdf(path: Path, pages: int) -> Path:
    images = []
    for number in range(pages):
        image = Image.new("RGB", (300, 420), "white")
        draw = ImageDraw.Draw(image)
        for line in range(number + 3):
            draw.line((30, 60 + line * 12, 270, 60 + line * 12), fill="black", width=2)
        images.append(image)
    images[0].save(path, save_all=True, append_images=images[1:])
    return path


@dataclass
class World:
    engine: Engine
    user_id: int
    fake: FakeStorage
    reader: FakeReader
    folder: Path

    def session(self) -> Session:
        return Session(self.engine)

    @property
    def context(self) -> Context:
        return Context(self.session, self.user_id, lambda session: self.fake, self.reader)

    def add(
        self, pages: int = 2, *, limit: float = 10, batch: bool = False, name: str = "Reels.pdf"
    ) -> int:
        """A picked file and its waiting job."""
        self.folder.mkdir(exist_ok=True)
        path = self.folder / name
        if not path.is_file():  # a PDF made again would not have the same bytes
            make_pdf(path, pages)
        picked = self.fake.upload(path, name, None).file_id
        with self.session() as session, session.begin():
            run = Run(user_id=self.user_id, limit_usd=limit, batch=batch)
            session.add(run)
            session.flush()
            job = Job(
                user_id=self.user_id,
                run_id=run.id,
                kind="add",
                name=name,
                drive_file_id=picked,
                source_sha256=sha256_of(path),
                hint="loose",
                pages=list(range(1, pages + 1)),
                state="waiting",
            )
            session.add(job)
            session.flush()
            return job.id

    def run(self, job_id: int, steps: int = 100) -> None:
        for _ in range(steps):
            if advance(self.context, job_id) is None:
                return

    def job(self, job_id: int) -> Job:
        with self.session() as session:
            return session.get_one(Job, job_id)

    def tunes(self) -> list[Tune]:
        with self.session() as session:
            return list(session.scalars(select(Tune).order_by(Tune.title)))

    def rows(self) -> tuple[list[Page], list[Reading], list[SourceFile]]:
        with self.session() as session:
            return (
                list(session.scalars(select(Page).order_by(Page.source_page))),
                list(session.scalars(select(Reading).order_by(Reading.source_page))),
                list(session.scalars(select(SourceFile))),
            )

    def drive_files(self) -> list[tuple[str, str]]:
        """(folder name, content hash) of every file."""
        found = []
        for record in self.fake.root.glob("*.json"):
            content = self.fake.root / record.stem
            meta = self.fake._meta(record.stem)
            if content.is_file() and meta["parent"]:
                folder = self.fake._meta(meta["parent"])["name"]
                found.append((folder, hashlib.sha256(content.read_bytes()).hexdigest()))
        return found


def make_world(url: str, tmp_path: Path) -> World:
    migrate(url)
    engine = make_engine(url)
    with Session(engine) as session, session.begin():
        user_id = local_user(session)
    return World(
        engine, user_id, FakeStorage(tmp_path / "drive"), FakeReader(), tmp_path / "picked"
    )
