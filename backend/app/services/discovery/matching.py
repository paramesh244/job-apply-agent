"""Filters and scoring for one job against one search profile. Pure functions, no I/O.

Hard filters (any one rejects the job, with a reason the user can read):
  cheap, from search results: age, company lists, location / work mode, experience range;
  after opening the job page: still open, applicant count, must-have skills.
Score (0-100, weights from the search profile): skills, title, experience, location, salary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.models.enums import UnknownApplicantsPolicy, WorkMode
from app.services.discovery.jd import JDAnalysis
from app.services.discovery.parse import fmt_hours, location_matches, norm_company
from app.services.profile.skills import normalize_skill


@dataclass
class ProfileRules:
    """The parts of a search profile that matching needs (decoupled from the ORM row)."""

    titles: list[str]
    locations: list[str]
    work_modes: list[str]
    company_blacklist: list[str]
    company_whitelist: list[str]
    must_have_skills: list[str]
    nice_skills: list[str]
    exp_min: float | None
    exp_max: float | None
    salary_min: int | None
    max_post_age_hours: int
    max_applicants: int
    unknown_applicants_policy: UnknownApplicantsPolicy
    scoring_weights: dict[str, float]

    @classmethod
    def of(cls, sp: Any) -> ProfileRules:
        return cls(**{f: getattr(sp, f) for f in cls.__dataclass_fields__})


# ---------- hard filters ----------

_VAGUE = re.compile(r"^(india|remote|anywhere|worldwide|multiple locations?|[a-z]{2})$", re.I)


def _vague(location: str | None) -> bool:
    if not location:
        return True
    parts = [p.strip() for p in re.split(r"[,/|]", location) if p.strip()]
    return all(_VAGUE.match(p) for p in parts)


def cheap_filter(
    r: ProfileRules,
    *,
    company: str,
    location: str | None,
    work_mode: WorkMode | None,
    exp_min: float | None,
    exp_max: float | None,
    age_min_h: float | None,
) -> str | None:
    """Reason to drop the job using only search-result data, or None to keep it."""
    if age_min_h is not None and age_min_h >= r.max_post_age_hours:
        return f"Posted {fmt_hours(age_min_h)} ago; your limit is {r.max_post_age_hours} h"

    company_n = norm_company(company)
    if any((b_n := norm_company(b)) and b_n in company_n for b in r.company_blacklist):
        return f"{company} is on your never-apply list"
    if r.company_whitelist and not any(
        (w_n := norm_company(w)) and w_n in company_n for w in r.company_whitelist
    ):
        return f"{company} isn't on your only-apply list"

    remote_ok = not r.work_modes or WorkMode.remote.value in r.work_modes
    if r.work_modes and work_mode is not None and work_mode.value not in r.work_modes:
        return f"{work_mode.value.capitalize()} job; you want {', '.join(r.work_modes)}"
    if r.locations and not (
        (work_mode == WorkMode.remote and remote_ok)
        or location_matches(location, r.locations)
        or _vague(location)
    ):
        return f"Located in {location}, not {', '.join(r.locations)}"

    if exp_min is not None and r.exp_max is not None and exp_min > r.exp_max:
        return f"Asks for {exp_min:g}+ years; your range ends at {r.exp_max:g}"
    if exp_max is not None and r.exp_min is not None and exp_max < r.exp_min:
        return f"For up to {exp_max:g} years; your range starts at {r.exp_min:g}"
    return None


def applicants_filter(r: ProfileRules, lower: int | None, upper: int | None, text: str | None) -> str | None:
    """Confirmed over the limit -> drop. Unknown or uncertain (e.g. "first 25" with a limit of 10)
    -> the profile's unknown-applicants policy decides."""
    if lower is not None and lower > r.max_applicants:
        return f"{text or f'{lower}+ applicants'}; your limit is {r.max_applicants}"
    confirmed = upper is not None and upper <= r.max_applicants
    if not confirmed and r.unknown_applicants_policy == UnknownApplicantsPolicy.deny:
        shown = f'Only "{text}" shown' if text else "Applicant count not shown"
        return f"{shown}; you skip jobs without a confirmed count under {r.max_applicants}"
    return None


