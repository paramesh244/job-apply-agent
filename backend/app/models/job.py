"""Global job catalog (shared across users): jobs, per-platform postings, snapshots, JD extractions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import ARRAY, BigInteger, ForeignKey, Identity, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UUIDPk, str_enum
from app.models.enums import ApplyType, Platform, WorkMode

EMBED_DIM = 384


class Job(UUIDPk, Base):
    __tablename__ = "jobs"

    dedupe_key: Mapped[str] = mapped_column(String(400), index=True)
    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(300))
    company_norm: Mapped[str] = mapped_column(String(300), index=True)
    location: Mapped[str | None] = mapped_column(String(300))
    work_mode: Mapped[WorkMode | None] = mapped_column(str_enum(WorkMode))
    salary_min: Mapped[int | None] = mapped_column(BigInteger)
    salary_max: Mapped[int | None] = mapped_column(BigInteger)
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    description: Mapped[str | None] = mapped_column(Text)
    skills: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    experience_min: Mapped[float | None]
    experience_max: Mapped[float | None]
    employment_type: Mapped[str | None] = mapped_column(String(50))
    posted_at: Mapped[datetime | None]
    first_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    title_embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))


class JobPosting(UUIDPk, Base):
    __tablename__ = "job_postings"
    __table_args__ = (UniqueConstraint("platform", "external_id"),)

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    platform: Mapped[Platform] = mapped_column(str_enum(Platform))
    external_id: Mapped[str] = mapped_column(String(200))
    source_url: Mapped[str] = mapped_column(Text)
    apply_url: Mapped[str | None] = mapped_column(Text)
    apply_type: Mapped[ApplyType | None] = mapped_column(str_enum(ApplyType))

    posted_text: Mapped[str | None] = mapped_column(String(100))
    posted_age_min_h: Mapped[float | None]
    posted_age_max_h: Mapped[float | None]

    applicants_lower: Mapped[int | None]
    applicants_upper: Mapped[int | None]
    applicants_text: Mapped[str | None] = mapped_column(String(100))
    applicants_checked_at: Mapped[datetime | None]

    raw: Mapped[dict[str, Any]] = mapped_column(default=dict)
    scraped_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PostingSnapshot(Base):
    __tablename__ = "posting_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    posting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), index=True)
    checked_at: Mapped[datetime] = mapped_column(server_default=func.now())
    applicants_lower: Mapped[int | None]
    applicants_upper: Mapped[int | None]
    still_open: Mapped[bool] = mapped_column(default=True)


class JDExtraction(CreatedAt, Base):
    __tablename__ = "jd_extractions"

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    required_skills: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    nice_skills: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    min_years: Mapped[float | None]
    responsibilities: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    seniority: Mapped[str | None] = mapped_column(String(50))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    model: Mapped[str] = mapped_column(String(100))


class CareerBoard(UUIDPk, Base):
    """A company's job board (Greenhouse, Lever, Workday...), found by a career-site search or by
    looking up a company seen hiring elsewhere. Career-site searches check a random few, so coverage
    grows over time."""

    __tablename__ = "career_boards"
    __table_args__ = (UniqueConstraint("ats", "board"),)

    ats: Mapped[str] = mapped_column(String(32))
    board: Mapped[str] = mapped_column(String(200))
    company: Mapped[str] = mapped_column(String(300))
    first_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class CareerProbe(Base):
    """A company whose boards were looked for (by guessing their ids), so it isn't looked up again
    on every run."""

    __tablename__ = "career_probes"

    company_norm: Mapped[str] = mapped_column(String(300), primary_key=True)
    company: Mapped[str] = mapped_column(String(300))
    boards_found: Mapped[int] = mapped_column(default=0)
    probed_at: Mapped[datetime] = mapped_column(server_default=func.now())
