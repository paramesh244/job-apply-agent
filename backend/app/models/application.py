"""Per-user pipeline: applications, resume versions, answers, artifacts, generated docs, reminders."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UUIDPk, str_enum
from app.models.enums import (
    AnswerSource,
    ApplicationStatus,
    ApplyMode,
    ArtifactKind,
    DocKind,
    DocStatus,
    ResumeKind,
    ValidationStatus,
)


class Application(UUIDPk, Timestamps, Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),  # idempotency: never apply to the same job twice
        Index("ix_applications_user_status", "user_id", "status"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    search_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("search_profiles.id", ondelete="SET NULL")
    )
    posting_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_postings.id", ondelete="SET NULL"))
    status: Mapped[ApplicationStatus] = mapped_column(
        str_enum(ApplicationStatus), default=ApplicationStatus.discovered
    )
    mode: Mapped[ApplyMode] = mapped_column(str_enum(ApplyMode), default=ApplyMode.review)

    score: Mapped[float | None] = mapped_column(Numeric(5, 2, asdecimal=False))
    score_breakdown: Mapped[dict[str, Any]] = mapped_column(default=dict)
    explanation: Mapped[str | None] = mapped_column(Text)
    filter_reason: Mapped[str | None] = mapped_column(String(255))

    resume_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL", use_alter=True)
    )
    # With tailoring off: the uploaded role resume picked for this job (none: the master resume file).
    role_resume_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("role_resumes.id", ondelete="SET NULL")
    )
    needs_attention_reason: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None]
    applicants_at_submit: Mapped[int | None]
    outcome: Mapped[str | None] = mapped_column(String(32))
    last_status_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ResumeVersion(UUIDPk, CreatedAt, Base):
    __tablename__ = "resume_versions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    master_profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("resume_versions.id", ondelete="SET NULL"))
    kind: Mapped[ResumeKind] = mapped_column(str_enum(ResumeKind))
    content: Mapped[dict[str, Any]]
    plan: Mapped[dict[str, Any] | None]
    pdf_key: Mapped[str | None] = mapped_column(String(512))
    docx_key: Mapped[str | None] = mapped_column(String(512))
    diff: Mapped[dict[str, Any] | None]
    validation_report: Mapped[dict[str, Any] | None]
    validation_status: Mapped[ValidationStatus] = mapped_column(
        str_enum(ValidationStatus), default=ValidationStatus.pending
    )
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("resume_templates.id", ondelete="SET NULL"))
    variant_label: Mapped[str | None] = mapped_column(String(50))
    content_hash: Mapped[str] = mapped_column(String(64))


class ApplicationAnswer(UUIDPk, CreatedAt, Base):
    __tablename__ = "application_answers"

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    field_type: Mapped[str] = mapped_column(String(32))
    options: Mapped[list[Any] | None]
    answer: Mapped[str | None] = mapped_column(Text)
    source: Mapped[AnswerSource | None] = mapped_column(str_enum(AnswerSource))
    confidence: Mapped[float | None]
    needs_input: Mapped[bool] = mapped_column(default=False)


class Artifact(UUIDPk, CreatedAt, Base):
    __tablename__ = "artifacts"

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    kind: Mapped[ArtifactKind] = mapped_column(str_enum(ArtifactKind))
    storage_key: Mapped[str] = mapped_column(String(512))
    note: Mapped[str | None] = mapped_column(String(255))


class GeneratedDoc(UUIDPk, Timestamps, Base):
    __tablename__ = "generated_docs"

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    kind: Mapped[DocKind] = mapped_column(str_enum(DocKind))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[DocStatus] = mapped_column(str_enum(DocStatus), default=DocStatus.draft)


class Reminder(UUIDPk, CreatedAt, Base):
    __tablename__ = "reminders"

    application_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    due_at: Mapped[datetime]
    done_at: Mapped[datetime | None]