_SPELLINGS = {"restfull": "rest", "restful": "rest", "rest api": "rest", "rest apis": "rest", "apis": "api"}


def must_haves_mentioned(r: ProfileRules, jd: JDAnalysis, description: str | None) -> list[str]:
    """Which of the profile's must-have skills the job mentions (any spelling we know, or the words
    themselves: "backend development" counts if those words appear)."""
    if not description:
        return []
    mentioned = set(jd.required) | set(jd.nice)
    text = description.lower()
    hits = []
    for skill in r.must_have_skills:
        plain = " ".join(skill.lower().split())
        canon = _SPELLINGS.get(plain, normalize_skill(skill))
        if canon in mentioned or re.search(rf"(?<![\w]){re.escape(plain)}(?![\w])", text):
            hits.append(skill)
    return hits


# ---------- score ----------

_TITLE_PHRASES = [
    (r"front[\s-]?end", "frontend"),
    (r"back[\s-]?end", "backend"),
    (r"full[\s-]?stack", "fullstack"),
    (r"node\.?js", "node"),
    (r"machine learning|\bml\b", "ml"),
    (r"artificial intelligence", "ai"),
    (r"\bsde\b|\bswe\b", "software engineer"),
    (r"\bdevops\b", "devops"),
]
_TITLE_WORDS = {
    "developer": "engineer",
    "engg": "engineer",
    "eng": "engineer",
    "programmer": "engineer",
    "dev": "engineer",
    "mgr": "manager",
}
_TITLE_STOP = {
    "senior",
    "junior",
    "sr",
    "jr",
    "lead",
    "principal",
    "staff",
    "i",
    "ii",
    "iii",
    "iv",
    "the",
    "a",
    "an",
    "of",
    "and",
    "for",
    "with",
    "to",
    "in",
    "at",
    "&",
    "-",
    "associate",
}


def _title_tokens(title: str) -> set[str]:
    t = title.lower()
    for pat, rep in _TITLE_PHRASES:
        t = re.sub(pat, f" {rep} ", t)
    words = re.findall(r"[a-z0-9+#]+", t)
    return {_TITLE_WORDS.get(w, w) for w in words} - _TITLE_STOP


def title_similarity(job_title: str, targets: list[str]) -> tuple[float, str | None]:
    """0..1 against the closest target title. Each segment of the job title is tried too, so
    "Back End Developer - Bengaluru (Whitefield)" compares as "Back End Developer"."""
    segments = [job_title, *re.split(r"\s+[-|–—:]\s+|\(|\)|,", job_title)]
    jobs = [tok for seg in segments if (tok := _title_tokens(seg))]
    best, best_t = 0.0, None
    for t in targets:
        want = _title_tokens(t)
        for job in jobs:
            if not want:
                continue
            common = len(want & job)
            s = 0.75 * common / len(want) + 0.25 * common / len(want | job)
            if s > best:
                best, best_t = s, t
    return best, best_t


@dataclass
class ScoreInput:
    title: str
    location: str | None
    work_mode: WorkMode | None
    exp_min: float | None
    exp_max: float | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    jd: JDAnalysis
    user_skills: set[str]  # normalized
    user_years: float | None
    description: str | None = None


def _weights(raw: dict[str, float]) -> dict[str, float]:
    keys = ("skills", "title", "experience", "location", "salary")
    w = {k: max(float(raw.get(k, 0)), 0.0) for k in keys}
    total = sum(w.values()) or 1.0
    return {k: v * 100 / total for k, v in w.items()}


def _list(items: list[str], n: int = 4) -> str:
    return ", ".join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "")


