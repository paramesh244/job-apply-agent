"""Jobs the agent found for the user (one application row per job), with scores and filter reasons."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import Select, case, func, or_, select

from app.api.routers.resumes import version_out
from app.deps import CurrentUser, SessionDep
from app.models import (
    Application,
    Event,
    JDExtraction,
    Job,
    JobPosting,
    MasterProfile,
    ResumeVersion,
    SearchProfile,
    Task,
)
from app.models.enums import ApplicationStatus, TaskStatus
from app.schemas.agent import JobDetailOut, JobItem, JobsOut, PostingOut
from app.schemas.resume import ChosenResumeOut, JobResumeOut
from app.services.discovery.pipeline import user_skills
from app.services.engine import worker_online
from app.services.events import event_to_dict
from app.services.profile.schema import MasterProfileData
from app.services.profile.store import current_profile
from app.services.resume import MANUAL_PRIORITY, enqueue_tailor, tailor_key, tailoring_on
from app.services.resume.roles import candidates, fit, jd_for, pick
from app.services.resume.service import MANUAL_STATUSES, tailor_state

router = APIRouter(prefix="/jobs", tags=["jobs"])

StatusFilter = Literal["matched", "skipped", "filtered_out", "discovered", "needs_attention", "all"]


def _item(
    app: Application, job: Job, posting: JobPosting | None, sp_name: str | None, resume_status: object = None
) -> JobItem:
    age = None
    if posting and posting.posted_age_min_h is not None:
        age = posting.posted_age_min_h + (datetime.now(UTC) - posting.scraped_at).total_seconds() / 3600
    return JobItem(
        id=app.id,
        status=app.status.value,
        score=app.score,
        title=job.title,
        company=job.company,
        location=job.location,
        work_mode=job.work_mode.value if job.work_mode else None,
        platform=posting.platform.value if posting else "",
        url=posting.source_url if posting else "",
        posted_text=posting.posted_text if posting else None,
        age_hours=round(age, 1) if age is not None else None,
        applicants_text=posting.applicants_text if posting else None,
        applicants_lower=posting.applicants_lower if posting else None,
        applicants_upper=posting.applicants_upper if posting else None,
        filter_reason=app.filter_reason,
        search_profile=sp_name,
        found_at=app.created_at,
        resume_status=getattr(resume_status, "value", resume_status),
    )


def _base(user_id: uuid.UUID) -> Select:
    return (
        select(Application, Job, JobPosting, SearchProfile.name, ResumeVersion.validation_status)
        .join(Job, Job.id == Application.job_id)
        .outerjoin(JobPosting, JobPosting.id == Application.posting_id)
        .outerjoin(SearchProfile, SearchProfile.id == Application.search_profile_id)
        .outerjoin(ResumeVersion, ResumeVersion.id == Application.resume_version_id)
        .where(Application.user_id == user_id)
    )


@router.get("", response_model=JobsOut)
async def list_jobs(
    user: CurrentUser,
    session: SessionDep,
    status_: Annotated[StatusFilter, Query(alias="status")] = "matched",
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobsOut:
    stmt = _base(user.id)
    if status_ != "all":
        stmt = stmt.where(Application.status == ApplicationStatus(status_))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Job.title.ilike(like), Job.company.ilike(like), Job.location.ilike(like)))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # Best matches first; jobs with a confirmed low applicant count before unknown ones at equal score.
    confirmed = case((JobPosting.applicants_upper.is_not(None), 0), else_=1)
    stmt = stmt.order_by(Application.score.desc().nulls_last(), confirmed, Application.created_at.desc())
    rows = (await session.execute(stmt.limit(limit).offset(offset))).all()
    counts = dict(
        (
            await session.execute(
                select(Application.status, func.count())
                .where(Application.user_id == user.id)
                .group_by(Application.status)
            )
        ).all()
    )
    return JobsOut(
        items=[_item(*row) for row in rows],
        total=total,
        counts={k.value if hasattr(k, "value") else k: v for k, v in counts.items()},
    )


@router.get("/{application_id}", response_model=JobDetailOut)
async def get_job(application_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> JobDetailOut:
    row = (await session.execute(_base(user.id).where(Application.id == application_id))).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    app, job, posting, sp_name, resume_status = row
    jd = await session.get(JDExtraction, job.id)
    postings = await session.scalars(select(JobPosting).where(JobPosting.job_id == job.id))
    events = await session.scalars(
        select(Event).where(Event.user_id == user.id, Event.application_id == app.id).order_by(Event.id)
    )
    yours: list[str] = []
    if jd and app.search_profile_id and (sp := await session.get(SearchProfile, app.search_profile_id)):
        prof = await current_profile(session, user.id)
        master = MasterProfileData.model_validate(prof.parsed) if prof else None
        mine = user_skills(master, sp)
        yours = [s for s in [*jd.required_skills, *jd.nice_skills] if s in mine]
    item = _item(app, job, posting, sp_name, resume_status)
    return JobDetailOut(
        **item.model_dump(),
        description=job.description,
        employment_type=job.employment_type,
        # The platform's own field first, else what the description says ("3 to 5 years").
        experience_min=job.experience_min
        if job.experience_min is not None
        else (jd.min_years if jd else None),
        experience_max=job.experience_max
        if job.experience_min is not None
        else ((jd.data or {}).get("max_years") if jd else None),
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        score_breakdown=app.score_breakdown or {},
        explanation=app.explanation,
        required_skills=list(jd.required_skills) if jd else [],
        nice_skills=list(jd.nice_skills) if jd else [],
        your_skills=yours,
        postings=[
            PostingOut(
                platform=p.platform.value,
                url=p.source_url,
                apply_url=p.apply_url,
                posted_text=p.posted_text,
                applicants_text=p.applicants_text,
                applicants_checked_at=p.applicants_checked_at,
            )
            for p in postings
        ],
        timeline=[event_to_dict(e) for e in events],
    )


async def _chosen(session: SessionDep, app: Application) -> ChosenResumeOut:
    """The role resume the agent picked when the job matched. Jobs matched while tailoring was on
    haven't been given one, so they show the one that would be picked now."""
    job = await session.get(Job, app.job_id)
    assert job is not None
    jd = await jd_for(session, job)
    found = await candidates(session, app.user_id)
    stored = next((c for c in found if c.resume.id == app.role_resume_id), None)
    best = pick(found, title=job.title, jd=jd, description=job.description, found_by=app.search_profile_id)
    if stored:
        c, why = stored, fit(stored, title=job.title, jd=jd, description=job.description)[1]
    elif best:
        c, why = best.candidate, best.reason
    else:
        return ChosenResumeOut()
    return ChosenResumeOut(
        id=c.resume.id,
        filename=c.resume.filename,
        search_profile_id=c.profile.id,
        search_profile=c.profile.name,
        reason=why,
    )


