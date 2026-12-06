"""A throwaway library of made-up tunes, served for the browser tests.

uv run python -m tests.ui_server --port 8765 [--passcode "open sesame"] [--drive]

With --drive the files are in a stand-in for Google Drive, and the pages of three
exercises have been put in its trash. Claude is stood in for too, and there is a
new file to pick for each browser: "pick-desktop", "pick-tablet", "pick-phone".
"""

import argparse
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import httpx
import uvicorn
from PIL import Image, ImageDraw
from sqlalchemy import Engine, create_engine, make_url, select, text
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.extraction.split import write_outputs
from bagpipe.extraction.types import (
    Attribution,
    Book,
    Box,
    Confidence,
    Index,
    PageResult,
    Segment,
    Tune,
    TuneType,
)
from bagpipe.library.access import set_passcode
from bagpipe.library.db import database_url, local_user, make_engine, migrate
from bagpipe.library.load import load_output
from bagpipe.library.models import Page, StorageConnection
from bagpipe.storage.fake import FakeStorage
from bagpipe.storage.push import push
from bagpipe.storage.vault import seal
from tests.builders import page
from tests.jobs.support import FakeReader, analysis, make_pdf

BOOK = "Example Collection"


def _draw(path: Path, headings: list[tuple[str, float]]) -> None:
    """A page of staff lines with a title at the top of each box."""
    image = Image.new("RGB", (1200, 1700), "white")
    pen = ImageDraw.Draw(image)
    for title, top in headings:
        y = int(top * 1700) + 10
        pen.text((400, y), title, fill="black", font_size=48)
        for staff in range(3):
            for line in range(5):
                level = y + 90 + staff * 90 + line * 12
                pen.line((90, level, 1110, level), fill="black", width=2)
            for note in range(14):
                x = 130 + note * 70
                level = y + 90 + staff * 90 + (note % 5) * 12
                pen.ellipse((x, level - 7, x + 18, level + 7), fill="black")
    image.save(path, quality=90)


def _long_book(work: Path, sources: Path, results: list[PageResult], tunes: list[Tune]) -> None:
    """A PDF long enough to be a book: tunes on pages 3, 4 to 5, and 7."""
    # (title, type, pages of the file)
    entries = [
        ("Book Air", TuneType.SLOW_AIR, (3,)),
        ("The Long March", TuneType.MARCH, (4, 5)),
        ("Sample Reel", TuneType.REEL, (7,)),
    ]
    first = len(results)
    images = []
    for number in range(1, 13):
        image = work / f"{first + number:04d}.jpg"
        headings = [(title, 0.05) for title, _, at in entries if at[0] == number]
        _draw(image, headings or [(f"Page {number}", 0.05)])
        images.append(image)
    source = sources / f"{BOOK}.pdf"
    drawn = [Image.open(image) for image in images]
    drawn[0].save(source, save_all=True, append_images=drawn[1:])
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    for number, image in enumerate(images, 1):
        result = page(
            first + number,
            source.name,
            printed=str(number + 10),
            attribution=Attribution.BOOK,
            book_key="example",
            image_path=image,
        )
        result.page.source_page = number
        result.page.source_sha256 = digest
        results.append(result)
    for title, kind, at in entries:
        tunes.append(
            Tune(
                id=f"b{at[0]:04d}",
                segments=[
                    Segment(page_seq=first + n, box=Box(x0=0.05, y0=0.05, x1=0.95, y1=0.45))
                    for n in at
                ],
                title=title,
                composer=None,
                arranger=None,
                tune_type=kind,
                time_signature="2/4",
                parts=None,
                confidence=Confidence.HIGH,
                attribution=Attribution.BOOK,
                book_key="example",
                printed_page_number=str(at[0] + 10),
                flags=[],
            )
        )


