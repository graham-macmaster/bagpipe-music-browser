import re
import unicodedata


def normalized(text: str) -> str:
    """Compare titles without case, accents, punctuation or spacing noise."""
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c)
    )
    return " ".join(re.sub(r"[^\w\s]", "", plain).split())


def conflicting_titles(first: str | None, second: str | None) -> bool:
    return bool(first and second) and normalized(first or "") != normalized(second or "")
