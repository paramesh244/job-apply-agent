from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.deps import CurrentUser, SessionDep
from app.models import ResumeTemplate, SearchProfile, User
from app.models.enums import Actor, ApplyMode
from app.schemas.search_profile import SearchProfileIn, SearchProfileOut
from app.services.events import emit_event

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
async def delete_profile(profile_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    sp = await _get_owned(session, user, profile_id)
    await session.delete(sp)
    await emit_event(session, user_id=user.id, type="search_profile.deleted",
                     message=f"Deleted search profile '{sp.name}'", actor=Actor.user)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
