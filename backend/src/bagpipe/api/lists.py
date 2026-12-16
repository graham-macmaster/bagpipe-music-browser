"""Named, ordered lists of tunes, and the Favorites star."""

from collections.abc import Callable
from typing import Annotated

from fastapi import FastAPI, Response
from fastapi import Path as PathParam
from pydantic import AfterValidator, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from bagpipe.api import schemas
from bagpipe.library import lists

Id = Annotated[int, PathParam(ge=1, le=schemas.MAX_ID)]
Name = Annotated[str, Field(max_length=300), AfterValidator(schemas.no_nul)]


class NameIn(schemas.Request):
    name: Name


class PlaceIn(schemas.Request):
    position: Annotated[int, Field(ge=0, le=schemas.MAX_ID)] | None = None


def add_lists(app: FastAPI, engine: Engine, user_id: int, *, changed: Callable[[], None]) -> None:
    @app.get("/api/lists")
    def all_lists() -> list[lists.ListOut]:
        with Session(engine) as session:
            return lists.all_lists(session, user_id)

    @app.post("/api/lists")
    def create(body: NameIn) -> lists.ListOut:
        with Session(engine) as session:
            made = lists.create(session, user_id, body.name)
            session.commit()
            changed()
            return made

    @app.get("/api/lists/{list_id}")
    def read(list_id: Id) -> lists.ListDetail:
        with Session(engine) as session:
            return lists.detail(session, user_id, list_id)

    @app.put("/api/lists/{list_id}/name")
    def rename(list_id: Id, body: NameIn) -> lists.ListDetail:
        with Session(engine) as session:
            lists.rename(session, user_id, list_id, body.name)
            session.commit()
            changed()
            return lists.detail(session, user_id, list_id)

    @app.delete("/api/lists/{list_id}", status_code=204)
    def delete(list_id: Id) -> Response:
        with Session(engine) as session:
            lists.delete(session, user_id, list_id)
            session.commit()
            changed()
        return Response(status_code=204)

    @app.put("/api/lists/{list_id}/tunes/{tune_id}")
    def put_tune(list_id: Id, tune_id: Id, body: PlaceIn | None = None) -> lists.ListDetail:
        with Session(engine) as session:
            place = body.position if body else None
            lists.put_tune(session, user_id, list_id, tune_id, place)
            session.commit()
            changed()
            return lists.detail(session, user_id, list_id)

    @app.delete("/api/lists/{list_id}/tunes/{tune_id}")
    def remove_tune(list_id: Id, tune_id: Id) -> lists.ListDetail:
        with Session(engine) as session:
            lists.remove_tune(session, user_id, list_id, tune_id)
            session.commit()
            changed()
            return lists.detail(session, user_id, list_id)

    @app.get("/api/tunes/{tune_id}/lists")
    def memberships(tune_id: Id) -> list[lists.Membership]:
        with Session(engine) as session:
            return lists.memberships(session, user_id, tune_id)

    @app.put("/api/tunes/{tune_id}/favorite")
    def star(tune_id: Id) -> list[lists.Membership]:
        with Session(engine) as session:
            lists.set_favorite(session, user_id, tune_id, True)
            session.commit()
            changed()
            return lists.memberships(session, user_id, tune_id)

    @app.delete("/api/tunes/{tune_id}/favorite")
    def unstar(tune_id: Id) -> list[lists.Membership]:
        with Session(engine) as session:
            lists.set_favorite(session, user_id, tune_id, False)
            session.commit()
            changed()
            return lists.memberships(session, user_id, tune_id)
