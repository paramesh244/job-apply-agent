"""Job platforms the agent can use: the catalog, per-user on/off settings, and saved sign-in sessions.

A platform is usable once the user has connected it (we hold an encrypted browser session that they
captured by signing in themselves) and switched it on. The agent only searches and applies on
platforms that are switched on. Career sites are the exception: companies' own job boards are public,
so there's nothing to sign in to and switching them on is enough.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models.ops import default_platform_settings


@dataclass(frozen=True)
class PlatformInfo:
    id: str
    label: str
    login_url: str
    domains: tuple[str, ...]
    # Any one of these cookies marks a signed-in session. Left empty where we can't be sure of the
    # name; those sessions are checked by the agent before its first run instead.
    auth_cookies: tuple[str, ...] = ()
    needs_session: bool = True
    # Searched for every active search profile once switched on, instead of only the profiles that
    # tick it (career sites aren't a site you'd pick per kind of job).
    every_profile: bool = False

    def owns(self, host: str) -> bool:
        host = host.lstrip(".").lower()
        return any(host == d or host.endswith(f".{d}") for d in self.domains)


PLATFORMS: dict[str, PlatformInfo] = {
    p.id: p
    for p in (
        PlatformInfo("linkedin", "LinkedIn", "https://www.linkedin.com/login", ("linkedin.com",), ("li_at",)),
        PlatformInfo("naukri", "Naukri", "https://www.naukri.com/nlogin/login", ("naukri.com",)),
        PlatformInfo("indeed", "Indeed", "https://secure.indeed.com/auth", ("indeed.com",)),
        PlatformInfo("foundit", "Foundit", "https://www.foundit.in/", ("foundit.in",)),
        PlatformInfo("instahyre", "Instahyre", "https://www.instahyre.com/", ("instahyre.com",)),
        PlatformInfo("wellfound", "Wellfound", "https://wellfound.com/login", ("wellfound.com",)),
        PlatformInfo("career_sites", "Career sites", "", (), needs_session=False, every_profile=True),
    )
}


def session_purpose(platform_id: str) -> str:
    """Encryption purpose for a stored session, so a blob can't be moved to another platform's row."""
    return f"platform_session:{platform_id}"


def platform_settings(stored: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Stored per-platform settings layered over the defaults (rows created before a platform was
    added to the catalog don't have its key yet)."""
    defaults = default_platform_settings()
    stored = stored or {}
    return {pid: {**defaults.get(pid, {}), **stored.get(pid, {})} for pid in PLATFORMS}
