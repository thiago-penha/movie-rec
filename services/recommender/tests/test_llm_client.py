"""The Claude client and usage tracking, with the SDK call replaced: no network, no cost."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import BaseModel
from sqlalchemy import select, update

from common.models import LlmUsage
from recommender.llm.client import (
    ClaudeLLM,
    Completion,
    LlmUnavailableError,
    calls_today,
    cost_usd,
    record_usage,
    spent_today,
)


class Answer(BaseModel):
    text: str


def claude_returning(monkeypatch, response=None, error=None) -> tuple[ClaudeLLM, dict]:
    llm = ClaudeLLM("sk-ant-test", "claude-haiku-5-5")
    sent: dict = {}

    def parse(**kwargs):
        sent.update(kwargs)
        if error:
            raise error
        return response

    monkeypatch.setattr(llm._client.messages, "parse", parse)
    return llm, sent


def response(stop_reason: str, parsed: Answer | None) -> SimpleNamespace:
    usage = SimpleNamespace(input_tokens=1200, output_tokens=80)
    return SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed, usage=usage)


def test_returns_the_parsed_answer_and_the_token_counts(monkeypatch) -> None:
    llm, sent = claude_returning(monkeypatch, response("end_turn", Answer(text="hi")))

    completion = llm.complete("be brief", "say hi", Answer)

    assert completion == Completion(Answer(text="hi"), 1200, 80, "claude-haiku-5-5")
    assert sent["output_format"] is Answer and sent["system"] == "be brief"
    assert sent["output_config"] == {"effort": "low"}


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_an_unusable_answer_has_no_output_but_keeps_the_usage(monkeypatch, stop_reason) -> None:
    llm, _ = claude_returning(monkeypatch, response(stop_reason, None))
    completion = llm.complete("s", "p", Answer)
    assert (completion.output, completion.input_tokens) == (None, 1200)


def test_api_errors_become_llm_unavailable(monkeypatch) -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    llm, _ = claude_returning(monkeypatch, error=anthropic.APIConnectionError(request=request))
    with pytest.raises(LlmUnavailableError):
        llm.complete("s", "p", Answer)


def test_cost_uses_the_configured_prices() -> None:
    # Defaults: US$0.10 in / US$0.50 out per million tokens (Claude Haiku 5.5).
    assert cost_usd(1_000_000, 0) == Decimal("0.10")
    assert cost_usd(1200, 80) == Decimal("0.00016")


def test_usage_counts_today_only(db_session, ana) -> None:
    _, user = ana
    completion = Completion(None, 1200, 80, "claude-haiku-5-5")
    record_usage(db_session, user.id, "explain", completion)
    record_usage(db_session, user.id, "explain", completion)
    record_usage(db_session, None, "explain", completion)
    # One of the user's calls was yesterday: it counts neither for the quota nor the budget.
    yesterday = datetime.now(UTC) - timedelta(days=1)
    first = db_session.scalars(select(LlmUsage.id).order_by(LlmUsage.id)).first()
    db_session.execute(update(LlmUsage).where(LlmUsage.id == first).values(created_at=yesterday))
    db_session.commit()

    assert calls_today(db_session, user.id) == 1
    assert spent_today(db_session) == Decimal("0.00032")
