from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.db import session_factory
from app.deps import CurrentUser, SessionDep, authenticate
from app.models import Event
from app.services.events import EventBroker, event_to_dict, sse_stream

router = APIRouter(prefix="/events", tags=["events"])


@router.get("")
async def list_events(
    user: CurrentUser,
    session: SessionDep,
    application_id: uuid.UUID | None = None,
    type_prefix: Annotated[str | None, Query(max_length=64)] = None,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    """History, newest first. Paginate with before_id=<smallest id seen>."""
    q = select(Event).where(Event.user_id == user.id)
    if application_id:
        q = q.where(Event.application_id == application_id)
    if type_prefix:
        q = q.where(Event.type.startswith(type_prefix, autoescape=True))
    if before_id:
        q = q.where(Event.id < before_id)
    rows = await session.scalars(q.order_by(Event.id.desc()).limit(limit))
    return [event_to_dict(e) for e in rows]


@router.get("/stream")
async def stream_events(
    request: Request,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    # Authenticate with a short-lived session rather than CurrentUser: a dependency session would
    # stay checked out (idle in transaction) for the whole life of the stream.
    async with session_factory()() as session:
        user_id = (await authenticate(request, session)).id
    broker: EventBroker = request.app.state.event_broker
    last = int(last_event_id) if last_event_id and last_event_id.isdigit() else None
    return StreamingResponse(
        sse_stream(broker, session_factory(), user_id, last),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
