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
from bagpipe.extraction.ingest import ingest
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
    pages = [normalize_page(p, work_dir / "pages") for p in ingest(sources, work_dir / "raw")]

    spent = 0.0
    counted: set[Path] = set()
    results: list[PageResult] = []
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
        results.append(
            PageResult(
                page=page,
                analysis=cached.analysis if cached else None,
                error=error,
                attribution=Attribution.UNKNOWN,
                book_key=None,
            )
        )

    results, books = attribute_books(results, hint, book_title)
    return Index(books=books, pages=results, tunes=assemble_tunes(results), cost_usd=spent)
