"""Sign-in windows for job platforms, opened on the computer running the API.

"Connect" opens a real Chrome window at the platform's sign-in page. The user signs in there
themselves (OTP and CAPTCHA included), so JobPilot never sees or stores the password. When they
click "I've signed in" in the dashboard, the window's cookies and localStorage are captured and the
window closes. A window that is never finished closes on its own after `timeout_s`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

from app.services.platforms import PlatformInfo

if TYPE_CHECKING:
    from playwright.async_api import Browser, BrowserContext, Playwright

log = logging.getLogger(__name__)
T = TypeVar("T")
_Key = tuple[uuid.UUID, str]

_CANT_LAUNCH = (
    "Couldn't open a browser window on this computer. Install it with "
    "`python -m playwright install chromium` inside backend/.venv, or paste a session file instead."
)
_REOPEN = "Click Connect to open it again."


class LoginWindowError(Exception):
    """The window couldn't be opened or read. The message is safe to show the user."""


@dataclass
class _Window:
    context: BrowserContext
    timer: asyncio.TimerHandle


class LoginBrowser:
    def __init__(self, *, timeout_s: float = 900) -> None:
        self._timeout_s = timeout_s
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._windows: dict[_Key, _Window] = {}
        self._lock = asyncio.Lock()

    def is_open(self, user_id: uuid.UUID, platform_id: str) -> bool:
        return (user_id, platform_id) in self._windows

    async def open(self, user_id: uuid.UUID, platform: PlatformInfo) -> None:
        key = (user_id, platform.id)
        async with self._lock:
            await self._discard(key)  # one window per user and platform
            browser = await self._ensure_browser()
            context = await browser.new_context(no_viewport=True)
            page = await context.new_page()
            loop = asyncio.get_running_loop()
            timer = loop.call_later(self._timeout_s, lambda: loop.create_task(self.cancel(*key)))
            self._windows[key] = _Window(context, timer)
        # A slow or failing page still leaves the window open for the user to navigate.
        with contextlib.suppress(Exception):
            await page.goto(platform.login_url, wait_until="domcontentloaded", timeout=30_000)
        with contextlib.suppress(Exception):
            await page.bring_to_front()

    async def capture(self, user_id: uuid.UUID, platform_id: str, accept: Callable[[Any], T]) -> T:
        """Read the window's session and hand it to `accept`. If `accept` raises (the user hasn't
        finished signing in), the window stays open; otherwise it closes."""
        key = (user_id, platform_id)
        async with self._lock:
            window = self._windows.get(key)
            if window is None:
                raise LoginWindowError(f"The sign-in window isn't open any more. {_REOPEN}")
            try:
                state = await window.context.storage_state()
            except Exception as e:
                await self._discard(key)
                raise LoginWindowError(f"The sign-in window was closed. {_REOPEN}") from e
            result = accept(state)
            await self._discard(key)
            return result

    async def cancel(self, user_id: uuid.UUID, platform_id: str) -> bool:
        async with self._lock:
            return await self._discard((user_id, platform_id))

    async def close(self) -> None:
        async with self._lock:
            for key in list(self._windows):
                await self._discard(key)
            if self._browser is not None:
                with contextlib.suppress(Exception):
                    await self._browser.close()
            if self._pw is not None:
                with contextlib.suppress(Exception):
                    await self._pw.stop()
            self._browser = self._pw = None

    async def _discard(self, key: _Key) -> bool:
        window = self._windows.pop(key, None)
        if window is None:
            return False
        window.timer.cancel()
        with contextlib.suppress(Exception):
            await window.context.close()
        return True

    async def _ensure_browser(self) -> Browser:
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        try:
            from playwright.async_api import async_playwright
        except ImportError as e:
            raise LoginWindowError(_CANT_LAUNCH) from e
        try:
            if self._pw is None:
                self._pw = await async_playwright().start()
        except Exception as e:
            log.warning("could not start Playwright: %s", e)
            raise LoginWindowError(_CANT_LAUNCH) from e
        # Prefer the user's installed Google Chrome (with its own temporary profile, so it runs
        # alongside their normal Chrome), else Playwright's bundled "Chrome for Testing".
        try:
            browser = await self._pw.chromium.launch(channel="chrome", headless=False)
        except Exception as e:
            log.info("installed Chrome unavailable, using the bundled browser: %s", e)
            try:
                browser = await self._pw.chromium.launch(headless=False)
            except Exception as e2:
                log.warning("could not launch the sign-in browser: %s", e2)
                raise LoginWindowError(_CANT_LAUNCH) from e2
        browser.on("disconnected", self._on_disconnected)
        self._browser = browser
        return browser

    def _on_disconnected(self, _browser: Browser) -> None:
        # The user quit the sign-in browser: every window went with it.
        for window in self._windows.values():
            window.timer.cancel()
        self._windows.clear()
        self._browser = None


_login_browser: LoginBrowser | None = None


def get_login_browser() -> LoginBrowser:
    """FastAPI dependency (tests override it with a fake)."""
    global _login_browser
    if _login_browser is None:
        _login_browser = LoginBrowser()
    return _login_browser


async def close_login_browser() -> None:
    global _login_browser
    if _login_browser is not None:
        await _login_browser.close()
    _login_browser = None
