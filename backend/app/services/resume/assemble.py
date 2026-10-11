"""Turn a plan into a resume that says only what the master profile says.

1. `draft` maps the plan onto the master profile. Roles keep their master order and facts (company,
   title, dates); IDs that don't exist are ignored; every bullet becomes a `Claim` carrying the
   results of the deterministic checks (`claims.py`).
2. The caller has the LLM judge check the claims that passed (`tailor.judge`).
3. `finalize` replaces every claim that failed either check with the master bullets it cited,
   re-checks the finished resume, and writes the validation report.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from app.services.profile.schema import MasterProfileData
from app.services.profile.skills import normalize_skill
from app.services.resume.claims import ClaimChecker, skill_backed, split_skill
from app.services.resume.model import (
    SECTIONS,
    PlanBullet,
    PlanEntry,
    Section,
    TailoredResume,
    TailorPlan,
    TBullet,
    TExperience,
    TProject,
    TSkill,
    Verdict,
)
from app.services.resume.offline import as_written, items, master_text

MAX_PLAN_BULLETS = 8
MAX_PLAN_PROJECTS = 5
MAX_PLAN_SKILLS = 40
MAX_BULLET_CHARS = 400
MAX_SUMMARY_CHARS = 900


def clean(text: str, limit: int = MAX_BULLET_CHARS) -> str:
    return re.sub(r"\s+", " ", text).strip().lstrip("•*-–·▪ ").strip()[:limit]


def same(a: str, b: str) -> bool:
    return clean(a, 10_000).casefold() == clean(b, 10_000).casefold()


@dataclass
class Claim:
    key: str  # "exp_1#0", "summary": what the judge's verdict refers to
    item_id: str
    text: str
    valid: list[str]  # cited IDs that belong to this item
    sources: list[str]  # their master text
    problems: list[str] = field(default_factory=list)
    unchanged: bool = False  # identical to a master bullet of this item

    @property
    def needs_judge(self) -> bool:
        return not self.problems and not self.unchanged


@dataclass
class DraftItem:
    kind: Literal["experience", "projects"]
    id: str
    label: str
    claims: list[Claim]
    fallback_ids: list[str]  # bullets to show if every claim is dropped


@dataclass
class Draft:
    master: MasterProfileData
    checker: ClaimChecker
    section_order: list[Section]
    experience: list[DraftItem]
    projects: list[DraftItem]
    summary: Claim | None
    skills: list[TSkill]
    rejected_skills: list[str]
    notes: list[str]

    def claims(self) -> list[Claim]:
        out = [c for item in [*self.experience, *self.projects] for c in item.claims]
        return out + ([self.summary] if self.summary else [])


def _sections(order: list[Any]) -> list[Section]:
    seen: list[Section] = []
    for s in order:
        if s in SECTIONS and s not in seen:
            seen.append(s)
    return seen + [s for s in SECTIONS if s not in seen]


def _claim(
    key: str,
    item_id: str,
    pb: PlanBullet,
    own: dict[str, str],
    owner: dict[str, str],
    checker: ClaimChecker,
    extra: str,
) -> Claim:
    text = clean(pb.text)
    verbatim = next((bid for bid, t in own.items() if same(t, text)), None)
    if verbatim:  # the master bullet itself, whatever it cites
        return Claim(key, item_id, own[verbatim], [verbatim], [own[verbatim]], unchanged=True)
    cited = list(dict.fromkeys(x.strip() for x in pb.source_ids if x.strip()))
    valid = [x for x in cited if x in own]
    claim = Claim(key, item_id, text, valid, [own[x] for x in valid])
    if not text:
        claim.problems.append("The bullet was empty")
    if not cited:
        claim.problems.append("Doesn't say which of your bullets it's based on")
    for x in cited:
        if x in own:
            continue
        if x in owner:
            kind = "role" if owner[x].startswith("exp") else "project"
            claim.problems.append(f"Borrows a bullet ({x}) from another {kind}")
        else:
            claim.problems.append(f'Cites "{x}", which isn\'t in your profile')
    if valid and text:
        claim.problems += checker.problems(text, "\n".join(claim.sources), extra)
    return claim


def _facts(master: MasterProfileData) -> str:
    """What a summary may mention without citing a bullet."""
    parts = [f"{e.title} {e.company}" for e in master.experience]
    parts += [" ".join(filter(None, [d.degree, d.field, d.institution])) for d in master.education]
    parts += [s.name for s in master.skills]
    if master.total_years_experience is not None:
        parts.append(f"{master.total_years_experience:g} years")
    return "\n".join(parts)


def _listed(master: MasterProfileData) -> dict[str, tuple[str, str | None]]:
    """normalized skill -> (name as listed, category), for whole entries and their parts."""
    out: dict[str, tuple[str, str | None]] = {}
    for s in master.skills:
        out.setdefault(normalize_skill(s.name), (s.name, s.category))
        for part in split_skill(s.name):
            out.setdefault(normalize_skill(part), (part, s.category))
    for item in items(master):
        for name in item.skills:
            for part in split_skill(name):
                out.setdefault(normalize_skill(part), (part, None))
    return out


def draft(master: MasterProfileData, plan: TailorPlan, checker: ClaimChecker, fallback: TailorPlan) -> Draft:
    owner = {b.id: item.id for item in items(master) for b in item.bullets if b.id and item.id}
    notes: list[str] = []
    fallback_entries = {e.id: e for e in [*fallback.experience, *fallback.projects]}

    def make(kind: Literal["experience", "projects"], entry: PlanEntry, label: str, extra: str) -> DraftItem:
        src = next(
            x for x in (master.experience if kind == "experience" else master.projects) if x.id == entry.id
        )
        own = {b.id: b.text for b in src.bullets if b.id}
        claims = [
            _claim(f"{entry.id}#{i}", entry.id, pb, own, owner, checker, extra)
            for i, pb in enumerate(entry.bullets[:MAX_PLAN_BULLETS])
        ]
        fb = fallback_entries.get(entry.id)
        fallback_ids = [s for b in fb.bullets for s in b.source_ids] if fb else list(own)[:2]
        return DraftItem(kind, entry.id, label, claims, fallback_ids)

    planned = {e.id: e for e in reversed(plan.experience)}  # first mention wins
    experience = []
    for exp in master.experience:
        label = f"{exp.title} at {exp.company}"
        entry = planned.get(exp.id or "")
        if entry is None or (not entry.bullets and exp.bullets):
            notes.append(f"The plan left out {label}, so your own bullets for it were used")
            entry = fallback_entries.get(exp.id or "") or PlanEntry(id=exp.id or "", bullets=[])
        experience.append(make("experience", entry, label, f"{exp.company} {exp.title} {exp.location or ''}"))

    projects_by_id = {p.id: p for p in master.projects}
    projects: list[DraftItem] = []
    for entry in plan.projects:
        proj = projects_by_id.get(entry.id)
        if proj is None or any(p.id == entry.id for p in projects) or len(projects) >= MAX_PLAN_PROJECTS:
            continue
        if not entry.bullets and proj.bullets:
            entry = fallback_entries.get(entry.id) or PlanEntry(
                id=entry.id,
                bullets=[PlanBullet(text=b.text, source_ids=[b.id or ""]) for b in proj.bullets[:4]],
            )
        projects.append(make("projects", entry, proj.name, proj.name))
    known = {x.id for x in items(master)}
    unknown = [e.id for e in [*plan.experience, *plan.projects] if e.id not in known]
    if unknown:
        notes.append(f"Ignored {len(unknown)} item(s) in the plan that aren't in your profile")

    summary = None
    if plan.summary and clean(plan.summary, MAX_SUMMARY_CHARS):
        text = clean(plan.summary, MAX_SUMMARY_CHARS)
        if master.summary and same(text, master.summary):
            summary = Claim(
                "summary", "summary", master.summary, ["summary"], [master.summary], unchanged=True
            )
        else:
            texts = {b.id: b.text for item in items(master) for b in item.bullets if b.id}
            if master.summary:
                texts["summary"] = master.summary
            valid = [x for x in dict.fromkeys(plan.summary_source_ids) if x in texts]
            summary = Claim("summary", "summary", text, valid, [texts[x] for x in valid])
            facts = _facts(master)
            summary.problems = checker.problems(text, "\n".join(summary.sources), facts)
            summary.sources.append("Roles, education, skills and years: " + facts.replace("\n", "; "))

    listed = _listed(master)
    mtext = master_text(master)
    skills: list[TSkill] = []
    rejected: list[str] = []
    seen: set[str] = set()
    for name in (plan.skills or fallback.skills)[:MAX_PLAN_SKILLS]:
        n = clean(name, 60)
        canon = normalize_skill(n)
        if not n or canon in seen:
            continue
        if not skill_backed(n, set(listed), mtext, checker.vocab):
            rejected.append(n)
            continue
        seen.add(canon)
        as_listed, category = listed.get(canon) or (as_written(canon, mtext, checker.vocab) or n, None)
        skills.append(TSkill(name=as_listed, category=category))

    return Draft(
        master=master,
        checker=checker,
        section_order=_sections(plan.section_order),
        experience=experience,
        projects=projects,
        summary=summary,
        skills=skills,
        rejected_skills=rejected,
        notes=notes,
    )


def apply_verdicts(d: Draft, verdicts: dict[str, Verdict] | None, unavailable: str | None = None) -> None:
    """Fail every claim the judge didn't support. Without verdicts (the judge couldn't run), every
    reworded claim fails: an unchecked rewording is never used."""
    for c in d.claims():
        if not c.needs_judge:
            continue
        v = verdicts.get(c.key) if verdicts is not None else None
        if verdicts is None:
            c.problems.append(unavailable or "Couldn't be double-checked")
        elif v is None:
            c.problems.append("The double-check didn't return a verdict for it")
        elif not v.supported:
            c.problems.append(
                "The double-check found it says more than your bullets"
                + (f": {v.reason}" if v.reason else "")
            )


def _bullets(
    item: DraftItem, own: dict[str, str], issues: list[dict[str, Any]], notes: list[str]
) -> list[TBullet]:
    passing = [c for c in item.claims if not c.problems]
    covered = {x for c in passing for x in c.valid}
    out: list[TBullet] = []
    for c in item.claims:
        if not c.problems:
            out.append(
                TBullet(text=c.text, source_ids=c.valid, status="original" if c.unchanged else "rewritten")
            )
            continue
        back = [x for x in c.valid if x not in covered]
        covered.update(back)
        out += [TBullet(text=own[x], source_ids=[x], status="reverted") for x in back]
        issues.append(
            {
                "item_id": item.id,
                "where": item.label,
                "proposed": c.text,
                "problems": c.problems,
                "action": "reverted" if back else "dropped",
                "replacement": [own[x] for x in back],
            }
        )
    deduped: list[TBullet] = []
    for b in out:
        if not any(same(b.text, x.text) for x in deduped):
            deduped.append(b)
    if not deduped and own:
        deduped = [TBullet(text=own[x], source_ids=[x]) for x in item.fallback_ids if x in own]
        notes.append(f"{item.label}: every proposed bullet was dropped, so your own were used")
    return deduped


def finalize(d: Draft) -> tuple[TailoredResume, dict[str, Any]]:
    """Build the resume from a draft whose claims have been judged (`apply_verdicts`)."""
    m = d.master
    issues: list[dict[str, Any]] = []
    notes = list(d.notes)
    exp_by_id = {e.id: e for e in m.experience}
    proj_by_id = {p.id: p for p in m.projects}

    experience = []
    for item in d.experience:
        e = exp_by_id[item.id]
        own = {b.id: b.text for b in e.bullets if b.id}
        experience.append(
            TExperience(
                id=item.id,
                company=e.company,
                title=e.title,
                location=e.location,
                start=e.start,
                end=e.end,
                current=e.current,
                bullets=_bullets(item, own, issues, notes),
            )
        )
    projects = []
    for item in d.projects:
        p = proj_by_id[item.id]
        own = {b.id: b.text for b in p.bullets if b.id}
        projects.append(
            TProject(id=item.id, name=p.name, url=p.url, bullets=_bullets(item, own, issues, notes))
        )

    summary, summary_status = None, None
    if d.summary:
        c = d.summary
        if not c.problems:
            summary, summary_status = c.text, ("original" if c.unchanged else "rewritten")
        else:
            summary, summary_status = (m.summary, "reverted") if m.summary else (None, None)
            issues.append(
                {
                    "item_id": "summary",
                    "where": "Summary",
                    "proposed": c.text,
                    "problems": c.problems,
                    "action": "reverted" if m.summary else "dropped",
                    "replacement": [m.summary] if m.summary else [],
                }
            )
    for name in d.rejected_skills:
        issues.append(
            {
                "item_id": "skills",
                "where": "Skills",
                "proposed": name,
                "problems": ["Not listed in your master profile or named in any of your bullets"],
                "action": "removed",
                "replacement": [],
            }
        )

    content = TailoredResume(
        contact=m.contact,
        summary=summary,
        summary_status=summary_status,
        section_order=d.section_order,
        skills=d.skills,
        experience=experience,
        projects=projects,
        education=m.education,
        certifications=m.certifications,
    )
    final_problems = verify(content, m, d.checker)
    bullets = [b for e in experience for b in e.bullets] + [b for p in projects for b in p.bullets]
    counts = {
        "bullets": len(bullets),
        "rewritten": sum(b.status == "rewritten" for b in bullets),
        "original": sum(b.status == "original" for b in bullets),
        "reverted": sum(b.status == "reverted" for b in bullets),
        "dropped": sum(i["action"] == "dropped" for i in issues),
        "skills_removed": len(d.rejected_skills),
    }
    status = "failed" if final_problems else ("fixed" if issues else "passed")
    report = {
        "status": status,
        "counts": counts,
        "issues": issues,
        "notes": notes,
        "final_check": final_problems,
    }
    return content, report


def verify(content: TailoredResume, master: MasterProfileData, checker: ClaimChecker) -> list[str]:
    """Re-check the finished resume against the master profile. Assembly should make this
    impossible to fail; it's the last line of defence before anything is rendered."""
    problems: list[str] = []
    exp_by_id = {e.id: e for e in master.experience}
    proj_by_id = {p.id: p for p in master.projects}

    def check(label: str, bullets: list[TBullet], own: dict[str, str], extra: str) -> None:
        for b in bullets:
            if not b.source_ids or any(x not in own for x in b.source_ids):
                problems.append(f"{label}: a bullet cites something outside this item")
            elif b.status != "rewritten" and not same(b.text, own[b.source_ids[0]]):
                problems.append(f"{label}: a bullet marked as yours doesn't match your wording")
            elif b.status == "rewritten" and checker.problems(
                b.text, "\n".join(own[x] for x in b.source_ids), extra
            ):
                problems.append(f"{label}: a reworded bullet isn't backed by its sources")

    for e in content.experience:
        src = exp_by_id.get(e.id)
        if src is None or (e.company, e.title, e.start, e.end) != (
            src.company,
            src.title,
            src.start,
            src.end,
        ):
            problems.append(f"{e.title} at {e.company} doesn't match your profile")
            continue
        check(
            f"{e.title} at {e.company}",
            e.bullets,
            {b.id: b.text for b in src.bullets if b.id},
            f"{src.company} {src.title} {src.location or ''}",
        )
    for p in content.projects:
        proj = proj_by_id.get(p.id)
        if proj is None or p.name != proj.name:
            problems.append(f"Project {p.name} doesn't match your profile")
            continue
        check(p.name, p.bullets, {b.id: b.text for b in proj.bullets if b.id}, proj.name)
    listed = set(_listed(master))
    mtext = master_text(master)
    problems += [
        f'Skill "{s.name}" isn\'t in your profile'
        for s in content.skills
        if not skill_backed(s.name, listed, mtext, checker.vocab)
    ]
    return problems
