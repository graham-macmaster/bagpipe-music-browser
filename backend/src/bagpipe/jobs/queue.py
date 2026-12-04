"""When each job takes its next step. What is unfinished is in our own tables."""

import asyncio
import contextlib
import logging

import procrastinate
from procrastinate.jobs import Status
from psycopg import AsyncConnection
from sqlalchemy import make_url, or_, select

from bagpipe.jobs.advance import advance
from bagpipe.jobs.state import ACTIVE, Context
from bagpipe.library.models import Job

_LOCK = 0x62616770  # a Postgres advisory lock: one server works the queue
_log = logging.getLogger(__name__)


class Queue:
    def __init__(self, url: str, context: Context) -> None:
        self._context = context
        self._conninfo = (
            make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
        )
        self._app = procrastinate.App(
            connector=procrastinate.PsycopgConnector(conninfo=self._conninfo)
        )
        # Retried so that a database hiccup does not strand a job until restart.
        retry = procrastinate.RetryStrategy(max_attempts=20, wait=30)
        self._task = self._app.task(name="advance_job", retry=retry)(self._advance)
        self._worker: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._guard: AsyncConnection | None = None

    @property
    def working(self) -> bool:
        return self._worker is not None

    async def start(self) -> None:
        self._guard = await AsyncConnection.connect(self._conninfo, autocommit=True)
        found = await (
            await self._guard.execute("SELECT pg_try_advisory_lock(%s)", (_LOCK,))
        ).fetchone()
        if not (found and found[0]):
            _log.warning("another Bagpipe server is reading music; this one will not")
            await self._guard.close()
            self._guard = None
            return
        await self._app.open_async()
        self._loop = asyncio.get_running_loop()
        # Holding the lock, anything still "doing" was left by a process that died.
        for stale in await self._app.job_manager.get_stalled_jobs(seconds_since_heartbeat=0):
            await self._app.job_manager.finish_job(stale, Status.FAILED, delete_job=True)
        for job_id in await asyncio.to_thread(self._unfinished):
            await self._defer(job_id, 0)
        self._worker = asyncio.create_task(
            self._app.run_worker_async(
                concurrency=1, install_signal_handlers=False, shutdown_graceful_timeout=5
            )
        )

    async def close(self) -> None:
        if self._worker is None:
            return
        self._worker.cancel()
        with contextlib.suppress(asyncio.CancelledError, TimeoutError):
            await asyncio.wait_for(self._worker, timeout=30)
        self._worker = self._loop = None
        await self._app.close_async()
        if self._guard:
            await self._guard.close()

    def wake(self, job_id: int) -> None:
        """Take a step soon. For request threads, not the event loop."""
        if self._loop:
            asyncio.run_coroutine_threadsafe(self._defer(job_id, 0), self._loop).result(10)

    def _unfinished(self) -> list[int]:
        with self._context.sessions() as session:
            return list(
                session.scalars(
                    select(Job.id)
                    .where(
                        Job.user_id == self._context.user_id,
                        or_(
                            Job.state.in_(ACTIVE),
                            (Job.state == "stopped") & Job.batch_id.is_not(None),
                        ),
                    )
                    .order_by(Job.id)
                )
            )

    async def _defer(self, job_id: int, delay: float) -> None:
        lock = f"job-{job_id}"
        # If one is already waiting, that will take the step.
        with contextlib.suppress(procrastinate.exceptions.AlreadyEnqueued):
            await self._task.configure(
                lock=lock, queueing_lock=lock, schedule_in={"seconds": int(delay)}
            ).defer_async(job_id=job_id)

    async def _advance(self, job_id: int) -> None:
        delay = await asyncio.to_thread(advance, self._context, job_id)
        self._context.changed()
        if delay is not None:
            await self._defer(job_id, delay)
