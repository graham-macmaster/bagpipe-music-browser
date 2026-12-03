"""A person's corrections. Whatever is set here survives reloading."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from bagpipe.extraction.types import TuneType
from bagpipe.library.identity import link_tune, own_tune, refresh_identity
from bagpipe.library.matching import search_text
from bagpipe.library.models import Tune

MAX_PARTS = 40
_REGROUPS = {"title", "composer", "tune_type"}


def _text(name: str, value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError(f"{name} must be text")
    return value.strip() or None


def _checked(name: str, value: object) -> Any:
    if name == "title":
        if title := _text(name, value):
            return title
        raise ValueError("title cannot be empty")
    if name in ("composer", "arranger", "time_signature"):
        return _text(name, value)
    if name == "alt_titles":
        if not isinstance(value, list):
            raise ValueError("alt_titles must be a list")
        return [t for item in value if (t := _text(name, item))]
    if name == "tune_type":
        return None if value is None else TuneType(str(value)).value
    if name == "parts":
        if value is None or (type(value) is int and 1 <= value <= MAX_PARTS):
            return value
        raise ValueError(f"parts must be from 1 to {MAX_PARTS}")
    if name == "reviewed":
        if isinstance(value, bool):
            return value
        raise ValueError("reviewed must be true or false")
    raise ValueError(f"{name} cannot be changed")


def update_tune(
    session: Session, user_id: int, tune_id: int, changes: Mapping[str, object]
) -> Tune:
    tune = own_tune(session, user_id, tune_id)
    checked = {name: _checked(name, value) for name, value in changes.items()}
    changed = {name for name, value in checked.items() if getattr(tune, name) != value}
    for name, value in checked.items():
        setattr(tune, name, value)
    tune.edited_fields = sorted({*tune.edited_fields, *checked} - {"reviewed"})
    tune.search_text = search_text(tune.title, tune.alt_titles)
    session.flush()
    if changed & _REGROUPS:
        if tune.identity_locked:
            refresh_identity(session, tune.identity_id)
        else:
            link_tune(session, tune)
    return tune
