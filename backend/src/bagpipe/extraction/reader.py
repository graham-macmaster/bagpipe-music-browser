"""Claude as the background jobs use it, one page at a time or in batches."""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol, cast

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

from bagpipe.extraction import normalize
from bagpipe.extraction.analyze import Attempt, PageAnalyzer
from bagpipe.extraction.types import PageAnalysis

_NO_CREDENTIALS = "Could not resolve authentication method"
# Failures that say nothing about the page: wait, and try it again.
_TRANSIENT = (
    anthropic.APIConnectionError,
    anthropic.RateLimitError,
    anthropic.InternalServerError,
)


class Unavailable(Exception):
    """Claude cannot be used just now."""


def reading_version(fingerprint: str) -> str:
    """Changes whenever the same source page could be read differently."""
    return hashlib.sha256(f"{normalize.PREPARATION}|{fingerprint}".encode()).hexdigest()[:12]


class Reader(Protocol):
    @property
    def version(self) -> str: ...

    def check(self) -> None:
        """Raise Unavailable if reading could not work. Costs nothing."""
        ...

    def read(self, image: Path) -> tuple[PageAnalysis, float]: ...

    def submit(self, items: list[tuple[str, Path, str]]) -> str:
        """Send (custom id, page image, model) as one batch, and give its id."""
        ...

    def ended(self, batch_id: str) -> bool: ...

    def results(self, batch_id: str, images: dict[str, Path]) -> dict[str, Attempt]:
        """By custom id: "-1" ids are first passes, "-2" second."""
        ...

    def cancel(self, batch_id: str) -> None: ...


@contextmanager
def _calling() -> Iterator[None]:
    try:
        yield
    except anthropic.AnthropicError as error:
        raise Unavailable(f"Claude: {error}") from error
    except TypeError as error:
        if _NO_CREDENTIALS not in str(error):
            raise
        raise Unavailable(
            "no Claude credentials; run `ant auth login` or set ANTHROPIC_API_KEY"
        ) from error


class ClaudeReader:
    def __init__(self, client: anthropic.Anthropic) -> None:
        self._client = client
        self._analyzer = PageAnalyzer(client, stop_on=_TRANSIENT)

    @property
    def version(self) -> str:
        return reading_version(self._analyzer.fingerprint)

    def check(self) -> None:
        with _calling():
            self._client.models.retrieve(self._analyzer.model)

    def read(self, image: Path) -> tuple[PageAnalysis, float]:
        with _calling():
            return self._analyzer.analyze(image)

    def submit(self, items: list[tuple[str, Path, str]]) -> str:
        requests = [
            Request(
                custom_id=custom_id,
                params=cast(MessageCreateParamsNonStreaming, self._analyzer.params(image, model)),
            )
            for custom_id, image, model in items
        ]
        with _calling():
            return self._client.messages.batches.create(requests=requests).id

    def ended(self, batch_id: str) -> bool:
        with _calling():
            return self._client.messages.batches.retrieve(batch_id).processing_status == "ended"

    def results(self, batch_id: str, images: dict[str, Path]) -> dict[str, Attempt]:
        found: dict[str, Attempt] = {}
        with _calling():
            for entry in self._client.messages.batches.results(batch_id):
                image = images.get(entry.custom_id)
                if image is None:
                    continue
                if entry.result.type != "succeeded":
                    problem = f"batch request {entry.result.type}"
                    found[entry.custom_id] = Attempt(None, 0.0, problem)
                    continue
                second = entry.custom_id.endswith("-2")
                model = self._analyzer.escalation_model if second else self._analyzer.model
                found[entry.custom_id] = self._analyzer.parse(
                    model, entry.result.message, image, batch=True
                )
        return found

    def cancel(self, batch_id: str) -> None:
        with _calling():
            self._client.messages.batches.cancel(batch_id)
