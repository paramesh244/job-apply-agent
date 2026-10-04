"""In-process sliding-window rate limiter (ASGI middleware).

Limits are per client IP and route group. This is per API process; run one API replica or put
an edge limiter (Caddy/nginx) in front when scaling horizontally.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send


class SlidingWindowLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._hits: dict[str, deque[float]] = {}
        self._clock = clock
        self._last_sweep = clock()

    def hit(self, key: str, limit: int, window_s: float = 60.0) -> tuple[bool, float]:
        """Record a hit. Returns (allowed, retry_after_seconds)."""
        now = self._clock()
        q = self._hits.setdefault(key, deque())
        while q and q[0] <= now - window_s:
            q.popleft()
        if len(q) >= limit:
            return False, max(0.0, q[0] + window_s - now)
        q.append(now)
        self._maybe_sweep(now, window_s)
        return True, 0.0

    def _maybe_sweep(self, now: float, window_s: float) -> None:
        if now - self._last_sweep < window_s:
            return
        self._last_sweep = now
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - window_s]:
            del self._hits[k]


def client_ip(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, *, auth_per_min: int, default_per_min: int, trust_proxy: bool):
        self.app = app
        self.limiter = SlidingWindowLimiter()
        self.auth_per_min = auth_per_min
        self.default_per_min = default_per_min
        self.trust_proxy = trust_proxy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        path = request.url.path
        # Long-lived streams and health checks are not rate limited.
        if path.endswith("/events/stream") or path.endswith("/health"):
            await self.app(scope, receive, send)
            return
        is_auth = "/auth/" in path and request.method == "POST"
        group, limit = ("auth", self.auth_per_min) if is_auth else ("api", self.default_per_min)
        ok, retry = self.limiter.hit(f"{group}:{client_ip(request, self.trust_proxy)}", limit)
        if not ok:
            resp: Response = JSONResponse(
                {"detail": "Too many requests"}, status_code=429, headers={"Retry-After": str(int(retry) + 1)}
            )
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)