def _library(folder: Path, sources: Path) -> Index:
    # (title, page, top of box, type, book)
    entries: list[tuple[str, int, float, TuneType, bool]] = [
        ("A Sample March", 1, 0.05, TuneType.MARCH, False),
        ("Sample Reel", 3, 0.05, TuneType.REEL, True),
        ("Sample Reel", 4, 0.05, TuneType.REEL, False),
    ]
    entries += [
        (f"Exercise {n:02}", 5 + n // 4, 0.03 + 0.24 * (n % 4), TuneType.JIG, False)
        for n in range(20)
    ]
    work = folder / ".work" / "pages"
    work.mkdir(parents=True)
    results: list[PageResult] = []
    for seq in range(1, 10):
        image = work / f"{seq:04d}.jpg"
        headings = [(title, top) for title, at, top, _, _ in entries if at == seq]
        _draw(image, headings or [("(continued)", 0.05)])
        in_book = seq == 3
        result = page(
            seq,
            f"sample{seq}.jpg",
            printed="12" if in_book else None,
            attribution=Attribution.BOOK if in_book else Attribution.LOOSE,
            book_key="example" if in_book else None,
            image_path=image,
        )
        result.page.source_page = 1
        source = sources / f"sample{seq}.jpg"
        # Trailing bytes keep two pages drawn alike from counting as one.
        source.write_bytes(image.read_bytes() + str(seq).encode())
        result.page.source_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
        results.append(result)
    tunes = []
    for number, (title, at, top, kind, in_book) in enumerate(entries, 1):
        height = 0.4 if at < 5 else 0.22
        segments = [Segment(page_seq=at, box=Box(x0=0.05, y0=top, x1=0.95, y1=top + height))]
        if title == "A Sample March":
            segments.append(Segment(page_seq=2, box=Box(x0=0.05, y0=0.05, x1=0.95, y1=0.45)))
        tunes.append(
            Tune(
                id=f"t{number:04d}",
                segments=segments,
                title=title,
                composer="A. Sample" if number < 4 else None,
                arranger=None,
                tune_type=kind,
                time_signature="6/8" if kind is TuneType.JIG else "2/4",
                parts=None,
                confidence=Confidence.HIGH,
                attribution=Attribution.BOOK if in_book else Attribution.LOOSE,
                book_key="example" if in_book else None,
                printed_page_number="12" if in_book else None,
                flags=[],
            )
        )
    _long_book(work, sources, results, tunes)
    book = Book(key="example", title=BOOK, editor=None, volume="1", is_partial=True)
    return Index(books=[book], pages=results, tunes=tunes, cost_usd=0)


def _to_drive(engine: Engine, user: int, sources: Path, temporary: Path) -> FakeStorage:
    fake = FakeStorage(temporary / "drive")
    push(lambda: Session(engine), user, fake, [sources])
    config = temporary / "config"
    config.mkdir(exist_ok=True)
    (config / "google.json").write_text(
        '{"client_id": "i", "client_secret": "s", "api_key": "k", "app_id": "1"}'
    )
    for browser in ("desktop", "tablet", "phone"):
        new = make_pdf(temporary / f"{browser}.pdf", 2)
        new.write_bytes(new.read_bytes() + f"%{browser}".encode())  # each its own file
        # Known ids, which the stubbed picker hands back.
        meta = {"name": f"New {browser} tunes.pdf", "parent": None, "trashed": False}
        fake._write(f"pick-{browser}", meta)
        shutil.copyfile(new, fake.root / f"pick-{browser}")
    with Session(engine) as session, session.begin():
        session.add(StorageConnection(user_id=user, provider="google", refresh_token=seal("r")))
        for seq in (5, 6, 7):  # one for each browser the tests run in
            page = session.scalars(select(Page).where(Page.seq == seq)).one()
            fake.trash(page.image_file_id or "")
    shutil.rmtree(temporary / "library")
    return fake


def _google(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"access_token": "short", "expires_in": 3600})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--passcode")
    parser.add_argument("--drive", action="store_true")
    args = parser.parse_args()

    server = make_url(database_url())
    name = f"bagpipe_ui_{args.port}"
    admin = create_engine(server.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {name}"))
    admin.dispose()
    url = server.set(database=name).render_as_string(hide_password=False)
    migrate(url)
    engine = make_engine(url)
    with tempfile.TemporaryDirectory() as temporary:
        # Never this machine's own settings or cache.
        os.environ["BAGPIPE_CONFIG_DIR"] = str(Path(temporary) / "config")
        os.environ["BAGPIPE_CACHE_DIR"] = str(Path(temporary) / "cache")
        os.environ["BAGPIPE_WORK_DIR"] = str(Path(temporary) / "work")
        folder = Path(temporary) / "library"
        sources = Path(temporary) / "sources"
        sources.mkdir()
        write_outputs(_library(folder, sources), folder)
        with Session(engine) as session, session.begin():
            user = local_user(session)
            load_output(session, user, folder)
            if args.passcode:
                set_passcode(session, user, args.passcode)
        if args.drive:
            fake = _to_drive(engine, user, sources, Path(temporary))
            app = create_app(
                engine,
                storage=lambda session: fake,
                reader=FakeReader(says=lambda page: analysis(f"Fresh Tune {page}")),
                config_http=httpx.Client(transport=httpx.MockTransport(_google)),
            )
        else:
            app = create_app(engine, require_passcode=bool(args.passcode))
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
