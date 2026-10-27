import json
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.db import session_factory
from app.models import PlatformSession
from app.security.crypto import Envelope
from app.services.platforms import PlatformInfo
from app.services.platforms.login_browser import LoginWindowError, get_login_browser


def linkedin_cookies(name: str = "li_at") -> list[dict[str, Any]]:
    return [{"name": name, "value": "secret-session", "domain": ".linkedin.com", "path": "/",
             "expirationDate": time.time() + 86400, "secure": True, "httpOnly": True}]


class FakeLoginBrowser:
    """Stands in for the Chromium sign-in window: `state` is what the window would hold."""

    def __init__(self) -> None:
        self.open_windows: set[tuple[uuid.UUID, str]] = set()
        self.state: dict[str, Any] = {"cookies": [], "origins": []}

    def is_open(self, user_id: uuid.UUID, platform_id: str) -> bool:
        return (user_id, platform_id) in self.open_windows

    async def open(self, user_id: uuid.UUID, platform: PlatformInfo) -> None:
        self.open_windows.add((user_id, platform.id))

    async def capture(
        self, user_id: uuid.UUID, platform_id: str, accept: Callable[[dict[str, Any]], Any]
    ) -> Any:
        if (user_id, platform_id) not in self.open_windows:
            raise LoginWindowError("The sign-in window isn't open any more.")
        result = accept(self.state)
        self.open_windows.discard((user_id, platform_id))
        return result

    async def cancel(self, user_id: uuid.UUID, platform_id: str) -> bool:
        was_open = (user_id, platform_id) in self.open_windows
        self.open_windows.discard((user_id, platform_id))
        return was_open


@pytest.fixture
def login_browser(app: Any) -> Iterator[FakeLoginBrowser]:
    fake = FakeLoginBrowser()
    app.dependency_overrides[get_login_browser] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_login_browser, None)


def by_id(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["id"]: p for p in body["platforms"]}


async def test_lists_all_platforms_off(user_client: httpx.AsyncClient, login_browser) -> None:
    r = await user_client.get("/api/platforms")
    assert r.status_code == 200
    platforms = by_id(r.json())
    assert list(platforms) == [
        "linkedin", "naukri", "indeed", "foundit", "instahyre", "wellfound", "career_sites",
    ]  # fmt: skip
    assert all(p["status"] == "not_connected" and not p["enabled"] for p in platforms.values())
    assert platforms["naukri"]["max_day"] == 15


async def test_cannot_switch_on_before_connecting(user_client: httpx.AsyncClient, login_browser) -> None:
    r = await user_client.patch("/api/platforms/linkedin", json={"enabled": True})
    assert r.status_code == 409
    assert "Connect LinkedIn" in r.json()["detail"]


async def test_paste_toggle_disconnect(user_client: httpx.AsyncClient, login_browser) -> None:
    content = json.dumps(linkedin_cookies())
    r = await user_client.put("/api/platforms/linkedin/session", json={"content": content})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "connected" and r.json()["captured_at"]

    # Stored encrypted, bound to this user and platform, and never echoed back.
    user_id = uuid.UUID(user_client.user["id"])  # type: ignore[attr-defined]
    async with session_factory()() as s:
        row = await s.scalar(select(PlatformSession).where(PlatformSession.user_id == user_id))
        assert row is not None and b"secret-session" not in row.storage_state_enc
        from app.models import User

        user = await s.get(User, user_id)
        state = Envelope.from_settings().decrypt_json(
            user.wrapped_dek, row.storage_state_enc, user_id=str(user_id), purpose="platform_session:linkedin"
        )
        assert state["cookies"][0]["value"] == "secret-session"
    assert "secret-session" not in (await user_client.get("/api/platforms")).text

    r = await user_client.patch("/api/platforms/linkedin", json={"enabled": True})
    assert r.status_code == 200 and r.json()["enabled"] is True
    assert by_id((await user_client.get("/api/platforms")).json())["linkedin"]["enabled"] is True

    r = await user_client.delete("/api/platforms/linkedin/session")
    assert r.status_code == 200
    assert r.json()["status"] == "not_connected" and r.json()["enabled"] is False

    events = (await user_client.get("/api/events", params={"type_prefix": "platform."})).json()
    types = [e["type"] for e in events]
    assert types == ["platform.disconnected", "platform.enabled", "platform.connected"]


async def test_paste_rejects_bad_input(user_client: httpx.AsyncClient, login_browser) -> None:
    r = await user_client.put("/api/platforms/linkedin/session", json={"content": "not json"})
    assert r.status_code == 422 and "valid JSON" in r.json()["detail"]
    r = await user_client.put("/api/platforms/linkedin/session",
                              json={"content": json.dumps(linkedin_cookies(name="lang"))})
    assert r.status_code == 422 and "signed-in LinkedIn" in r.json()["detail"]
    r = await user_client.put("/api/platforms/myspace/session", json={"content": "[]"})
    assert r.status_code == 404


async def test_sign_in_window_flow(user_client: httpx.AsyncClient, login_browser: FakeLoginBrowser) -> None:
    r = await user_client.post("/api/platforms/linkedin/login-window")
    assert r.status_code == 200 and r.json()["login_window_open"] is True

    # Not signed in yet: the window stays open.
    r = await user_client.post("/api/platforms/linkedin/login-window/finish")
    assert r.status_code == 422 and "signed in to LinkedIn yet" in r.json()["detail"]
    assert by_id((await user_client.get("/api/platforms")).json())["linkedin"]["login_window_open"] is True

    signed_in = {**linkedin_cookies()[0], "expires": time.time() + 86400}
    login_browser.state = {"cookies": [signed_in], "origins": []}
    r = await user_client.post("/api/platforms/linkedin/login-window/finish")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "connected" and r.json()["login_window_open"] is False

    r = await user_client.post("/api/platforms/linkedin/login-window/finish")
    assert r.status_code == 409


async def test_cancel_sign_in_window(user_client: httpx.AsyncClient, login_browser: FakeLoginBrowser) -> None:
    await user_client.post("/api/platforms/naukri/login-window")
    assert (await user_client.delete("/api/platforms/naukri/login-window")).status_code == 204
    assert not login_browser.open_windows


async def test_sessions_are_per_user(user_client: httpx.AsyncClient, make_client, login_browser) -> None:
    await user_client.put("/api/platforms/linkedin/session", json={"content": json.dumps(linkedin_cookies())})
    other = await make_client()
    assert by_id((await other.get("/api/platforms")).json())["linkedin"]["status"] == "not_connected"
    assert (await other.patch("/api/platforms/linkedin", json={"enabled": True})).status_code == 409
