from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, HTTPException, UploadFile, status
from sqlalchemy import select

from app.config import get_settings
from app.deps import CurrentUser, LLMDep, SessionDep, StorageDep
from app.llm import BudgetExceeded, LLMError, LLMRefusal
from app.models import MasterProfile
from app.models.enums import Actor
from app.schemas.profile import ProfileOut, ProfileVersionOut, SourceUrlOut
from app.services.events import emit_event
from app.services.profile.files import EXTENSIONS, UnsupportedFile, sniff_type
from app.services.profile.parse_resume import parse_resume, read_resume_offline
from app.services.profile.schema import MasterProfileData
from app.services.profile.store import current_profile, save_new_version
from app.storage import user_key

log = logging.getLogger(__name__)
router = APIRouter(prefix="/profile", tags=["profile"])


def _out(row: MasterProfile) -> ProfileOut:
    return ProfileOut(
        id=row.id,
        version=row.version,
        source_filename=row.source_filename,
        created_at=row.created_at,
        data=MasterProfileData.model_validate(row.parsed),
    )


@router.get("", response_model=ProfileOut)
async def get_profile(user: CurrentUser, session: SessionDep) -> ProfileOut:
    row = await current_profile(session, user.id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No master profile yet - upload your resume")
    return _out(row)


@router.get("/versions", response_model=list[ProfileVersionOut])
async def list_versions(user: CurrentUser, session: SessionDep) -> list[ProfileVersionOut]:
    rows = await session.scalars(
        select(MasterProfile).where(MasterProfile.user_id == user.id).order_by(MasterProfile.version.desc())
    )
    return [
        ProfileVersionOut(id=r.id, version=r.version, source_filename=r.source_filename,
                          is_current=r.is_current, created_at=r.created_at)
        for r in rows
    ]


async def read_upload(file: UploadFile) -> tuple[str, str, bytes]:
    """(filename, sniffed content type, bytes) of an uploaded resume, within the size limit."""
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"File exceeds {max_bytes // 2**20} MB")
    filename = (file.filename or "resume").rsplit("/", 1)[-1][:200]
    try:
        content_type = sniff_type(filename, data)
    except UnsupportedFile as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(e)) from e
    return filename, content_type, data


@router.post("/upload", response_model=ProfileOut, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile, user: CurrentUser, session: SessionDep, llm: LLMDep, storage: StorageDep
) -> ProfileOut:
    filename, content_type, data = await read_upload(file)

    key = user_key(user.id, "resumes", "master", f"{uuid.uuid4().hex}.{EXTENSIONS[content_type]}")
    await storage.put(key, data, content_type)

    read_with = get_settings().effective_resume_reader()
    try:
        if read_with == "offline":
            parsed = read_resume_offline(content_type=content_type, data=data)
        else:
            parsed = await parse_resume(llm, user_id=user.id, content_type=content_type, data=data)
    except UnsupportedFile as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    except BudgetExceeded as e:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(e)) from e
    except LLMRefusal as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The model declined to parse this file") from e
    except LLMError as e:
        log.warning("resume parse failed", extra={"err": str(e)})
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Resume parsing failed; please try again") from e

    row = await save_new_version(
        session, user.id, parsed, source_file_key=key, source_filename=filename, preserve_ids=False
    )
    await emit_event(
        session,
        user_id=user.id,
        type="profile.uploaded",
        message=(
            f"Read resume '{filename}' {'with AI' if read_with == 'ai' else 'offline (no AI)'} "
            f"into master profile v{row.version}: {_count(len(parsed.experience), 'role')}, "
            f"{_count(len(parsed.skills), 'skill')}, {_count(len(parsed.projects), 'project')}, "
            f"{_count(len(parsed.education), 'education entry')}"
        ),
        data={"version": row.version, "read_with": read_with, "experience": len(parsed.experience),
              "skills": len(parsed.skills)},
        actor=Actor.user,
    )
    await session.commit()
    return _out(row).model_copy(update={"read_with": read_with})


def _count(n: int, noun: str) -> str:
    plural = noun[:-1] + "ies" if noun.endswith("y") else noun + "s"
    return f"{n} {noun if n == 1 else plural}"


@router.put("", response_model=ProfileOut)
async def update_profile(body: MasterProfileData, user: CurrentUser, session: SessionDep) -> ProfileOut:
    current = await current_profile(session, user.id)
    row = await save_new_version(
        session,
        user.id,
        body,
        source_file_key=current.source_file_key if current else None,
        source_filename=current.source_filename if current else None,
        preserve_ids=True,
    )
    await emit_event(session, user_id=user.id, type="profile.edited",
                     message=f"Saved master profile v{row.version}", data={"version": row.version},
                     actor=Actor.user)
    await session.commit()
    return _out(row)


@router.get("/source-url", response_model=SourceUrlOut)
async def source_url(user: CurrentUser, session: SessionDep, storage: StorageDep) -> SourceUrlOut:
    row = await current_profile(session, user.id)
    if row is None or not row.source_file_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No uploaded resume")
    return SourceUrlOut(url=await storage.url(row.source_file_key, download_name=row.source_filename))
