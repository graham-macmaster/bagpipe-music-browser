from sqlalchemy import select

from bagpipe.extraction.types import PageAnalysis, PageKind
from bagpipe.jobs import reread
from bagpipe.library.flags import put
from bagpipe.library.models import Flag, Job, Proposal, SourceFile, Tune
from tests.builders import region
from tests.jobs.support import World, analysis


def of(*regions: object) -> PageAnalysis:
    return PageAnalysis(
        kind=PageKind.MUSIC, printed_page_number=None, book_hint=None, tunes=list(regions)
    )


def added(world: World, pages: int = 2) -> list[int]:
    """A file read by version v1; then the method changes to v2."""
    job = world.add(pages)
    world.run(job)
    world.reader.version = "v2"
    world.reader.reads.clear()
    return [p.id for p in world.rows()[0]]


def start(world: World, page_ids: list[int], limit: float = 10) -> list[int]:
    with world.session() as session, session.begin():
        found = reread.select_pages(session, world.user_id, world.reader.version, page_ids)
        return reread.start(session, world.user_id, found, limit)


def run_all(world: World, jobs: list[int]) -> None:
    for job in jobs:
        world.run(job)


def proposals(world: World) -> list[Proposal]:
    with world.session() as session:
        return list(session.scalars(select(Proposal).order_by(Proposal.id)))


def seen(world: World) -> list[object]:
    return [
        [(t.title, t.parts, t.search_text, t.flags) for t in world.tunes()],
        [p.reading_version for p in world.rows()[0]],
    ]


def test_groups_follow_shared_tunes(world: World) -> None:
    world.reader.says = lambda page: of(
        region("Long", y=0.1, on_next=page == 1, from_prev=page == 2)
        if page < 3
        else region("Short")
    )
    first, second, third = added(world, 3)
    with world.session() as session:
        assert reread.groups(session, world.user_id, [second]) == [[first, second]]
        assert reread.groups(session, world.user_id, [third, first]) == [[first, second], [third]]


def test_reread_changes_nothing_in_search(world: World) -> None:
    ids = added(world)
    before = seen(world)
    world.reader.says = lambda page: analysis(f"New {page}")
    run_all(world, start(world, ids))
    assert sorted(world.reader.reads) == [1, 2]
    assert seen(world) == before
    assert [(p.page_ids, p.version, p.state) for p in proposals(world)] == [
        ([ids[0]], "v2", "pending"),
        ([ids[1]], "v2", "pending"),
    ]
    with world.session() as session:
        jobs = session.scalars(select(Job).where(Job.kind == "reread")).all()
        assert [(j.state, j.tunes, j.name) for j in jobs] == [("done", 2, "Reels.pdf")]


def test_current_version_pages_cost_nothing(world: World) -> None:
    ids = added(world)
    world.reader.says = lambda page: analysis(f"New {page}")
    run_all(world, start(world, ids[:1]))
    with world.session() as session, session.begin():
        for found in session.scalars(select(Proposal)):
            found.state = "discarded"
    with world.session() as session:
        selection = reread.select_pages(session, world.user_id, "v2", ids)
    assert (selection.pages, selection.to_pay) == (2, 1)
    world.reader.reads.clear()
    run_all(world, start(world, ids[:1]))
    assert world.reader.reads == []
    assert [p.state for p in proposals(world)] == ["discarded", "pending"]


def test_no_difference_marks_read_without_asking(world: World) -> None:
    ids = added(world)
    with world.session() as session, session.begin():
        put(session, world.user_id, world.tunes()[0].id, "still wrong")
    run_all(world, start(world, ids))
    assert proposals(world) == []
    assert [p.reading_version for p in world.rows()[0]] == ["v2", "v2"]
    # Nothing changed, so what was wrong still is.
    with world.session() as session:
        assert len(session.scalars(select(Flag)).all()) == 1


def test_a_persons_edits_are_not_differences(world: World) -> None:
    ids = added(world)
    with world.session() as session, session.begin():
        tune = session.scalars(select(Tune).order_by(Tune.title)).first()
        assert tune
        tune.title, tune.edited_fields = "My name for it", ["title"]
    run_all(world, start(world, ids))
    assert proposals(world) == []


def test_continuation_pulls_in_the_neighbour(world: World) -> None:
    first, second = added(world)
    world.reader.says = lambda page: of(region("Long", on_next=page == 1, from_prev=page == 2))
    run_all(world, start(world, [first]))
    assert sorted(world.reader.reads) == [1, 2]
    (found,) = proposals(world)
    assert found.page_ids == [first, second]


def test_missing_source_is_named(world: World) -> None:
    ids = added(world)
    with world.session() as session, session.begin():
        for copy in session.scalars(select(SourceFile)):
            session.delete(copy)
    with world.session() as session:
        selection = reread.select_pages(session, world.user_id, "v2", ids)
    assert (selection.pages, selection.to_pay, selection.no_source) == (0, 0, ["Reels.pdf"])
    assert start(world, ids) == []


def test_one_pending_proposal_per_page(world: World) -> None:
    ids = added(world)
    world.reader.says = lambda page: analysis(f"New {page}")
    jobs = start(world, ids[:1])
    # While it is being read, it is not offered again.
    assert start(world, ids[:1]) == []
    run_all(world, jobs)
    assert start(world, ids[:1]) == []
    run_all(world, start(world, ids))
    assert [p.page_ids for p in proposals(world)] == [[ids[0]], [ids[1]]]


def test_failed_page_makes_no_proposal(world: World) -> None:
    ids = added(world)
    world.reader.fail = {1}
    world.reader.says = lambda page: analysis(f"New {page}")
    run_all(world, start(world, ids))
    assert [p.page_ids for p in proposals(world)] == [[ids[1]]]


def test_selections(world: World) -> None:
    ids = added(world)
    with world.session() as session, session.begin():
        put(session, world.user_id, world.tunes()[1].id, "")
        first_job = session.scalars(select(Job)).first()
        assert first_job
        job_id = first_job.id
    with world.session() as session:
        user = world.user_id
        assert reread.chosen(session, user, "v2", flagged=True) == [ids[1]]
        assert reread.chosen(session, user, "v2", older=True) == ids
        assert reread.chosen(session, user, "v1", older=True) == []
        assert reread.chosen(session, user, "v2", job_id=job_id) == ids
        assert reread.chosen(session, user, "v2", book_id="9" * 64) == []
