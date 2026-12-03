import re
import unicodedata

from bagpipe.extraction.types import TuneRegion


def in_reading_order(regions: list[TuneRegion]) -> list[TuneRegion]:
    return sorted(regions, key=lambda r: (r.box.y0, r.box.x0))


def normalized(text: str) -> str:
    """Compare titles without case, accents, punctuation or spacing noise."""
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )
    return " ".join(re.sub(r"[^\w\s]", "", plain).split())


_CONTINUED = re.compile(
    r"[\s\-:,]*\(?\s*\b(continued|cont'd|contd|cont)\b\.?\s*\)?\s*$", re.IGNORECASE
)


def conflicting_titles(first: str | None, second: str | None) -> bool:
    def base(title: str) -> str:
        return normalized(_CONTINUED.sub("", title))

    return bool(first and second) and base(first or "") != base(second or "")
