"""Models shared by every extraction step."""

from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TuneType(StrEnum):
    MARCH = "march"
    RETREAT_MARCH = "retreat_march"
    STRATHSPEY = "strathspey"
    REEL = "reel"
    JIG = "jig"
    HORNPIPE = "hornpipe"
    SLOW_AIR = "slow_air"
    PIOBAIREACHD = "piobaireachd"
    WALTZ = "waltz"
    POLKA = "polka"
    OTHER = "other"


class PageKind(StrEnum):
    COVER = "cover"
    TITLE = "title"
    INDEX = "index"
    MUSIC = "music"
    OTHER = "other"


class Attribution(StrEnum):
    BOOK = "book"
    LOOSE = "loose"
    UNKNOWN = "unknown"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Box(Model):
    """A rectangle as fractions (0..1) of the page."""

    x0: float
    y0: float
    x1: float
    y1: float


class TuneRegion(Model):
    box: Box
    title: str | None
    alt_titles: list[str] = []
    composer: str | None
    arranger: str | None
    tune_type: TuneType | None
    time_signature: str | None
    continues_from_previous: bool
    continues_on_next: bool
    confidence: Confidence


class BookHint(Model):
    title: str | None
    editor: str | None
    volume: str | None


class PageAnalysis(Model):
    kind: PageKind
    printed_page_number: str | None
    book_hint: BookHint | None
    tunes: list[TuneRegion]
    flags: list[str] = []


class Page(Model):
    seq: int
    source_name: str
    source_page: int
    image_path: Path
    source_sha256: str = ""


class Book(Model):
    key: str
    title: str
    editor: str | None
    volume: str | None
    is_partial: bool


class PageResult(Model):
    page: Page
    analysis: PageAnalysis | None
    error: str | None
    attribution: Attribution
    book_key: str | None


class Segment(Model):
    page_seq: int
    box: Box


class Tune(Model):
    id: str
    segments: list[Segment]
    title: str
    alt_titles: list[str] = []
    composer: str | None
    arranger: str | None
    tune_type: TuneType | None
    time_signature: str | None
    parts: int | None  # filled in by a person; automatic counting was unreliable
    confidence: Confidence
    attribution: Attribution
    book_key: str | None
    printed_page_number: str | None
    flags: list[str]
    file: str | None = None


class Index(Model):
    books: list[Book]
    pages: list[PageResult]
    tunes: list[Tune]
    cost_usd: float
