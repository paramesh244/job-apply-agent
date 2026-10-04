"""Events: append-only audit trail + job timeline + live log.

`emit_event` inserts a row and issues `pg_notify` in the *same transaction*, so listeners only
hear about committed events. Each API process runs one `EventBroker` (a single LISTEN connection)
that fans notifications out to per-user SSE subscribers.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.logging import scrub
from app.models import Event
from app.models.enums import Actor

log = logging.getLogger(__name__)
CHANNEL = "jp_events"


async def emit_event(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    type: str,
    message: str,
    data: dict[str, Any] | None = None,
    application_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
    actor: Actor = Actor.system,
    level: str = "info",
) -> Event:
    ev = Event(
        user_id=user_id,
        application_id=application_id,
        task_id=task_id,
        type=type,
        level=level,
        actor=actor,
        message=scrub(message),
        data=scrub(data or {}),
    )
    session.add(ev)
    await session.flush()
    await session.execute(
        text("SELECT pg_notify(:ch, :payload)"),
        {"ch": CHANNEL, "payload": json.dumps({"id": ev.id, "user_id": str(user_id)})},
    )
    return ev


def event_to_dict(ev: Event) -> dict[str, Any]:
    return {
        "id": ev.id,
        "type": ev.type,
        "level": ev.level,
        "actor": ev.actor.value if hasattr(ev.actor, "value") else ev.actor,
        "message": ev.message,
        "data": ev.data,
        "application_id": str(ev.application_id) if ev.application_id else None,
        "created_at": ev.created_at.isoformat() if ev.created_at else None,
    }


class EventBroker:
    """One LISTEN connection per process; reconnects with backoff if the connection drops."""

    def __init__(self, dsn: str):
        self.dsn = dsn
        self._subs: dict[str, set[asyncio.Queue[int]]] = defaultdict(set)
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()
        self.connected = asyncio.Event()

    def subscribe(self, user_id: uuid.UUID) -> asyncio.Queue[int]:
        q: asyncio.Queue[int] = asyncio.Queue(maxsize=1000)
        self._subs[str(user_id)].add(q)
        return q

    def unsubscribe(self, user_id: uuid.UUID, q: asyncio.Queue[int]) -> None:
        subs = self._subs.get(str(user_id))
        if subs:
            subs.discard(q)
            if not subs:
                self._subs.pop(str(user_id), None)

    def publish(self, user_id: str, event_id: int) -> None:
        for q in list(self._subs.get(user_id, ())):
            if q.full():  # slow consumer: drop oldest; the stream re-reads from the DB anyway
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            q.put_nowait(event_id)

    def _on_notify(self, _conn: Any, _pid: int, _channel: str, payload: str) -> None:
        try:
            msg = json.loads(payload)
            self.publish(msg["user_id"], int(msg["id"]))
        except (ValueError, KeyError):
            log.warning("bad event notification payload")

    async def _run(self) -> None:
        backoff = 1.0
        stop_wait = asyncio.create_task(self._stopping.wait())
        try:
            while not self._stopping.is_set():
                conn = None
                try:
                    conn = await asyncpg.connect(self.dsn)
                    await conn.add_listener(CHANNEL, self._on_notify)
                    self.connected.set()
                    backoff = 1.0
                    while not self._stopping.is_set() and not conn.is_closed():
                        await asyncio.wait({stop_wait}, timeout=5)
                except Exception:
                    log.exception("event broker connection failed; retrying")
                finally:
                    self.connected.clear()
                    if conn is not None and not conn.is_closed():
                        await conn.close()
                if not self._stopping.is_set():
                    # Wake subscribers so they re-read from the DB after reconnecting.
                    for user_id in list(self._subs):
                        self.publish(user_id, 0)
                    await asyncio.wait({stop_wait}, timeout=backoff)
                    backoff = min(backoff * 2, 30)
        finally:
            stop_wait.cancel()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="event-broker")

    async def stop(self) -> None:
        self._stopping.set()
        if self._task:
            await self._task


async def fetch_events_after(
    sessions: async_sessionmaker[AsyncSession], user_id: uuid.UUID, after_id: int, limit: int = 200
) -> list[dict[str, Any]]:
    async with sessions() as s:
        rows = await s.scalars(
            select(Event).where(Event.user_id == user_id, Event.id > after_id).order_by(Event.id).limit(limit)
        )
        return [event_to_dict(e) for e in rows]


def format_sse(ev: dict[str, Any]) -> str:
    return f"id: {ev['id']}\ndata: {json.dumps(ev, default=str)}\n\n"


async def sse_stream(
    broker: EventBroker,
    sessions: async_sessionmaker[AsyncSession],
    user_id: uuid.UUID,
    last_event_id: int | None,
    heartbeat_s: float = 15.0,
) -> AsyncIterator[str]:
    """Replay events after Last-Event-ID, then stream new ones. Notifications only carry IDs;
    the payload is always read back from the DB, scoped to the user."""
    q = broker.subscribe(user_id)
    try:
        last = last_event_id or 0
        if last_event_id is None:
            # Fresh connection: start from the current tail (the UI loads history separately).
            async with sessions() as s:
                tail = await s.scalar(
                    select(Event.id).where(Event.user_id == user_id).order_by(Event.id.desc()).limit(1)
                )
            last = tail or 0
        else:
            for ev in await fetch_events_after(sessions, user_id, last, limit=500):
                last = ev["id"]
                yield format_sse(ev)
        yield "retry: 3000\n\n"
        while True:
            try:
                await asyncio.wait_for(q.get(), timeout=heartbeat_s)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            for ev in await fetch_events_after(sessions, user_id, last):
                last = ev["id"]
                yield format_sse(ev)
    finally:
        broker.unsubscribe(user_id, q)
