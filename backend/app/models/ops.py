"""Operational tables: events (audit/timeline/log), task queue, engine state/settings, LLM usage,
platform sessions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UUIDPk, str_enum
from app.models.enums import Actor, EngineRunState, Platform, SessionStatus, TaskStatus


class Event(Base):
    """Append-only audit trail. Also the per-job timeline and the live log source (SSE)."""

    __tablename__ = "events"
    __table_args__ = (Index("ix_events_user_id_id", "user_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    type: Mapped[str] = mapped_column(String(64))
    level: Mapped[str] = mapped_column(String(10), default="info")
    actor: Mapped[Actor] = mapped_column(str_enum(Actor), default=Actor.system)
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Task(UUIDPk, Timestamps, Base):
    """Postgres-backed work queue. Workers claim with FOR UPDATE SKIP LOCKED + a lease."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index(
            "ix_tasks_claimable",
            "priority",
            "run_after",
            postgresql_where=text("status IN ('queued', 'failed')"),
        ),
        Index("uq_tasks_dedupe_active", "dedupe_key", unique=True,
              postgresql_where=text("dedupe_key IS NOT NULL AND status IN ('queued', 'running', 'failed')")),
        Index("ix_tasks_kind_dedupe_created", "kind", "dedupe_key", "created_at"),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[TaskStatus] = mapped_column(str_enum(TaskStatus), default=TaskStatus.queued)
    priority: Mapped[int] = mapped_column(default=100)  # lower runs first
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=5)
    last_error: Mapped[str | None] = mapped_column(Text)
    locked_by: Mapped[str | None] = mapped_column(String(100))
    lease_until: Mapped[datetime | None]
    dedupe_key: Mapped[str | None] = mapped_column(String(255))


class EngineState(Base):
    __tablename__ = "engine_state"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    state: Mapped[EngineRunState] = mapped_column(str_enum(EngineRunState), default=EngineRunState.stopped)
    reason: Mapped[str | None] = mapped_column(Text)
    current_action: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def default_platform_settings() -> dict[str, Any]:
    return {
        "naukri": {"enabled": False, "max_hour": 4, "max_day": 15, "cooldown_s": [180, 480]},
        "linkedin": {"enabled": False, "max_hour": 3, "max_day": 8, "cooldown_s": [180, 480]},
        "indeed": {"enabled": False, "max_hour": 3, "max_day": 10, "cooldown_s": [180, 480]},
        "foundit": {"enabled": False, "max_hour": 3, "max_day": 10, "cooldown_s": [180, 480]},
        "instahyre": {"enabled": False, "max_hour": 3, "max_day": 10, "cooldown_s": [180, 480]},
        "wellfound": {"enabled": False, "max_hour": 2, "max_day": 8, "cooldown_s": [180, 480]},
        "career_sites": {"enabled": False, "max_hour": 3, "max_day": 10, "cooldown_s": [180, 480]},
    }


class EngineSettings(Base):
    __tablename__ = "engine_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    # [{"days": [0,1,2,3,4], "start": "09:00", "end": "18:00"}]
    run_windows: Mapped[list[Any]] = mapped_column(
        default=lambda: [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "09:00", "end": "21:00"}]
    )
    discover_every_min: Mapped[int] = mapped_column(default=60)
    platforms: Mapped[dict[str, Any]] = mapped_column(default=default_platform_settings)
    failure_pause_after: Mapped[int] = mapped_column(default=3)
    # Off: matched jobs get the user's best-fitting uploaded role resume instead of a tailored one.
    tailor_resumes: Mapped[bool] = mapped_column(default=True)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class WorkerHeartbeat(Base):
    """One row per background worker process, refreshed while it runs. The dashboard uses it to
    tell the user when no worker is running (so pressing Start would do nothing)."""

    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    current_task: Mapped[str | None] = mapped_column(String(255))


class LLMCall(UUIDPk, CreatedAt, Base):
    __tablename__ = "llm_calls"
    __table_args__ = (Index("ix_llm_calls_user_created", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"))
    purpose: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(100))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cache_read_tokens: Mapped[int] = mapped_column(default=0)
    cache_write_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6, asdecimal=False), default=0)
    latency_ms: Mapped[int] = mapped_column(default=0)
    stop_reason: Mapped[str | None] = mapped_column(String(32))
    request_id: Mapped[str | None] = mapped_column(String(100))
    ok: Mapped[bool] = mapped_column(default=True)


class PlatformSession(UUIDPk, Timestamps, Base):
    __tablename__ = "platform_sessions"
    __table_args__ = (UniqueConstraint("user_id", "platform"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    platform: Mapped[Platform] = mapped_column(str_enum(Platform))
    storage_state_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    status: Mapped[SessionStatus] = mapped_column(str_enum(SessionStatus), default=SessionStatus.needs_login)
    captured_at: Mapped[datetime | None]
    last_verified_at: Mapped[datetime | None]
