import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from bagpipe.api.app import create_app
from bagpipe.extraction.types import PageAnalysis, PageKind, TuneRegion
from bagpipe.jobs import accept
from bagpipe.library.edit import update_tune
from bagpipe.library.flags import put
from bagpipe.library.models import Flag, Page, Proposal, Tune
from bagpipe.storage.base import Missing, Unreachable
from tests.builders import region
from tests.jobs.support import World, analysis
from tests.jobs.test_reread import added, proposals, run_all, seen, start


def of(*regions: TuneRegion) -> PageAnalysis:
    return PageAnalysis(
        kind=PageKind.MUSIC, printed_page_number=None, book_hint=None, tunes=list(regions)
    )


def read_again(world: World, says: object, pages: int = 1) -> int:
    """A file read by v1, then again by v2 which sees `says`. Returns the proposal."""
    ids = added(world, pages)
    world.reader.says = says  # type: ignore[assignment]
    run_all(world, start(world, ids))
    return proposals(world)[0].id


def take(world: World, proposal: int, remove: list[int] | None = None) -> None:
    accept.accept(world.context, proposal, remove or [])


def edit(world: World, tune: int, **changes: object) -> None:
    with world.session() as session, session.begin():
        update_tune(session, world.user_id, tune, changes)


def stored(world: World, file_id: str | None) -> bytes:
    assert file_id
    world.fake.info(file_id)  # raises if trashed
    return (world.fake.root / file_id).read_bytes()


def test_accept_applies_and_keeps_edits(world: World) -> None:
    proposal = read_again(world, lambda page: of(region("Better", composer="Ann")))
    (tune,) = world.tunes()
    with world.session() as session, session.begin():
        put(session, world.user_id, tune.id, "wrong title")
    edit(world, tune.id, parts=4)
    take(world, proposal)
    (found,) = world.tunes()
    assert (found.id, found.title, found.composer, found.parts) == (tune.id, "Better", "Ann", 4)
    assert found.identity_id
    assert [p.reading_version for p in world.rows()[0]] == ["v2"]
    assert [p.state for p in proposals(world)] == ["accepted"]
    with world.session() as session:
        assert session.scalars(select(Flag)).all() == []


def test_edit_made_after_reading_survives_accept(world: World) -> None:
    proposal = read_again(world, lambda page: of(region("Better", composer="Ann")))
    (tune,) = world.tunes()
    edit(world, tune.id, title="My Name")
    take(world, proposal)
    (found,) = world.tunes()
    assert (found.title, found.read_title, found.composer) == ("My Name", "Better", "Ann")


def test_edited_tune_missing_is_kept_unless_listed(world: World) -> None:
    proposal = read_again(world, lambda page: of(region("Elsewhere", y=0.6)))
    (old,) = world.tunes()
    edit(world, old.id, reviewed=True)
    take(world, proposal)
    kept = {t.title: t for t in world.tunes()}
    assert sorted(kept) == ["Elsewhere", "Tune 1"]
    assert "missing_from_reload" in kept["Tune 1"].flags


def test_edited_tune_is_removed_when_chosen_and_untouched_one_always(world: World) -> None:
    world.reader.says = lambda page: of(region("One", y=0.1), region("Two", y=0.4))
    proposal = read_again(world, lambda page: of(region("Three", y=0.7)))
    one = next(t for t in world.tunes() if t.title == "One")
    edit(world, one.id, reviewed=True)
    take(world, proposal, [one.id])
    assert [t.title for t in world.tunes()] == ["Three"]


def test_new_page_image_and_pdfs_replace_the_old(world: World) -> None:
    proposal = read_again(world, lambda page: of(region("Better", y=0.5)))
    (before,) = world.tunes()
    old_pdf = stored(world, before.pdf_file_id)
    take(world, proposal)
    (after,) = world.tunes()
    assert stored(world, after.pdf_file_id) != old_pdf
    assert after.pdf_file_id != before.pdf_file_id
    with pytest.raises(Missing):
        world.fake.info(before.pdf_file_id or "")
    (page,) = world.rows()[0]
    assert stored(world, page.image_file_id)


