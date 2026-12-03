"""Join the regions found on each page into tunes."""

from dataclasses import dataclass

from bagpipe.extraction.text import conflicting_titles, in_reading_order, normalized
from bagpipe.extraction.types import Confidence, PageResult, Segment, Tune, TuneRegion, TuneType

_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


@dataclass
class _Draft:
    parts: list[tuple[PageResult, TuneRegion]]
    flags: set[str]

    def accepts(self, result: PageResult, region: TuneRegion) -> bool:
        last, _ = self.parts[-1]
        if result.page.seq != last.page.seq + 1:
            return False
        if (result.attribution, result.book_key) != (last.attribution, last.book_key):
            return False
        title = next((r.title for _, r in self.parts if r.title), None)
        return not conflicting_titles(title, region.title)


# Names of piobaireachd movements, which are printed like titles.
_MOVEMENTS = {
    "urlar", "ground", "thumb", "variation", "var", "siubhal", "dithis", "taorludh",
    "taorluath", "leumluath", "crunluath", "crunluaith", "crunluadh",
}  # fmt: skip
_MOVEMENT_WORDS = _MOVEMENTS | {"doubling", "singling", "trebling", "and", "a", "mach", "breabach"}


def _is_movement_heading(title: str | None) -> bool:
    words = [w for w in normalized(title or "").split() if not w.isdigit()]
    return bool(words) and set(words) <= _MOVEMENT_WORDS and not _MOVEMENTS.isdisjoint(words)


def _continuing_movement(draft: _Draft, region: TuneRegion) -> TuneRegion:
    """Mark a region that is really a later movement of `draft` as continuing it."""
    if (
        region.composer is None
        and _is_movement_heading(region.title)
        and any(r.tune_type is TuneType.PIOBAIREACHD for _, r in draft.parts)
    ):
        return region.model_copy(update={"continues_from_previous": True, "title": None})
    return region


def _untitled_continuation(draft: _Draft, region: TuneRegion) -> bool:
    """Untitled music of a matching kind, which the page reading did not mark."""
    if region.continues_from_previous or region.title or region.composer:
        return False
    same_type = region.tune_type is None or all(
        r.tune_type in (None, region.tune_type) for _, r in draft.parts
    )
    # A page with no header gives only a guess at the type, so a matching time
    # signature is enough on its own.
    same_time = region.time_signature is not None and any(
        r.time_signature == region.time_signature for _, r in draft.parts
    )
    return same_type or same_time


def _drafts(results: list[PageResult]) -> list[_Draft]:
    drafts: list[_Draft] = []
    for result in sorted(results, key=lambda r: r.page.seq):
        if result.analysis is None:
            continue
        for position, region in enumerate(in_reading_order(result.analysis.tunes)):
            flags = set(result.analysis.flags)
            if position == 0 and drafts:
                region = _continuing_movement(drafts[-1], region)
                if _untitled_continuation(drafts[-1], region) and drafts[-1].accepts(
                    result, region
                ):
                    flags.add("assumed_continuation")
                    region = region.model_copy(update={"continues_from_previous": True})
            if region.continues_from_previous:
                # Only a page's first tune can carry on the previous page's last one.
                if position == 0 and drafts and drafts[-1].accepts(result, region):
                    drafts[-1].parts.append((result, region))
                    drafts[-1].flags |= flags
                    continue
                flags.add("orphan_continuation")
            drafts.append(_Draft([(result, region)], flags))
    return drafts


def _total_parts(regions: list[TuneRegion]) -> int | None:
    """Add up the parts ending on each page, where that is meaningful."""
    if len(regions) == 1:
        return regions[0].parts
    counts = [r.parts for r in regions if r.parts is not None]
    piobaireachd = any(r.tune_type is TuneType.PIOBAIREACHD for r in regions)
    return sum(counts) if len(counts) == len(regions) and not piobaireachd else None


def _tune(number: int, draft: _Draft) -> Tune:
    first_page, _ = draft.parts[0]
    regions = [region for _, region in draft.parts]
    flags = set(draft.flags)
    parts = _total_parts(regions)
    if len(regions) > 1 and parts is None:
        flags.add("check_parts")
    if regions[-1].continues_on_next:
        flags.add("incomplete")
    title = next((r.title for r in regions if r.title), None)
    if title is None:
        flags.add("untitled")
        title = f"Untitled (page {first_page.page.seq})"
    assert first_page.analysis is not None
    return Tune(
        id=f"t{number:04d}",
        segments=[Segment(page_seq=p.page.seq, box=r.box) for p, r in draft.parts],
        title=title,
        composer=next((r.composer for r in regions if r.composer), None),
        arranger=next((r.arranger for r in regions if r.arranger), None),
        tune_type=next((r.tune_type for r in regions if r.tune_type), None),
        time_signature=next((r.time_signature for r in regions if r.time_signature), None),
        parts=parts,
        confidence=min((r.confidence for r in regions), key=_RANK.__getitem__),
        attribution=first_page.attribution,
        book_key=first_page.book_key,
        printed_page_number=first_page.analysis.printed_page_number,
        flags=sorted(flags),
    )


def assemble_tunes(results: list[PageResult]) -> list[Tune]:
    return [_tune(number, draft) for number, draft in enumerate(_drafts(results), start=1)]
