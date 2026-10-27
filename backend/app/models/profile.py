"""Master profile, search profiles, answer bank, skill aliases, resume templates."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ARRAY, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UUIDPk, str_enum
from app.models.enums import ApplyMode, UnknownApplicantsPolicy

TextArray = ARRAY(Text)


class MasterProfile(UUIDPk, CreatedAt, Base):
    __tablename__ = "master_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", "version"),
        # At most one current profile per user.
        Index("uq_master_profiles_current", "user_id", unique=True, postgresql_where=text("is_current")),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    source_file_key: Mapped[str | None] = mapped_column(String(512))
    source_filename: Mapped[str | None] = mapped_column(String(255))
    # Structured profile with stable item IDs; see app.services.profile.schema.MasterProfileData
    parsed: Mapped[dict[str, Any]]
    is_current: Mapped[bool] = mapped_column(default=True)


class SkillAlias(Base):
    __tablename__ = "skill_aliases"

    alias: Mapped[str] = mapped_column(String(100), primary_key=True)  # lowercase normalized
    canonical: Mapped[str] = mapped_column(String(100), index=True)


class ResumeTemplate(UUIDPk, CreatedAt, Base):
    __tablename__ = "resume_templates"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    template_path: Mapped[str] = mapped_column(String(255))
    is_default: Mapped[bool] = mapped_column(default=False)


class SearchProfile(UUIDPk, Timestamps, Base):
    __tablename__ = "search_profiles"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(default=True)

    titles: Mapped[list[str]] = mapped_column(TextArray, default=list)
    keywords: Mapped[list[str]] = mapped_column(TextArray, default=list)
    must_have_skills: Mapped[list[str]] = mapped_column(TextArray, default=list)
    nice_skills: Mapped[list[str]] = mapped_column(TextArray, default=list)
    locations: Mapped[list[str]] = mapped_column(TextArray, default=list)
    work_modes: Mapped[list[str]] = mapped_column(TextArray, default=list)
    job_types: Mapped[list[str]] = mapped_column(TextArray, default=list)
    platforms: Mapped[list[str]] = mapped_column(TextArray, default=list)
    company_blacklist: Mapped[list[str]] = mapped_column(TextArray, default=list)
    company_whitelist: Mapped[list[str]] = mapped_column(TextArray, default=list)

    exp_min: Mapped[float | None]
    exp_max: Mapped[float | None]
    salary_min: Mapped[int | None]
    salary_max: Mapped[int | None]
    currency: Mapped[str] = mapped_column(String(3), default="INR")

    # Freshness / competition targeting
    max_post_age_hours: Mapped[int] = mapped_column(default=24)
    max_applicants: Mapped[int] = mapped_column(default=10)
    unknown_applicants_policy: Mapped[UnknownApplicantsPolicy] = mapped_column(
        str_enum(UnknownApplicantsPolicy), default=UnknownApplicantsPolicy.allow
    )

    score_threshold: Mapped[int] = mapped_column(default=65)
    scoring_weights: Mapped[dict[str, Any]] = mapped_column(
        default=lambda: {"skills": 40, "title": 20, "experience": 15, "location": 15, "salary": 10}
    )
    mode: Mapped[ApplyMode] = mapped_column(str_enum(ApplyMode), default=ApplyMode.review)
    resume_template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("resume_templates.id", ondelete="SET NULL")
    )
    naukri_swap_profile_resume: Mapped[bool] = mapped_column(default=True)


class RoleResume(UUIDPk, CreatedAt, Base):
    """A resume the user wrote for one kind of role, uploaded on its search profile. With tailoring
    off, the agent sends whichever of these fits the job best instead of a tailored one."""

    __tablename__ = "role_resumes"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    search_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("search_profiles.id", ondelete="CASCADE"), unique=True
    )
    storage_key: Mapped[str] = mapped_column(String(512))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    # Normalized skills read from the file, used to pick a resume for each job.
    skills: Mapped[list[str]] = mapped_column(TextArray, default=list)


class AnswerBankEntry(UUIDPk, Timestamps, Base):
    __tablename__ = "answer_bank"
    __table_args__ = (UniqueConstraint("user_id", "key"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(100))  # e.g. "notice_period", "expected_ctc"
    label: Mapped[str] = mapped_column(String(255))
    question_patterns: Mapped[list[str]] = mapped_column(TextArray, default=list)
    answer: Mapped[str] = mapped_column(Text)
    answer_type: Mapped[str] = mapped_column(String(32), default="text")  # text|number|boolean|choice|url
    is_sensitive: Mapped[bool] = mapped_column(default=False)
    source: Mapped[str] = mapped_column(String(16), default="user")  # user|learned