def test_drive_failure_mid_accept_is_retryable(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal = read_again(world, lambda page: of(region("Better", y=0.5), region("Also", y=0.1)))
    before = seen(world)
    files = [(t.pdf_file_id, t.pdf_md5) for t in world.tunes()]
    upload, calls = world.fake.upload, []

    def failing(*args: object) -> object:
        calls.append(args)
        if len(calls) == 2:
            raise Unreachable("offline")
        return upload(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(world.fake, "upload", failing)
    with pytest.raises(Unreachable):
        take(world, proposal)
    assert seen(world) == before
    assert [(t.pdf_file_id, t.pdf_md5) for t in world.tunes()] == files
    assert all(stored(world, f) for f, _ in files)
    assert [p.state for p in proposals(world)] == ["pending"]
    monkeypatch.setattr(world.fake, "upload", upload)
    count = len(world.drive_files())
    take(world, proposal)
    assert sorted(t.title for t in world.tunes()) == ["Also", "Better"]
    # One tune more than before, and nothing left over from the failed try.
    assert len(world.drive_files()) <= count + 1


def test_discard_changes_nothing_and_remembers_the_result(world: World) -> None:
    proposal = read_again(world, lambda page: analysis("Better"))
    before = seen(world)
    accept.discard(world.context, proposal)
    assert seen(world) == before
    assert [p.state for p in proposals(world)] == ["discarded"]
    world.reader.reads.clear()
    run_all(world, start(world, [world.rows()[0][0].id]))
    assert world.reader.reads == []
    with pytest.raises(accept.Stale):
        take(world, proposal)


def test_pages_gone_since_reading_are_refused(world: World) -> None:
    proposal = read_again(world, lambda page: analysis("Better"))
    with world.session() as session, session.begin():
        for page in session.scalars(select(Page)):
            session.delete(page)
    with pytest.raises(accept.Stale):
        take(world, proposal)
    accept.discard(world.context, proposal)


def test_api_shows_the_comparison_and_only_the_computer_decides(world: World) -> None:
    proposal = read_again(world, lambda page: of(region("Better", y=0.5)))
    app = create_app(world.engine, storage=lambda s: world.fake, reader=world.reader)
    near = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1))
    far = TestClient(app, base_url="http://localhost", client=("192.168.0.9", 1))
    (listed,) = far.get("/api/proposals").json()
    assert (listed["id"], listed["source_name"], listed["source_pages"]) == (
        proposal,
        "Reels.pdf",
        [1],
    )
    detail = far.get(f"/api/proposals/{proposal}").json()
    assert [t["title"] for t in detail["added"]] == ["Better"]
    assert [t["title"] for t in detail["removed"]] == ["Tune 1"]
    (page,) = detail["pages"]
    assert [b["title"] for b in page["old_boxes"]] == ["Tune 1"]
    assert [b["title"] for b in page["new_boxes"]] == ["Better"]
    image = far.get(f"/api/proposals/{proposal}/pages/{page['page_id']}/image")
    assert image.headers["content-type"] == "image/jpeg"
    assert far.get(f"/api/proposals/{proposal}/pages/999/image").status_code == 404
    for path in (f"/api/proposals/{proposal}/accept", f"/api/proposals/{proposal}/discard"):
        assert far.post(path, json={"remove_tune_ids": []}).status_code == 403
        foreign = near.post(path, json={}, headers={"Origin": "https://evil.test"})
        assert foreign.status_code == 403
    done = near.post(f"/api/proposals/{proposal}/accept", json={"remove_tune_ids": []})
    assert done.status_code == 204, done.text
    assert far.get("/api/proposals").json() == []
    again = near.post(f"/api/proposals/{proposal}/accept", json={"remove_tune_ids": []})
    assert again.status_code == 409
    assert near.get("/api/proposals/999").status_code == 404
    assert near.get(f"/api/tunes/{world.tunes()[0].id}").json()["problem"] is None
    with world.session() as session:
        assert session.scalars(select(Tune.title)).all() == ["Better"]
        assert session.scalars(select(Proposal.state)).all() == ["accepted"]
