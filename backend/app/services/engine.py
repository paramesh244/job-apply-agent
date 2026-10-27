"""Agent control: readiness, start / pause / stop, run windows, and the scheduler that enqueues
discovery runs.

Each (active search profile, platform) pair is searched every `discover_every_min` minutes while the
user's agent is running and inside a run window. Platforms must be switched on (Overview) and be
one the agent can search (`DISCOVERY_PLATFORMS`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import String, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    EngineSettings,
    EngineState,
    MasterProfile,
    SearchProfile,
    Task,
    WorkerHeartbeat,
)
from app.models.enums import Actor, ApplicationStatus, EngineRunState, TaskStatus
from app.services import queue
from app.services.discovery.sources import DISCOVERY_PLATFORMS
from app.services.events import emit_event
from app.services.platforms import PLATFORMS, platform_settings
from app.services.resume import enqueue_tailor, tailoring_on

WORKER_STALE = timedelta(minutes=2)
# Older matches are past the freshness window that makes applying worthwhile.
TAILOR_BACKFILL = timedelta(hours=48)


@dataclass
class Problem:
    key: str
    message: str
    href: str


def discover_key(search_profile_id: uuid.UUID, platform: str) -> str:
    return f"discover:{search_profile_id}:{platform}"


async def get_state(session: AsyncSession, user_id: uuid.UUID) -> EngineState:
    st = await session.get(EngineState, user_id)
    if st is None:
        st = EngineState(user_id=user_id, state=EngineRunState.stopped)
        session.add(st)
        await session.flush()
    return st


async def get_settings(session: AsyncSession, user_id: uuid.UUID) -> EngineSettings:
    es = await session.get(EngineSettings, user_id)
    if es is None:
        es = EngineSettings(user_id=user_id)
        session.add(es)
        await session.flush()
    return es


def searchable_platforms(es: EngineSettings) -> list[str]:
    """Platforms switched on for the agent that it can also search."""
    settings = platform_settings(es.platforms)
    return [p for p in PLATFORMS if settings[p].get("enabled") and p in DISCOVERY_PLATFORMS]


async def active_profiles(session: AsyncSession, user_id: uuid.UUID) -> list[SearchProfile]:
    rows = await session.scalars(
        select(SearchProfile)
        .where(SearchProfile.user_id == user_id, SearchProfile.is_active.is_(True))
        .order_by(SearchProfile.created_at)
    )
    return [sp for sp in rows if sp.titles or sp.keywords]


def pairs(profiles: list[SearchProfile], platforms: list[str]) -> list[tuple[SearchProfile, str]]:
    """(profile, platform) searches to run: the platforms each profile ticks, plus the ones every
    profile uses (career sites)."""
    return [
        (sp, p)
        for sp in profiles
        for p in platforms
        if p in (sp.platforms or []) or PLATFORMS[p].every_profile
    ]


async def readiness(session: AsyncSession, user_id: uuid.UUID) -> list[Problem]:
    problems: list[Problem] = []
    has_profile = await session.scalar(
        select(MasterProfile.id).where(MasterProfile.user_id == user_id, MasterProfile.is_current.is_(True))
    )
    if not has_profile:
        problems.append(Problem("resume", "Upload your master resume", "/resumes"))
    profiles = await active_profiles(session, user_id)
    if not profiles:
        problems.append(
            Problem(
                "search_profile", "Add an active search profile with at least one job title", "/preferences"
            )
        )
    platforms = searchable_platforms(await get_settings(session, user_id))
    if not platforms:
        problems.append(
            Problem(
                "platform",
                "Switch on LinkedIn, Naukri, Indeed or Career sites (the ones the agent can search so far)",
                "/overview",
            )
        )
    elif profiles and not pairs(profiles, platforms):
        problems.append(
            Problem(
                "overlap",
                "None of your active search profiles searches a platform that's switched on",
                "/preferences",
            )
        )
    return problems


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Asia/Kolkata")


def in_run_window(es: EngineSettings, now: datetime | None = None) -> bool:
    now = (now or datetime.now(UTC)).astimezone(_zone(es.timezone))
    windows = es.run_windows or []
    if not windows:
        return True
    hhmm = now.strftime("%H:%M")
    for w in windows:
        if now.weekday() not in w.get("days", range(7)):
            continue
        start, end = w.get("start", "00:00"), w.get("end", "24:00")
        if (start <= hhmm < end) if start <= end else (hhmm >= start or hhmm < end):  # overnight windows
            return True
    return False


async def worker_online(session: AsyncSession) -> bool:
    seen = await session.scalar(select(func.max(WorkerHeartbeat.seen_at)))
    return seen is not None and seen > datetime.now(UTC) - WORKER_STALE


async def last_runs(session: AsyncSession, keys: list[str]) -> dict[str, datetime]:
    if not keys:
        return {}
    rows = await session.execute(
        select(Task.dedupe_key, func.max(Task.created_at))
        .where(Task.kind == "discover", Task.dedupe_key.in_(keys))
        .group_by(Task.dedupe_key)
    )
    return {k: t for k, t in rows if k}


async def enqueue_discovery(
    session: AsyncSession, user_id: uuid.UUID, *, only_due: bool, manual: bool = False
) -> int:
    """Queue a discovery run for every (profile, platform) pair; with `only_due`, only those whose
    last run is older than the interval. Returns how many were queued."""
    es = await get_settings(session, user_id)
    todo = pairs(await active_profiles(session, user_id), searchable_platforms(es))
    keys = [discover_key(sp.id, p) for sp, p in todo]
    last = await last_runs(session, keys) if only_due else {}
    due_before = datetime.now(UTC) - timedelta(minutes=es.discover_every_min)
    queued = 0
    for (sp, platform), key in zip(todo, keys, strict=True):
        if only_due and key in last and last[key] > due_before:
            continue
        task_id = await queue.enqueue(
            session,
            kind="discover",
            user_id=user_id,
            dedupe_key=key,
            priority=50,
            manual=manual,
            payload={"search_profile_id": str(sp.id), "platform": platform},
        )
        queued += task_id is not None
    await requeue_unchecked(session, user_id, manual=manual)
    return queued


async def requeue_unchecked(session: AsyncSession, user_id: uuid.UUID, *, manual: bool = False) -> int:
    """Queue a check for every job still waiting for one, and tailoring for recent matches without
    a resume. Stop cancels queued work, so without this those jobs would stay in "Checking" (or
    without a resume) forever. Already-queued tasks are left alone."""
    ids = await session.scalars(
        select(Application.id).where(
            Application.user_id == user_id, Application.status == ApplicationStatus.discovered
        )
    )
    queued = 0
    for app_id in ids:
        task_id = await queue.enqueue(
            session,
            kind="evaluate",
            user_id=user_id,
            dedupe_key=f"evaluate:{app_id}",
            priority=80,
            payload={"application_id": str(app_id)},
            manual=manual,
        )
        queued += task_id is not None
    return queued + await requeue_untailored(session, user_id, manual=manual)


async def requeue_untailored(session: AsyncSession, user_id: uuid.UUID, *, manual: bool = False) -> int:
    """Queue tailoring for recent matches without a resume whose tailoring was cancelled (by Stop)
    or never queued. Matches whose tailoring finished or gave up aren't retried here, so a failing
    job can't cost an AI call every minute; the user can still regenerate it."""
    if not await tailoring_on(session, user_id):
        return 0
    settled = (
        select(Task.id)
        .where(
            Task.kind == "tailor",
            Task.dedupe_key == func.concat("tailor:", func.cast(Application.id, String)),
            Task.status.in_([TaskStatus.succeeded, TaskStatus.dead]),
        )
        .exists()
    )
    ids = await session.scalars(
        select(Application.id).where(
            Application.user_id == user_id,
            Application.status == ApplicationStatus.matched,
            Application.resume_version_id.is_(None),
            Application.created_at > datetime.now(UTC) - TAILOR_BACKFILL,
            ~settled,
        )
    )
    queued = 0
    for app_id in ids:
        queued += await enqueue_tailor(session, user_id, app_id, manual=manual) is not None
    return queued


