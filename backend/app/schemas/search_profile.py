from __future__ import annotations

import uuid
from datetime import datetime
from typing import Self

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import ApplyMode, UnknownApplicantsPolicy, WorkMode
from app.schemas.common import ORMModel, clean_str_list

SEARCH_PLATFORMS = {"naukri", "linkedin", "indeed", "foundit", "instahyre", "wellfound", "career_sites"}
WEIGHT_KEYS = {"skills", "title", "experience", "location", "salary"}


class SearchProfileBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    is_active: bool = True
    titles: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    must_have_skills: list[str] = Field(default_factory=list)
    nice_skills: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    work_modes: list[WorkMode] = Field(default_factory=list)
    job_types: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=lambda: ["naukri", "linkedin", "indeed"])
    company_blacklist: list[str] = Field(default_factory=list)
    company_whitelist: list[str] = Field(default_factory=list)
    exp_min: float | None = Field(None, ge=0, le=60)
    exp_max: float | None = Field(None, ge=0, le=60)
    salary_min: int | None = Field(None, ge=0)
    salary_max: int | None = Field(None, ge=0)
    currency: str = Field("INR", pattern=r"^[A-Z]{3}$")
    max_post_age_hours: int = Field(24, ge=1, le=720)
    max_applicants: int = Field(10, ge=1, le=1000)
    unknown_applicants_policy: UnknownApplicantsPolicy = UnknownApplicantsPolicy.allow
    score_threshold: int = Field(65, ge=0, le=100)
    scoring_weights: dict[str, float] = Field(
        default_factory=lambda: {"skills": 40, "title": 20, "experience": 15, "location": 15, "salary": 10}
    )
    mode: ApplyMode = ApplyMode.review
    resume_template_id: uuid.UUID | None = None
    naukri_swap_profile_resume: bool = True

    @field_validator(
        "titles", "keywords", "must_have_skills", "nice_skills", "locations", "job_types",
        "company_blacklist", "company_whitelist",
    )
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        return clean_str_list(v)

    @field_validator("work_modes")
    @classmethod
    def _dedupe_modes(cls, v: list[WorkMode]) -> list[WorkMode]:
        return list(dict.fromkeys(v))

    @field_validator("platforms")
    @classmethod
    def _platforms(cls, v: list[str]) -> list[str]:
        v = list(dict.fromkeys(p.strip().lower() for p in v))
        bad = set(v) - SEARCH_PLATFORMS
        if bad:
            raise ValueError(f"unknown platforms: {sorted(bad)}")
        return v

    @field_validator("scoring_weights")
    @classmethod
    def _weights(cls, v: dict[str, float]) -> dict[str, float]:
        bad = set(v) - WEIGHT_KEYS
        if bad:
            raise ValueError(f"unknown weight keys: {sorted(bad)}")
        if any(w < 0 or w > 100 for w in v.values()):
            raise ValueError("weights must be between 0 and 100")
        if sum(v.values()) <= 0:
            raise ValueError("at least one weight must be positive")
        return {k: float(v.get(k, 0)) for k in sorted(WEIGHT_KEYS)}

    @model_validator(mode="after")
    def _ranges(self) -> Self:
        if self.exp_min is not None and self.exp_max is not None and self.exp_min > self.exp_max:
            raise ValueError("exp_min must be <= exp_max")
        if self.salary_min is not None and self.salary_max is not None and self.salary_min > self.salary_max:
            raise ValueError("salary_min must be <= salary_max")
        overlap = {c.lower() for c in self.company_blacklist} & {c.lower() for c in self.company_whitelist}
        if overlap:
            raise ValueError(f"companies in both blacklist and whitelist: {sorted(overlap)}")
        return self


class SearchProfileIn(SearchProfileBase):
    # Auto mode submits applications without review; the UI must get explicit confirmation.
    confirm_auto: bool = False

    @model_validator(mode="after")
    def _auto_confirmed(self) -> Self:
        if self.mode == ApplyMode.auto and not self.confirm_auto:
            raise ValueError("Auto mode requires confirm_auto=true (explicit user confirmation)")
        return self


class SearchProfileOut(SearchProfileBase, ORMModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    work_modes: list[WorkMode]  # type: ignore[assignment]


class RoleResumeOut(ORMModel):
    id: uuid.UUID
    search_profile_id: uuid.UUID
    filename: str
    skills: list[str]
    created_at: datetime
