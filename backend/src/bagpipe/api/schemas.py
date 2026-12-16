"""Request and response shapes."""

from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt

from bagpipe.library.models import Tune
from bagpipe.library.shelf import ShelfBook

MAX_ID = 2**31 - 1
BOOK_ID = r"^[0-9a-f]{64}$"


def no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("text cannot contain NUL")
    return value


Text = Annotated[str, Field(max_length=200), AfterValidator(no_nul)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchParams(Request):
    q: Text = ""
    composer: Text | None = None
    composer_exact: Text | None = None
    tune_type: Text | None = None
    time_signature: Text | None = None
    parts: int | None = Field(None, ge=1, le=MAX_ID)
    book_id: str | None = Field(None, pattern=BOOK_ID)
    source: Literal["book", "loose"] | None = None
    reviewed: bool | None = None
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0, le=MAX_ID)


class TunePatch(Request):
    """Only the fields present are changed; values are checked by the library."""

    title: str | None = None
    alt_titles: list[str] | None = None
    composer: str | None = None
    arranger: str | None = None
    tune_type: str | None = None
    time_signature: str | None = None
    parts: StrictInt | None = None
    reviewed: StrictBool | None = None


class IdentityChoice(Request):
    identity_id: int | None = Field(ge=1, le=MAX_ID)


class BookRef(BaseModel):
    """Where a tune is on the shelf: the page of the file it starts on."""

    id: str
    page: int


def _place(tune: Tune, shelf: Mapping[str, ShelfBook]) -> tuple[str, BookRef | None]:
    page = tune.segments[0].page if tune.segments else None
    book = shelf.get(page.source_sha256) if page else None
    if page is None or book is None:
        return "Loose sheet", None
    label = f"{book.name}, p. {page.source_page}"
    if page.printed_page_number and page.printed_page_number != str(page.source_page):
        label += f" (printed {page.printed_page_number})"
    return label, BookRef(id=book.id, page=page.source_page)


class Setting(BaseModel):
    id: int
    identity_id: int
    title: str
    alt_titles: list[str]
    composer: str | None
    arranger: str | None
    tune_type: str | None
    time_signature: str | None
    parts: int | None
    reviewed: bool
    flags: list[str]
    source: str
    book: BookRef | None

    @classmethod
    def of(cls, tune: Tune, shelf: Mapping[str, ShelfBook]) -> "Setting":
        derived = ("source", "book")
        values = {n: getattr(tune, n) for n in Setting.model_fields if n not in derived}
        source, book = _place(tune, shelf)
        return cls(**values, source=source, book=book)


class Result(BaseModel):
    identity_id: int
    title: str
    composer: str | None
    tune_type: str | None
    setting_count: int
    settings: list[Setting]


class Results(BaseModel):
    total: int
    results: list[Result]


class SegmentOut(BaseModel):
    page_id: int
    box: tuple[float, float, float, float]
    # What to show of the page, and its pixel size; None if the image cannot be read.
    crop: tuple[float, float, float, float] | None
    size: tuple[int, int] | None
    # Box, crop and size are of the page after turning it this far clockwise.
    rotation: int = 0


class Suggestion(BaseModel):
    id: int
    identity_id: int
    title: str
    composer: str | None
    score: float


class TuneDetail(Setting):
    segments: list[SegmentOut]
    suggestions: list[Suggestion]
    settings: list[Setting]  # every setting of this tune, this one included
    pdf_available: bool
    # Why the sheet music cannot be shown, if it cannot.
    problem: Literal["missing", "reconnect", "offline"] | None
    rebuildable: bool  # a copy of the source file is in storage
    flag: str | None  # the note of a "this is wrong" mark; None if not marked


class BookOut(BaseModel):
    id: str
    name: str
    pages: int
    tunes: int


class BookTune(BaseModel):
    id: int
    title: str
    box: tuple[float, float, float, float]


class BookPage(BaseModel):
    page_id: int
    number: int  # the page of the file
    printed: str | None
    rotation: int = 0
    tunes: list[BookTune]


class BookDetail(BaseModel):
    id: str
    name: str
    pages: list[BookPage]


class NewRotation(Request):
    rotation: Literal[0, 90, 180, 270]


class NewName(Request):
    name: Text