async def set_run_state(
    session: AsyncSession,
    user_id: uuid.UUID,
    state: EngineRunState,
    *,
    reason: str | None = None,
    actor: Actor = Actor.user,
) -> EngineState:
    st = await get_state(session, user_id)
    previous = st.state
    st.state, st.reason = state, reason
    if state != EngineRunState.running:
        st.current_action = None
    dropped = 0
    if state == EngineRunState.stopped:
        dropped = await queue.cancel_all(session, user_id)
    if previous != state:
        verb = {
            EngineRunState.running: "Started",
            EngineRunState.paused: "Paused",
            EngineRunState.stopped: "Stopped",
        }[state]
        msg = f"{verb} the agent" + (f": {reason}" if reason else "")
        if dropped:
            msg += f" ({dropped} step{'s' if dropped != 1 else ''} cancelled)"
        await emit_event(session, user_id=user_id, type=f"agent.{state.value}", message=msg, actor=actor)
    return st


async def set_action(session: AsyncSession, user_id: uuid.UUID, action: str | None) -> None:
    st = await get_state(session, user_id)
    st.current_action = action
    await session.commit()


async def scheduler_tick(session: AsyncSession) -> dict[str, Any]:
    """Queue due discovery runs for every running agent inside its run window."""
    users = await session.scalars(
        select(EngineState.user_id).where(EngineState.state == EngineRunState.running)
    )
    queued = 0
    for user_id in list(users):
        es = await get_settings(session, user_id)
        if in_run_window(es):
            queued += await enqueue_discovery(session, user_id, only_due=True)
    await queue.prune(session)
    await session.commit()
    return {"queued": queued}
