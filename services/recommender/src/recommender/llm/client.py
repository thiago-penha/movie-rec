"""The only code that calls Claude, and the record of what each call cost (spec §10.2).

The rest of the recommender sees the `LLM` protocol, not the SDK: tests pass a fake
that returns canned answers, so CI never makes a real (paid) call.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from typing import Protocol
from uuid import UUID

import anthropic
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from common.config import get_settings
from common.models import LlmUsage

logger = logging.getLogger(__name__)

# A reason is two sentences, but Claude Haiku 5.5 thinks before answering (adaptive
# thinking, on by default) and thinking counts towards max_tokens: leave room for it,
# or the answer gets cut off. Low effort keeps the thinking short.
MAX_TOKENS = 1024
EFFORT = "low"
# Explanations are on demand ("Why?"): fail after ~20 s rather than leave a spinner
# for minutes. One retry (spec) for a 429/5xx or a dropped connection.
TIMEOUT_SECONDS = 20.0
MAX_RETRIES = 1


@dataclass
class Completion[T: BaseModel]:
    # None when the model answered but not usefully: refused, or cut off at max_tokens.
    # The call still cost tokens, so the caller records the usage either way.
    output: T | None
    input_tokens: int
    output_tokens: int
    model: str


class LlmUnavailableError(Exception):
    """The API could not be reached or returned an error (after the retry). Nothing billed."""


class LLM(Protocol):
    def complete[T: BaseModel](self, system: str, prompt: str, output: type[T]) -> Completion[T]:
        """Ask for a JSON answer that validates against `output`."""
        ...


class ClaudeLLM:
    def __init__(self, api_key: str, model: str) -> None:
        self.model = model
        self._client = anthropic.Anthropic(
            api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=MAX_RETRIES
        )

    def complete[T: BaseModel](self, system: str, prompt: str, output: type[T]) -> Completion[T]:
        try:
            # parse() sends the Pydantic model as a JSON schema (structured outputs): the
            # answer is guaranteed to be valid JSON of that shape, no prompt tricks needed.
            response = self._client.messages.parse(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=output,
                output_config={"effort": EFFORT},
            )
        except anthropic.APIError as error:
            logger.warning("Claude call failed: %r", error)
            raise LlmUnavailableError(str(error)) from error
        parsed = response.parsed_output if response.stop_reason == "end_turn" else None
        if parsed is None:
            logger.warning("Claude gave no usable answer: stop_reason=%s", response.stop_reason)
        return Completion(
            parsed, response.usage.input_tokens, response.usage.output_tokens, self.model
        )


@cache
def get_llm() -> LLM:
    """FastAPI dependency: one client per process (it keeps a connection pool)."""
    settings = get_settings()
    if settings.anthropic_api_key is None:
        raise LlmUnavailableError("ANTHROPIC_API_KEY is not set")
    return ClaudeLLM(settings.anthropic_api_key.get_secret_value(), settings.llm_model)


def cost_usd(input_tokens: int, output_tokens: int) -> Decimal:
    settings = get_settings()
    per_token = Decimal(1_000_000)
    return (
        input_tokens * settings.llm_price_input_per_mtok
        + output_tokens * settings.llm_price_output_per_mtok
    ) / per_token


def record_usage(
    session: Session, user_id: UUID | None, endpoint: str, completion: Completion
) -> None:
    """One llm_usage row per call: the source for quotas and the daily budget."""
    session.add(
        LlmUsage(
            user_id=user_id,
            endpoint=endpoint,
            model=completion.model,
            input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
            est_cost_usd=cost_usd(completion.input_tokens, completion.output_tokens),
        )
    )
    session.commit()


def _today_start() -> datetime:
    # Days are UTC days: quotas reset at 00:00 UTC (21:00 in Brazil).
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def calls_today(session: Session, user_id: UUID) -> int:
    return session.scalar(
        select(func.count())
        .select_from(LlmUsage)
        .where(LlmUsage.user_id == user_id, LlmUsage.created_at >= _today_start())
    )


def spent_today(session: Session) -> Decimal:
    return session.scalar(
        select(func.coalesce(func.sum(LlmUsage.est_cost_usd), 0)).where(
            LlmUsage.created_at >= _today_start()
        )
    )
