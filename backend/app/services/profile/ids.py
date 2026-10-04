"""Stable ID assignment for master profile items.

`ensure_ids` keeps every existing ID and assigns fresh, never-reused IDs to new items, so edits
in the UI don't break references held by earlier tailored resumes.
"""

from __future__ import annotations

import re

from app.services.profile.schema import Bullet, MasterProfileData, ParsedResume

_NUM = re.compile(r"^([a-z]+)_(\d+)(?:\.b(\d+))?$")


def skill_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9+#.]+", "-", name.strip().lower()).strip("-")
    return f"skill:{slug or 'x'}"


def _next(prefix: str, used: set[str]) -> str:
    n = 1
    while f"{prefix}_{n}" in used:
        n += 1
    used.add(f"{prefix}_{n}")
    return f"{prefix}_{n}"


def _ensure_bullets(parent_id: str, bullets: list[Bullet], used: set[str]) -> None:
    prefix = parent_id + ".b"
    seen: set[str] = set()
    for b in bullets:
        # Keep a well-formed, non-duplicate ID; clear anything else for reassignment.
        if b.id and b.id.startswith(prefix) and b.id not in seen:
            seen.add(b.id)
            used.add(b.id)
        else:
            b.id = None
    n = 1
    for b in bullets:
        if b.id is None:
            while f"{prefix}{n}" in used:
                n += 1
            b.id = f"{prefix}{n}"
            used.add(b.id)


def ensure_ids(profile: MasterProfileData, previously_used: set[str] | None = None) -> MasterProfileData:
    """Assign IDs to items missing one. `previously_used` (IDs from earlier versions) are never reused."""
    used: set[str] = set(previously_used or ())
    seen_now: set[str] = set()

    def keep(item_id: str | None, prefix: str) -> bool:
        # Keep an existing ID unless it's malformed or duplicated within this version.
        if not item_id or not item_id.startswith(prefix + "_") or item_id in seen_now:
            return False
        seen_now.add(item_id)
        used.add(item_id)
        return True

    groups = [("exp", profile.experience), ("proj", profile.projects), ("edu", profile.education),
              ("cert", profile.certifications)]
    for prefix, items in groups:
        kept = [keep(i.id, prefix) for i in items]
        for item, ok in zip(items, kept, strict=True):
            if not ok:
                item.id = _next(prefix, used)
                seen_now.add(item.id)

    for exp in profile.experience:
        _ensure_bullets(exp.id or "", exp.bullets, used)
    for proj in profile.projects:
        _ensure_bullets(proj.id or "", proj.bullets, used)

    seen_skills: set[str] = set()
    deduped = []
    for s in profile.skills:
        sid = skill_id(s.name)
        if sid in seen_skills:
            continue
        seen_skills.add(sid)
        s.id = sid
        deduped.append(s)
    profile.skills = deduped
    return profile


def from_parsed(parsed: ParsedResume) -> MasterProfileData:
    data = parsed.model_dump()
    for section in ("experience", "projects"):
        for item in data[section]:
            item["bullets"] = [{"text": t} for t in item["bullets"] if t and t.strip()]
    return ensure_ids(MasterProfileData.model_validate(data))


def all_ids(profile: MasterProfileData) -> set[str]:
    ids: set[str] = set()
    for group in (profile.experience, profile.projects, profile.education, profile.certifications):
        ids.update(i.id for i in group if i.id)
    for exp in profile.experience:
        ids.update(b.id for b in exp.bullets if b.id)
    for proj in profile.projects:
        ids.update(b.id for b in proj.bullets if b.id)
    return ids
