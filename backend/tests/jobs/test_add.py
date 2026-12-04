from typing import Any

import pytest

from bagpipe.extraction.reader import Unavailable
from bagpipe.jobs import advance as jobs
from bagpipe.jobs.work import job_dir, work_dir
from bagpipe.library.edit import update_tune
from bagpipe.library.search import Query, search
from bagpipe.storage.base import AuthLapsed
from tests.jobs.support import World


class Crash(BaseException):
    """The process dying: nothing handles it."""


def test_add_reads_loads_and_stores(world: World) -> None:
    job = world.add(2)
    world.run(job)
    done = world.job(job)
    assert (done.state, done.reason, done.tunes) == ("done", None, 2)
    with world.session() as session:
        assert search(session, world.user_id, Query())[0] == 2
    pages, readings, sources = world.rows()
    assert [p.reading_version for p in pages] == ["v1", "v1"]
    assert all(p.image_file_id and p.image_md5 for p in pages)
    assert all(t.pdf_file_id and t.pdf_md5 for t in world.tunes())
    assert len(readings) == 2 and len(sources) == 1
    assert [f for f, _ in world.drive_files()].count("Sources") == 1
    assert not job_dir(job).exists()
    assert work_dir().stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize(
    "boundary", ["_source", "_copy", "_prepare", "_read_next", "load_output", "push"]
)
def test_repeating_any_step_pays_once(
    world: World, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    job = world.add(2)
    real = getattr(jobs, boundary)
    died = []

    def dies_after(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        if not died:
            died.append(True)
            raise Crash
        return result

    monkeypatch.setattr(jobs, boundary, dies_after)
    with pytest.raises(Crash):
        world.run(job)
    world.run(job)
    assert world.job(job).state == "done"
    assert sorted(world.reader.reads) == [1, 2]
    pages, _, sources = world.rows()
    assert len(pages) == 2 and len(sources) == 1 and len(world.tunes()) == 2
    folders = [f for f, _ in world.drive_files()]
    assert (folders.count("Sources"), folders.count("pages"), folders.count("tunes")) == (1, 2, 2)


def test_limit_pauses_before_the_page_that_would_pass_it(world: World) -> None:
    world.reader.cost = 0.9
    job = world.add(3, limit=1.0)
    world.run(job)
    paused = world.job(job)
    assert (paused.state, paused.reason) == ("paused", "limit")
    assert world.reader.reads == [1, 2]
    jobs.resume(world.context, job, 5.0)
    world.run(job)
    assert world.job(job).state == "done"
    assert world.reader.reads == [1, 2, 3]


def test_lapsed_signin_pauses_and_resumes(world: World) -> None:
    job = world.add(2)
    assert jobs.advance(world.context, job) == 0
    world.fake.fail_with = AuthLapsed("expired")
    world.run(job)
    assert (world.job(job).state, world.job(job).reason) == ("paused", "reconnect")
    world.fake.fail_with = None
    jobs.resume(world.context, job, None)
    world.run(job)
    assert world.job(job).state == "done"
    assert sorted(world.reader.reads) == [1, 2]


def test_claude_unavailable_pauses(world: World) -> None:
    world.reader.raises = Unavailable("no Claude credentials")
    job = world.add(1)
    world.run(job)
    assert (world.job(job).state, world.job(job).reason) == ("paused", "claude")


def test_failed_page_listed_and_retried_alone_keeping_edits(world: World) -> None:
    world.reader.fail = {2}
    job = world.add(2)
    world.run(job)
    assert world.job(job).state == "done"
    assert jobs.failed_pages(world.context, job) == [2]
    (tune,) = world.tunes()
    with world.session() as session, session.begin():
        update_tune(session, world.user_id, tune.id, {"title": "Mine"})
    world.reader.fail = set()
    jobs.retry_failed(world.context, job)
    world.run(job)
    assert world.reader.reads == [1, 2, 2]
    assert [t.title for t in world.tunes()] == ["Mine", "Tune 2"]
    assert jobs.failed_pages(world.context, job) == []
    # The failed attempt was still paid for.
    with world.session() as session:
        assert jobs.run_of(session, job).limit_usd == pytest.approx(10 - 0.04)


def test_stop_keeps_what_was_paid(world: World) -> None:
    job = world.add(3)
    assert jobs.advance(world.context, job) == 0
    jobs.stop(world.context, job)
    assert jobs.advance(world.context, job) is None
    assert world.job(job).state == "stopped"
    assert len(world.rows()[1]) == len(world.reader.reads)
    jobs.resume(world.context, job, None)
    world.run(job)
    assert sorted(world.reader.reads) == [1, 2, 3]


def test_stop_during_a_read_is_not_undone(world: World) -> None:
    job = world.add(2)
    says = world.reader.says

    def stopping(page: int) -> Any:
        jobs.stop(world.context, job)
        return says(page)

    world.reader.says = stopping
    world.run(job)
    assert world.job(job).state == "stopped"
    assert world.reader.reads == [1]


def test_known_reading_is_free(world: World) -> None:
    first = world.add(2)
    world.run(first)
    again = world.add(2)
    world.run(again)
    assert world.job(again).state == "done"
    assert sorted(world.reader.reads) == [1, 2]
    assert len(world.rows()[0]) == 2 and len(world.tunes()) == 2


def test_unreadable_source_fails_the_job(world: World) -> None:
    job = world.add(1)
    picked = world.job(job).drive_file_id
    assert picked
    (world.fake.root / picked).write_bytes(b"changed")
    world.run(job)
    assert world.job(job).state == "failed"
    assert "changed" in (world.job(job).reason or "")
    assert world.reader.reads == []
