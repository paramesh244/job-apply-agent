"""Connect job platforms and switch them on or off for the agent.

Connecting stores an encrypted browser session that the user captured by signing in themselves,
either in a sign-in window opened on this computer or by pasting an exported cookie file. Platform
passwords are never sent here.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select

from app.config import get_settings
from app.deps import CurrentUser, SessionDep
from app.llm import web_search_provider
from app.models import EngineSettings, PlatformSession, User
from app.models.enums import Actor, Platform, SessionStatus
from app.schemas.platforms import PlatformOut, PlatformsOut, PlatformUpdate, SessionFileIn
from app.security.crypto import Envelope
from app.services.discovery.sources import DISCOVERY_PLATFORMS
from app.services.events import emit_event
from app.services.platforms import PLATFORMS, PlatformInfo, platform_settings, session_purpose
from app.services.platforms.login_browser import LoginBrowser, LoginWindowError, get_login_browser
from app.services.platforms.session_state import SessionStateError, normalize_storage_state

router = APIRouter(prefix="/platforms", tags=["platforms"])
LoginBrowserDep = Annotated[LoginBrowser, Depends(get_login_browser)]


def _platform(platform_id: str) -> PlatformInfo:
    info = PLATFORMS.get(platform_id)
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown platform")
    return info


def _signin_platform(platform_id: str) -> PlatformInfo:
    """A platform that's used through a saved sign-in session."""
    info = _platform(platform_id)
    if not info.needs_session:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{info.label} don't need signing in. Switch them on instead."
        )
    return info


async def _engine_settings(session: SessionDep, user: User) -> EngineSettings:
    es = await session.get(EngineSettings, user.id)
    if es is None:
        es = EngineSettings(user_id=user.id)
        session.add(es)
        await session.flush()
    return es


async def _session_row(session: SessionDep, user: User, info: PlatformInfo) -> PlatformSession | None:
    return await session.scalar(
        select(PlatformSession).where(
            PlatformSession.user_id == user.id, PlatformSession.platform == Platform(info.id)
        )
    )


def _out(
    info: PlatformInfo, row: PlatformSession | None, settings: dict[str, Any], window_open: bool
) -> PlatformOut:
    return PlatformOut(
        id=info.id,
        label=info.label,
        domain=info.domains[0] if info.domains else "",
        status=row.status.value if row else "not_connected",
        captured_at=row.captured_at if row else None,
        last_verified_at=row.last_verified_at if row else None,
        enabled=bool(settings.get("enabled")),
        max_hour=int(settings.get("max_hour", 0)),
        max_day=int(settings.get("max_day", 0)),
        login_window_open=window_open,
        searchable=info.id in DISCOVERY_PLATFORMS,
        needs_session=info.needs_session,
    )


async def _platform_out(
    session: SessionDep, user: User, info: PlatformInfo, browser: LoginBrowser
) -> PlatformOut:
    es = await session.get(EngineSettings, user.id)
    settings = platform_settings(es.platforms if es else None)[info.id]
    return _out(info, await _session_row(session, user, info), settings, browser.is_open(user.id, info.id))


async def _save_session(
    session: SessionDep, user: User, info: PlatformInfo, state: dict[str, Any], *, method: str
) -> None:
    blob = Envelope.from_settings().encrypt_json(
        user.wrapped_dek, state, user_id=str(user.id), purpose=session_purpose(info.id)
    )
    row = await _session_row(session, user, info)
    if row is None:
        row = PlatformSession(user_id=user.id, platform=Platform(info.id))
        session.add(row)
    row.storage_state_enc = blob
    row.status = SessionStatus.connected
    row.captured_at = datetime.now(UTC)
    row.last_verified_at = None
    await emit_event(session, user_id=user.id, type="platform.connected",
                     message=f"Connected {info.label} ({method})",
                     data={"platform": info.id, "method": method}, actor=Actor.user)


@router.get("", response_model=PlatformsOut)
async def list_platforms(user: CurrentUser, session: SessionDep, browser: LoginBrowserDep) -> PlatformsOut:
    es = await session.get(EngineSettings, user.id)
    settings = platform_settings(es.platforms if es else None)
    rows = await session.scalars(select(PlatformSession).where(PlatformSession.user_id == user.id))
    by_platform = {r.platform.value: r for r in rows}
    return PlatformsOut(
        login_window_available=get_settings().login_window_enabled,
        career_web_search=web_search_provider() is not None,
        platforms=[
            _out(info, by_platform.get(pid), settings[pid], browser.is_open(user.id, pid))
            for pid, info in PLATFORMS.items()
        ],
    )


