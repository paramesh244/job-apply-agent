"""Task handlers for discovery.

`discover` (one search profile on one platform): search each title x location, store jobs and
postings (deduplicated across platforms), create one application per new job, apply the cheap
filters, and queue an `evaluate` task for each job that's left. Career sites also get boards found on
earlier runs to check again, and remember the boards this run found jobs on.

`evaluate` (one application): open the job page for the applicant count and full description,
apply the remaining filters, read the job's skills offline and score it. A match queues a `tailor`
task for its resume (app.services.resume), or, with tailoring off, gets the best-fitting role resume
the user uploaded (app.services.resume.roles).
"""

from __future__ import annotations

import asyncio
import random
import re
import time
import uuid
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import (
    Application,
    CareerBoard,
    CareerProbe,
    JDExtraction,
    Job,
    JobPosting,
    PostingSnapshot,
    SearchProfile,
    Task,
)
from app.models.enums import Actor, ApplicationStatus, Platform, WorkMode
from app.services import queue
from app.services.discovery.jd import analyse
from app.services.discovery.matching import (
    ProfileRules,
    ScoreInput,
    applicants_filter,
    cheap_filter,
    score,
)
from app.services.discovery.parse import dedupe_key, norm_company
from app.services.discovery.sources import get_source
from app.services.discovery.types import Board, Found, SearchQuery, SourceError
from app.services.engine import set_action
from app.services.events import emit_event
from app.services.platforms import PLATFORMS
from app.services.profile.schema import MasterProfileData
from app.services.profile.skills import normalize_skills
from app.services.profile.store import current_profile
from app.services.resume import enqueue_tailor, tailoring_on
from app.services.resume.roles import use_role_resume

Sessions = async_sessionmaker[AsyncSession]

MAX_TITLES = 3
MAX_LOCATIONS = 2
RESULTS_PER_QUERY = 25
# Pauses that keep the agent's traffic close to a person browsing. Tests set these to 0.
QUERY_DELAY = (3.0, 7.0)
DETAIL_GAP_S = 4.0
DETAILS_FRESH = timedelta(minutes=30)
# Career sites: companies whose boards are looked up per run (a few requests per hiring system
# each), how long a lookup counts, and how many known boards each run checks.
CAREER_PROBES_PER_RUN = 6
CAREER_PROBE_FRESH = timedelta(days=30)
CAREER_BOARDS_PER_RUN = 12
CAREER_BOARDS_FRESH = timedelta(days=30)
_last_detail: dict[str, float] = {}


def _label(platform: str) -> str:
    info = PLATFORMS.get(platform)
    return info.label if info else platform


def _filter_kind(reason: str) -> str:
    for prefix, kind in (
        ("Posted", "too old"),
        ("Located", "location"),
        ("Asks", "experience"),
        ("For up to", "experience"),
        ("Remote job", "work mode"),
        ("Hybrid job", "work mode"),
        ("Onsite job", "work mode"),
    ):
        if reason.startswith(prefix):
            return kind
    return "company list" if "list" in reason else "other"


# ---------- discover ----------


async def _upsert(s: AsyncSession, f: Found) -> tuple[Job, JobPosting]:
    platform = Platform(f.platform)
    posting = await s.scalar(
        select(JobPosting).where(JobPosting.platform == platform, JobPosting.external_id == f.external_id)
    )
    job: Job | None = await s.get(Job, posting.job_id) if posting else None
    if job is None:
        key = dedupe_key(f.company, f.title, f.location)
        job = await s.scalar(select(Job).where(Job.dedupe_key == key).limit(1))
        if job is None:
            job = Job(
                dedupe_key=key,
                title=f.title[:300],
                company=f.company[:300],
                company_norm=norm_company(f.company)[:300],
                skills=[],
            )
            s.add(job)
    # Fill in what this sighting adds; never erase what an earlier one found.
    job.location = job.location or f.location
    job.work_mode = job.work_mode or f.work_mode
    job.description = job.description or f.description
    job.skills = list(dict.fromkeys([*(job.skills or []), *f.skills]))
    job.experience_min = job.experience_min if job.experience_min is not None else f.exp_min
    job.experience_max = job.experience_max if job.experience_max is not None else f.exp_max
    job.salary_min = job.salary_min or f.salary_min
    job.salary_max = job.salary_max or f.salary_max
    job.salary_currency = job.salary_currency or f.salary_currency
    job.employment_type = job.employment_type or f.employment_type
    job.posted_at = job.posted_at or f.posted_at
    await s.flush()

    if posting is None:
        posting = JobPosting(
            job_id=job.id, platform=platform, external_id=f.external_id, source_url=f.url, raw={}
        )
        s.add(posting)
    posting.apply_url = f.apply_url or posting.apply_url
    posting.posted_text = (f.posted_text or "")[:100] or posting.posted_text
    posting.posted_age_min_h = f.age_min_h
    posting.posted_age_max_h = f.age_max_h
    posting.scraped_at = datetime.now(UTC)
    posting.raw = f.raw
    if f.applicants:
        posting.applicants_lower, posting.applicants_upper = f.applicants.lower, f.applicants.upper
        posting.applicants_text = f.applicants.text
    await s.flush()
    return job, posting