async def _resume_state(session: SessionDep, user_id: uuid.UUID, app: Application) -> JobResumeOut:
    resume = None
    if app.resume_version_id and (rv := await session.get(ResumeVersion, app.resume_version_id)):
        master_version = await session.scalar(
            select(MasterProfile.version).where(MasterProfile.id == rv.master_profile_id)
        )
        resume = version_out(rv, master_version)
    pending, error = await tailor_state(session, app.id)
    reason = None
    if app.status not in MANUAL_STATUSES:
        reason = "Tailored resumes are made for matched jobs"
    elif await current_profile(session, user_id) is None:
        reason = "Upload your master resume first"
    tailoring = await tailoring_on(session, user_id)
    return JobResumeOut(
        tailoring=tailoring,
        chosen=None if tailoring else await _chosen(session, app),
        resume=resume,
        pending=pending,
        error=error,
        can_generate=reason is None,
        reason=reason,
        worker_online=await worker_online(session),
    )


async def _owned_app(session: SessionDep, user_id: uuid.UUID, application_id: uuid.UUID) -> Application:
    app = await session.get(Application, application_id)
    if app is None or app.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return app


@router.get("/{application_id}/resume", response_model=JobResumeOut)
async def get_job_resume(application_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> JobResumeOut:
    """The job's current tailored resume, and whether one is being made."""
    return await _resume_state(session, user.id, await _owned_app(session, user.id, application_id))


@router.post("/{application_id}/resume", response_model=JobResumeOut, status_code=status.HTTP_202_ACCEPTED)
async def tailor_job_resume(
    application_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> JobResumeOut:
    """Make (or remake) the job's tailored resume. Runs on the worker even while the agent is
    stopped; a new version replaces the current one, which is kept as its parent."""
    app = await _owned_app(session, user.id, application_id)
    state = await _resume_state(session, user.id, app)
    if not state.can_generate:
        raise HTTPException(status.HTTP_409_CONFLICT, state.reason)
    if await enqueue_tailor(session, user.id, app.id, manual=True) is None:
        # Already waiting, perhaps for a paused agent: the user asked, so run it now.
        task = await session.scalar(
            select(Task).where(
                Task.dedupe_key == tailor_key(app.id), Task.status.in_([TaskStatus.queued, TaskStatus.failed])
            )
        )
        if task is not None:
            task.payload = {**task.payload, "manual": True}
            task.priority = min(task.priority, MANUAL_PRIORITY)
    await session.commit()
    return await _resume_state(session, user.id, app)
