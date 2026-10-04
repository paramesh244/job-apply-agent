"""LLMService: model routing per purpose, monthly budget enforcement and usage/cost tracking.

Every call (success or failure) writes an `llm_calls` row in its own transaction, so cost is
recorded even when the caller's transaction rolls back.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.llm.pricing import cost_usd
from app.llm.provider import BudgetExceeded, LLMProvider, LLMRefusal, LLMRequest, LLMResult, T
from app.models import LLMCall, User

log = logging.getLogger(__name__)


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def month_spend(session: AsyncSession, user_id: uuid.UUID) -> float:
    total = await session.scalar(
        select(func.coalesce(func.sum(LLMCall.cost_usd), 0)).where(
            LLMCall.user_id == user_id, LLMCall.created_at >= month_start()
        )
    )
    return float(total or 0)


class LLMService:
    def __init__(self, provider: LLMProvider, sessions: async_sessionmaker[AsyncSession], settings: Settings):
        self.provider = provider
        self.sessions = sessions
        self.settings = settings

    async def structured(
        self,
        req: LLMRequest[T],
        *,
        user_id: uuid.UUID | None,
        application_id: uuid.UUID | None = None,
    ) -> LLMResult[T]:
        model = self.settings.model_for(req.purpose)
        effort = self.settings.effort_for(req.purpose)

        if user_id is not None:
            async with self.sessions() as s:
                budget = await s.scalar(select(User.monthly_llm_budget_usd).where(User.id == user_id))
                spent = await month_spend(s, user_id)
            if budget is not None and spent >= budget:
                raise BudgetExceeded(f"monthly LLM budget of ${budget:.2f} reached (spent ${spent:.2f})")

        started = time.perf_counter()
        try:
            result = await self.provider.structured(req, model=model, effort=effort)
        except LLMRefusal:
            await self._record(user_id, application_id, req.purpose, model, None, started, ok=False,
                               stop_reason="refusal")
            raise
        except Exception:
            await self._record(user_id, application_id, req.purpose, model, None, started, ok=False)
            raise
        await self._record(user_id, application_id, req.purpose, result.model, result, started, ok=True,
                           stop_reason=result.stop_reason)
        return result

    async def _record(
        self,
        user_id: uuid.UUID | None,
        application_id: uuid.UUID | None,
        purpose: str,
        model: str,
        result: LLMResult[T] | None,
        started: float,
        *,
        ok: bool,
        stop_reason: str | None = None,
    ) -> None:
        u = result.usage if result else None
        row = LLMCall(
            user_id=user_id,
            application_id=application_id,
            purpose=purpose,
            model=model,
            input_tokens=u.input_tokens if u else 0,
            output_tokens=u.output_tokens if u else 0,
            cache_read_tokens=u.cache_read_tokens if u else 0,
            cache_write_tokens=u.cache_write_tokens if u else 0,
            cost_usd=cost_usd(model, u, self.settings.llm_prices) if u else 0.0,
            latency_ms=int((time.perf_counter() - started) * 1000),
            stop_reason=stop_reason,
            request_id=result.request_id if result else None,
            ok=ok,
        )
        try:
            async with self.sessions() as s:
                s.add(row)
                await s.commit()
        except Exception:  # tracking must never break the caller
            log.exception("failed to record llm call", extra={"purpose": purpose})