async def _queries(sp: SearchProfile) -> list[SearchQuery]:
    titles = sp.titles[:MAX_TITLES] or [" ".join(sp.keywords)]
    locations: list[str | None] = list(sp.locations[:MAX_LOCATIONS]) or [None]
    remote_only = sp.work_modes == [WorkMode.remote.value]
    return [
        SearchQuery(
            keywords=t,
            location=loc,
            max_age_hours=sp.max_post_age_hours,
            limit=RESULTS_PER_QUERY,
            remote_only=remote_only,
        )
        for t in titles
        for loc in locations
    ]


def _blocked(company: str, excluded: list[str]) -> bool:
    n = norm_company(company)
    return any(x in n for x in excluded)


async def _companies_to_probe(s: AsyncSession, user_id: uuid.UUID, blacklist: list[str]) -> list[str]:
    """Career sites: companies to look up boards for. First ones seen hiring for this user's
    searches on other platforms, then any seen in the last week; never ones on the never-apply list,
    ones looked up lately, or ones whose board is already how the job was found."""
    excluded = [n for c in blacklist if (n := norm_company(c))]
    now = datetime.now(UTC)
    probed = select(CareerProbe.company_norm).where(CareerProbe.probed_at > now - CAREER_PROBE_FRESH)
    on_board = (
        select(JobPosting.id)
        .where(JobPosting.job_id == Job.id, JobPosting.platform == Platform.career_sites)
        .exists()
    )
    fresh = [Job.company_norm.not_in(probed), ~on_board]
    mine = (
        select(Job.company, Job.company_norm)
        .join(Application, Application.job_id == Job.id)
        .where(Application.user_id == user_id, *fresh)
        .group_by(Job.company, Job.company_norm)
        .order_by(func.max(Application.created_at).desc())
        .limit(CAREER_PROBES_PER_RUN * 3)
    )
    recent = (
        select(Job.company, Job.company_norm)
        .where(Job.first_seen_at > now - timedelta(days=7), *fresh)
        .order_by(Job.first_seen_at.desc())
        .limit(CAREER_PROBES_PER_RUN * 3)
    )
    out: dict[str, str] = {}
    for stmt in (mine, recent):
        for company, norm in (await s.execute(stmt)).tuples():
            if norm and norm not in out and not _blocked(company, excluded):
                out[norm] = company
    return list(out.values())[:CAREER_PROBES_PER_RUN]


async def _remember_boards(s: AsyncSession, boards: list[Board]) -> None:
    """Career sites: keep boards for later runs (shared by every user)."""
    for b in {(b.ats, b.board): b for b in boards}.values():
        await s.execute(
            insert(CareerBoard)
            .values(ats=b.ats, board=b.board, company=b.company[:300])
            .on_conflict_do_update(
                index_elements=["ats", "board"], set_={"company": b.company[:300], "last_seen_at": func.now()}
            )
        )


async def _record_probes(s: AsyncSession, found: dict[str, list[Board]]) -> None:
    for company, boards in found.items():
        values = {"company": company[:300], "boards_found": len(boards)}
        await s.execute(
            insert(CareerProbe)
            .values(company_norm=norm_company(company)[:300], **values)
            .on_conflict_do_update(index_elements=["company_norm"], set_={**values, "probed_at": func.now()})
        )
    await _remember_boards(s, [b for bs in found.values() for b in bs])


