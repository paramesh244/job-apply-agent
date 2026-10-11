from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator


class ProblemOut(BaseModel):
    key: str
    message: str
    href: str


class AgentOut(BaseModel):
    state: Literal["running", "paused", "stopped"]
    reason: str | None
    current_action: str | None
    updated_at: datetime | None
    worker_online: bool
    in_run_window: bool
    problems: list[ProblemOut]
    queue: dict[str, int]
    searching: list[str]  # platform labels the agent will search
    last_search_at: datetime | None
    discover_every_min: int
    timezone: str
    window_start: str
    window_end: str
    window_days: list[int]


_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$")


class AgentSettingsIn(BaseModel):
    discover_every_min: int = Field(ge=15, le=1440)
    timezone: str = Field(min_length=1, max_length=64)
    window_start: str
    window_end: str
    window_days: list[int] = Field(min_length=1)

    @field_validator("window_start", "window_end")
    @classmethod
    def _time(cls, v: str) -> str:
        if not _HHMM.match(v):
            raise ValueError("use HH:MM, 24-hour")
        return v

    @field_validator("window_days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("days are 0 (Monday) to 6 (Sunday)")
        return sorted(set(v))

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError("unknown time zone") from e
        return v

    @model_validator(mode="after")
    def _window(self) -> Self:
        if self.window_start == self.window_end:
            raise ValueError("the run window must not start and end at the same time")
        return self


class JobItem(BaseModel):
    id: uuid.UUID  # the application
    status: str
    score: float | None
    title: str
    company: str
    location: str | None
    work_mode: str | None
    platform: str
    url: str
    posted_text: str | None
    age_hours: float | None  # minimum age now
    applicants_text: str | None
    applicants_lower: int | None
    applicants_upper: int | None
    filter_reason: str | None
    search_profile: str | None
    found_at: datetime
    resume_status: str | None = None  # the tailored resume's check result: passed | fixed | failed


class JobsOut(BaseModel):
    items: list[JobItem]
    total: int
    counts: dict[str, int]


class PostingOut(BaseModel):
    platform: str
    url: str
    apply_url: str | None
    posted_text: str | None
    applicants_text: str | None
    applicants_checked_at: datetime | None


class JobDetailOut(JobItem):
    description: str | None
    employment_type: str | None
    experience_min: float | None
    experience_max: float | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    score_breakdown: dict[str, Any]
    explanation: str | None
    required_skills: list[str]
    nice_skills: list[str]
    your_skills: list[str]  # normalized skills of the user that this job mentions
    postings: list[PostingOut]
    timeline: list[dict[str, Any]]
