from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.services.profile.schema import MasterProfileData


class ProfileOut(BaseModel):
    id: uuid.UUID
    version: int
    source_filename: str | None
    created_at: datetime
    data: MasterProfileData
    # Set on upload only: how the file was read.
    read_with: Literal["ai", "offline"] | None = None


class ProfileVersionOut(BaseModel):
    id: uuid.UUID
    version: int
    source_filename: str | None
    is_current: bool
    created_at: datetime


class SourceUrlOut(BaseModel):
    url: str
