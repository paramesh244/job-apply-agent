"""LLMService.web_search: budget enforcement and cost tracking (tokens plus the per-search fee)."""

import uuid

import httpx
import pytest
from sqlalchemy import select, update

from app.config import get_settings
from app.db import session_factory
from app.llm.fake import FakeProvider
from app.llm.pricing import cost_usd
from app.llm.provider import BudgetExceeded, Usage
from app.llm.service import LLMService
from app.llm.web_search import FakeWebSearch, WebHit, WebSearchUnavailable
from app.models import LLMCall, User

HIT = WebHit("https://jobs.lever.co/globex/abc", "Globex - Backend Developer")


def service(web: FakeWebSearch | None) -> LLMService:
    return LLMService(FakeProvider(), session_factory(), get_settings(), web_search=web)


async def test_records_cost_with_search_fee(user_client: httpx.AsyncClient) -> None:
    user_id = uuid.UUID(user_client.user["id"])  # type: ignore[attr-defined]
    web = FakeWebSearch({"Backend": [HIT]})
    result = await service(web).web_search(
        "Backend Engineer jobs", user_id=user_id, allowed_domains=["lever.co"], purpose="career_search"
    )
    assert result.hits == [HIT]
    assert web.calls == [("Backend Engineer jobs", ["lever.co"])]
    async with session_factory()() as s:
        row = await s.scalar(
            select(LLMCall).where(LLMCall.user_id == user_id, LLMCall.purpose == "career_search")
        )
    assert row is not None and row.ok
    tokens = cost_usd(get_settings().web_search_model, Usage(input_tokens=500, output_tokens=50))
    assert row.cost_usd == pytest.approx(tokens + 0.01)  # one search at $10 per 1,000


async def test_over_budget_or_unconfigured(user_client: httpx.AsyncClient) -> None:
    user_id = uuid.UUID(user_client.user["id"])  # type: ignore[attr-defined]
    with pytest.raises(WebSearchUnavailable):
        await service(None).web_search("x", user_id=user_id, allowed_domains=[])
    async with session_factory()() as s:
        await s.execute(update(User).where(User.id == user_id).values(monthly_llm_budget_usd=0))
        await s.commit()
    web = FakeWebSearch()
    with pytest.raises(BudgetExceeded):
        await service(web).web_search("x", user_id=user_id, allowed_domains=[])
    assert web.calls == []