def score(r: ProfileRules, s: ScoreInput) -> tuple[int, dict[str, Any], str]:
    """(total 0-100, breakdown, one-line explanation). Every component is 0..1 times its weight."""
    parts: dict[str, tuple[float, str]] = {}

    req, nice = s.jd.required, s.jd.nice
    if req or nice:
        hit_r = [x for x in req if x in s.user_skills]
        hit_n = [x for x in nice if x in s.user_skills]
        value = (2 * len(hit_r) + len(hit_n)) / (2 * len(req) + len(nice))
        missing = [x for x in req if x not in s.user_skills]
        note = f"You have {len(hit_r)} of {len(req)} required" if req else "No required skills listed"
        if nice:
            note += f", {len(hit_n)} of {len(nice)} nice-to-have"
        if missing:
            note += f"; missing {_list(missing)}"
        parts["skills"] = (value, note)
    else:
        parts["skills"] = (0.5, "No skills recognised in the description")

    # Must-have skills: a job that asks for none of them scores low (it isn't filtered out).
    if r.must_have_skills and s.description:
        hits = must_haves_mentioned(r, s.jd, s.description)
        value, note = parts["skills"]
        if hits:
            parts["skills"] = (value, f"{note}; mentions your must-haves {_list(hits)}")
        else:
            parts["skills"] = (value * 0.25, f"{note}; mentions none of your must-have skills")

    sim, closest = title_similarity(s.title, r.titles)
    parts["title"] = (
        (sim, f'Closest to your title "{closest}"' if closest else "No target titles set")
        if r.titles
        else (0.7, "No target titles set")
    )

    jmin = s.exp_min if s.exp_min is not None else s.jd.min_years
    jmax = s.exp_max if s.exp_max is not None else s.jd.max_years
    if jmin is None or s.user_years is None:
        parts["experience"] = (
            0.6,
            "Experience not stated" if jmin is None else "Your years of experience aren't set",
        )
    else:
        y = s.user_years
        need = f"{jmin:g}-{jmax:g}" if jmax is not None else f"{jmin:g}+"
        if y < jmin:
            parts["experience"] = (max(0.0, 1 - (jmin - y) / 3), f"Needs {need} years; you have {y:g}")
        elif jmax is not None and y > jmax:
            parts["experience"] = (max(0.4, 1 - (y - jmax) / 6), f"For {need} years; you have {y:g}")
        else:
            parts["experience"] = (1.0, f"Needs {need} years; you have {y:g}")

    remote_ok = not r.work_modes or WorkMode.remote.value in r.work_modes
    if not r.locations:
        parts["location"] = (1.0, "Any location")
    elif s.work_mode == WorkMode.remote and remote_ok:
        parts["location"] = (1.0, "Remote")
    elif location_matches(s.location, r.locations):
        city = next((w for w in r.locations if location_matches(s.location, [w])), r.locations[0])
        parts["location"] = (1.0, f"In {city}")
    else:
        parts["location"] = (0.6, f"Location unclear ({s.location or 'not shown'})")

    if s.salary_min is None and s.salary_max is None:
        parts["salary"] = (0.5, "Salary not listed")
    else:
        listed = "-".join(f"{v:,}" for v in (s.salary_min, s.salary_max) if v)
        cur = f" {s.salary_currency}" if s.salary_currency else ""
        top = s.salary_max or s.salary_min or 0
        if not r.salary_min:
            parts["salary"] = (1.0, f"Listed {listed}{cur}")
        elif top >= r.salary_min:
            parts["salary"] = (1.0, f"Listed {listed}{cur}, meets your minimum")
        else:
            parts["salary"] = (max(0.0, top / r.salary_min), f"Listed {listed}{cur}, under your minimum")

    weights = _weights(r.scoring_weights)
    points = {k: round(weights[k] * v, 1) for k, (v, _) in parts.items()}
    breakdown: dict[str, Any] = {
        k: {"points": points[k], "max": round(weights[k], 1), "note": note} for k, (_, note) in parts.items()
    }
    total = round(sum(points.values()))
    labels = {
        "skills": "Skills",
        "title": "Title",
        "experience": "Experience",
        "location": "Location",
        "salary": "Salary",
    }
    explanation = " · ".join(
        f"{labels[k]} {b['points']:g}/{b['max']:g}: {b['note']}" for k, b in breakdown.items() if b["max"]
    )
    return total, breakdown, explanation
