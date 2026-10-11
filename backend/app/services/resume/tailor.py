"""Making a tailored resume: plan, check, judge, assemble.

1. Plan. With AI, the model sees the master profile (stable per user, so it's cached across jobs)
   and the job, and returns a `TailorPlan`. Contact details are never sent. Without AI, or when the
   monthly budget is used up or the model declines, `offline_plan` picks and orders the user's own
   bullets instead.
2. Check every reworded bullet deterministically (`claims.py`), then have the LLM judge the ones
   that passed in one batched call.
3. Anything that failed is reverted to the user's own bullets, and the result is re-checked.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from importlib import resources
from typing import Any

from app.llm import BudgetExceeded, LLMRefusal, LLMRequest, LLMService, TextPart
from app.models.enums import ValidationStatus
from app.services.profile.schema import MasterProfileData
from app.services.resume.assemble import Claim, apply_verdicts, draft, finalize
from app.services.resume.claims import ClaimChecker, build_vocab
from app.services.resume.model import JudgeResult, TailoredResume, TailorPlan, Verdict
from app.services.resume.offline import JobInfo, items, offline_plan

log = logging.getLogger(__name__)

MAX_DESCRIPTION_CHARS = 12_000
JUDGE_BATCH = 30


@dataclass
class Outcome:
    content: TailoredResume
    plan: dict[str, Any]  # stored in resume_versions.plan, with how it was made
    report: dict[str, Any]  # stored in resume_versions.validation_report
    status: ValidationStatus


def _prompt(name: str) -> str:
    return resources.files("app.llm").joinpath(f"prompts/{name}.md").read_text(encoding="utf-8")


def profile_context(master: MasterProfileData) -> str:
    data = master.model_dump(mode="json", exclude={"contact"}, exclude_none=True)
    return (
        "<master_profile>\n"
        + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        + "\n</master_profile>"
    )


def job_prompt(job: JobInfo) -> str:
    lines = [f"Title: {job.title}", f"Company: {job.company}"]
    if job.required:
        lines.append(f"Skills it asks for: {', '.join(job.required)}")
    if job.nice:
        lines.append(f"Nice to have: {', '.join(job.nice)}")
    desc = (job.description or "").strip()[:MAX_DESCRIPTION_CHARS]
    lines.append(f"Description:\n{desc}" if desc else "Description: not available")
    return "<job>\n" + "\n".join(lines) + "\n</job>\n\nPlan the tailored resume for this job."


async def ai_plan(
    llm: LLMService,
    master: MasterProfileData,
    job: JobInfo,
    *,
    user_id: uuid.UUID,
    application_id: uuid.UUID | None,
) -> tuple[TailorPlan, str]:
    req = LLMRequest(
        purpose="tailor",
        system=_prompt("tailor_resume"),
        context=profile_context(master),
        content=[TextPart(job_prompt(job))],
        schema=TailorPlan,
        max_tokens=16000,
    )
    result = await llm.structured(req, user_id=user_id, application_id=application_id)
    return result.data, result.model


async def judge(
    llm: LLMService, claims: list[Claim], *, user_id: uuid.UUID, application_id: uuid.UUID | None
) -> dict[str, Verdict]:
    """One verdict per claim key. A claim with conflicting verdicts counts as unsupported."""
    keys = {c.key for c in claims}
    verdicts: dict[str, Verdict] = {}
    for i in range(0, len(claims), JUDGE_BATCH):
        batch = [
            {"claim_id": c.key, "claim": c.text, "sources": c.sources} for c in claims[i : i + JUDGE_BATCH]
        ]
        req = LLMRequest(
            purpose="judge",
            system=_prompt("judge_claims"),
            content=[
                TextPart("<claims>\n" + json.dumps(batch, ensure_ascii=False, indent=1) + "\n</claims>")
            ],
            schema=JudgeResult,
            max_tokens=8000,
        )
        result = await llm.structured(req, user_id=user_id, application_id=application_id)
        for v in result.data.verdicts:
            if v.claim_id in keys and (v.claim_id not in verdicts or not v.supported):
                verdicts[v.claim_id] = v
    return verdicts


def vocab_for(master: MasterProfileData) -> ClaimChecker:
    names = [s.name for s in master.skills]
    names += [s for item in items(master) for s in item.skills]
    return ClaimChecker(build_vocab(names))


async def tailor(
    master: MasterProfileData,
    job: JobInfo,
    *,
    llm: LLMService | None,
    user_id: uuid.UUID,
    application_id: uuid.UUID | None = None,
    final_attempt: bool = True,
) -> Outcome:
    """Make and check a tailored resume. `llm=None` tailors offline. An unexpected AI failure is
    raised so the task retries, except on the final attempt, which falls back to offline."""
    checker = vocab_for(master)
    fallback = offline_plan(master, job, checker.vocab)
    plan, meta = fallback, {"method": "offline", "model": None}
    notes: list[str] = []
    if llm is not None:
        try:
            plan, model = await ai_plan(llm, master, job, user_id=user_id, application_id=application_id)
            meta = {"method": "ai", "model": model}
        except BudgetExceeded:
            notes.append(
                "This month's AI budget is used up, so this version reorders your bullets without rewording"
            )
        except LLMRefusal:
            notes.append(
                "The AI model declined this job, so this version reorders your bullets without rewording"
            )
        except Exception:
            if not final_attempt:
                raise
            log.exception("tailoring with AI failed; using the offline plan")
            notes.append("AI tailoring failed, so this version reorders your bullets without rewording")

    d = draft(master, plan, checker, fallback)
    to_judge = [c for c in d.claims() if c.needs_judge]
    judged = "not_needed"
    if to_judge and llm is not None:
        try:
            apply_verdicts(d, await judge(llm, to_judge, user_id=user_id, application_id=application_id))
            judged = "ran"
        except Exception as e:  # an unchecked rewording is never used
            log.warning("claim check failed: %s", type(e).__name__)
            reason = "the AI budget is used up" if isinstance(e, BudgetExceeded) else "the AI check failed"
            apply_verdicts(d, None, f"Couldn't be double-checked ({reason}), so your own wording is used")
            judged = "unavailable"
    elif to_judge:
        apply_verdicts(d, None, "Couldn't be double-checked, so your own wording is used")
        judged = "unavailable"

    content, report = finalize(d)
    report["method"] = meta["method"]
    report["judge"] = judged
    report["notes"] = notes + report["notes"]
    return Outcome(
        content=content,
        plan={**plan.model_dump(mode="json"), **meta},
        report=report,
        status=ValidationStatus(report["status"]),
    )
