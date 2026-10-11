"""Tailored resumes: the list, one version with its diff and checks, its HTML preview and files."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.deps import CurrentUser, SessionDep, StorageDep
from app.models import Application, Job, MasterProfile, ResumeVersion
from app.models.enums import ResumeKind
from app.schemas.resume import FileUrlOut, HtmlOut, PlanOut, ResumeVersionOut, TailoredItem
from app.services.resume.model import TailoredResume
from app.services.resume.render import RenderError, file_name, render_html
from app.services.resume.service import Format, ensure_file, template_for

router = APIRouter(prefix="/resumes", tags=["resumes"])


def version_out(rv: ResumeVersion, master_version: int | None) -> ResumeVersionOut:
    plan = rv.plan or {}
    return ResumeVersionOut(
        id=rv.id,
        application_id=rv.application_id,
        parent_id=rv.parent_id,
        kind=rv.kind.value,
        created_at=rv.created_at,
        master_version=master_version,
        validation_status=rv.validation_status.value,
        content=rv.content,
        plan=PlanOut(method=plan.get("method", "offline"), model=plan.get("model"), focus=plan.get("focus")),
        diff=rv.diff or {},
        validation_report=rv.validation_report or {},
    )


async def _owned(
    session: SessionDep, user_id: uuid.UUID, version_id: uuid.UUID
) -> tuple[ResumeVersion, Job | None]:
    row = (
        await session.execute(
            select(ResumeVersion, Job)
            .outerjoin(Application, Application.id == ResumeVersion.application_id)
            .outerjoin(Job, Job.id == Application.job_id)
            .where(ResumeVersion.id == version_id, ResumeVersion.user_id == user_id)
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Resume not found")
    return row[0], row[1]


@router.get("/tailored", response_model=list[TailoredItem])
async def list_tailored(
    user: CurrentUser, session: SessionDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[TailoredItem]:
    """The resume each job currently uses, newest first."""
    rows = await session.execute(
        select(ResumeVersion, Job)
        .join(Application, Application.resume_version_id == ResumeVersion.id)
        .join(Job, Job.id == Application.job_id)
        .where(Application.user_id == user.id, ResumeVersion.kind != ResumeKind.master)
        .order_by(ResumeVersion.created_at.desc())
        .limit(limit)
    )
    return [
        TailoredItem(
            id=rv.id,
            application_id=rv.application_id,
            job_title=job.title,
            company=job.company,
            validation_status=rv.validation_status.value,
            method=(rv.plan or {}).get("method", "offline"),
            counts=(rv.validation_report or {}).get("counts", {}),
            created_at=rv.created_at,
        )
        for rv, job in rows
        if rv.application_id
    ]


@router.get("/{version_id}", response_model=ResumeVersionOut)
async def get_version(version_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ResumeVersionOut:
    rv, _ = await _owned(session, user.id, version_id)
    return version_out(
        rv,
        await session.scalar(select(MasterProfile.version).where(MasterProfile.id == rv.master_profile_id)),
    )


@router.get("/{version_id}/html", response_model=HtmlOut)
async def get_html(version_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> HtmlOut:
    """The same HTML the PDF is printed from, for an in-page preview."""
    rv, _ = await _owned(session, user.id, version_id)
    _, template = await template_for(session, rv.template_id)
    return HtmlOut(html=render_html(TailoredResume.model_validate(rv.content), template))


@router.get("/{version_id}/download", response_model=FileUrlOut)
async def download(
    version_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    storage: StorageDep,
    format: Annotated[Format, Query()] = "pdf",  # noqa: A002 - the query parameter's name
) -> FileUrlOut:
    rv, job = await _owned(session, user.id, version_id)
    try:
        key = await ensure_file(session, storage, rv, format)
    except RenderError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from e
    name = file_name(TailoredResume.model_validate(rv.content), job.company if job else "", format)
    return FileUrlOut(url=await storage.url(key, download_name=name), filename=name)
