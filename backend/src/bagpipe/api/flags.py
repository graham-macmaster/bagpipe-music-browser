"""Marking tunes wrong, from any signed-in device."""

from collections.abc import Callable
from typing import Annotated

from fastapi import FastAPI
from fastapi import Path as PathParam
from pydantic import AfterValidator, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from bagpipe.api import schemas
from bagpipe.library import flags

TuneId = Annotated[int, PathParam(ge=1, le=schemas.MAX_ID)]
Note = Annotated[str, Field(max_length=500), AfterValidator(schemas.no_nul)]


class FlagIn(schemas.Request):
    note: Note


def add_flags(
    app: FastAPI,
    engine: Engine,
    user_id: int,
    *,
    changed: Callable[[], None],
    detail: Callable[[Session, int], schemas.TuneDetail],
) -> None:
    @app.put("/api/tunes/{tune_id}/flag")
    def mark(tune_id: TuneId, body: FlagIn) -> schemas.TuneDetail:
        with Session(engine) as session:
            flags.put(session, user_id, tune_id, body.note.strip())
            session.commit()
            changed()
            return detail(session, tune_id)

    @app.delete("/api/tunes/{tune_id}/flag")
    def unmark(tune_id: TuneId) -> schemas.TuneDetail:
        with Session(engine) as session:
            flags.remove(session, user_id, tune_id)
            session.commit()
            changed()
            return detail(session, tune_id)

    @app.get("/api/flags")
    def listed() -> list[flags.FlaggedPage]:
        with Session(engine) as session:
            return flags.pages(session, user_id)
