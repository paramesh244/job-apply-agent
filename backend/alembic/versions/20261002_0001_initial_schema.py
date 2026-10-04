"""initial schema (full ERD)

Revision ID: 0001
Revises:
Create Date: 2026-10-02
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()
TS = sa.DateTime(timezone=True)
TEXT_ARRAY = postgresql.ARRAY(sa.Text())


def _enum() -> sa.String:
    # StrEnums are stored as VARCHAR(32) (see app.models.base.str_enum).
    return sa.String(length=32)


def _id() -> sa.Column:
    return sa.Column("id", UUID, nullable=False)


def _created() -> sa.Column:
    return sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False)


def _updated() -> sa.Column:
    return sa.Column("updated_at", TS, server_default=sa.text("now()"), nullable=False)


def _user_fk(nullable: bool = False) -> sa.Column:
    return sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=nullable)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "users",
        _id(), _created(), _updated(),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(200)),
        sa.Column("role", _enum(), nullable=False),
        sa.Column("wrapped_dek", sa.LargeBinary(), nullable=False),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("monthly_llm_budget_usd", sa.Numeric(10, 2), nullable=False),
        sa.Column("tos_ack_at", TS),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "skill_aliases",
        sa.Column("alias", sa.String(100), nullable=False),
        sa.Column("canonical", sa.String(100), nullable=False),
        sa.PrimaryKeyConstraint("alias", name="pk_skill_aliases"),
    )
    op.create_index("ix_skill_aliases_canonical", "skill_aliases", ["canonical"])

    op.create_table(
        "resume_templates",
        _id(), _created(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("template_path", sa.String(255), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_resume_templates"),
        sa.UniqueConstraint("name", name="uq_resume_templates_name"),
    )

    op.create_table(
        "master_profiles",
        _id(), _created(), _user_fk(),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_file_key", sa.String(512)),
        sa.Column("source_filename", sa.String(255)),
        sa.Column("parsed", JSONB, nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_master_profiles"),
        sa.UniqueConstraint("user_id", "version", name="uq_master_profiles_user_id"),
    )
    op.create_index("ix_master_profiles_user_id", "master_profiles", ["user_id"])
    op.create_index("uq_master_profiles_current", "master_profiles", ["user_id"], unique=True,
                    postgresql_where=sa.text("is_current"))

    op.create_table(
        "search_profiles",
        _id(), _created(), _updated(), _user_fk(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        *[sa.Column(c, TEXT_ARRAY, nullable=False) for c in (
            "titles", "keywords", "must_have_skills", "nice_skills", "locations", "work_modes",
            "job_types", "platforms", "company_blacklist", "company_whitelist")],
        sa.Column("exp_min", sa.Float()),
        sa.Column("exp_max", sa.Float()),
        sa.Column("salary_min", sa.Integer()),
        sa.Column("salary_max", sa.Integer()),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("max_post_age_hours", sa.Integer(), nullable=False),
        sa.Column("max_applicants", sa.Integer(), nullable=False),
        sa.Column("unknown_applicants_policy", _enum(), nullable=False),
        sa.Column("score_threshold", sa.Integer(), nullable=False),
        sa.Column("scoring_weights", JSONB, nullable=False),
        sa.Column("mode", _enum(), nullable=False),
        sa.Column("resume_template_id", UUID, sa.ForeignKey("resume_templates.id", ondelete="SET NULL")),
        sa.Column("naukri_swap_profile_resume", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_search_profiles"),
        sa.UniqueConstraint("user_id", "name", name="uq_search_profiles_user_id"),
    )
    op.create_index("ix_search_profiles_user_id", "search_profiles", ["user_id"])

    op.create_table(
        "answer_bank",
        _id(), _created(), _updated(), _user_fk(),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("question_patterns", TEXT_ARRAY, nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("answer_type", sa.String(32), nullable=False),
        sa.Column("is_sensitive", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_answer_bank"),
        sa.UniqueConstraint("user_id", "key", name="uq_answer_bank_user_id"),
    )
    op.create_index("ix_answer_bank_user_id", "answer_bank", ["user_id"])

    op.create_table(
        "jobs",
        _id(),
        sa.Column("dedupe_key", sa.String(400), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("company", sa.String(300), nullable=False),
        sa.Column("company_norm", sa.String(300), nullable=False),
        sa.Column("location", sa.String(300)),
        sa.Column("work_mode", _enum()),
        sa.Column("salary_min", sa.BigInteger()),
        sa.Column("salary_max", sa.BigInteger()),
        sa.Column("salary_currency", sa.String(3)),
        sa.Column("description", sa.Text()),
        sa.Column("skills", TEXT_ARRAY, nullable=False),
        sa.Column("experience_min", sa.Float()),
        sa.Column("experience_max", sa.Float()),
        sa.Column("employment_type", sa.String(50)),
        sa.Column("posted_at", TS),
        sa.Column("first_seen_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("title_embedding", pgvector.sqlalchemy.Vector(384)),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
    )
    op.create_index("ix_jobs_dedupe_key", "jobs", ["dedupe_key"])
    op.create_index("ix_jobs_company_norm", "jobs", ["company_norm"])

    op.create_table(
        "job_postings",
        _id(),
        sa.Column("job_id", UUID, sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform", _enum(), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("apply_url", sa.Text()),
        sa.Column("apply_type", _enum()),
        sa.Column("posted_text", sa.String(100)),
        sa.Column("posted_age_min_h", sa.Float()),
        sa.Column("posted_age_max_h", sa.Float()),
        sa.Column("applicants_lower", sa.Integer()),
        sa.Column("applicants_upper", sa.Integer()),
        sa.Column("applicants_text", sa.String(100)),
        sa.Column("applicants_checked_at", TS),
        sa.Column("raw", JSONB, nullable=False),
        sa.Column("scraped_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_job_postings"),
        sa.UniqueConstraint("platform", "external_id", name="uq_job_postings_platform"),
    )
    op.create_index("ix_job_postings_job_id", "job_postings", ["job_id"])

    op.create_table(
        "posting_snapshots",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("posting_id", UUID, sa.ForeignKey("job_postings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("checked_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("applicants_lower", sa.Integer()),
        sa.Column("applicants_upper", sa.Integer()),
        sa.Column("still_open", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_posting_snapshots"),
    )
    op.create_index("ix_posting_snapshots_posting_id", "posting_snapshots", ["posting_id"])

    op.create_table(
        "jd_extractions",
        _created(),
        sa.Column("job_id", UUID, sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("required_skills", TEXT_ARRAY, nullable=False),
        sa.Column("nice_skills", TEXT_ARRAY, nullable=False),
        sa.Column("min_years", sa.Float()),
        sa.Column("responsibilities", TEXT_ARRAY, nullable=False),
        sa.Column("seniority", sa.String(50)),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.PrimaryKeyConstraint("job_id", name="pk_jd_extractions"),
    )

    op.create_table(
        "applications",
        _id(), _created(), _updated(),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", UUID, sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("search_profile_id", UUID, sa.ForeignKey("search_profiles.id", ondelete="SET NULL")),
        sa.Column("posting_id", UUID, sa.ForeignKey("job_postings.id", ondelete="SET NULL")),
        sa.Column("status", _enum(), nullable=False),
        sa.Column("mode", _enum(), nullable=False),
        sa.Column("score", sa.Numeric(5, 2)),
        sa.Column("score_breakdown", JSONB, nullable=False),
        sa.Column("explanation", sa.Text()),
        sa.Column("filter_reason", sa.String(255)),
        sa.Column("resume_version_id", UUID),  # FK added after resume_versions exists (cycle)
        sa.Column("needs_attention_reason", sa.Text()),
        sa.Column("submitted_at", TS),
        sa.Column("applicants_at_submit", sa.Integer()),
        sa.Column("outcome", sa.String(32)),
        sa.Column("last_status_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_applications"),
        sa.UniqueConstraint("user_id", "job_id", name="uq_applications_user_id"),
    )
    op.create_index("ix_applications_job_id", "applications", ["job_id"])
    op.create_index("ix_applications_user_status", "applications", ["user_id", "status"])

    op.create_table(
        "resume_versions",
        _id(), _created(), _user_fk(),
        sa.Column("application_id", UUID, sa.ForeignKey("applications.id", ondelete="CASCADE")),
        sa.Column("master_profile_id", UUID, sa.ForeignKey("master_profiles.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("parent_id", UUID, sa.ForeignKey("resume_versions.id", ondelete="SET NULL")),
        sa.Column("kind", _enum(), nullable=False),
        sa.Column("content", JSONB, nullable=False),
        sa.Column("plan", JSONB),
        sa.Column("pdf_key", sa.String(512)),
        sa.Column("docx_key", sa.String(512)),
        sa.Column("diff", JSONB),
        sa.Column("validation_report", JSONB),
        sa.Column("validation_status", _enum(), nullable=False),
        sa.Column("template_id", UUID, sa.ForeignKey("resume_templates.id", ondelete="SET NULL")),
        sa.Column("variant_label", sa.String(50)),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_resume_versions"),
    )
    op.create_index("ix_resume_versions_user_id", "resume_versions", ["user_id"])
    op.create_index("ix_resume_versions_application_id", "resume_versions", ["application_id"])
    op.create_foreign_key(
        "fk_applications_resume_version_id_resume_versions",
        "applications", "resume_versions", ["resume_version_id"], ["id"], ondelete="SET NULL",
    )

    def app_child(name: str, *cols: sa.Column, updated: bool = False) -> None:
        op.create_table(
            name,
            _id(), _created(), *([_updated()] if updated else []),
            sa.Column("application_id", UUID, sa.ForeignKey("applications.id", ondelete="CASCADE"),
                      nullable=False),
            *cols,
            sa.PrimaryKeyConstraint("id", name=f"pk_{name}"),
        )
        op.create_index(f"ix_{name}_application_id", name, ["application_id"])

    app_child(
        "application_answers",
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("field_type", sa.String(32), nullable=False),
        sa.Column("options", JSONB),
        sa.Column("answer", sa.Text()),
        sa.Column("source", _enum()),
        sa.Column("confidence", sa.Float()),
        sa.Column("needs_input", sa.Boolean(), nullable=False),
    )
    app_child(
        "artifacts",
        sa.Column("kind", _enum(), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("note", sa.String(255)),
    )
    app_child(
        "generated_docs",
        sa.Column("kind", _enum(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", _enum(), nullable=False),
        updated=True,
    )
    app_child(
        "reminders",
        sa.Column("due_at", TS, nullable=False),
        sa.Column("done_at", TS),
    )

    op.create_table(
        "tasks",
        _id(), _created(), _updated(), _user_fk(nullable=True),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("status", _enum(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("run_after", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text()),
        sa.Column("locked_by", sa.String(100)),
        sa.Column("lease_until", TS),
        sa.Column("dedupe_key", sa.String(255)),
        sa.PrimaryKeyConstraint("id", name="pk_tasks"),
    )
    op.create_index("ix_tasks_user_id", "tasks", ["user_id"])
    op.create_index("ix_tasks_claimable", "tasks", ["priority", "run_after"],
                    postgresql_where=sa.text("status IN ('queued', 'failed')"))
    op.create_index("uq_tasks_dedupe_active", "tasks", ["dedupe_key"], unique=True,
                    postgresql_where=sa.text(
                        "dedupe_key IS NOT NULL AND status IN ('queued', 'running', 'failed')"))

    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        _user_fk(),
        sa.Column("application_id", UUID, sa.ForeignKey("applications.id", ondelete="CASCADE")),
        sa.Column("task_id", UUID, sa.ForeignKey("tasks.id", ondelete="SET NULL")),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("actor", _enum(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("data", JSONB, nullable=False),
        _created(),
        sa.PrimaryKeyConstraint("id", name="pk_events"),
    )
    op.create_index("ix_events_application_id", "events", ["application_id"])
    op.create_index("ix_events_user_id_id", "events", ["user_id", "id"])

    op.create_table(
        "engine_state",
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("state", _enum(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("current_action", sa.Text()),
        _updated(),
        sa.PrimaryKeyConstraint("user_id", name="pk_engine_state"),
    )

    op.create_table(
        "engine_settings",
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("run_windows", JSONB, nullable=False),
        sa.Column("discover_every_min", sa.Integer(), nullable=False),
        sa.Column("platforms", JSONB, nullable=False),
        sa.Column("failure_pause_after", sa.Integer(), nullable=False),
        _updated(),
        sa.PrimaryKeyConstraint("user_id", name="pk_engine_settings"),
    )

    op.create_table(
        "llm_calls",
        _id(), _created(), _user_fk(nullable=True),
        sa.Column("application_id", UUID, sa.ForeignKey("applications.id", ondelete="SET NULL")),
        sa.Column("purpose", sa.String(64), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("stop_reason", sa.String(32)),
        sa.Column("request_id", sa.String(100)),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_llm_calls"),
    )
    op.create_index("ix_llm_calls_user_created", "llm_calls", ["user_id", "created_at"])

    op.create_table(
        "platform_sessions",
        _id(), _created(), _updated(), _user_fk(),
        sa.Column("platform", _enum(), nullable=False),
        sa.Column("storage_state_enc", sa.LargeBinary()),
        sa.Column("status", _enum(), nullable=False),
        sa.Column("captured_at", TS),
        sa.Column("last_verified_at", TS),
        sa.PrimaryKeyConstraint("id", name="pk_platform_sessions"),
        sa.UniqueConstraint("user_id", "platform", name="uq_platform_sessions_user_id"),
    )

    op.create_table(
        "notification_channels",
        _id(), _created(), _updated(), _user_fk(),
        sa.Column("type", _enum(), nullable=False),
        sa.Column("config_enc", sa.LargeBinary(), nullable=False),
        sa.Column("events", TEXT_ARRAY, nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_notification_channels"),
    )
    op.create_index("ix_notification_channels_user_id", "notification_channels", ["user_id"])

    op.create_table(
        "email_messages",
        _id(), _created(), _user_fk(),
        sa.Column("gmail_id", sa.String(100), nullable=False),
        sa.Column("sender", sa.String(320)),
        sa.Column("subject", sa.Text()),
        sa.Column("received_at", TS),
        sa.Column("classification", sa.String(32)),
        sa.Column("confidence", sa.Float()),
        sa.Column("application_id", UUID, sa.ForeignKey("applications.id", ondelete="SET NULL")),
        sa.PrimaryKeyConstraint("id", name="pk_email_messages"),
        sa.UniqueConstraint("user_id", "gmail_id", name="uq_email_messages_user_id"),
    )
    op.create_index("ix_email_messages_user_id", "email_messages", ["user_id"])

    op.create_table(
        "oauth_tokens",
        _created(), _updated(),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("token_enc", sa.LargeBinary(), nullable=False),
        sa.Column("scopes", TEXT_ARRAY, nullable=False),
        sa.PrimaryKeyConstraint("user_id", "provider", name="pk_oauth_tokens"),
    )


def downgrade() -> None:
    op.drop_constraint("fk_applications_resume_version_id_resume_versions", "applications", type_="foreignkey")
    for table in (
        "oauth_tokens", "email_messages", "notification_channels", "platform_sessions", "llm_calls",
        "engine_settings", "engine_state", "events", "tasks", "reminders", "generated_docs", "artifacts",
        "application_answers", "resume_versions", "applications", "jd_extractions", "posting_snapshots",
        "job_postings", "jobs", "answer_bank", "search_profiles", "master_profiles", "resume_templates",
        "skill_aliases", "users",
    ):
        op.drop_table(table)
