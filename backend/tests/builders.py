"""Short constructors for extraction models used across tests."""

from pathlib import Path

from bagpipe.extraction.types import (
    Attribution,
    BookHint,
    Box,
    Confidence,
    Page,
    PageAnalysis,
    PageKind,
    PageResult,
    TuneRegion,
)


def region(
    title: str | None = "Tune",
    *,
    y: float = 0.1,
    from_prev: bool = False,
    on_next: bool = False,
    composer: str | None = None,
    confidence: Confidence = Confidence.HIGH,
) -> TuneRegion:
    return TuneRegion(
        box=Box(x0=0.1, y0=y, x1=0.9, y1=y + 0.2),
        title=title,
        composer=composer,
        arranger=None,
        tune_type=None,
        time_signature=None,
        parts=None,
        continues_from_previous=from_prev,
        continues_on_next=on_next,
        confidence=confidence,
    )


def page(
    seq: int,
    source: str = "a.pdf",
    *,
    hint: str | None = None,
    volume: str | None = None,
    printed: str | None = None,
    tunes: list[TuneRegion] | None = None,
    flags: list[str] | None = None,
    error: str | None = None,
    attribution: Attribution = Attribution.UNKNOWN,
    book_key: str | None = None,
    image_path: Path = Path("x.jpg"),
) -> PageResult:
    analysis = None
    if error is None:
        analysis = PageAnalysis(
            kind=PageKind.MUSIC,
            printed_page_number=printed,
            book_hint=BookHint(title=hint, editor=None, volume=volume) if hint else None,
            tunes=tunes or [],
            flags=flags or [],
        )
    return PageResult(
        page=Page(seq=seq, source_name=source, source_page=seq, image_path=image_path),
        analysis=analysis,
        error=error,
        attribution=attribution,
        book_key=book_key,
    )
