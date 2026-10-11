"""What changed between the master profile and a tailored resume.

- Structural: section order; roles and projects kept, moved or left out; bullets left out or
  reordered; skills kept, left out or brought in from the user's bullets.
- Word level: each bullet against the master bullets it came from.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from app.services.profile.schema import Bullet, MasterProfileData
from app.services.profile.skills import normalize_skill
from app.services.resume.claims import split_skill
from app.services.resume.model import SECTIONS, TailoredResume, TBullet
from app.services.resume.offline import items

_WORD = re.compile(r"\S+\s*")


def word_ops(old: str, new: str) -> list[list[str]]:
    """[op, text] runs, op being equal, delete or insert. Joining the equal and insert runs gives
    `new` exactly. Words compare case- and punctuation-insensitively, so equal runs show `new`'s
    spelling."""
    a, b = _WORD.findall(old), _WORD.findall(new)
    key = [w.strip().lower().strip(".,;:") for w in a], [w.strip().lower().strip(".,;:") for w in b]
    ops: list[list[str]] = []

    def add(op: str, text: str) -> None:
        if not text:
            return
        if ops and ops[-1][0] == op:
            ops[-1][1] += text
        else:
            ops.append([op, text])

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, key[0], key[1], autojunk=False).get_opcodes():
        if tag == "equal":
            add("equal", "".join(b[j1:j2]))
        else:
            add("delete", "".join(a[i1:i2]))
            add("insert", "".join(b[j1:j2]))
    return ops


def _master_sections(m: MasterProfileData) -> list[str]:
    present = {
        "summary": bool(m.summary),
        "skills": bool(m.skills),
        "experience": bool(m.experience),
        "projects": bool(m.projects),
        "education": bool(m.education),
        "certifications": bool(m.certifications),
    }
    return [s for s in SECTIONS if present[s]]


def _tailored_sections(t: TailoredResume) -> list[str]:
    present = {
        "summary": bool(t.summary),
        "skills": bool(t.skills),
        "experience": bool(t.experience),
        "projects": bool(t.projects),
        "education": bool(t.education),
        "certifications": bool(t.certifications),
    }
    return [s for s in t.section_order if present.get(s)]


def _items(kind: str, master: list[Any], tailored: list[Any], label: Any) -> list[dict[str, Any]]:
    kept_ids = [x.id for x in tailored]
    master_kept = [x.id for x in master if x.id in kept_ids]
    out = []
    for m in master:
        if m.id not in kept_ids:
            out.append(
                {
                    "kind": kind,
                    "id": m.id,
                    "label": label(m),
                    "change": "left_out",
                    "bullets_left_out": [],
                    "reordered": False,
                }
            )
            continue
        t = tailored[kept_ids.index(m.id)]
        used = [s for b in t.bullets for s in b.source_ids]
        order = [b.id for b in m.bullets if b.id in used]
        first_use = sorted(order, key=used.index)
        out.append(
            {
                "kind": kind,
                "id": m.id,
                "label": label(m),
                "change": "moved" if master_kept.index(m.id) != kept_ids.index(m.id) else "kept",
                "bullets_left_out": [b.text for b in m.bullets if b.id not in used],
                "reordered": first_use != order,
            }
        )
    return out


def _bullet(item_id: str, label: str, b: TBullet, own: dict[str, Bullet]) -> dict[str, Any]:
    sources = [own[x].text for x in b.source_ids if x in own]
    old = " ".join(sources)
    return {
        "item_id": item_id,
        "label": label,
        "status": b.status,
        "text": b.text,
        "sources": sources,
        "ops": word_ops(old, b.text) if b.status == "rewritten" else [["equal", b.text]],
    }


def build_diff(master: MasterProfileData, t: TailoredResume) -> dict[str, Any]:
    exp_by_id = {e.id: e for e in master.experience}
    proj_by_id = {p.id: p for p in master.projects}
    bullets = []
    for e in t.experience:
        own = {b.id: b for b in exp_by_id[e.id].bullets if b.id} if e.id in exp_by_id else {}
        bullets += [_bullet(e.id, f"{e.title} at {e.company}", b, own) for b in e.bullets]
    for p in t.projects:
        own = {b.id: b for b in proj_by_id[p.id].bullets if b.id} if p.id in proj_by_id else {}
        bullets += [_bullet(p.id, p.name, b, own) for b in p.bullets]

    tailored_canon = {normalize_skill(s.name) for s in t.skills}
    master_canon: set[str] = set()
    left_out = []
    for s in master.skills:
        parts = {normalize_skill(s.name), *(normalize_skill(x) for x in split_skill(s.name))}
        master_canon |= parts
        if not parts & tailored_canon:
            left_out.append(s.name)
    for item in items(master):
        master_canon |= {normalize_skill(x) for n in item.skills for x in split_skill(n)}

    summary = None
    if t.summary_status == "rewritten" and t.summary:
        summary = {"status": "rewritten", "ops": word_ops(master.summary or "", t.summary)}
    elif master.summary and not t.summary:
        summary = {"status": "left_out", "ops": [["delete", master.summary]]}
    elif t.summary_status:
        summary = {"status": t.summary_status, "ops": [["equal", t.summary or ""]]}

    return {
        "sections": {"master": _master_sections(master), "tailored": _tailored_sections(t)},
        "items": [
            *_items("experience", master.experience, t.experience, lambda e: f"{e.title} at {e.company}"),
            *_items("projects", master.projects, t.projects, lambda p: p.name),
        ],
        "bullets": bullets,
        "skills": {
            "kept": [s.name for s in t.skills if normalize_skill(s.name) in master_canon],
            "added_from_bullets": [s.name for s in t.skills if normalize_skill(s.name) not in master_canon],
            "left_out": left_out,
        },
        "summary": summary,
    }
