"""Turn a captured or exported browser session into a Playwright storage state for one platform.

Accepted input:
- a Playwright storage state: `{"cookies": [...], "origins": [...]}` (what the sign-in window
  captures, and what `context.storage_state()` writes);
- a cookie list exported by a browser extension such as Cookie-Editor: `[{"name", "value",
  "domain", "expirationDate", "sameSite", ...}]`.

Only the platform's own cookies and localStorage are kept, so a full-browser export never stores
the user's other sites.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

from app.services.platforms import PlatformInfo

MAX_COOKIES = 2000
_SAME_SITE = {"lax": "Lax", "strict": "Strict", "none": "None", "no_restriction": "None"}


class SessionStateError(ValueError):
    """The input isn't a usable signed-in session. The message is safe to show the user."""


def normalize_storage_state(raw: Any, platform: PlatformInfo, *, now: float | None = None) -> dict[str, Any]:
    if isinstance(raw, list):
        cookies_in: list[Any] = raw
        origins_in: list[Any] = []
    elif isinstance(raw, dict) and isinstance(raw.get("cookies"), list):
        cookies_in = raw["cookies"]
        origins = raw.get("origins")
        origins_in = origins if isinstance(origins, list) else []
    else:
        raise SessionStateError(
            "Expected a cookie list exported from your browser, "
            'or a Playwright storage state ({"cookies": [...]}).'
        )
    if len(cookies_in) > MAX_COOKIES:
        raise SessionStateError(f"Too many cookies (max {MAX_COOKIES}).")

    domain = platform.domains[0]
    cookies = [c for c in map(_cookie, cookies_in) if c and platform.owns(c["domain"])]
    if not cookies:
        raise SessionStateError(f"No {domain} cookies found. Export them while you're signed in on {domain}.")
    now = time.time() if now is None else now
    live = [c for c in cookies if c["expires"] == -1 or c["expires"] > now]
    if not live:
        raise SessionStateError(f"Every {domain} cookie has expired. Sign in again, then export.")
    if platform.auth_cookies and not any(c["name"] in platform.auth_cookies for c in live):
        raise SessionStateError(
            f"This doesn't look like a signed-in {platform.label} session "
            f"(no {' or '.join(platform.auth_cookies)} cookie). Sign in first."
        )

    origins = [
        o for o in map(_origin, origins_in) if o and platform.owns(urlparse(o["origin"]).hostname or "")
    ]
    return {"cookies": live, "origins": origins}


def _cookie(c: Any) -> dict[str, Any] | None:
    if not isinstance(c, dict):
        return None
    name, value = c.get("name"), c.get("value")
    domain = c.get("domain") or c.get("host")
    if not (isinstance(name, str) and name and isinstance(value, str) and isinstance(domain, str) and domain):
        return None
    expires = c.get("expires", c.get("expirationDate"))
    if c.get("session") is True or isinstance(expires, bool) or not isinstance(expires, int | float):
        expires = -1  # session cookie
    elif expires <= 0:
        expires = -1
    path = c.get("path")
    secure = bool(c.get("secure"))
    same_site = _SAME_SITE.get(str(c.get("sameSite") or "").lower(), "Lax")
    if same_site == "None" and not secure:
        same_site = "Lax"  # browsers (and Playwright) reject SameSite=None without Secure
    return {
        "name": name,
        "value": value,
        "domain": domain.lower(),
        "path": path if isinstance(path, str) and path.startswith("/") else "/",
        "expires": float(expires),
        "httpOnly": bool(c.get("httpOnly")),
        "secure": secure,
        "sameSite": same_site,
    }


def _origin(o: Any) -> dict[str, Any] | None:
    if not isinstance(o, dict):
        return None
    if not isinstance(o.get("origin"), str) or not isinstance(o.get("localStorage"), list):
        return None
    items = [
        {"name": i["name"], "value": i["value"]}
        for i in o["localStorage"]
        if isinstance(i, dict) and isinstance(i.get("name"), str) and isinstance(i.get("value"), str)
    ]
    return {"origin": o["origin"], "localStorage": items}
