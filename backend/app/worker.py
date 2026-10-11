"""Background worker: `python -m app.worker`.

One loop per process: every minute the scheduler queues due discovery runs; otherwise the worker
takes one task at a time from the queue and runs it (search, check a job, tailor a resume). Running
one task at a time per process also keeps request rates to the job sites low. A heartbeat row tells
the dashboard the worker is alive.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.db import dispose_engine, init_engine, session_factory
from app.logging import configure_logging
from app.models import Task, WorkerHeartbeat
from app.models.enums import Actor
from app.services import engine, queue
from app.services.discovery import pipeline
from app.services.discovery.types import SourceError
from app.services.events import emit_event
from app.services.resume.service import run_tailor

log = logging.getLogger("jobpilot.worker")

Handler = Callable[[Any, Task], Awaitable[dict[str, Any]]]
HANDLERS: dict[str, Handler] = {
    "discover": pipeline.run_discover,
    "evaluate": pipeline.run_evaluate,
    "tailor": run_tailor,
}


async def _heartbeat(worker_id: str, current: str | None = None) -> None:
    async with session_factory()() as s:
        stmt = insert(WorkerHeartbeat).values(worker_id=worker_id, current_task=current)
        await s.execute(
            stmt.on_conflict_do_update(
                index_elements=["worker_id"], set_={"seen_at": func.now(), "current_task": current}
            )
        )
        await s.commit()


async def _beat_forever(worker_id: str, state: dict[str, str | None], every_s: float) -> None:
    while True:
        await asyncio.sleep(every_s)
        with contextlib.suppress(Exception):
            await _heartbeat(worker_id, state.get("current"))


async def run_one(worker_id: str) -> bool:
    """Claim and run one task. False if there was nothing to do."""
    sessions = session_factory()
    async with sessions() as s:
        task = await queue.claim(s, worker_id)
    if task is None:
        return False
    handler = HANDLERS.get(task.kind)
    started = time.monotonic()
    try:
        if handler is None:
            raise ValueError(f"unknown task kind {task.kind!r}")
        result = await handler(sessions, task)
    except queue.TaskCancelled:
        log.info("task %s %s cancelled by the user", task.kind, task.id)
    except SourceError as e:
        async with sessions() as s:
            status = await queue.fail(s, task, str(e))
        log.warning("task %s %s failed (%s): %s", task.kind, task.id, status.value, e)
    except Exception as e:
        log.exception("task %s %s crashed", task.kind, task.id)
        async with sessions() as s:
            status = await queue.fail(s, task, f"{type(e).__name__}: {e}")
            if task.user_id and status.value == "dead":
                await emit_event(
                    s,
                    user_id=task.user_id,
                    type="agent.task_failed",
                    level="error",
                    actor=Actor.system,
                    message=f"A {task.kind} step failed repeatedly and was set aside: {type(e).__name__}",
                    data={"task_id": str(task.id)},
                )
                await s.commit()
    else:
        async with sessions() as s:
            await queue.complete(s, task.id)
        log.info("task %s %s done in %.1fs: %s", task.kind, task.id, time.monotonic() - started, result)
    finally:
        if task.user_id:  # never leave a stale "Searching..." on the dashboard
            async with sessions() as s:
                with contextlib.suppress(Exception):
                    await engine.set_action(s, task.user_id, None)
    return True


async def run_worker(
    stop: asyncio.Event,
    *,
    poll_s: float = 3.0,
    tick_s: float = 60.0,
    beat_s: float = 30.0,
    worker_id: str | None = None,
) -> None:
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"[:100]
    state: dict[str, str | None] = {"current": None}
    await _heartbeat(worker_id)
    beat = asyncio.create_task(_beat_forever(worker_id, state, beat_s))
    log.info("worker %s started", worker_id)
    last_tick = float("-inf")
    try:
        while not stop.is_set():
            if time.monotonic() - last_tick >= tick_s:
                last_tick = time.monotonic()
                try:
                    async with session_factory()() as s:
                        await engine.scheduler_tick(s)
                except Exception:
                    log.exception("scheduler tick failed")
            try:
                did_work = await run_one(worker_id)
            except Exception:
                log.exception("claiming a task failed")
                did_work = False
            if not did_work:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=poll_s)
    finally:
        beat.cancel()
        with contextlib.suppress(Exception):
            async with session_factory()() as s:
                await s.execute(delete(WorkerHeartbeat).where(WorkerHeartbeat.worker_id == worker_id))
                await s.commit()
        log.info("worker %s stopped", worker_id)


async def main() -> None:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    init_engine()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        await run_worker(stop)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
