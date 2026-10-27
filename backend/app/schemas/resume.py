from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class PlanOut(BaseModel):
    method: str  # "ai" or "offline"
    model: str | None
    focus: str | None


class ResumeVersionOut(BaseModel):
    id: uuid.UUID
    application_id: uuid.UUID | None
    parent_id: uuid.UUID | None
    kind: str
    created_at: datetime
    master_version: int | None
    validation_status: str  # passed | fixed | failed
    content: dict[str, Any]  # TailoredResume
    plan: PlanOut
    diff: dict[str, Any]
    validation_report: dict[str, Any]


class ChosenResumeOut(BaseModel):
    """With tailoring off: the uploaded resume this job uses."""

    id: uuid.UUID | None = None  # the role resume; None = the master resume as uploaded
    filename: str | None = None
    search_profile_id: uuid.UUID | None = None
    search_profile: str | None = None
    reason: str | None = None  # why it fits this job


class JobResumeOut(BaseModel):
    tailoring: bool  # the user's switch: tailored resumes, or their uploaded role resumes
    chosen: ChosenResumeOut | None  # set when tailoring is off
    resume: ResumeVersionOut | None
    pending: bool  # tailoring is queued or running
    error: str | None  # why the last attempt gave up
    can_generate: bool
    reason: str | None  # why it can't be generated
    worker_online: bool


class TailoredItem(BaseModel):
    id: uuid.UUID
    application_id: uuid.UUID
    job_title: str
    company: str
    validation_status: str
    method: str
    counts: dict[str, int]
    created_at: datetime


class FileUrlOut(BaseModel):
    url: str
    filename: str


class HtmlOut(BaseModel):
    html: str
