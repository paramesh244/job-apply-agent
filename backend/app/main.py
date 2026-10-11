from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routers import (
    agent,
    answers,
    auth,
    events,
    files,
    jobs,
    me,
    platforms,
    profile,
    resumes,
    search_profiles,
)
from app.config import get_settings
from app.db import asyncpg_dsn, dispose_engine, get_engine, init_engine
from app.logging import configure_logging
from app.security.crypto import Envelope
from app.security.ratelimit import RateLimitMiddleware
from app.services.events import EventBroker
from app.services.platforms.login_browser import close_login_browser
from app.storage import S3Storage, get_storage

log = logging.getLogger("jobpilot")


def _check_secrets() -> None:
    """Fail fast on missing/weak secrets rather than at first use."""
    Envelope.from_settings()
    if len(get_settings().jwt_secret.get_secret_value()) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 characters")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    _check_secrets()
    init_engine()
    storage = get_storage()
    if isinstance(storage, S3Storage):
        await storage.ensure_bucket()
    broker = EventBroker(asyncpg_dsn())
    broker.start()
    app.state.event_broker = broker
    log.info("api started", extra={"env": s.env})
    try:
        yield
    finally:
        await close_login_browser()
        await broker.stop()
        await dispose_engine()


def create_app(*, use_lifespan: bool = True) -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="JobPilot API",
        version="0.1.0",
        lifespan=lifespan if use_lifespan else None,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        RateLimitMiddleware,
        auth_per_min=s.rate_limit_auth_per_min,
        default_per_min=s.rate_limit_default_per_min,
        trust_proxy=s.trust_proxy_headers,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization", "Last-Event-ID"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", extra={"path": request.url.path})
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    @app.get("/api/health", tags=["health"])
    async def health() -> dict[str, str]:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    for r in (auth, me, profile, resumes, search_profiles, answers, platforms, agent, jobs, events, files):
        app.include_router(r.router, prefix="/api")
    return app


app = create_app()
