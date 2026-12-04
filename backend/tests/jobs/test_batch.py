from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from bagpipe.extraction.analyze import Attempt
from bagpipe.jobs import advance as jobs
from bagpipe.library.models import Job
from tests.jobs.support import FakeReader, World, analysis, page_of


class Batching(FakeReader):
    """Batches that end when told to."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[list[str]] = []
        self.done = True
        self.doubtful: set[int] = set()
        self.expired: set[int] = set()
        self.cancelled: list[str] = []
        self.dies = False
        self.price = 0.02  # charged per request

    def submit(self, items: list[tuple[str, Path, str]]) -> str:
        if self.dies:
            raise KeyboardInterrupt
        assert all(image.is_file() for _, image, _ in items)
        self.sent.append([custom_id for custom_id, _, _ in items])
        return f"batch_{len(self.sent)}"

    def ended(self, batch_id: str) -> bool:
        return self.done

    def results(self, batch_id: str, images: dict[str, Path]) -> dict[str, Attempt]:
        found = {}
        for custom_id in reversed(self.sent[int(batch_id.split("_")[1]) - 1]):
            page = page_of(images[custom_id])
            first = custom_id.endswith("-1")
            if page in self.expired:
                found[custom_id] = Attempt(None, 0.0, "batch request expired")
            elif batch_id in self.cancelled and page > 1:
                found[custom_id] = Attempt(None, 0.0, "batch request canceled")
            else:
                reading = analysis(f"Tune {page}" if first else f"Better {page}")
                if first and page in self.doubtful:
                    reading = reading.model_copy(update={"flags": ["invalid_box"]})
                found[custom_id] = Attempt(reading, self.price)
        return found

    def cancel(self, batch_id: str) -> None:
        self.cancelled.append(batch_id)


@pytest.fixture
def batching(world: World) -> Batching:
    world.reader = Batching()
    return world.reader


def test_batch_two_passes_then_loads(world: World, batching: Batching) -> None:
    batching.doubtful = {2}
    batching.done = False
    job = world.add(3, batch=True)
    assert jobs.advance(world.context, job) == 60
    assert world.job(job).state == "batch"
    assert jobs.advance(world.context, job) == 60
    batching.done = True
    world.run(job)
    assert batching.sent == [["p1-1", "p2-1", "p3-1"], ["p2-2"]]
    assert world.job(job).state == "done"
    # Results arrive in any order; each lands on its own page.
    assert [t.title for t in world.tunes()] == ["Better 2", "Tune 1", "Tune 3"]
    assert [r.cost_usd for r in world.rows()[1]] == [0.02, 0.04, 0.02]


def test_death_while_sending_never_resends_by_itself(world: World, batching: Batching) -> None:
    batching.dies = True
    job = world.add(2, batch=True)
    with pytest.raises(KeyboardInterrupt):
        world.run(job)
    batching.dies = False
    assert world.job(job).state == "sending"
    world.run(job)
    assert (world.job(job).state, world.job(job).reason) == ("paused", "unsure")
    assert batching.sent == []
    jobs.resume(world.context, job, None)
    world.run(job)
    assert world.job(job).state == "done"
    assert batching.sent == [["p1-1", "p2-1"]]


def test_limit_blocks_the_send(world: World, batching: Batching) -> None:
    # Not room for even one page with its margin.
    job = world.add(3, limit=0.01, batch=True)
    world.run(job)
    assert (world.job(job).state, world.job(job).reason) == ("paused", "limit")
    assert batching.sent == []


def test_expired_pages_are_failed_not_charged(world: World, batching: Batching) -> None:
    batching.expired = {2}
    job = world.add(2, batch=True)
    world.run(job)
    assert world.job(job).state == "done"
    assert jobs.failed_pages(world.context, job) == [2]
    assert [r.cost_usd for r in world.rows()[1]] == [0.02, 0.0]


def test_stop_cancels_and_keeps_finished_pages(world: World, batching: Batching) -> None:
    batching.done = False
    job = world.add(3, batch=True)
    jobs.advance(world.context, job)
    jobs.stop(world.context, job)
    assert batching.cancelled == ["batch_1"]
    assert jobs.advance(world.context, job) == 60
    batching.done = True
    world.run(job)
    assert world.job(job).state == "stopped" and world.job(job).batch_id is None
    assert [r.source_page for r in world.rows()[1]] == [1]
    jobs.resume(world.context, job, None)
    batching.cancelled = []
    world.run(job)
    assert batching.sent[-1] == ["p2-1", "p3-1"]
    assert world.job(job).state == "done"


def test_files_sharing_a_limit_count_what_is_already_sent(world: World, batching: Batching) -> None:
    batching.done, batching.price = False, 0.008
    first = world.add(3, limit=0.055, batch=True)
    other = world.add(3, name="Jigs.pdf", batch=True)
    with world.session() as session, session.begin():
        session.get_one(Job, other).run_id = session.get_one(Job, first).run_id
    # Room for either file's batch, not both.
    jobs.advance(world.context, first)
    assert jobs.advance(world.context, other) == 60
    assert len(batching.sent) == 1
    assert world.job(other).state == "reading"
    batching.done = True
    world.run(first)
    world.run(other)
    # What the first really cost leaves room for the second, a part at a time.
    assert batching.sent[1:] == [["p1-1", "p2-1"], ["p3-1"]]
    assert sum(r.cost_usd for r in world.rows()[1]) <= 0.055


def test_death_right_after_collecting_does_not_strand_the_job(
    world: World, batching: Batching, monkeypatch: pytest.MonkeyPatch
) -> None:
    batching.doubtful = {1}
    job = world.add(2, batch=True)
    jobs.advance(world.context, job)
    commit, results = Session.commit, batching.results
    collecting: list[bool] = []

    def noted(batch_id: str, images: dict[str, Path]) -> dict[str, Attempt]:
        collecting.append(True)
        return results(batch_id, images)

    def die_after_collect(session: Session) -> None:
        commit(session)
        if collecting:
            collecting.clear()
            raise KeyboardInterrupt

    monkeypatch.setattr(batching, "results", noted)

    monkeypatch.setattr(Session, "commit", die_after_collect)
    with pytest.raises(KeyboardInterrupt):
        jobs.advance(world.context, job)
    monkeypatch.setattr(Session, "commit", commit)
    world.run(job, steps=20)
    assert world.job(job).state == "done"
    assert batching.sent == [["p1-1", "p2-1"], ["p1-2"]]


def test_a_batch_too_big_for_the_limit_is_sent_in_parts(world: World, batching: Batching) -> None:
    # Room, with the margin, for two pages of three; the estimate for all three is lower.
    batching.done, batching.price = False, 0.008
    job = world.add(3, limit=0.035, batch=True)
    jobs.advance(world.context, job)
    assert batching.sent == [["p1-1", "p2-1"]]
    assert world.job(job).state == "batch"
    batching.done = True
    world.run(job, steps=20)
    # What the first two really cost leaves room for the third.
    assert batching.sent == [["p1-1", "p2-1"], ["p3-1"]]
    assert world.job(job).state == "done"
