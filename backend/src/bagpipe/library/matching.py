"""Decide whether two titles or composers mean the same thing."""

import re

from bagpipe.extraction.text import normalized

_APOSTROPHES = re.compile(r"['\u2018\u2019\u02bc`]")
_RANKS = re.compile(r"^\s*((pipe major|p/m|pm|capt|captain|dr)\b\.?\s*)+", re.IGNORECASE)
_ANYONE = {"", "traditional", "trad", "unknown", "anon", "anonymous"}


def title_key(title: str) -> str:
    words = normalized(_APOSTROPHES.sub("", title)).split()
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    return " ".join(words)


def search_text(title: str, alt_titles: list[str]) -> str:
    return " ".join(filter(None, (title_key(t) for t in [title, *alt_titles])))


def _name(composer: str | None) -> tuple[str, str] | None:
    """(first initial, surname), or None for a composer that could be anyone."""
    name = _APOSTROPHES.sub("", _RANKS.sub("", composer or "")).replace(".", " ")
    words = normalized(name).split()
    if not words or " ".join(words) in _ANYONE:
        return None
    return (words[0][0] if len(words) > 1 else ""), words[-1]


def composers_compatible(a: str | None, b: str | None) -> bool:
    first, second = _name(a), _name(b)
    if first is None or second is None:
        return True
    initials_agree = not first[0] or not second[0] or first[0] == second[0]
    return first[1] == second[1] and initials_agree


def types_compatible(a: str | None, b: str | None) -> bool:
    return a is None or b is None or a == b
