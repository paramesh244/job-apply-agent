"""Test fixtures.

Database: uses TEST_DATABASE_URL when set (Docker/CI); otherwise starts an embedded Postgres with
pgvector via `pgserver`. The schema is built by running the real Alembic migrations.
LLM: a FakeProvider is injected; no network calls are made.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

# Must be set before any app module reads settings.
os.environ.update(
    {
        "ENV": "test",
        "JWT_SECRET": "test-jwt-secret-" + "x" * 40,
        "JOBPILOT_MASTER_KEY": "rH0zXcWbm6y1t2JZ9mJ4gq2b1bq5Zz6m9fD7oQ2xWvA=",
        "LLM_PROVIDER": "fake",
        # Upload tests drive the AI path through the FakeProvider; the offline reader has its own tests.
        "RESUME_READER": "ai",
        "STORAGE_BACKEND": "local",
        "STORAGE_LOCAL_ROOT": tempfile.mkdtemp(prefix="jobpilot-test-storage-"),
        "COOKIE_SECURE": "false",
        "LOG_JSON": "false",
        "RATE_LIMIT_AUTH_PER_MIN": "100000",
        "RATE_LIMIT_DEFAULT_PER_MIN": "100000",
    }
)

import httpx
import pytest
from sqlalchemy.pool import NullPool

BACKEND = Path(__file__).resolve().parents[1]


def _start_embedded_pg(base: Path) -> str:
    import pgserver

    srv = pgserver.get_server(base, cleanup_mode="stop")
    srv.psql("DROP DATABASE IF EXISTS jobpilot_test;")
    srv.psql("CREATE DATABASE jobpilot_test;")
    uri = srv.get_uri()  # postgresql://postgres:@/postgres?host=/path/to/socket
    return uri.replace("postgresql://", "postgresql+asyncpg://").replace("/postgres?", "/jobpilot_test?")


@pytest.fixture(scope="session")
def database_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    url = os.environ.get("TEST_DATABASE_URL") or _start_embedded_pg(tmp_path_factory.mktemp("pg"))
    os.environ["DATABASE_URL"] = url
    from app.config import get_settings

    get_settings.cache_clear()
    yield url


@pytest.fixture(scope="session")
def migrated(database_url: str) -> str:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.attributes["url"] = database_url
    if os.environ.get("TEST_DATABASE_URL"):
        # A reused external DB: start from scratch so migrations are exercised end to end.
        command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    return database_url


@pytest.fixture(scope="session")
async def app(migrated: str) -> AsyncIterator[object]:
    from app.config import get_settings
    from app.db import asyncpg_dsn, init_engine, session_factory
    from app.llm import get_llm
    from app.llm.fake import FakeProvider
    from app.llm.service import LLMService
    from app.main import create_app
    from app.services.events import EventBroker

    init_engine(migrated, poolclass=NullPool)
    application = create_app(use_lifespan=False)
    broker = EventBroker(asyncpg_dsn(migrated))
    broker.start()
    application.state.event_broker = broker
    fake = FakeProvider()
    application.state.fake_llm = fake
    application.dependency_overrides[get_llm] = lambda: LLMService(fake, session_factory(), get_settings())
    yield application
    await broker.stop()


@pytest.fixture(autouse=True)
def _fake_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tailored resumes are printed by Chromium; tests use a stand-in PDF so they're fast and
    don't need Chromium installed. tests/unit/test_resume_units.py prints a real one when it can."""
    from app.services.resume import service

    async def fake_pdf(html: str) -> bytes:
        return b"%PDF-1.7 test " + html[:200].encode()

    monkeypatch.setattr(service, "html_to_pdf", fake_pdf)


@pytest.fixture
def fake_llm(app: object):
    return app.state.fake_llm  # type: ignore[attr-defined]


@pytest.fixture
async def client(app: object) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def register(c: httpx.AsyncClient, email: str | None = None, password: str = "correct-horse-42") -> dict:
    email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
    r = await c.post("/api/auth/register", json={"email": email, "password": password, "full_name": "Test User"})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
async def user_client(client: httpx.AsyncClient) -> httpx.AsyncClient:
    """A client logged in as a freshly registered user."""
    client.user = await register(client)  # type: ignore[attr-defined]
    return client


@pytest.fixture
async def make_client(app: object) -> AsyncIterator[object]:
    """Factory for additional independent logged-in clients (multi-user isolation tests)."""
    clients: list[httpx.AsyncClient] = []

    async def _make() -> httpx.AsyncClient:
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")  # type: ignore[arg-type]
        clients.append(c)
        c.user = await register(c)  # type: ignore[attr-defined]
        return c

    yield _make
    for c in clients:
        await c.aclose()
