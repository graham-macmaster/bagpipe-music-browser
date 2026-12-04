"""Read one page image with Claude."""

import base64
import io
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anthropic
from PIL import Image
from pydantic import ValidationError

from bagpipe.extraction.cost import (
    BATCH_DISCOUNT,
    ESCALATION_MODEL,
    FIRST_PASS_MODEL,
    PRICES,
    usage_cost,
)
from bagpipe.extraction.types import (
    BookHint,
    Box,
    Confidence,
    Model,
    PageAnalysis,
    PageKind,
    TuneRegion,
    TuneType,
)

MAX_LONG_EDGE = 2576
# The API downscales anything above this many 28px patches, which would break
# the 1:1 mapping between returned pixel coordinates and the image we sent.
MAX_PATCHES = 4784
PATCH = 28
MIN_BOX_SIDE = 0.02

# Errors that would fail every page alike, so they must stop the run.
_FATAL = (
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
)

INSTRUCTIONS = """\
This image is one page of Highland bagpipe music: a printed book, a photocopy, a
band sheet or a handwritten manuscript. The image is {width} x {height} pixels.

Report what is on the page.

kind: cover, title, index, music or other.
printed_page_number: the page number printed on the page.
book_hint: the book's title, editor and volume, only from visible evidence such
as a cover, title page or running header or footer, including a collection name
printed at the foot of a page. Use null for loose or
handwritten sheets and whenever the page does not show which book it is from.

tunes: one entry per tune, top to bottom. Empty for pages without music.
- box: pixel coordinates (x0, y0 top-left; x1, y1 bottom-right) of one region
  covering the whole tune, from its title through its last staff, including
  composer lines and part endings.
- title, composer, arranger: as printed. Leave "continued" out of a title.
- alt_titles: other titles printed for the same tune, such as a translation or
  subtitle in brackets under the title. Not dedications, notes or section headings.
- tune_type: march, retreat_march, strathspey, reel, jig, hornpipe, slow_air,
  piobaireachd, waltz, polka or other.
- time_signature: such as 2/4, 6/8, 3/4, 4/4 or 9/8. Write C as 4/4 and cut
  common time as 2/2.
- continues_from_previous: true if the tune started on an earlier page.
- continues_on_next: true if the tune is cut off by the end of this page.
  A continuation with no title of its own has a null title.
  Tunes often run over several pages. Music at the top of a page with no tune
  title above it, or headed "continued", carries on an earlier tune.
  Section headings are part of a tune and are never titles: Urlar, Ground,
  Doubling, Thumb Variation, Siubhal, Dithis, Variation 1, Taorludh, Leumluath,
  Crunluath, A Mach and the like. They never start a new region. A page that
  opens with such a heading and no tune title is a continuation, as is any notes
  or key to the playing of its movements at the end of the tune.
- confidence: low if the boundaries or title are doubtful or the page is hard to
  read, medium if other details are doubtful, otherwise high.

Report only what is printed or evident from the music. Use null otherwise; do
not supply a composer or title from your own knowledge of the tune.
"""


class _PixelBox(Model):
    x0: float
    y0: float
    x1: float
    y1: float


class _WireRegion(Model):
    box: _PixelBox
    title: str | None
    alt_titles: list[str]
    composer: str | None
    arranger: str | None
    tune_type: TuneType | None
    time_signature: str | None
    continues_from_previous: bool
    continues_on_next: bool
    confidence: Confidence


class _WirePage(Model):
    kind: PageKind
    printed_page_number: str | None
    book_hint: BookHint | None
    tunes: list[_WireRegion]


class AnalysisError(Exception):
    def __init__(self, message: str, cost_usd: float = 0.0) -> None:
        super().__init__(message)
        self.cost_usd = cost_usd


@dataclass
class Attempt:
    analysis: PageAnalysis | None
    cost_usd: float
    problem: str | None = None

    @property
    def doubtful(self) -> bool:
        if self.analysis is None:
            return True
        return (
            any(t.confidence is Confidence.LOW for t in self.analysis.tunes)
            or "invalid_box" in self.analysis.flags
            or (self.analysis.kind is PageKind.MUSIC and not self.analysis.tunes)
        )


