"""Postgres task queue (the `tasks` table).

- `enqueue` skips a task whose `dedupe_key` is already queued/running/failed (partial unique index).
- `claim` takes one runnable task with FOR UPDATE SKIP LOCKED, so several workers never share one.
  A running task whose lease expired (its worker died) is claimed again.
- Tasks only run while their user's agent is running, unless enqueued with `manual=True` ("Run now").
- Failures retry with exponential backoff; after `max_attempts` a task is `dead` (the dead-letter queue).
"""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Task
from app.models.enums import TaskStatus

LEASE = timedelta(minutes=10)
_ACTIVE = "dedupe_key IS NOT NULL AND status IN ('queued', 'running', 'failed')"


async def enqueue(
    session: AsyncSession,
    *,
    kind: str,
    user_id: uuid.UUID | None,
    payload: dict[str, Any] | None = None,
    dedupe_key: str | None = None,
    priority: int = 100,
    delay: timedelta | None = None,
    max_attempts: int = 3,
    manual: bool = False,
) -> uuid.UUID | None:
    """Returns the new task's ID, or None if an identical task is already pending."""
    values = {
        "id": uuid.uuid4(),
        "user_id": user_id,
        "kind": kind,
        "payload": {**(payload or {}), **({"manual": True} if manual else {})},
        "dedupe_key": dedupe_key,
        "priority": priority,
        "max_attempts": max_attempts,
        "run_after": func.now() + (delay or timedelta()),
    }
    stmt = (
        insert(Task)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["dedupe_key"], index_where=text(_ACTIVE))
        .returning(Task.id)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


_CLAIM = text("""
UPDATE tasks SET status = 'running', locked_by = :worker, lease_until = now() + :lease,
                 attempts = attempts + 1, updated_at = now()
WHERE id = (
    SELECT t.id FROM tasks t
    LEFT JOIN engine_state e ON e.user_id = t.user_id
    WHERE ((t.status IN ('queued', 'failed') AND t.run_after <= now())
           OR (t.status = 'running' AND t.lease_until < now()))
      AND (t.user_id IS NULL OR e.state = 'running' OR (t.payload->>'manual') = 'true')
    ORDER BY t.priority, t.run_after
    FOR UPDATE OF t SKIP LOCKED
    LIMIT 1
)
RETURNING id
""")


async def claim(session: AsyncSession, worker: str) -> Task | None:
    row = (await session.execute(_CLAIM, {"worker": worker, "lease": LEASE})).mappings().first()
    await session.commit()
    if row is None:
        return None
    return await session.get(Task, row["id"], populate_existing=True)


async def complete(session: AsyncSession, task_id: uuid.UUID) -> None:
    await session.execute(
        update(Task)
        .where(Task.id == task_id, Task.status == TaskStatus.running)  # don't undo a cancel
        .values(status=TaskStatus.succeeded, lease_until=None, locked_by=None, last_error=None)
    )
    await session.commit()


def backoff(attempts: int) -> timedelta:
    base = 30 * 2 ** max(attempts - 1, 0)
    return timedelta(seconds=min(base, 3600) * random.uniform(0.8, 1.2))  # noqa: S311 - jitter, not crypto


async def fail(session: AsyncSession, task: Task, error: str, *, retry: bool = True) -> TaskStatus:
    dead = not retry or task.attempts >= task.max_attempts
    status = TaskStatus.dead if dead else TaskStatus.failed
    await session.execute(
        update(Task)
        .where(Task.id == task.id, Task.status == TaskStatus.running)  # don't undo a cancel
        .values(
            status=status,
            last_error=error[:2000],
            lease_until=None,
            locked_by=None,
            run_after=datetime.now(UTC) + (timedelta() if dead else backoff(task.attempts)),
        )
    )
    await session.commit()
    return status


async def counts(session: AsyncSession, user_id: uuid.UUID) -> dict[str, int]:
    rows = await session.execute(
        select(Task.status, func.count()).where(Task.user_id == user_id).group_by(Task.status)
    )
    out = {s.value: 0 for s in TaskStatus}
    out.update({(s.value if hasattr(s, "value") else s): n for s, n in rows})
    return out


class TaskCancelled(Exception):
    """Raised inside a task handler once the user has cancelled the task."""


async def cancel_all(session: AsyncSession, user_id: uuid.UUID) -> int:
    """Cancel a user's waiting, retrying and running tasks. Running ones notice at their next
    `check_cancelled` and stop. Cancelled tasks stay in the table, so the scheduler still sees when
    each search last ran and doesn't immediately start the same one again."""
    result = await session.execute(
        update(Task)
        .where(
            Task.user_id == user_id,
            Task.status.in_([TaskStatus.queued, TaskStatus.failed, TaskStatus.running]),
        )
        .values(status=TaskStatus.cancelled, lease_until=None)
    )
    return getattr(result, "rowcount", 0) or 0


async def check_cancelled(session: AsyncSession, task_id: uuid.UUID) -> None:
    status = await session.scalar(select(Task.status).where(Task.id == task_id))
    if status == TaskStatus.cancelled:
        raise TaskCancelled


async def prune(session: AsyncSession, older_than: timedelta = timedelta(days=7)) -> None:
    await session.execute(
        delete(Task).where(
            Task.status.in_([TaskStatus.succeeded, TaskStatus.cancelled]),
            Task.updated_at < datetime.now(UTC) - older_than,
        )
    )
