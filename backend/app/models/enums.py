"""Domain enums. Stored as VARCHAR (non-native) so adding a value needs no DB enum migration."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    user = "user"
    admin = "admin"


class Platform(StrEnum):
    naukri = "naukri"
    linkedin = "linkedin"
    indeed = "indeed"
    foundit = "foundit"
    instahyre = "instahyre"
    wellfound = "wellfound"
    career_sites = "career_sites"  # companies' own job boards (Greenhouse, Lever, Workday...)
    external = "external"
    email_alert = "email_alert"


class WorkMode(StrEnum):
    remote = "remote"
    hybrid = "hybrid"
    onsite = "onsite"


class ApplyMode(StrEnum):
    auto = "auto"
    review = "review"
    dry_run = "dry_run"


class UnknownApplicantsPolicy(StrEnum):
    allow = "allow"
    deny = "deny"


class ApplyType(StrEnum):
    easy = "easy"
    external = "external"


class ApplicationStatus(StrEnum):
    discovered = "discovered"
    filtered_out = "filtered_out"
    skipped = "skipped"  # below score threshold
    matched = "matched"
    tailoring = "tailoring"
    needs_user_input = "needs_user_input"
    pending_review = "pending_review"
    approved = "approved"
    applying = "applying"
    applied = "applied"
    dry_run_complete = "dry_run_complete"
    stale = "stale"  # exceeded age/applicant limits before submit
    needs_attention = "needs_attention"
    failed = "failed"
    rejected_by_user = "rejected_by_user"
    interview = "interview"
    rejected = "rejected"
    offer = "offer"
    withdrawn = "withdrawn"


class ResumeKind(StrEnum):
    master = "master"
    tailored = "tailored"
    edited = "edited"


class ValidationStatus(StrEnum):
    pending = "pending"
    passed = "passed"
    fixed = "fixed"  # some bullets reverted to master text
    failed = "failed"


class AnswerSource(StrEnum):
    bank = "bank"
    llm = "llm"
    user = "user"


class ArtifactKind(StrEnum):
    pre_submit = "pre_submit"
    post_submit = "post_submit"
    confirmation = "confirmation"
    error = "error"
    html = "html"


class Actor(StrEnum):
    agent = "agent"
    user = "user"
    system = "system"


class TaskStatus(StrEnum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"  # will retry
    dead = "dead"  # dead-letter: exhausted retries
    cancelled = "cancelled"  # stopped by the user; a running task notices and quits early


class EngineRunState(StrEnum):
    running = "running"
    paused = "paused"
    stopped = "stopped"


class SessionStatus(StrEnum):
    connected = "connected"
    expired = "expired"
    needs_login = "needs_login"


class ChannelType(StrEnum):
    email = "email"
    telegram = "telegram"
    slack = "slack"


class DocKind(StrEnum):
    cover_letter = "cover_letter"
    outreach = "outreach"
    interview_prep = "interview_prep"


class DocStatus(StrEnum):
    draft = "draft"
    approved = "approved"
    sent = "sent"