def _encode(image_path: Path) -> tuple[str, int, int]:
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
    scale = min(1.0, MAX_LONG_EDGE / max(image.size))
    while True:
        width, height = round(image.width * scale), round(image.height * scale)
        if math.ceil(width / PATCH) * math.ceil(height / PATCH) <= MAX_PATCHES:
            break
        scale *= 0.98
    if (width, height) != image.size:
        image = image.resize((width, height), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return base64.standard_b64encode(buffer.getvalue()).decode("ascii"), width, height


def _to_analysis(wire: _WirePage, width: int, height: int) -> PageAnalysis:
    def clamp(value: float) -> float:
        return min(1.0, max(0.0, value))

    tunes: list[TuneRegion] = []
    flags: list[str] = []
    for region in wire.tunes:
        box = Box(
            x0=clamp(region.box.x0 / width),
            y0=clamp(region.box.y0 / height),
            x1=clamp(region.box.x1 / width),
            y1=clamp(region.box.y1 / height),
        )
        if box.x1 - box.x0 < MIN_BOX_SIDE or box.y1 - box.y0 < MIN_BOX_SIDE:
            flags.append("invalid_box")
            continue
        tunes.append(TuneRegion(box=box, **region.model_dump(exclude={"box"})))
    return PageAnalysis(
        kind=wire.kind,
        printed_page_number=wire.printed_page_number,
        book_hint=wire.book_hint,
        tunes=tunes,
        flags=sorted(set(flags)),
    )


def combine(first: Attempt, second: Attempt | None) -> tuple[PageAnalysis, float]:
    """The reading to keep of one page, and what both attempts cost."""
    if second is None:
        if first.analysis is None:
            raise AnalysisError(first.problem or "unusable reply", first.cost_usd)
        return first.analysis, first.cost_usd
    spent = first.cost_usd + second.cost_usd
    best = second if second.analysis is not None else first
    if best.analysis is None:
        raise AnalysisError(second.problem or "unusable reply", spent)
    analysis = best.analysis
    if best.doubtful:
        analysis = analysis.model_copy(update={"flags": [*analysis.flags, "needs_review"]})
    return analysis, spent


def _request(model: str, data: str, width: int, height: int) -> dict[str, Any]:
    return {
        "model": model,
        "max_tokens": 16000,
        "thinking": {"type": "adaptive"},
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": anthropic.transform_schema(_WirePage)},
        },
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/jpeg", "data": data},
                    },
                    {"type": "text", "text": INSTRUCTIONS.format(width=width, height=height)},
                ],
            }
        ],
    }


def _attempt_from(
    response: Any, model: str, width: int, height: int, discount: float = 1.0
) -> Attempt:
    served_by = response.model if response.model in PRICES else model
    cost = usage_cost(served_by, response.usage.input_tokens, response.usage.output_tokens)
    cost *= discount
    if response.stop_reason != "end_turn":
        return Attempt(None, cost, f"model stopped early: {response.stop_reason}")
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        wire = _WirePage.model_validate_json(text)
    except ValidationError:
        return Attempt(None, cost, "model reply did not match the schema")
    return Attempt(_to_analysis(wire, width, height), cost)


class PageAnalyzer:
    def __init__(
        self,
        client: anthropic.Anthropic,
        model: str = FIRST_PASS_MODEL,
        escalation_model: str = ESCALATION_MODEL,
        *,
        stop_on: tuple[type[Exception], ...] = (),
    ) -> None:
        """`stop_on` errors in the first pass are raised, not blamed on the page."""
        for name in (model, escalation_model):
            if name not in PRICES:
                raise ValueError(f"no price known for model {name}")
        self.client = client
        self.raised: tuple[type[Exception], ...] = _FATAL + stop_on
        self.model = model
        self.escalation_model = escalation_model

    @property
    def fingerprint(self) -> str:
        return f"{self.model}|{self.escalation_model}|{INSTRUCTIONS}"

    def params(self, image_path: Path, model: str) -> dict[str, Any]:
        """The request for one page, as the Batches API takes it."""
        return _request(model, *_encode(image_path))

    def parse(self, model: str, message: Any, image_path: Path, *, batch: bool) -> Attempt:
        _, width, height = _encode(image_path)
        return _attempt_from(message, model, width, height, BATCH_DISCOUNT if batch else 1.0)

    def analyze(self, image_path: Path) -> tuple[PageAnalysis, float]:
        data, width, height = _encode(image_path)
        try:
            first = self._attempt(self.model, data, width, height)
        except self.raised:
            raise
        except anthropic.APIError as error:
            raise AnalysisError(f"API error: {error}") from error
        if first.analysis is not None and not first.doubtful:
            return combine(first, None)

        try:
            second = self._attempt(self.escalation_model, data, width, height)
        except _FATAL:
            raise
        except anthropic.APIError as error:
            second = Attempt(None, 0.0, f"API error: {error}")
        return combine(first, second)

    def _attempt(self, model: str, data: str, width: int, height: int) -> Attempt:
        response = self.client.beta.messages.create(
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            **_request(model, data, width, height),
        )
        return _attempt_from(response, model, width, height)
