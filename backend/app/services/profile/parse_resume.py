from __future__ import annotations

import uuid
from importlib import resources

from app.llm import LLMRequest, LLMService
from app.services.profile.files import extract_text, to_parts
from app.services.profile.ids import from_parsed
from app.services.profile.offline_reader import read_resume
from app.services.profile.schema import MasterProfileData, ParsedResume


def _prompt(name: str) -> str:
    return resources.files("app.llm").joinpath(f"prompts/{name}.md").read_text(encoding="utf-8")


async def parse_resume(
    llm: LLMService, *, user_id: uuid.UUID, content_type: str, data: bytes
) -> MasterProfileData:
    req = LLMRequest(
        purpose="parse_resume",
        system=_prompt("parse_resume"),
        content=to_parts(content_type, data),
        schema=ParsedResume,
        max_tokens=16000,
    )
    result = await llm.structured(req, user_id=user_id)
    return from_parsed(result.data)


def read_resume_offline(*, content_type: str, data: bytes) -> MasterProfileData:
    """Rule-based reading: no AI call, so no cost and nothing leaves this machine."""
    text, links = extract_text(content_type, data)
    return from_parsed(read_resume(text, links))
