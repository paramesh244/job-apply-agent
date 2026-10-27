"""role resumes (one uploaded resume per search profile), the tailoring switch, and the role resume
picked for each job

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "role_resumes",
        sa.Column("id", UUID, nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "search_profile_id", UUID, sa.ForeignKey("search_profiles.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("skills", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_role_resumes"),
        sa.UniqueConstraint("search_profile_id", name="uq_role_resumes_search_profile_id"),
    )
    op.create_index("ix_role_resumes_user_id", "role_resumes", ["user_id"])
    op.add_column(
        "applications",
        sa.Column(
            "role_resume_id",
            UUID,
            sa.ForeignKey(
                "role_resumes.id", ondelete="SET NULL", name="fk_applications_role_resume_id_role_resumes"
            ),
        ),
    )
    op.add_column(
        "engine_settings",
        sa.Column("tailor_resumes", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("engine_settings", "tailor_resumes")
    op.drop_column("applications", "role_resume_id")
    op.drop_index("ix_role_resumes_user_id", table_name="role_resumes")
    op.drop_table("role_resumes")
