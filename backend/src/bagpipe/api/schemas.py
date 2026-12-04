"""Request and response shapes."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt

from bagpipe.library.models import Tune

MAX_ID = 2**31 - 1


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
    book_id: int | None = Field(None, ge=1, le=MAX_ID)
    source: Literal["book", "loose", "unknown"] | None = None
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


def source_label(tune: Tune) -> str:
    book = tune.book
    if book is None:
        if tune.attribution == "loose":
            return "Loose sheet"
        name = tune.segments[0].page.source_name if tune.segments else "no file"
        return f"Unknown source - {name}"
    label = book.title
    if book.volume and "vol" not in label.lower():
        label += f" Vol. {book.volume}"
    if tune.printed_page_number:
        label += f", p. {tune.printed_page_number}"
    return label + (" (partial copy)" if book.is_partial else "")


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

    @classmethod
    def of(cls, tune: Tune) -> "Setting":
        values = {n: getattr(tune, n) for n in Setting.model_fields if n != "source"}
        return cls(**values, source=source_label(tune))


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
    id: int
    title: str
    editor: str | None
    volume: str | None
    is_partial: bool
    pages: list[str]  # printed page numbers held
