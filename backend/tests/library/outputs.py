"""Write real extraction output folders for loader tests."""

from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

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
)
from bagpipe.library.load import LoadReport, load_output
from bagpipe.library.models import Tune as TuneRow
from tests.builders import page


@dataclass
class T:
    title: str
    page: int = 1
    composer: str | None = None
    tune_type: str | None = None
    time_signature: str | None = None
    y: float = 0.1
    alt: tuple[str, ...] = ()


def make_output(
    out: Path,
    tunes: list[T],
    *,
    pages: int | None = None,
    sources: dict[int, str] | None = None,
    book: str | None = None,
    printed: dict[int, str] | None = None,
    failed: tuple[int, ...] = (),
) -> Path:
    """`sources` names the file each page came from; the name doubles as its hash."""
    count = pages or max((t.page for t in tunes), default=1)
    work = out / ".work" / "pages"
    work.mkdir(parents=True, exist_ok=True)
    results: list[PageResult] = []
    for seq in range(1, count + 1):
        image = work / f"{seq:04d}.jpg"
        Image.new("RGB", (200, 300), "white").save(image)
        name = (sources or {}).get(seq, f"page{seq}.jpg")
        result = page(
            seq,
            name,
            printed=(printed or {}).get(seq),
            error="unreadable" if seq in failed else None,
            attribution=Attribution.BOOK if book else Attribution.LOOSE,
            book_key=book,
            image_path=image,
        )
        result.page.source_page = 1
        result.page.source_sha256 = f"sha-{name}"
        results.append(result)
    index = Index(
        books=[Book(key=book, title=book, editor=None, volume=None, is_partial=False)]
        if book
        else [],
        pages=results,
        tunes=[
            Tune(
                id=f"t{n:04d}",
                segments=[Segment(page_seq=t.page, box=Box(x0=0.1, y0=t.y, x1=0.9, y1=t.y + 0.2))],
                title=t.title,
                alt_titles=list(t.alt),
                composer=t.composer,
                arranger=None,
                tune_type=t.tune_type,
                time_signature=t.time_signature,
                parts=None,
                confidence=Confidence.HIGH,
                attribution=Attribution.BOOK if book else Attribution.LOOSE,
                book_key=book,
                printed_page_number=(printed or {}).get(t.page),
                flags=[],
            )
            for n, t in enumerate(tunes, 1)
        ],
        cost_usd=0.1,
    )
    write_outputs(index, out)
    return out


def load(session: Session, user_id: int, out: Path) -> LoadReport:
    report = load_output(session, user_id, out)
    session.commit()
    return report


def rows(session: Session, user_id: int) -> list[TuneRow]:
    query = select(TuneRow).where(TuneRow.user_id == user_id).order_by(TuneRow.id)
    return list(session.scalars(query))
