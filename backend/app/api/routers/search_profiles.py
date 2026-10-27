from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.routers.profile import read_upload
from app.deps import CurrentUser, SessionDep, StorageDep
from app.models import ResumeTemplate, RoleResume, SearchProfile, User
from app.models.enums import Actor, ApplyMode
from app.schemas.resume import FileUrlOut
from app.schemas.search_profile import RoleResumeOut, SearchProfileIn, SearchProfileOut
from app.services.discovery.pipeline import skill_names
from app.services.events import emit_event
from app.services.profile.files import EXTENSIONS, UnsupportedFile
from app.services.profile.schema import MasterProfileData
from app.services.profile.store import current_profile
from app.services.resume.roles import read_skills
from app.storage import user_key

router = APIRouter(prefix="/search-profiles", tags=["search-profiles"])


async def _get_owned(session: SessionDep, user: User, profile_id: uuid.UUID) -> SearchProfile:
    sp = await session.get(SearchProfile, profile_id)
    if sp is None or sp.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Search profile not found")
    return sp


async def _validate(session: SessionDep, user: User, body: SearchProfileIn) -> dict[str, object]:
    if body.mode == ApplyMode.auto and user.tos_ack_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Acknowledge the ToS warning before enabling Auto mode")
    if body.resume_template_id and not await session.get(ResumeTemplate, body.resume_template_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown resume template")
    data = body.model_dump(exclude={"confirm_auto"})
    data["work_modes"] = [m.value for m in body.work_modes]
    return data


@router.get("", response_model=list[SearchProfileOut])
async def list_profiles(user: CurrentUser, session: SessionDep) -> list[SearchProfile]:
    rows = await session.scalars(
        select(SearchProfile).where(SearchProfile.user_id == user.id).order_by(SearchProfile.created_at)
    )
    return list(rows)


@router.get("/resumes", response_model=list[RoleResumeOut])
async def list_role_resumes(user: CurrentUser, session: SessionDep) -> list[RoleResume]:
    """The resume uploaded on each search profile (profiles without one are left out)."""
    rows = await session.scalars(
        select(RoleResume).where(RoleResume.user_id == user.id).order_by(RoleResume.created_at)
    )
    return list(rows)


@router.post("", response_model=SearchProfileOut, status_code=status.HTTP_201_CREATED)
async def create_profile(body: SearchProfileIn, user: CurrentUser, session: SessionDep) -> SearchProfile:
    sp = SearchProfile(user_id=user.id, **await _validate(session, user, body))
    session.add(sp)
    try:
        await session.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "A search profile with this name already exists") from e
    await emit_event(session, user_id=user.id, type="search_profile.created",
                     message=f"Created search profile '{sp.name}' (mode: {sp.mode.value})",
                     data={"search_profile_id": str(sp.id)}, actor=Actor.user)
    await session.commit()
    await session.refresh(sp)
    return sp


@router.get("/{profile_id}", response_model=SearchProfileOut)
async def get_profile(profile_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> SearchProfile:
    return await _get_owned(session, user, profile_id)


@router.put("/{profile_id}", response_model=SearchProfileOut)
async def update_profile(
    profile_id: uuid.UUID, body: SearchProfileIn, user: CurrentUser, session: SessionDep
) -> SearchProfile:
    sp = await _get_owned(session, user, profile_id)
    old_mode = sp.mode
    for k, v in (await _validate(session, user, body)).items():
        setattr(sp, k, v)
    try:
        await session.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "A search profile with this name already exists") from e
    msg = f"Updated search profile '{sp.name}'"
    if old_mode != sp.mode:
        msg += f" (mode {old_mode.value} -> {sp.mode.value})"
    await emit_event(session, user_id=user.id, type="search_profile.updated", message=msg,
                     data={"search_profile_id": str(sp.id)}, actor=Actor.user)
    await session.commit()
    await session.refresh(sp)
    return sp


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_profile(
    profile_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    sp = await _get_owned(session, user, profile_id)
    resume_key = await session.scalar(
        select(RoleResume.storage_key).where(RoleResume.search_profile_id == sp.id)
    )
    await session.delete(sp)  # the database deletes its role resume row
    await emit_event(session, user_id=user.id, type="search_profile.deleted",
                     message=f"Deleted search profile '{sp.name}'", actor=Actor.user)
    await session.commit()
    if resume_key:
        await storage.delete(resume_key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- the role resume uploaded on a search profile ----------


async def _role_resume(session: SessionDep, sp: SearchProfile) -> RoleResume:
    rr = await session.scalar(select(RoleResume).where(RoleResume.search_profile_id == sp.id))
    if rr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No resume uploaded for this search profile")
    return rr


@router.put("/{profile_id}/resume", response_model=RoleResumeOut)
async def upload_role_resume(
    profile_id: uuid.UUID, file: UploadFile, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> RoleResume:
    """Upload (or replace) the resume sent for jobs of this kind while tailoring is off. It's sent
    exactly as uploaded; its skills are read only to choose between your resumes."""
    sp = await _get_owned(session, user, profile_id)
    filename, content_type, data = await read_upload(file)
    master = await current_profile(session, user.id)
    known = skill_names(MasterProfileData.model_validate(master.parsed) if master else None, sp)
    try:
        skills = read_skills(content_type, data, known)
    except UnsupportedFile as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e

    key = user_key(user.id, "resumes", "roles", f"{uuid.uuid4().hex}.{EXTENSIONS[content_type]}")
    await storage.put(key, data, content_type)
    rr = await session.scalar(select(RoleResume).where(RoleResume.search_profile_id == sp.id))
    old_key = rr.storage_key if rr else None
    if rr is None:
        rr = RoleResume(user_id=user.id, search_profile_id=sp.id)
        session.add(rr)
    rr.storage_key, rr.filename, rr.content_type, rr.skills = key, filename, content_type, skills
    await emit_event(
        session,
        user_id=user.id,
        type="role_resume.uploaded",
        actor=Actor.user,
        message=f"{'Replaced' if old_key else 'Added'} the resume for search profile '{sp.name}': "
        f"{filename} ({len(skills)} skill{'s' if len(skills) != 1 else ''} recognised)",
        data={"search_profile_id": str(sp.id)},
    )
    await session.commit()
    if old_key:
        await storage.delete(old_key)
    await session.refresh(rr)
    return rr


@router.get("/{profile_id}/resume/url", response_model=FileUrlOut)
async def role_resume_url(
    profile_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> FileUrlOut:
    rr = await _role_resume(session, await _get_owned(session, user, profile_id))
    return FileUrlOut(url=await storage.url(rr.storage_key, download_name=rr.filename), filename=rr.filename)


@router.delete("/{profile_id}/resume", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role_resume(
    profile_id: uuid.UUID, user: CurrentUser, session: SessionDep, storage: StorageDep
) -> Response:
    sp = await _get_owned(session, user, profile_id)
    rr = await _role_resume(session, sp)
    key = rr.storage_key
    await session.delete(rr)
    await emit_event(session, user_id=user.id, type="role_resume.deleted", actor=Actor.user,
                     message=f"Removed the resume for search profile '{sp.name}'",
                     data={"search_profile_id": str(sp.id)})
    await session.commit()
    await storage.delete(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
