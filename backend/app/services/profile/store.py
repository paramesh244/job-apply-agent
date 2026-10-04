"""Master profile versioning. Every save creates a new immutable version; exactly one is current."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MasterProfile
from app.services.profile.ids import all_ids, ensure_ids
from app.services.profile.schema import MasterProfileData


async def current_profile(session: AsyncSession, user_id: uuid.UUID) -> MasterProfile | None:
    return await session.scalar(
        select(MasterProfile).where(MasterProfile.user_id == user_id, MasterProfile.is_current.is_(True))
    )


async def used_ids(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    ids: set[str] = set()
    for parsed in await session.scalars(select(MasterProfile.parsed).where(MasterProfile.user_id == user_id)):
        ids |= all_ids(MasterProfileData.model_validate(parsed))
    return ids


async def save_new_version(
    session: AsyncSession,
    user_id: uuid.UUID,
    data: MasterProfileData,
    *,
    source_file_key: str | None,
    source_filename: str | None,
    preserve_ids: bool,
) -> MasterProfile:
    """Persist `data` as the new current version (caller commits).

    preserve_ids=True (manual edits): keep IDs present in `data`, never reuse retired ones.
    preserve_ids=False (fresh upload): IDs were just assigned by the parser; still avoid reusing
    IDs from older versions so old tailored resumes never point at unrelated new items.
    """
    # Serialize concurrent saves for the same user.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"profile:{user_id}"})
    previous = await used_ids(session, user_id)
    if not preserve_ids:
        _clear_ids(data)
    data = ensure_ids(data, previously_used=previous)

    next_version = (
        await session.scalar(
            select(func.coalesce(func.max(MasterProfile.version), 0)).where(MasterProfile.user_id == user_id)
        )
        or 0
    ) + 1
    await session.execute(
        update(MasterProfile)
        .where(MasterProfile.user_id == user_id, MasterProfile.is_current.is_(True))
        .values(is_current=False)
    )
    row = MasterProfile(
        user_id=user_id,
        version=next_version,
        source_file_key=source_file_key,
        source_filename=source_filename,
        parsed=data.model_dump(mode="json"),
        is_current=True,
    )
    session.add(row)
    await session.flush()
    return row


def _clear_ids(data: MasterProfileData) -> None:
    for group in (data.experience, data.projects, data.education, data.certifications):
        for item in group:
            item.id = None
    for exp in data.experience:
        for b in exp.bullets:
            b.id = None
    for proj in data.projects:
        for b in proj.bullets:
            b.id = None