@router.patch("/{platform_id}", response_model=PlatformOut)
async def update_platform(
    platform_id: str, body: PlatformUpdate, user: CurrentUser, session: SessionDep, browser: LoginBrowserDep
) -> PlatformOut:
    """Switch a platform on or off for the agent. Switching on needs a connected session, except for
    career sites."""
    info = _platform(platform_id)
    if body.enabled and info.needs_session:
        row = await _session_row(session, user, info)
        if row is None or row.status != SessionStatus.connected:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Connect {info.label} before switching it on.")
    es = await _engine_settings(session, user)
    settings = platform_settings(es.platforms)
    if bool(settings[info.id].get("enabled")) != body.enabled:
        settings[info.id]["enabled"] = body.enabled
        es.platforms = settings
        action = "Switched on" if body.enabled else "Switched off"
        await emit_event(session, user_id=user.id,
                         type="platform.enabled" if body.enabled else "platform.disabled",
                         message=f"{action} {info.label} for the agent",
                         data={"platform": info.id}, actor=Actor.user)
        await session.commit()
    return await _platform_out(session, user, info, browser)


@router.put("/{platform_id}/session", response_model=PlatformOut)
async def upload_session(
    platform_id: str, body: SessionFileIn, user: CurrentUser, session: SessionDep, browser: LoginBrowserDep
) -> PlatformOut:
    """Connect by pasting an exported cookie file (or a Playwright storage state)."""
    info = _signin_platform(platform_id)
    try:
        raw = json.loads(body.content)
    except json.JSONDecodeError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "That isn't valid JSON. Paste the whole exported file.") from e
    try:
        state = normalize_storage_state(raw, info)
    except SessionStateError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    await _save_session(session, user, info, state, method="session file")
    await session.commit()
    return await _platform_out(session, user, info, browser)


@router.delete("/{platform_id}/session", response_model=PlatformOut)
async def disconnect(
    platform_id: str, user: CurrentUser, session: SessionDep, browser: LoginBrowserDep
) -> PlatformOut:
    """Delete the saved session. The platform is switched off too."""
    info = _platform(platform_id)
    row = await _session_row(session, user, info)
    es = await _engine_settings(session, user)
    settings = platform_settings(es.platforms)
    if row is None and not settings[info.id].get("enabled"):
        return await _platform_out(session, user, info, browser)
    if row is not None:
        await session.delete(row)
    if settings[info.id].get("enabled"):
        settings[info.id]["enabled"] = False
        es.platforms = settings
    await emit_event(session, user_id=user.id, type="platform.disconnected",
                     message=f"Disconnected {info.label} and deleted its saved session",
                     data={"platform": info.id}, actor=Actor.user)
    await session.commit()
    return await _platform_out(session, user, info, browser)


@router.post("/{platform_id}/login-window", response_model=PlatformOut)
async def open_login_window(
    platform_id: str, user: CurrentUser, session: SessionDep, browser: LoginBrowserDep
) -> PlatformOut:
    """Open a Chromium window on this computer at the platform's sign-in page."""
    info = _signin_platform(platform_id)
    if not get_settings().login_window_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Sign-in windows are turned off on this server. Paste a session file instead.")
    try:
        await browser.open(user.id, info)
    except LoginWindowError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from e
    return await _platform_out(session, user, info, browser)


@router.post("/{platform_id}/login-window/finish", response_model=PlatformOut)
async def finish_login_window(
    platform_id: str, user: CurrentUser, session: SessionDep, browser: LoginBrowserDep
) -> PlatformOut:
    """Save the session from the sign-in window and close it. If the user isn't signed in yet, the
    window stays open."""
    info = _signin_platform(platform_id)
    try:
        state = await browser.capture(user.id, info.id, lambda s: normalize_storage_state(s, info))
    except SessionStateError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"You don't seem to be signed in to {info.label} yet. Finish signing in in the browser window, "
            "then try again.",
        ) from e
    except LoginWindowError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e
    await _save_session(session, user, info, state, method="sign-in window")
    await session.commit()
    return await _platform_out(session, user, info, browser)


@router.delete("/{platform_id}/login-window", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_login_window(platform_id: str, user: CurrentUser, browser: LoginBrowserDep) -> Response:
    info = _signin_platform(platform_id)
    await browser.cancel(user.id, info.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
