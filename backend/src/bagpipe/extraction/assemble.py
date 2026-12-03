"""Join the regions found on each page into tunes."""

from dataclasses import dataclass

from bagpipe.extraction.text import normalized
from bagpipe.extraction.types import Confidence, PageResult, Segment, Tune, TuneRegion

_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


@dataclass
class _Draft:
    parts: list[tuple[PageResult, TuneRegion]]
    flags: set[str]

    def accepts(self, result: PageResult, region: TuneRegion) -> bool:
        last, last_region = self.parts[-1]
        if not last_region.continues_on_next or result.page.seq != last.page.seq + 1:
            return False
        if (result.attribution, result.book_key) != (last.attribution, last.book_key):
            return False
        title = next((r.title for _, r in self.parts if r.title), None)
        return not (title and region.title) or normalized(title) == normalized(region.title)


def _drafts(results: list[PageResult]) -> list[_Draft]:
    drafts: list[_Draft] = []
    for result in sorted(results, key=lambda r: r.page.seq):
        if result.analysis is None:
            continue
        for region in sorted(result.analysis.tunes, key=lambda t: (t.box.y0, t.box.x0)):
            flags = set(result.analysis.flags)
            if region.continues_from_previous:
                open_draft = next((d for d in reversed(drafts) if d.accepts(result, region)), None)
                if open_draft:
                    open_draft.parts.append((result, region))
                    open_draft.flags |= flags
                    continue
                flags.add("orphan_continuation")
            drafts.append(_Draft([(result, region)], flags))
    return drafts


def _tune(number: int, draft: _Draft) -> Tune:
    first_page, _ = draft.parts[0]
    regions = [region for _, region in draft.parts]
    flags = set(draft.flags)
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
        parts=next((r.parts for r in regions if r.parts is not None), None),
        confidence=min((r.confidence for r in regions), key=_RANK.__getitem__),
        attribution=first_page.attribution,
        book_key=first_page.book_key,
        printed_page_number=first_page.analysis.printed_page_number,
        flags=sorted(flags),
    )


def assemble_tunes(results: list[PageResult]) -> list[Tune]:
    return [_tune(number, draft) for number, draft in enumerate(_drafts(results), start=1)]
