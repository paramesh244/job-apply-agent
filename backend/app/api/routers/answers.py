from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.deps import CurrentUser, SessionDep
from app.models import AnswerBankEntry, User
from app.models.enums import Actor
from app.schemas.answers import ANSWER_TEMPLATES, AnswerIn, AnswerOut, AnswerSuggestion, AnswerTemplate
from app.services.events import emit_event
from app.services.profile.answers import suggest_answers
from app.services.profile.schema import MasterProfileData
from app.services.profile.store import current_profile

router = APIRouter(prefix="/answers", tags=["answers"])


async def _get_owned(session: SessionDep, user: User, answer_id: uuid.UUID) -> AnswerBankEntry:
    row = await session.get(AnswerBankEntry, answer_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    return row


@router.get("/templates", response_model=list[AnswerTemplate])
async def templates() -> list[AnswerTemplate]:
    return ANSWER_TEMPLATES


@router.get("/suggestions", response_model=list[AnswerSuggestion])
async def suggestions(user: CurrentUser, session: SessionDep) -> list[AnswerSuggestion]:
    """Values for common questions read from the current master profile (empty without one)."""
    row = await current_profile(session, user.id)
    return suggest_answers(MasterProfileData.model_validate(row.parsed)) if row else []


@router.get("", response_model=list[AnswerOut])
async def list_answers(user: CurrentUser, session: SessionDep) -> list[AnswerBankEntry]:
    rows = await session.scalars(
        select(AnswerBankEntry).where(AnswerBankEntry.user_id == user.id).order_by(AnswerBankEntry.key)
    )
    return list(rows)


@router.post("", response_model=AnswerOut, status_code=status.HTTP_201_CREATED)
async def create_answer(body: AnswerIn, user: CurrentUser, session: SessionDep) -> AnswerBankEntry:
    row = AnswerBankEntry(user_id=user.id, source="user", **body.model_dump())
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"An answer for '{body.key}' already exists") from e
    # Never put the answer value itself in the audit log (may be salary etc.).
    await emit_event(session, user_id=user.id, type="answers.created", message=f"Saved answer '{body.label}'",
                     data={"key": body.key}, actor=Actor.user)
    await session.commit()
    await session.refresh(row)
    return row


@router.put("/{answer_id}", response_model=AnswerOut)
async def update_answer(
    answer_id: uuid.UUID, body: AnswerIn, user: CurrentUser, session: SessionDep
) -> AnswerBankEntry:
    row = await _get_owned(session, user, answer_id)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.source = "user"
    try:
        await session.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"An answer for '{body.key}' already exists") from e
    await emit_event(session, user_id=user.id, type="answers.updated", message=f"Updated answer '{body.label}'",
                     data={"key": body.key}, actor=Actor.user)
    await session.commit()
    await session.refresh(row)
    return row


@router.delete("/{answer_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_answer(answer_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    row = await _get_owned(session, user, answer_id)
    await session.delete(row)
    await emit_event(session, user_id=user.id, type="answers.deleted", message=f"Deleted answer '{row.label}'",
                     data={"key": row.key}, actor=Actor.user)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
