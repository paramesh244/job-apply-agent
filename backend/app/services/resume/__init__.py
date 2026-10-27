"""Tailored resumes: one per matched job, checked claim by claim against the master profile.

Kept free of heavy imports so the discovery pipeline and the scheduler can queue tailoring.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EngineSettings
from app.services import queue

TAILOR_PRIORITY = 90  # after discovery (50) and job checks (80)
MANUAL_PRIORITY = 40  # the user is waiting for it


async def tailoring_on(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Whether matched jobs get a tailored resume (the default) or the user's uploaded role resumes."""
    es = await session.get(EngineSettings, user_id)
    return es is None or es.tailor_resumes


def tailor_key(application_id: uuid.UUID) -> str:
    return f"tailor:{application_id}"


async def enqueue_tailor(
    session: AsyncSession, user_id: uuid.UUID, application_id: uuid.UUID, *, manual: bool = False
) -> uuid.UUID | None:
    """Queue tailoring for one job. None if it's already queued or running."""
    return await queue.enqueue(
        session,
        kind="tailor",
        user_id=user_id,
        dedupe_key=tailor_key(application_id),
        priority=MANUAL_PRIORITY if manual else TAILOR_PRIORITY,
        payload={"application_id": str(application_id)},
        manual=manual,
    )
