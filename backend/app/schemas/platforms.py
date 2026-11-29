from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ConnectionStatus = Literal["not_connected", "connected", "expired", "needs_login"]


class PlatformOut(BaseModel):
    id: str
    label: str
    domain: str
    status: ConnectionStatus
    captured_at: datetime | None = None
    last_verified_at: datetime | None = None
    # The agent only searches and applies on platforms that are switched on.
    enabled: bool
    max_hour: int
    max_day: int
    login_window_open: bool = False
    # Whether the agent can search this platform yet (LinkedIn, Naukri, Indeed, Career sites).
    searchable: bool = False
    # Career sites are public: nothing to connect, switching them on is enough.
    needs_session: bool = True


class PlatformsOut(BaseModel):
    login_window_available: bool
    # Career sites: whether an LLM web search is configured (OPENAI_API_KEY) to find job pages.
    career_web_search: bool = False
    platforms: list[PlatformOut]


class PlatformUpdate(BaseModel):
    enabled: bool


class SessionFileIn(BaseModel):
    # JSON text: a cookie export from a browser extension, or a Playwright storage state.
    content: str = Field(min_length=2, max_length=2_000_000)