async def _with_boards(
    s: AsyncSession, queries: list[SearchQuery], blacklist: list[str], new: list[Board], user_id: uuid.UUID
) -> list[SearchQuery]:
    """Career sites: add the boards just found plus a random few known ones, leaving out companies on
    the never-apply list (the source also skips those among the boards its web search finds)."""
    excluded = [n for c in blacklist if (n := norm_company(c))]
    boards = {(b.ats, b.board): b for b in new if not _blocked(b.company, excluded)}
    rows = await s.scalars(
        select(CareerBoard)
        .where(CareerBoard.last_seen_at > datetime.now(UTC) - CAREER_BOARDS_FRESH)
        .order_by(func.random())
        .limit(CAREER_BOARDS_PER_RUN * 3)
    )
    for r in rows:
        if len(boards) >= max(CAREER_BOARDS_PER_RUN, len(new)):
            break
        if not _blocked(r.company, excluded):
            boards.setdefault((r.ats, r.board), Board(r.ats, r.board, r.company))
    return [
        replace(q, boards=tuple(boards.values()), exclude_companies=tuple(blacklist), user_id=user_id)
        for q in queries
    ]


async def run_discover(sessions: Sessions, task: Task) -> dict[str, Any]:
    payload = task.payload
    user_id = task.user_id
    assert user_id is not None
    platform = payload["platform"]
    manual = bool(payload.get("manual"))
    async with sessions() as s:
        sp = await s.get(SearchProfile, uuid.UUID(payload["search_profile_id"]))
        if sp is None or not sp.is_active or sp.user_id != user_id:
            return {"skipped": "search profile deleted or paused"}
        rules = ProfileRules.of(sp)
        queries = await _queries(sp)
        blacklist = list(sp.company_blacklist)
        career = platform == Platform.career_sites.value
        to_probe = await _companies_to_probe(s, user_id, blacklist) if career else []
        sp_id, sp_name, sp_mode = sp.id, sp.name, sp.mode

    source = get_source(platform)
    label = _label(platform)
    tally: Counter[str] = Counter()
    filtered: Counter[str] = Counter()
    errors: list[str] = []

    new_boards: list[Board] = []
    if career:
        find_boards = getattr(source, "find_boards", None)
        if to_probe and find_boards is not None:
            async with sessions() as s:
                await queue.check_cancelled(s, task.id)
                await set_action(s, user_id, f"Looking up the career sites of {len(to_probe)} companies")
            found_boards: dict[str, list[Board]] = await find_boards(to_probe)
            new_boards = [b for bs in found_boards.values() for b in bs]
            async with sessions() as s:
                await _record_probes(s, found_boards)
                await s.commit()
        async with sessions() as s:
            queries = await _with_boards(s, queries, blacklist, new_boards, user_id)

    for i, q in enumerate(queries):
        if i:
            await asyncio.sleep(random.uniform(*QUERY_DELAY))  # noqa: S311 - pacing, not crypto
        where = f" in {q.location}" if q.location else ""
        async with sessions() as s:
            await queue.check_cancelled(s, task.id)
            await set_action(s, user_id, f'Searching {label} for "{q.keywords}"{where}')
        try:
            found = await source.search(q)
        except SourceError as e:
            errors.append(str(e))
            continue
        tally["found"] += len(found)
        async with sessions() as s:
            await queue.check_cancelled(s, task.id)
            await _remember_boards(s, [Board(**b) for f in found if (b := f.raw.get("board"))])
            for f in found:
                job, posting = await _upsert(s, f)
                exists = await s.scalar(
                    select(Application.id).where(Application.user_id == user_id, Application.job_id == job.id)
                )
                if exists:
                    tally["seen"] += 1
                    continue
                reason = cheap_filter(
                    rules,
                    company=job.company,
                    location=job.location,
                    work_mode=job.work_mode,
                    exp_min=job.experience_min,
                    exp_max=job.experience_max,
                    age_min_h=posting.posted_age_min_h,
                )
                app = Application(
                    user_id=user_id,
                    job_id=job.id,
                    search_profile_id=sp_id,
                    posting_id=posting.id,
                    mode=sp_mode,
                    status=ApplicationStatus.filtered_out if reason else ApplicationStatus.discovered,
                    filter_reason=reason[:255] if reason else None,
                )
                s.add(app)
                await s.flush()
                tally["new"] += 1
                if reason:
                    filtered[_filter_kind(reason)] += 1
                else:
                    tally["to_check"] += 1
                    await queue.enqueue(
                        s,
                        kind="evaluate",
                        user_id=user_id,
                        dedupe_key=f"evaluate:{app.id}",
                        priority=80,
                        payload={"application_id": str(app.id)},
                        manual=manual,
                    )
            await s.commit()

    async with sessions() as s:
        await set_action(s, user_id, None)
        if errors and not tally["found"]:
            await emit_event(
                s,
                user_id=user_id,
                type="discovery.failed",
                level="warning",
                actor=Actor.agent,
                message=f"{label} search for '{sp_name}' failed: {errors[0]}",
                data={"platform": platform, "search_profile_id": str(sp_id)},
            )
            await s.commit()
            raise SourceError(errors[0])
        msg = f"{label} search for '{sp_name}': {tally['found']} jobs found, {tally['new']} new"
        if filtered:
            msg += (
                f", {sum(filtered.values())} filtered out ("
                + ", ".join(f"{n} {k}" for k, n in filtered.most_common())
                + ")"
            )
        if tally["to_check"]:
            msg += f", {tally['to_check']} to check"
        if companies := len({b.company for b in new_boards}):
            msg += f"; found the job boards of {companies} more compan{'y' if companies == 1 else 'ies'}"
        if errors:
            msg += f". {len(errors)} of {len(queries)} searches failed: {errors[0]}"
        await emit_event(
            s,
            user_id=user_id,
            type="discovery.finished",
            actor=Actor.agent,
            level="warning" if errors else "info",
            message=msg,
            data={"platform": platform, "search_profile_id": str(sp_id), **tally, "filtered": dict(filtered)},
        )
        await s.commit()
    return {**tally, "filtered": dict(filtered), "errors": len(errors)}


