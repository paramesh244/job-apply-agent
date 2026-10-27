from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select

from app.deps import CurrentUser, SessionDep
from app.llm.service import month_spend, month_start
from app.models import LLMCall, User
from app.models.enums import Actor
from app.schemas.auth import UsageOut, UserOut, UserUpdate
from app.services import engine
from app.services.events import emit_event

router = APIRouter(prefix="/me", tags=["me"])


class TosAckIn(BaseModel):
    accept: bool


class PreferencesIO(BaseModel):
    # Off: matched jobs get the best-fitting resume uploaded on a search profile, sent as is.
    tailor_resumes: bool


@router.get("", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user


@router.patch("", response_model=UserOut)
async def update_me(body: UserUpdate, user: CurrentUser, session: SessionDep) -> User:
    if body.full_name is not None:
        user.full_name = body.full_name.strip() or None
    await session.commit()
    return user


@router.get("/preferences", response_model=PreferencesIO)
async def get_preferences(user: CurrentUser, session: SessionDep) -> PreferencesIO:
    es = await engine.get_settings(session, user.id)
    await session.commit()  # get_settings may have created the row
    return PreferencesIO(tailor_resumes=es.tailor_resumes)


@router.put("/preferences", response_model=PreferencesIO)
async def update_preferences(body: PreferencesIO, user: CurrentUser, session: SessionDep) -> PreferencesIO:
    es = await engine.get_settings(session, user.id)
    if es.tailor_resumes != body.tailor_resumes:
        es.tailor_resumes = body.tailor_resumes
        await emit_event(
            session,
            user_id=user.id,
            type="preferences.tailoring",
            actor=Actor.user,
            message="Turned on tailored resumes: each match gets a resume tailored to the job"
            if body.tailor_resumes
            else "Turned off tailored resumes: each match gets the best fit of your uploaded role resumes",
        )
    await session.commit()
    return PreferencesIO(tailor_resumes=es.tailor_resumes)


@router.post("/tos-ack", response_model=UserOut)
async def tos_ack(body: TosAckIn, user: CurrentUser, session: SessionDep) -> User:
    if not body.accept:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You must accept to enable automation")
    if user.tos_ack_at is None:
        user.tos_ack_at = datetime.now(UTC)
        await emit_event(
            session,
            user_id=user.id,
            type="compliance.tos_ack",
            message="Acknowledged platform Terms-of-Service risk warning",
            actor=Actor.user,
        )
        await session.commit()
    return user


@router.get("/usage", response_model=UsageOut)
async def usage(user: CurrentUser, session: SessionDep) -> UsageOut:
    calls = await session.scalar(
        select(func.count()).select_from(LLMCall).where(
            LLMCall.user_id == user.id, LLMCall.created_at >= month_start()
        )
    )
    return UsageOut(
        month_spend_usd=round(await month_spend(session, user.id), 4),
        monthly_budget_usd=user.monthly_llm_budget_usd,
        calls_this_month=calls or 0,
    )
