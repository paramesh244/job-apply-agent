import asyncio
import uuid

import httpx

from app.db import session_factory
from app.services.events import emit_event, sse_stream


async def test_events_history_and_pagination(user_client: httpx.AsyncClient) -> None:
    for i in range(3):
        await user_client.post("/api/search-profiles", json={"name": f"P{i}"})
    page1 = (await user_client.get("/api/events", params={"limit": 2})).json()
    assert len(page1) == 2 and page1[0]["id"] > page1[1]["id"]
    page2 = (await user_client.get("/api/events", params={"limit": 50, "before_id": page1[-1]["id"]})).json()
    assert page2 and all(e["id"] < page1[-1]["id"] for e in page2)
    types = {e["type"] for e in page1 + page2}
    assert {"auth.registered", "search_profile.created"} <= types


async def test_events_isolated(user_client: httpx.AsyncClient, make_client) -> None:
    other = await make_client()
    mine = {e["id"] for e in (await user_client.get("/api/events")).json()}
    theirs = {e["id"] for e in (await other.get("/api/events")).json()}
    assert mine and theirs and not (mine & theirs)


async def test_stream_requires_auth(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/events/stream")).status_code == 401
    r = await client.get("/api/events/stream", headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401


async def test_sse_stream_delivers_committed_events(app, user_client: httpx.AsyncClient, make_client) -> None:
    broker = app.state.event_broker
    await asyncio.wait_for(broker.connected.wait(), timeout=10)
    user_id = uuid.UUID(user_client.user["id"])
    other_user_id = uuid.UUID((await make_client()).user["id"])

    stream = sse_stream(broker, session_factory(), user_id, last_event_id=None, heartbeat_s=0.2)
    assert (await anext(stream)).startswith("retry:")

    async def emit(uid: uuid.UUID, msg: str) -> None:
        async with session_factory()() as s:
            await emit_event(s, user_id=uid, type="test.ping", message=msg)
            await s.commit()

    await emit(other_user_id, "not for you")
    await emit(user_id, "hello")
    chunks = []
    while not any("hello" in c for c in chunks):
        chunks.append(await asyncio.wait_for(anext(stream), timeout=10))
    assert not any("not for you" in c for c in chunks)
    await stream.aclose()


async def test_sse_replays_after_last_event_id(user_client: httpx.AsyncClient, app) -> None:
    events = (await user_client.get("/api/events")).json()
    first_id = min(e["id"] for e in events)
    stream = sse_stream(app.state.event_broker, session_factory(), uuid.UUID(user_client.user["id"]),
                        last_event_id=first_id - 1, heartbeat_s=0.2)
    first = await anext(stream)
    assert first.startswith(f"id: {first_id}\n")
    await stream.aclose()

