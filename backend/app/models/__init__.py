"""Import every model so Base.metadata is complete (used by Alembic and tests)."""

from app.models.application import (
    Application,
    ApplicationAnswer,
    Artifact,
    GeneratedDoc,
    Reminder,
    ResumeVersion,
)
from app.models.base import Base
from app.models.job import CareerBoard, CareerProbe, JDExtraction, Job, JobPosting, PostingSnapshot
from app.models.notify import EmailMessage, NotificationChannel, OAuthToken
from app.models.ops import EngineSettings, EngineState, Event, LLMCall, PlatformSession, Task, WorkerHeartbeat
from app.models.profile import (
    AnswerBankEntry,
    MasterProfile,
    ResumeTemplate,
    RoleResume,
    SearchProfile,
    SkillAlias,
)
from app.models.user import User

__all__ = [
    "AnswerBankEntry",
    "Application",
    "ApplicationAnswer",
    "Artifact",
    "Base",
    "CareerBoard",
    "CareerProbe",
    "EmailMessage",
    "EngineSettings",
    "EngineState",
    "Event",
    "GeneratedDoc",
    "JDExtraction",
    "Job",
    "JobPosting",
    "LLMCall",
    "MasterProfile",
    "NotificationChannel",
    "OAuthToken",
    "PlatformSession",
    "PostingSnapshot",
    "Reminder",
    "ResumeTemplate",
    "ResumeVersion",
    "RoleResume",
    "SearchProfile",
    "SkillAlias",
    "Task",
    "User",
    "WorkerHeartbeat",
]
