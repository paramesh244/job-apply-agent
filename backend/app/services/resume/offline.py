"""Tailoring without AI: choose and order the master profile's own bullets, projects and skills by
how much of the job they cover. Nothing is reworded, so nothing can be invented.

The AI path also uses this plan as its fallback, e.g. for a role the model left out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.profile.schema import Bullet, Experience, MasterProfileData, Project
from app.services.profile.skills import normalize_skill
from app.services.resume.claims import Vocab, skills_in, split_skill
from app.services.resume.model import SECTIONS, PlanBullet, PlanEntry, TailorPlan

MAX_BULLETS_RECENT = 6  # most recent role
MAX_BULLETS = 4  # every other role
MAX_PROJECTS = 3
MAX_SKILLS = 24

_WORD = re.compile(r"[a-z][a-z+#.]{3,}")
_STOP = {
    "with", "that", "this", "from", "have", "will", "your", "their", "they", "work", "team", "teams",
    "experience", "years", "using", "used", "build", "built", "about", "role", "company", "skills",
    "ability", "strong", "good", "knowledge", "working", "including", "across", "into", "more",
}  # fmt: skip


@dataclass
class JobInfo:
    title: str
    company: str
    description: str | None = None
    required: list[str] = field(default_factory=list)  # normalized skill names
    nice: list[str] = field(default_factory=list)


class Relevance:
    """How much of the job a piece of text covers: required skills count double, nice-to-have
    skills once, and shared words from the description a little."""

    def __init__(self, job: JobInfo, vocab: Vocab):
        self.vocab = vocab
        self.wanted = list(dict.fromkeys([*job.required, *job.nice]))  # the job's order
        self.required = set(job.required)
        self.nice = set(job.nice) - self.required
        self.words = set(_WORD.findall(f"{job.title}\n{job.description or ''}".lower())) - _STOP

    def skills(self, text: str) -> set[str]:
        return set(skills_in(text, self.vocab))

    def score(self, text: str, extra_skills: list[str] | None = None) -> float:
        found = self.skills(text) | {normalize_skill(s) for s in extra_skills or []}
        s = 2.0 * len(found & self.required) + len(found & self.nice)
        return s + 0.1 * min(len(set(_WORD.findall(text.lower())) & self.words), 10)


def ranked(bullets: list[Bullet], rel: Relevance, limit: int) -> list[Bullet]:
    order = sorted(range(len(bullets)), key=lambda i: (-rel.score(bullets[i].text), i))
    return [bullets[i] for i in order[:limit]]


def _entry(item_id: str, bullets: list[Bullet]) -> PlanEntry:
    return PlanEntry(id=item_id, bullets=[PlanBullet(text=b.text, source_ids=[b.id or ""]) for b in bullets])


def items(master: MasterProfileData) -> list[Experience | Project]:
    """Roles and projects: everything that has bullets."""
    return [*master.experience, *master.projects]


def master_text(master: MasterProfileData) -> str:
    """Everything the user wrote that a listed skill can be backed by."""
    return "\n".join(
        [
            master.summary or "",
            *(b.text for e in master.experience for b in e.bullets),
            *(b.text for p in master.projects for b in p.bullets),
            *(s for e in master.experience for s in e.skills),
            *(s for p in master.projects for s in p.skills),
        ]
    )


def as_written(canon: str, text: str, vocab: Vocab) -> str | None:
    """How the user spelled a skill in their own text ("Docker" rather than "docker")."""
    spans = skills_in(text, {canon: vocab.get(canon, [])}).get(canon)
    return text[spans[0][0] : spans[0][1]] if spans else None


def skill_order(master: MasterProfileData, rel: Relevance) -> list[str]:
    """The job's skills that the user has first (required, then nice-to-have), then the rest of
    their listed skills. Skills the job wants that appear only in the user's bullets are added
    under the name the user wrote."""
    wanted = rel.wanted
    rank = {canon: i for i, canon in enumerate(wanted)}
    listed: dict[str, str] = {}
    for s in master.skills:
        for part in split_skill(s.name):
            listed.setdefault(normalize_skill(part), s.name)
    names: dict[str, str] = {}  # display name -> sort key
    keys: dict[str, tuple[int, int]] = {}
    for i, s in enumerate(master.skills):
        hits = [rank[c] for c in (normalize_skill(p) for p in split_skill(s.name)) if c in rank]
        keys[s.name] = (min(hits), i) if hits else (len(wanted), i)
        names[s.name] = s.name
    text = master_text(master)
    for canon in wanted:
        if canon in listed:
            continue
        written = as_written(canon, text, rel.vocab)
        if written and written not in names:
            names[written] = written
            keys[written] = (rank[canon], -1)
    ordered = sorted(names, key=lambda n: keys[n])
    matched = [n for n in ordered if keys[n][0] < len(wanted)]
    return matched + [n for n in ordered if keys[n][0] >= len(wanted)][: max(MAX_SKILLS - len(matched), 0)]


def offline_plan(master: MasterProfileData, job: JobInfo, vocab: Vocab) -> TailorPlan:
    rel = Relevance(job, vocab)
    experience = [
        _entry(e.id or "", ranked(e.bullets, rel, MAX_BULLETS_RECENT if i == 0 else MAX_BULLETS))
        for i, e in enumerate(master.experience)
    ]
    scored = [
        (
            sum(sorted((rel.score(b.text) for b in p.bullets), reverse=True)[:3])
            + rel.score(p.name, p.skills),
            i,
        )
        for i, p in enumerate(master.projects)
    ]
    relevant = [i for score, i in sorted(scored, key=lambda x: (-x[0], x[1])) if score >= 1]
    chosen = relevant[:MAX_PROJECTS] or list(range(min(2, len(master.projects))))
    projects = [
        _entry(master.projects[i].id or "", ranked(master.projects[i].bullets, rel, MAX_BULLETS))
        for i in chosen
    ]

    skills = skill_order(master, rel)
    top = [s for s in skills if normalize_skill(s) in rel.required | rel.nice][:3]
    focus = "Your own wording, with the bullets closest to this job first"
    focus += f"; leads with {_join(top)}." if top else "."
    order = list(SECTIONS)
    if not master.experience and master.projects:
        order.remove("projects")
        order.insert(order.index("experience"), "projects")
    return TailorPlan(
        focus=focus,
        section_order=order,
        summary=master.summary,
        summary_source_ids=["summary"] if master.summary else [],
        skills=skills,
        experience=experience,
        projects=projects,
    )


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