# ---------- evaluate ----------


def skill_names(master: MasterProfileData | None, sp: SearchProfile) -> list[str]:
    """Every skill the user claims: master profile (including each role's and project's), plus the
    search profile's must-have and nice skills. "AWS (Lambda, S3)" counts as AWS, Lambda and S3."""
    names: list[str] = [*sp.must_have_skills, *sp.nice_skills]
    if master:
        names += [s.name for s in master.skills]
        for exp in master.experience:
            names += exp.skills
        for proj in master.projects:
            names += proj.skills
    out: list[str] = []
    for n in names:
        base, _, inner = n.partition("(")
        out += [base.strip(), *(x.strip(" )") for x in inner.split(",") if x.strip(" )"))]
    return [x for x in out if x]


_IMPLIES = [  # (pattern on one of your skills, skill it also proves)
    (r"\brest(ful)?\b", "rest"),
    (r"^(postgresql|mysql|sql server|oracle|sqlite|mariadb)$|\bsql\b", "sql"),
    (r"\bexpress\b", "node.js"),
    (r"\b(next\.js|react native)\b", "react"),
]


def user_skills(master: MasterProfileData | None, sp: SearchProfile) -> set[str]:
    """Normalized skills the user has: listed ones, ones named in their summary and bullets (a
    resume that says "built REST APIs in Go" shows both), and a few that others imply
    (PostgreSQL -> SQL)."""
    names = skill_names(master, sp)
    have = set(normalize_skills(names))
    if master:
        text = "\n".join(
            [
                master.summary or "",
                *(b.text for e in master.experience for b in e.bullets),
                *(b.text for p in master.projects for b in p.bullets),
            ]
        )
        found = analyse(text, known=names)
        have |= set(found.required) | set(found.nice)
    for pattern, implied in _IMPLIES:
        if any(re.search(pattern, s) for s in have):
            have.add(implied)
    return have


async def _polite(platform: str) -> None:
    wait = _last_detail.get(platform, 0) + DETAIL_GAP_S - time.monotonic()
    if wait > 0:
        await asyncio.sleep(wait)
    _last_detail[platform] = time.monotonic()


