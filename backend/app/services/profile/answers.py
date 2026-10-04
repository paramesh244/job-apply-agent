"""Answers to common application questions that can be read straight off the master profile.

These are suggestions only: the user confirms each one before it's saved to the answer bank, and a
saved answer is never overwritten. Questions a resume doesn't answer (CTC, notice period, visa)
get no suggestion.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from app.schemas.answers import AnswerSuggestion
from app.services.profile.schema import Education, MasterProfileData

# Highest first. Matched against the degree text.
_DEGREE_RANK = [
    r"ph\.?\s?d|doctor",
    r"master|m\.?\s?tech|m\.?\s?sc|mca|mba|m\.?\s?com|m\.\s?[aes]\b",
    r"bachelor|b\.?\s?tech|b\.?\s?sc|bca|bba|b\.?\s?com|b\.\s?[aes]\b|llb|mbbs",
    r"diploma|associate",
    r"higher secondary|senior secondary|class xii|class 12|hsc|puc|pre-university|a-levels",
    r"secondary|class x|class 10|ssc|sslc|high school",
]


def _rank(e: Education) -> int:
    text = f"{e.degree or ''} {e.field or ''}".lower()
    return next((i for i, pat in enumerate(_DEGREE_RANK) if re.search(pat, text)), len(_DEGREE_RANK))


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _is(url: str, domain: str) -> bool:
    host = _host(url)
    return host == domain or host.endswith(f".{domain}")


def suggest_answers(p: MasterProfileData) -> list[AnswerSuggestion]:
    out: list[AnswerSuggestion] = []

    def add(key: str, answer: str | None, source: str) -> None:
        if answer and answer.strip():
            out.append(AnswerSuggestion(key=key, answer=answer.strip(), source=source))

    if p.total_years_experience is not None:
        years = p.total_years_experience
        add("total_experience_years", f"{years:g}", "Total years of experience")
    add("current_location", p.contact.location, "Contact location")

    current = next((e for e in p.experience if e.current), None) or next(
        (e for e in p.experience if e.start and not e.end), None
    )
    if current:
        add("current_company", current.company, "Your current role")
        add("current_job_title", current.title, "Your current role")

    if p.education:
        best = min(p.education, key=_rank)  # min() keeps resume order among equal ranks
        degree = best.degree or best.institution
        if best.degree and best.field:
            degree = f"{best.degree} in {best.field}"
        add("highest_qualification", degree, "Education")

    urls = [link.url for link in p.contact.links if re.match(r"^https?://\S+$", link.url or "")]
    add("linkedin_url", next((u for u in urls if _is(u, "linkedin.com")), None), "Contact links")
    add("github_url", next((u for u in urls if _is(u, "github.com")), None), "Contact links")
    others = [u for u in urls if not (_is(u, "linkedin.com") or _is(u, "github.com"))]
    add("portfolio_url", others[0] if others else None, "Contact links")
    return out
