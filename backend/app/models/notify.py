"""Notification channels, Gmail messages, OAuth tokens."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ARRAY, ForeignKey, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UUIDPk, str_enum
from app.models.enums import ChannelType


class NotificationChannel(UUIDPk, Timestamps, Base):
    __tablename__ = "notification_channels"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[ChannelType] = mapped_column(str_enum(ChannelType))
    config_enc: Mapped[bytes] = mapped_column(LargeBinary)
    events: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    is_enabled: Mapped[bool] = mapped_column(default=True)


class EmailMessage(UUIDPk, CreatedAt, Base):
    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("user_id", "gmail_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    gmail_id: Mapped[str] = mapped_column(String(100))
    sender: Mapped[str | None] = mapped_column(String(320))
    subject: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime | None]
    classification: Mapped[str | None] = mapped_column(String(32))
    confidence: Mapped[float | None]
    application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"))


class OAuthToken(Timestamps, Base):
    __tablename__ = "oauth_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    token_enc: Mapped[bytes] = mapped_column(LargeBinary)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