async def run_evaluate(sessions: Sessions, task: Task) -> dict[str, Any]:
    user_id = task.user_id
    assert user_id is not None
    app_id = uuid.UUID(task.payload["application_id"])
    async with sessions() as s:
        app = await s.get(Application, app_id)
        if app is None or app.user_id != user_id or app.status != ApplicationStatus.discovered:
            return {"skipped": "already evaluated"}
        job = await s.get(Job, app.job_id)
        posting = await s.get(JobPosting, app.posting_id) if app.posting_id else None
        sp = await s.get(SearchProfile, app.search_profile_id) if app.search_profile_id else None
        assert job is not None
        if sp is None or posting is None:
            app.status, app.filter_reason = ApplicationStatus.filtered_out, "Its search profile was deleted"
            await s.commit()
            return {"status": "filtered_out"}
        platform = posting.platform.value
        stale = (
            posting.applicants_checked_at is None
            or posting.applicants_checked_at < datetime.now(UTC) - DETAILS_FRESH
        )
        need_details = stale or not job.description
        ext_id, url, title, company = posting.external_id, posting.source_url, job.title, job.company
        job_id, posting_id = job.id, posting.id

    still_open = True
    if need_details:
        async with sessions() as s:
            await queue.check_cancelled(s, task.id)
            await set_action(s, user_id, f'Checking "{title}" at {company} on {_label(platform)}')
        await _polite(platform)
        details = await get_source(platform).details(ext_id, url)
        still_open = details.still_open
        async with sessions() as s:
            job = await s.get(Job, job_id)
            posting = await s.get(JobPosting, posting_id)
            assert job is not None and posting is not None
            job.description = details.description or job.description
            job.employment_type = job.employment_type or details.employment_type
            if details.applicants:
                posting.applicants_lower = details.applicants.lower
                posting.applicants_upper = details.applicants.upper
                posting.applicants_text = details.applicants.text
            posting.applicants_checked_at = datetime.now(UTC)
            s.add(
                PostingSnapshot(
                    posting_id=posting.id,
                    applicants_lower=posting.applicants_lower,
                    applicants_upper=posting.applicants_upper,
                    still_open=details.still_open,
                )
            )
            await s.commit()

    async with sessions() as s:
        await queue.check_cancelled(s, task.id)
        app = await s.get(Application, app_id)
        job = await s.get(Job, app.job_id) if app else None
        posting = await s.get(JobPosting, app.posting_id) if app and app.posting_id else None
        sp = await s.get(SearchProfile, app.search_profile_id) if app and app.search_profile_id else None
        if app is None or job is None or posting is None or sp is None:
            return {"skipped": "removed meanwhile"}
        rules = ProfileRules.of(sp)
        row = await current_profile(s, user_id)
        master = MasterProfileData.model_validate(row.parsed) if row else None
        names = skill_names(master, sp)
        jd = analyse(job.description, title=job.title, tags=job.skills, known=names)
        await s.execute(
            insert(JDExtraction)
            .values(
                job_id=job.id,
                required_skills=jd.required,
                nice_skills=jd.nice,
                min_years=jd.min_years,
                responsibilities=[],
                seniority=jd.seniority,
                data={"max_years": jd.max_years},
                model="offline-v1",
            )
            .on_conflict_do_update(
                index_elements=["job_id"],
                set_={
                    "required_skills": jd.required,
                    "nice_skills": jd.nice,
                    "min_years": jd.min_years,
                    "seniority": jd.seniority,
                    "data": {"max_years": jd.max_years},
                },
            )
        )

        reason = None if still_open else "No longer accepting applications"
        reason = reason or applicants_filter(
            rules, posting.applicants_lower, posting.applicants_upper, posting.applicants_text
        )
        if reason:
            app.status, app.filter_reason = ApplicationStatus.filtered_out, reason[:255]
            app.last_status_at = datetime.now(UTC)
            await set_action(s, user_id, None)
            await s.commit()
            return {"status": "filtered_out", "reason": reason}

        total, breakdown, explanation = score(
            rules,
            ScoreInput(
                title=job.title,
                location=job.location,
                work_mode=job.work_mode,
                exp_min=job.experience_min,
                exp_max=job.experience_max,
                salary_min=job.salary_min,
                salary_max=job.salary_max,
                salary_currency=job.salary_currency,
                jd=jd,
                user_skills=user_skills(master, sp),
                user_years=master.total_years_experience if master else None,
                description=job.description,
            ),
        )
        confirmed = posting.applicants_upper is not None and posting.applicants_upper <= rules.max_applicants
        app.score = total
        app.score_breakdown = {
            **breakdown,
            "_meta": {"applicants_confirmed": confirmed, "threshold": sp.score_threshold},
        }
        app.explanation = explanation
        app.status = ApplicationStatus.matched if total >= sp.score_threshold else ApplicationStatus.skipped
        app.last_status_at = datetime.now(UTC)
        if app.status == ApplicationStatus.matched:
            await emit_event(
                s,
                user_id=user_id,
                type="job.matched",
                application_id=app.id,
                actor=Actor.agent,
                message=f"Matched {total}/100: {job.title} at {job.company} ({_label(platform)})",
                data={"score": total, "platform": platform},
            )
            if not await tailoring_on(s, user_id):
                await use_role_resume(s, app, job, jd)
            elif master is not None:
                await enqueue_tailor(s, user_id, app.id, manual=bool(task.payload.get("manual")))
        await set_action(s, user_id, None)
        await s.commit()
        return {"status": app.status.value, "score": total}
