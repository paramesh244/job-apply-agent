"""career boards: companies' job boards found by career-site searches, and the companies whose
boards were looked for; shared across users

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "career_boards",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ats", sa.String(32), nullable=False),
        sa.Column("board", sa.String(200), nullable=False),
        sa.Column("company", sa.String(300), nullable=False),
        sa.Column("first_seen_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_career_boards"),
        sa.UniqueConstraint("ats", "board", name="uq_career_boards_ats"),
    )
    op.create_index("ix_career_boards_last_seen_at", "career_boards", ["last_seen_at"])
    op.create_table(
        "career_probes",
        sa.Column("company_norm", sa.String(300), nullable=False),
        sa.Column("company", sa.String(300), nullable=False),
        sa.Column("boards_found", sa.Integer(), nullable=False),
        sa.Column("probed_at", TS, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("company_norm", name="pk_career_probes"),
    )


def downgrade() -> None:
    op.drop_table("career_probes")
    op.drop_index("ix_career_boards_last_seen_at", table_name="career_boards")
    op.drop_table("career_boards")
