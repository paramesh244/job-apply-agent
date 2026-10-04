"""The agent: status, start / pause / stop, run now, schedule settings."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.deps import CurrentUser, SessionDep
from app.models import EngineSettings, Task, User
from app.models.enums import Actor, EngineRunState
from app.schemas.agent import AgentOut, AgentSettingsIn, ProblemOut
from app.services import engine, queue
from app.services.events import emit_event
from app.services.platforms import PLATFORMS

router = APIRouter(prefix="/agent", tags=["agent"])


def _window(es: EngineSettings) -> tuple[str, str, list[int]]:
    w = (es.run_windows or [{}])[0]
    return w.get("start", "00:00"), w.get("end", "24:00"), list(w.get("days", range(7)))


async def _out(session: SessionDep, user: User) -> AgentOut:
    st = await engine.get_state(session, user.id)
    # updated_at is set by the database on every change; load it explicitly (async can't lazy-load).
    await session.refresh(st)
    es = await engine.get_settings(session, user.id)
    start, end, days = _window(es)
    last: datetime | None = await session.scalar(
        select(func.max(Task.created_at)).where(Task.user_id == user.id, Task.kind == "discover")
    )
    return AgentOut(
        state=st.state.value,
        reason=st.reason,
        current_action=st.current_action,
        updated_at=st.updated_at,
        worker_online=await engine.worker_online(session),
        in_run_window=engine.in_run_window(es),
        problems=[ProblemOut(**p.__dict__) for p in await engine.readiness(session, user.id)],
        queue=await queue.counts(session, user.id),
        searching=[PLATFORMS[p].label for p in engine.searchable_platforms(es)],
        last_search_at=last,
        discover_every_min=es.discover_every_min,
        timezone=es.timezone,
        window_start=start,
        window_end=end,
        window_days=days,
    )


async def _require_ready(session: SessionDep, user: User) -> None:
    problems = await engine.readiness(session, user.id)
    if problems:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Before the agent can run: " + "; ".join(p.message for p in problems)
        )


@router.get("", response_model=AgentOut)
async def get_agent(user: CurrentUser, session: SessionDep) -> AgentOut:
    out = await _out(session, user)
    await session.commit()  # get_state/get_settings may have created the rows
    return out


@router.post("/start", response_model=AgentOut)
async def start(user: CurrentUser, session: SessionDep) -> AgentOut:
    await _require_ready(session, user)
    await engine.set_run_state(session, user.id, EngineRunState.running)
    # Search right away rather than waiting for the next scheduler tick (only what's due).
    es = await engine.get_settings(session, user.id)
    if engine.in_run_window(es):
        await engine.enqueue_discovery(session, user.id, only_due=True)
    await session.commit()
    return await _out(session, user)


@router.post("/pause", response_model=AgentOut)
async def pause(user: CurrentUser, session: SessionDep) -> AgentOut:
    await engine.set_run_state(session, user.id, EngineRunState.paused)
    await session.commit()
    return await _out(session, user)


@router.post("/stop", response_model=AgentOut)
async def stop(user: CurrentUser, session: SessionDep) -> AgentOut:
    await engine.set_run_state(session, user.id, EngineRunState.stopped)
    await session.commit()
    return await _out(session, user)


@router.post("/cancel", response_model=AgentOut)
async def cancel(user: CurrentUser, session: SessionDep) -> AgentOut:
    """Stop searching now: cancel every waiting and running step. The agent's on/off state is kept,
    so a running agent searches again at its next scheduled time."""
    cancelled = await queue.cancel_all(session, user.id)
    st = await engine.get_state(session, user.id)
    st.current_action = None
    if cancelled:
        later = " The agent keeps its schedule." if st.state == EngineRunState.running else ""
        await emit_event(
            session,
            user_id=user.id,
            type="agent.cancelled",
            actor=Actor.user,
            message=f"Stopped searching ({cancelled} step{'s' if cancelled != 1 else ''} cancelled).{later}",
        )
    await session.commit()
    return await _out(session, user)


@router.post("/run-now", response_model=AgentOut)
async def run_now(user: CurrentUser, session: SessionDep) -> AgentOut:
    """Search every profile and platform once, now, even outside the run window or while stopped."""
    await _require_ready(session, user)
    queued = await engine.enqueue_discovery(session, user.id, only_due=False, manual=True)
    await emit_event(
        session,
        user_id=user.id,
        type="agent.run_now",
        actor=Actor.user,
        message=f"Asked for a search now ({queued} search{'es' if queued != 1 else ''} queued)"
        if queued
        else "Asked for a search now (already queued)",
    )
    await session.commit()
    return await _out(session, user)


@router.put("/settings", response_model=AgentOut)
async def update_settings(body: AgentSettingsIn, user: CurrentUser, session: SessionDep) -> AgentOut:
    es = await engine.get_settings(session, user.id)
    es.discover_every_min = body.discover_every_min
    es.timezone = body.timezone
    es.run_windows = [{"days": body.window_days, "start": body.window_start, "end": body.window_end}]
    await emit_event(
        session,
        user_id=user.id,
        type="agent.settings",
        actor=Actor.user,
        message=f"Agent schedule: every {body.discover_every_min} min, {body.window_start}-"
        f"{body.window_end} ({body.timezone})",
    )
    await session.commit()
    return await _out(session, user)
