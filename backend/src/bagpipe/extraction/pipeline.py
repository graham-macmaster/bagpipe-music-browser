"""Run every extraction step over a set of source files."""

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from bagpipe.extraction.analyze import AnalysisError
from bagpipe.extraction.assemble import assemble_tunes
from bagpipe.extraction.books import SourceHint, attribute_books
from bagpipe.extraction.cost import estimate_cost
from bagpipe.extraction.ingest import ingest, render_page
from bagpipe.extraction.normalize import normalize_page
from bagpipe.extraction.types import (
    Attribution,
    Index,
    Model,
    Page,
    PageAnalysis,
    PageResult,
)


class Analyzer(Protocol):
    @property
    def fingerprint(self) -> str:
        """Changes whenever the same image could be read differently."""
        ...

    def analyze(self, image_path: Path) -> tuple[PageAnalysis, float]: ...


class BudgetExceeded(Exception):
    pass


class _Cached(Model):
    analysis: PageAnalysis
    cost_usd: float


def _cache_path(cache_dir: Path, page: Page, fingerprint: str) -> Path:
    digest = hashlib.sha256(fingerprint.encode())
    digest.update(page.image_path.read_bytes())
    return cache_dir / f"{digest.hexdigest()}.json"


def _load(path: Path) -> _Cached | None:
    try:
        return _Cached.model_validate_json(path.read_text())
    except (FileNotFoundError, ValidationError):
        return None


def _save(path: Path, cached: _Cached) -> None:
    partial = path.with_suffix(".tmp")
    partial.write_text(cached.model_dump_json())
    partial.replace(path)


def run_pipeline(
    sources: list[Path],
    work_dir: Path,
    analyzer: Analyzer,
    *,
    hint: SourceHint = SourceHint.AUTO,
    book_title: str | None = None,
    budget_usd: float = 10.0,
    progress: Callable[[str], None] = lambda message: None,
) -> Index:
    cache_dir = work_dir / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    progress("Preparing pages...")
    pages = prepare(sources, work_dir)

    spent = 0.0
    counted: set[Path] = set()
    analyses: dict[int, PageAnalysis | str] = {}
    for page in pages:
        path = _cache_path(cache_dir, page, analyzer.fingerprint)
        cached = _load(path)
        error: str | None = None
        if cached is None:
            if spent + estimate_cost(1) > budget_usd:
                raise BudgetExceeded(
                    f"stopped before page {page.seq} of {len(pages)}: ${spent:.2f} spent, "
                    f"budget ${budget_usd:.2f}. Rerun with a higher --budget to resume."
                )
            progress(f"Reading page {page.seq} of {len(pages)}...")
            try:
                analysis, cost = analyzer.analyze(page.image_path)
            except AnalysisError as failure:
                spent += failure.cost_usd
                error = str(failure)
            else:
                cached = _Cached(analysis=analysis, cost_usd=cost)
                _save(path, cached)
        if cached and path not in counted:
            counted.add(path)
            spent += cached.cost_usd
        analyses[page.seq] = cached.analysis if cached else error or "not read"

    return build_index(pages, analyses, hint=hint, book_title=book_title, cost_usd=spent)


def prepare(sources: list[Path], work_dir: Path) -> list[Page]:
    """Page images ready to be read, one for each page of the sources."""
    return [normalize_page(p, work_dir / "pages") for p in ingest(sources, work_dir / "raw")]


def prepare_pages(source: Path, sha256: str, numbers: list[int], work_dir: Path) -> list[Page]:
    """Only the given pages of one source, made as `prepare` would make them."""
    raw = work_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    pages = []
    for number in numbers:
        image = raw / f"{number}.png"
        render_page(source, number).save(image)
        page = Page(
            seq=number,
            source_name=source.name,
            source_page=number,
            image_path=image,
            source_sha256=sha256,
        )
        pages.append(normalize_page(page, work_dir / "pages"))
    return pages


def build_index(
    pages: list[Page],
    analyses: dict[int, PageAnalysis | str],
    *,
    hint: SourceHint = SourceHint.AUTO,
    book_title: str | None = None,
    cost_usd: float,
) -> Index:
    """Books and tunes, from each page's reading or why it has none, keyed by seq."""
    results = [
        PageResult(
            page=page,
            analysis=found if isinstance(found, PageAnalysis) else None,
            error=found if isinstance(found, str) else None,
            attribution=Attribution.UNKNOWN,
            book_key=None,
        )
        for page in pages
        for found in [analyses[page.seq]]
    ]
    results, books = attribute_books(results, hint, book_title)
    return Index(books=books, pages=results, tunes=assemble_tunes(results), cost_usd=cost_usd)
