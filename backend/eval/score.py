"""Measure extraction accuracy against hand-labelled pages."""

import argparse
import difflib
import json
import sys
from pathlib import Path
from typing import Any

import anthropic

from bagpipe.extraction.analyze import PageAnalyzer
from bagpipe.extraction.cost import ESCALATION_MODEL, FIRST_PASS_MODEL, estimate_cost
from bagpipe.extraction.ingest import count_pages
from bagpipe.extraction.pipeline import run_pipeline
from bagpipe.extraction.text import normalized
from bagpipe.extraction.types import Tune

GOLDEN = Path(__file__).parent / "golden"
MATCH_RATIO = 0.8
FIELDS = ("title", "tune_type", "time_signature", "parts", "pages")


def _pages(tune: Tune) -> list[int]:
    return sorted(s.page_seq for s in tune.segments)


def _matches(expected: list[dict[str, Any]], actual: list[Tune]) -> list[tuple[int, int]]:
    candidates = []
    for i, want in enumerate(expected):
        for j, got in enumerate(actual):
            ratio = difflib.SequenceMatcher(
                None, normalized(want["title"]), normalized(got.title)
            ).ratio()
            if ratio >= MATCH_RATIO:
                same_pages = sorted(want["pages"]) == _pages(got)
                candidates.append((ratio, same_pages, i, j))
    used_expected: set[int] = set()
    used_actual: set[int] = set()
    pairs = []
    for _, _, i, j in sorted(candidates, key=lambda c: (-c[0], not c[1], c[2], c[3])):
        if i not in used_expected and j not in used_actual:
            used_expected.add(i)
            used_actual.add(j)
            pairs.append((i, j))
    return pairs


def _agrees(field: str, want: dict[str, Any], got: Tune) -> bool:
    if field == "title":
        return str(want["title"]).casefold() == got.title.casefold()
    if field == "pages":
        return sorted(want["pages"]) == _pages(got)
    return bool(want[field] == getattr(got, field))


def score(expected: list[dict[str, Any]], actual: list[Tune]) -> dict[str, float]:
    pairs = _matches(expected, actual)
    result = {
        "recall": len(pairs) / len(expected) if expected else 1.0,
        "precision": len(pairs) / len(actual) if actual else float(not expected),
    }
    for field in FIELDS:
        labelled = [(i, j) for i, j in pairs if field in expected[i]]
        agreed = sum(_agrees(field, expected[i], actual[j]) for i, j in labelled)
        result[field] = agreed / len(labelled) if labelled else 0.0
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="use this one model for both passes")
    parser.add_argument("--budget", type=float, default=5.0, help="cap per case in USD")
    args = parser.parse_args()

    cases = sorted(p.parent for p in GOLDEN.glob("*/expected.json"))
    if not cases:
        print(f"No cases found in {GOLDEN}; see eval/README.md", file=sys.stderr)
        return 2
    total_pages = sum(count_pages([c / "source"]) for c in cases)
    print(f"{len(cases)} cases, {total_pages} pages, up to ~${estimate_cost(total_pages):.2f}")
    if input("Proceed? [y/N] ").strip().lower() not in ("y", "yes"):
        return 1

    analyzer = PageAnalyzer(
        anthropic.Anthropic(),
        model=args.model or FIRST_PASS_MODEL,
        escalation_model=args.model or ESCALATION_MODEL,
    )
    columns = ("recall", "precision", *FIELDS)
    print(f"{'case':20}" + "".join(f"{c:>16}" for c in columns))
    cost = 0.0
    failed = 0
    for case in cases:
        labels = json.loads((case / "expected.json").read_text(encoding="utf-8"))["tunes"]
        index = run_pipeline([case / "source"], case / ".work", analyzer, budget_usd=args.budget)
        cost += index.cost_usd
        failed += sum(1 for p in index.pages if p.error)
        result = score(labels, index.tunes)
        print(f"{case.name[:20]:20}" + "".join(f"{result[c]:16.2f}" for c in columns))
    print(
        f"Total cost ${cost:.2f}, ${cost / max(total_pages, 1):.3f} per page, {failed} pages failed"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
