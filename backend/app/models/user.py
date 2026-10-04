from __future__ import annotations

from datetime import datetime

from sqlalchemy import LargeBinary, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamps, UUIDPk, str_enum
from app.models.enums import Role


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(str_enum(Role), default=Role.user)
    # Per-user data key, wrapped by the master key (see app.security.crypto).
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    # Bumped on "log out everywhere" / password change to invalidate all tokens.
    token_version: Mapped[int] = mapped_column(default=0)
    monthly_llm_budget_usd: Mapped[float] = mapped_column(Numeric(10, 2, asdecimal=False), default=25.0)
    tos_ack_at: Mapped[datetime | None]
    is_active: Mapped[bool] = mapped_column(default=True)
