import asyncio
from collections.abc import Awaitable, Callable

from sqlalchemy import text

from bagpipe.jobs.queue import Queue
from bagpipe.library.db import migrate
from tests.jobs.support import World


async def until(done: Callable[[], bool], seconds: float = 20) -> None:
    for _ in range(int(seconds / 0.05)):
        if done():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timed out")


def url_of(world: World) -> str:
    return world.engine.url.render_as_string(hide_password=False)


def running(world: World, body: Callable[[Queue], Awaitable[None]]) -> None:
    async def main() -> None:
        queue = Queue(url_of(world), world.context)
        await queue.start()
        try:
            await body(queue)
        finally:
            await queue.close()

    asyncio.run(main())


def test_woken_job_runs_to_done(world: World) -> None:
    async def body(queue: Queue) -> None:
        job = world.add(2)
        await asyncio.to_thread(queue.wake, job)
        await until(lambda: world.job(job).state == "done")

    running(world, body)
    assert sorted(world.reader.reads) == [1, 2]


def test_start_picks_up_unfinished_jobs(world: World) -> None:
    job = world.add(1)

    async def body(queue: Queue) -> None:
        await until(lambda: world.job(job).state == "done")

    running(world, body)


def test_a_stalled_queue_job_does_not_block_its_lock(world: World) -> None:
    job = world.add(1)
    with world.session() as session, session.begin():
        # As left by a process that died while running it.
        session.execute(
            text(
                "INSERT INTO procrastinate_jobs"
                " (queue_name, task_name, lock, queueing_lock, args, status)"
                " VALUES ('default', 'advance_job', :lock, :lock,"
                " jsonb_build_object('job_id', CAST(:job AS int)), 'doing')"
            ),
            {"lock": f"job-{job}", "job": job},
        )

    async def body(queue: Queue) -> None:
        await until(lambda: world.job(job).state == "done")

    running(world, body)


def test_only_one_server_works_the_queue(world: World) -> None:
    async def body(first: Queue) -> None:
        second = Queue(url_of(world), world.context)
        await second.start()
        assert first.working and not second.working
        await second.close()

    running(world, body)


def test_migrate_from_stage_1_database_keeps_data(fresh_database: str) -> None:
    from alembic import command
    from sqlalchemy import create_engine

    from bagpipe.library.db import alembic_config

    command.upgrade(alembic_config(fresh_database), "0004")
    engine = create_engine(fresh_database)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO users (email) VALUES ('kept@example.test')"))
    migrate(fresh_database)
    migrate(fresh_database)  # and again, with nothing to do
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM users")) == 1
        assert connection.scalar(text("SELECT count(*) FROM procrastinate_jobs")) == 0
    engine.dispose()
