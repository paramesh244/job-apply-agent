from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import ORMModel, clean_str_list

AnswerType = Literal["text", "number", "boolean", "choice", "url"]


class AnswerIn(BaseModel):
    key: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_]+$")
    label: str = Field(min_length=1, max_length=255)
    question_patterns: list[str] = Field(default_factory=list)
    answer: str = Field(min_length=1, max_length=4000)
    answer_type: AnswerType = "text"
    is_sensitive: bool = False

    @field_validator("question_patterns")
    @classmethod
    def _patterns(cls, v: list[str]) -> list[str]:
        return clean_str_list(v, max_items=30, max_len=300)

    @model_validator(mode="after")
    def _typed(self) -> Self:
        a = self.answer.strip()
        if self.answer_type == "number" and not re.fullmatch(r"-?\d+(\.\d+)?", a.replace(",", "")):
            raise ValueError("answer must be a number")
        if self.answer_type == "boolean" and a.lower() not in {"yes", "no", "true", "false"}:
            raise ValueError("answer must be yes/no")
        if self.answer_type == "url" and not re.match(r"^https?://\S+$", a):
            raise ValueError("answer must be an http(s) URL")
        self.answer = a
        return self


class AnswerOut(AnswerIn, ORMModel):
    id: uuid.UUID
    source: str
    updated_at: datetime


class AnswerSuggestion(BaseModel):
    """A value for a common question, taken from the user's master profile. Never saved automatically."""

    key: str
    answer: str
    source: str  # where in the profile it came from, shown to the user


class AnswerTemplate(BaseModel):
    key: str
    label: str
    answer_type: AnswerType
    is_sensitive: bool
    question_patterns: list[str]


# Common questions asked across Naukri / LinkedIn / Indeed / ATS forms.
ANSWER_TEMPLATES: list[AnswerTemplate] = [
    AnswerTemplate(key="total_experience_years", label="Total experience (years)", answer_type="number",
                   is_sensitive=False, question_patterns=["total experience", "years of experience"]),
    AnswerTemplate(key="current_ctc", label="Current CTC (annual)", answer_type="number", is_sensitive=True,
                   question_patterns=["current ctc", "current salary", "current compensation"]),
    AnswerTemplate(key="expected_ctc", label="Expected CTC (annual)", answer_type="number", is_sensitive=True,
                   question_patterns=["expected ctc", "expected salary", "salary expectation"]),
    AnswerTemplate(key="notice_period_days", label="Notice period (days)", answer_type="number",
                   is_sensitive=False, question_patterns=["notice period", "how soon can you join", "joining time"]),
    AnswerTemplate(key="current_location", label="Current location", answer_type="text", is_sensitive=False,
                   question_patterns=["current location", "where are you based", "current city"]),
    AnswerTemplate(key="current_company", label="Current company", answer_type="text", is_sensitive=False,
                   question_patterns=["current company", "current employer", "present company"]),
    AnswerTemplate(key="current_job_title", label="Current job title", answer_type="text", is_sensitive=False,
                   question_patterns=["current designation", "current job title", "current role"]),
    AnswerTemplate(key="highest_qualification", label="Highest qualification", answer_type="text",
                   is_sensitive=False, question_patterns=["highest qualification", "highest education",
                                                          "highest degree"]),
    AnswerTemplate(key="willing_to_relocate", label="Willing to relocate", answer_type="boolean",
                   is_sensitive=False, question_patterns=["relocate", "relocation"]),
    AnswerTemplate(key="work_authorization", label="Work authorization", answer_type="text", is_sensitive=True,
                   question_patterns=["authorized to work", "work authorization", "visa", "sponsorship"]),
    AnswerTemplate(key="linkedin_url", label="LinkedIn URL", answer_type="url", is_sensitive=False,
                   question_patterns=["linkedin"]),
    AnswerTemplate(key="github_url", label="GitHub URL", answer_type="url", is_sensitive=False,
                   question_patterns=["github"]),
    AnswerTemplate(key="portfolio_url", label="Portfolio / website", answer_type="url", is_sensitive=False,
                   question_patterns=["portfolio", "personal website"]),
]
