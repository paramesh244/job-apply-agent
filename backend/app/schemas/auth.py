from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models.enums import Role
from app.schemas.common import ORMModel


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str | None = Field(None, max_length=200)

    @field_validator("password")
    @classmethod
    def strong_enough(cls, v: str) -> str:
        if v.isdigit() or v.isalpha() or len(set(v)) < 5:
            raise ValueError("password must mix letters with digits or symbols")
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    role: Role
    tos_ack_at: datetime | None
    monthly_llm_budget_usd: float
    created_at: datetime


class UserUpdate(BaseModel):
    full_name: str | None = Field(None, max_length=200)


class UsageOut(BaseModel):
    month_spend_usd: float
    monthly_budget_usd: float
    calls_this_month: int
