"""The `tailor` task, and storing and serving tailored resume files.

`tailor` (one application): make a tailored resume for the job, check it, render it to PDF and
DOCX, and save it as a new `resume_versions` row that the application points at. Regenerating adds
a new version whose parent is the previous one, so earlier versions are kept.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.llm import LLMService, get_llm
from app.models import Application, JDExtraction, Job, ResumeTemplate, ResumeVersion, SearchProfile, Task
from app.models.enums import Actor, ApplicationStatus, ResumeKind, TaskStatus, ValidationStatus
from app.services import queue
from app.services.discovery.jd import analyse
from app.services.engine import set_action
from app.services.events import emit_event
from app.services.profile.schema import MasterProfileData
from app.services.profile.store import current_profile
from app.services.resume import tailor_key, tailoring_on
from app.services.resume.diff import build_diff
from app.services.resume.model import TailoredResume
from app.services.resume.offline import JobInfo
from app.services.resume.render import RenderError, html_to_pdf, render_docx, render_html
from app.services.resume.tailor import tailor
from app.storage import Storage, get_storage, user_key

log = logging.getLogger(__name__)

Sessions = async_sessionmaker[AsyncSession]
Format = Literal["pdf", "docx"]

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# The agent tailors matched jobs; the user can also ask for one on a job below their threshold.
AUTO_STATUSES = {ApplicationStatus.matched}
MANUAL_STATUSES = {ApplicationStatus.matched, ApplicationStatus.skipped, ApplicationStatus.needs_attention}


def _llm() -> LLMService:
    """The LLM service the worker uses (tests replace this)."""
    return get_llm()


def content_hash(content: TailoredResume) -> str:
    raw = json.dumps(content.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


async def template_for(
    session: AsyncSession, template_id: uuid.UUID | None
) -> tuple[uuid.UUID | None, str | None]:
    """The chosen template, else the default one; None when none are seeded (the renderer then
    uses its built-in default)."""
    row = await session.get(ResumeTemplate, template_id) if template_id else None
    row = row or await session.scalar(
        select(ResumeTemplate).where(ResumeTemplate.is_default.is_(True)).limit(1)
    )
    return (row.id, row.template_path) if row else (None, None)


async def render_file(content: TailoredResume, fmt: Format, template: str | None) -> bytes:
    if fmt == "pdf":
        return await html_to_pdf(render_html(content, template))
    return await asyncio.to_thread(render_docx, content)


def file_key(user_id: uuid.UUID, version_id: uuid.UUID, fmt: Format) -> str:
    return user_key(user_id, "resumes", "tailored", f"{version_id}.{fmt}")


async def store_files(
    storage: Storage, user_id: uuid.UUID, version_id: uuid.UUID, content: TailoredResume, template: str | None
) -> tuple[dict[Format, str], str | None]:
    """Render and store the DOCX and PDF. Returns their keys and, if the PDF couldn't be made, why
    (it's made again on first download)."""
    keys: dict[Format, str] = {}
    error = None
    fmt: Format
    for fmt in ("docx", "pdf"):
        try:
            data = await render_file(content, fmt, template)
        except RenderError as e:
            error = str(e)
            continue
        key = file_key(user_id, version_id, fmt)
        await storage.put(key, data, PDF if fmt == "pdf" else DOCX)
        keys[fmt] = key
    return keys, error


async def ensure_file(session: AsyncSession, storage: Storage, rv: ResumeVersion, fmt: Format) -> str:
    """The storage key of a version's PDF or DOCX, rendering it now if it's missing. Raises
    RenderError when it can't be made."""
    key = rv.pdf_key if fmt == "pdf" else rv.docx_key
    if key and await storage.exists(key):
        return key
    _, template = await template_for(session, rv.template_id)
    data = await render_file(TailoredResume.model_validate(rv.content), fmt, template)
    key = file_key(rv.user_id, rv.id, fmt)
    await storage.put(key, data, PDF if fmt == "pdf" else DOCX)
    if fmt == "pdf":
        rv.pdf_key = key
    else:
        rv.docx_key = key
    await session.commit()
    return key


async def tailor_state(session: AsyncSession, application_id: uuid.UUID) -> tuple[bool, str | None]:
    """(waiting or running, why the last attempt gave up)."""
    task = await session.scalar(
        select(Task)
        .where(Task.kind == "tailor", Task.dedupe_key == tailor_key(application_id))
        .order_by(Task.created_at.desc())
        .limit(1)
    )
    if task is None:
        return False, None
    pending = task.status in (TaskStatus.queued, TaskStatus.running, TaskStatus.failed)
    return pending, task.last_error if task.status == TaskStatus.dead else None


def _message(title: str, company: str, report: dict[str, Any]) -> str:
    c = report["counts"]
    where = f'"{title}" at {company}'
    if report["status"] == "failed":
        return f"The tailored resume for {where} failed its final check and needs your attention"
    if report["method"] == "offline":
        msg = f"Tailored a resume for {where} without AI: your own bullets, reordered for the job"
        return msg + (f" ({report['notes'][0]})" if report["notes"] else "")
    msg = f"Tailored a resume for {where}: {c['rewritten']} of {c['bullets']} bullets reworded"
    fixes = []
    if c["reverted"]:
        fixes.append(f"{c['reverted']} put back in your own words")
    if c["dropped"]:
        fixes.append(f"{c['dropped']} dropped")
    if c["skills_removed"]:
        fixes.append(f"{c['skills_removed']} skill{'s' if c['skills_removed'] != 1 else ''} removed")
    if fixes:
        return msg + "; " + ", ".join(fixes) + " because they said more than your profile"
    return msg + ", every claim checked against your profile"


async def run_tailor(sessions: Sessions, task: Task) -> dict[str, Any]:
    user_id = task.user_id
    assert user_id is not None
    app_id = uuid.UUID(task.payload["application_id"])
    manual = bool(task.payload.get("manual"))
    async with sessions() as s:
        app = await s.get(Application, app_id)
        if app is None or app.user_id != user_id:
            return {"skipped": "job removed"}
        if app.status not in (MANUAL_STATUSES if manual else AUTO_STATUSES):
            return {"skipped": f"job is {app.status.value}"}
        if app.resume_version_id and not manual:
            return {"skipped": "already tailored"}
        if not manual and not await tailoring_on(s, user_id):
            return {"skipped": "tailoring is off"}
        profile = await current_profile(s, user_id)
        if profile is None:
            return {"skipped": "no master profile"}
        job = await s.get(Job, app.job_id)
        assert job is not None
        master = MasterProfileData.model_validate(profile.parsed)
        jd = await s.get(JDExtraction, job.id)
        if jd is not None:
            required, nice = list(jd.required_skills), list(jd.nice_skills)
        else:
            found = analyse(
                job.description, title=job.title, tags=job.skills, known=[x.name for x in master.skills]
            )
            required, nice = found.required, found.nice
        info = JobInfo(
            title=job.title, company=job.company, description=job.description, required=required, nice=nice
        )
        sp = await s.get(SearchProfile, app.search_profile_id) if app.search_profile_id else None
        template_id, template = await template_for(s, sp.resume_template_id if sp else None)
        profile_id, parent_id = profile.id, app.resume_version_id
        await queue.check_cancelled(s, task.id)
        await set_action(s, user_id, f'Tailoring a resume for "{job.title}" at {job.company}')

    llm = _llm() if get_settings().effective_resume_tailor() == "ai" else None
    outcome = await tailor(
        master,
        info,
        llm=llm,
        user_id=user_id,
        application_id=app_id,
        final_attempt=task.attempts >= task.max_attempts,
    )
    diff = build_diff(master, outcome.content)
    version_id = uuid.uuid4()
    storage = get_storage()
    keys, render_error = await store_files(storage, user_id, version_id, outcome.content, template)

    async with sessions() as s:
        await queue.check_cancelled(s, task.id)
        app = await s.get(Application, app_id)
        if app is None:
            return {"skipped": "job removed meanwhile"}
        rv = ResumeVersion(
            id=version_id,
            user_id=user_id,
            application_id=app_id,
            master_profile_id=profile_id,
            parent_id=parent_id,
            kind=ResumeKind.tailored,
            content=outcome.content.model_dump(mode="json"),
            plan=outcome.plan,
            pdf_key=keys.get("pdf"),
            docx_key=keys.get("docx"),
            diff=diff,
            validation_report=outcome.report,
            validation_status=outcome.status,
            template_id=template_id,
            content_hash=content_hash(outcome.content),
        )
        s.add(rv)
        await s.flush()
        app.resume_version_id = rv.id
        if outcome.status == ValidationStatus.failed:
            app.status = ApplicationStatus.needs_attention
            app.needs_attention_reason = (
                "Tailored resume failed its final check: " + outcome.report["final_check"][0]
            )
            app.last_status_at = datetime.now(UTC)
        await emit_event(
            s,
            user_id=user_id,
            type="resume.tailored",
            application_id=app_id,
            actor=Actor.agent,
            level="info" if outcome.status == ValidationStatus.passed else "warning",
            message=_message(info.title, info.company, outcome.report),
            data={
                "resume_version_id": str(rv.id),
                "validation_status": outcome.status.value,
                "method": outcome.report["method"],
                **outcome.report["counts"],
            },
        )
        if render_error:
            await emit_event(
                s,
                user_id=user_id,
                type="resume.render_failed",
                application_id=app_id,
                actor=Actor.system,
                level="warning",
                message=f'Saved the tailored resume for "{info.title}" but not its PDF. {render_error}',
            )
        await s.commit()
    return {"status": outcome.status.value, "method": outcome.report["method"], **outcome.report["counts"]}
