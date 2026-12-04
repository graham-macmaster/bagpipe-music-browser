"""Compare new readings, and accept or discard them."""

import threading
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bagpipe.api import schemas
from bagpipe.api.local import require_here
from bagpipe.extraction.ingest import IngestError
from bagpipe.extraction.types import Tune as ReadTune
from bagpipe.jobs import accept
from bagpipe.jobs.state import Context
from bagpipe.library.compare import tunes_on
from bagpipe.library.load import READ_FIELDS, overlap
from bagpipe.library.models import Page, Proposal, Tune
from bagpipe.storage.hashes import md5_of
from bagpipe.storage.rebuild import SourceGone

Id = Annotated[int, PathParam(ge=1, le=schemas.MAX_ID)]


class ProposalOut(BaseModel):
    id: int
    source_name: str
    source_pages: list[int]


class Boxed(BaseModel):
    title: str
    box: tuple[float, float, float, float]


class ProposalPage(BaseModel):
    page_id: int
    source_page: int
    old_boxes: list[Boxed]
    new_boxes: list[Boxed]
    new_image: bool  # the page itself is now prepared differently


class Found(BaseModel):
    title: str
    tune_type: str | None


class Named(BaseModel):
    id: int
    title: str


class Difference(BaseModel):
    field: str
    old: str
    new: str


class Changed(Named):
    differences: list[Difference]  # empty if only its place on the page differs


class ProposalDetail(ProposalOut):
    pages: list[ProposalPage]
    added: list[Found]
    removed: list[Named]
    changed: list[Changed]
    kept_by_person: list[Named]


class Accept(schemas.Request):
    remove_tune_ids: list[Annotated[int, Field(ge=1, le=schemas.MAX_ID)]] = Field(
        default_factory=list, max_length=1000
    )


def _words(value: object) -> str:
    if isinstance(value, list):
        return ", ".join(value)
    return "" if value is None else str(value)


def _differences(old: Tune, new: ReadTune) -> list[Difference]:
    found = []
    for name in READ_FIELDS:
        before = old.read_title if name == "title" else getattr(old, name)
        after = getattr(new, name)
        # What a person set stays, so is not a difference.
        kept = name != "title" and (old.reviewed or name in (old.edited_fields or []))
        if not kept and before != after:
            found.append(Difference(field=name, old=_words(before), new=_words(after)))
    return found


def _moved(old: Tune, new: ReadTune) -> bool:
    return len(old.segments) != len(new.segments) or any(
        s.page_id != n.page_seq or overlap(n.box, s) < 0.9
        for s, n in zip(old.segments, new.segments, strict=False)
    )


def _summary(session: Session, proposal: Proposal) -> ProposalOut:
    pages = list(
        session.scalars(select(Page).where(Page.id.in_(proposal.page_ids)).order_by(Page.seq))
    )
    return ProposalOut(
        id=proposal.id,
        source_name=pages[0].source_name if pages else "Pages no longer in the library",
        source_pages=[p.source_page for p in pages],
    )


def add_proposals(
    app: FastAPI,
    engine: Engine,
    user_id: int,
    *,
    context: Context | None,
    changed: Callable[[], None],
) -> None:
    # One decision at a time.
    deciding = threading.Lock()
    local = [Depends(require_here)]

    def jobs_context() -> Context:
        if context is None:
            raise HTTPException(409, "this server does not read music")
        return context

    @app.get("/api/proposals")
    def listed() -> list[ProposalOut]:
        with Session(engine) as session:
            found = session.scalars(
                select(Proposal)
                .where(Proposal.user_id == user_id, Proposal.state == "pending")
                .order_by(Proposal.id)
            )
            return [_summary(session, p) for p in found]

    @app.get("/api/proposals/{proposal_id}")
    def detail(proposal_id: Id) -> ProposalDetail:
        with Session(engine) as session:
            proposal = accept.own(session, user_id, proposal_id)
            if proposal.state != "pending":
                raise HTTPException(409, f"already {proposal.state}")
            try:
                pages, tunes, found = accept.new_reading(session, proposal)
                images = accept.page_images(jobs_context(), session, proposal)
            except (accept.Stale, SourceGone, IngestError) as error:
                raise HTTPException(409, str(error)) from error
            old = tunes_on(session, user_id, proposal.page_ids)
            shown = [
                ProposalPage(
                    page_id=page.id,
                    source_page=page.source_page,
                    old_boxes=[
                        Boxed(title=t.title, box=(s.x0, s.y0, s.x1, s.y1))
                        for t in old
                        for s in t.segments
                        if s.page_id == page.id
                    ],
                    new_boxes=[
                        Boxed(title=t.title, box=(s.box.x0, s.box.y0, s.box.x1, s.box.y1))
                        for t in tunes
                        for s in t.segments
                        if s.page_seq == page.id
                    ],
                    new_image=md5_of(images[page.id]) != page.image_md5,
                )
                for page in pages
            ]
            return ProposalDetail(
                **_summary(session, proposal).model_dump(),
                pages=shown,
                added=[Found(title=t.title, tune_type=t.tune_type) for t in found.added],
                removed=[Named(id=t.id, title=t.title) for t in found.removed],
                changed=[
                    Changed(id=t.id, title=t.title, differences=_differences(t, new))
                    for t, new in found.changed
                    if _differences(t, new) or _moved(t, new)
                ],
                kept_by_person=[Named(id=t.id, title=t.title) for t in found.kept_by_person],
            )

    @app.get("/api/proposals/{proposal_id}/pages/{page_id}/image")
    def image(proposal_id: Id, page_id: Id) -> FileResponse:
        with Session(engine) as session:
            proposal = accept.own(session, user_id, proposal_id)
            if proposal.state != "pending" or page_id not in proposal.page_ids:
                raise LookupError(f"no page {page_id} to show")
            try:
                path = accept.page_images(jobs_context(), session, proposal)[page_id]
            except (accept.Stale, SourceGone, IngestError) as error:
                raise HTTPException(409, str(error)) from error
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private"})

    @app.post("/api/proposals/{proposal_id}/accept", status_code=204, dependencies=local)
    def take(proposal_id: Id, body: Accept) -> Response:
        with deciding:
            try:
                accept.accept(jobs_context(), proposal_id, body.remove_tune_ids)
            except (accept.Stale, SourceGone, IngestError) as error:
                raise HTTPException(409, str(error)) from error
        changed()
        return Response(status_code=204)

    @app.post("/api/proposals/{proposal_id}/discard", status_code=204, dependencies=local)
    def leave(proposal_id: Id) -> Response:
        with deciding:
            try:
                accept.discard(jobs_context(), proposal_id)
            except accept.Stale as error:
                raise HTTPException(409, str(error)) from error
        changed()
        return Response(status_code=204)
