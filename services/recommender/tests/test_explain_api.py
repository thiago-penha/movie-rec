"""POST /rec/explain with a fake LLM: retrieval, validator, cache and cost controls.

No test reaches Claude: get_llm is replaced in every test (see the autouse fixture).
"""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import func, select

from common.config import get_settings
from common.models import ExplanationCache, LlmUsage, MovieEmbedding, MovieReview, ReviewChunk
from recommender import explain
from recommender.llm.client import Completion, LlmUnavailableError
from recommender.main import app, limiter

client = TestClient(app)


class FakeLLM:
    """Answers with a fixed reason about `answer_id` (the candidate, unless a test lies)."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.answer_id: int | None = None

    def complete[T: BaseModel](self, system: str, prompt: str, output: type[T]) -> Completion[T]:
        self.prompts.append(prompt)
        movie_id = self.answer_id or int(prompt.split('movie_id="')[1].split('"')[0])
        answer = output.model_validate({"movie_id": movie_id, "reason": "Both are lonely robots."})
        return Completion(answer, 1200, 80, "fake")


@pytest.fixture(autouse=True)
def llm(monkeypatch) -> FakeLLM:
    fake = FakeLLM()
    monkeypatch.setattr(explain, "get_llm", lambda: fake)
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_enabled", True)
    monkeypatch.setattr(settings, "llm_daily_requests_per_user", 20)
    monkeypatch.setattr(settings, "llm_global_daily_budget_usd", Decimal("1.00"))
    limiter.reset()
    return fake


def post(token: str, movie_id: int, seed_ids: list[int] | None = None):
    return client.post(
        "/rec/explain",
        json={"movie_id": movie_id, "seed_ids": seed_ids or []},
        headers={"Authorization": f"Bearer {token}"},
    )


def usage_rows(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(LlmUsage))


def add_review(db_session, movie_id: int, chunks: list[str]) -> None:
    review = MovieReview(movie_id=movie_id, source_id=f"r{movie_id}", author="a", content="")
    db_session.add(review)
    db_session.flush()
    # Any vector works: the test only checks that the chunks reach the prompt.
    vector = db_session.scalar(
        select(MovieEmbedding.embedding).where(MovieEmbedding.movie_id == movie_id)
    )
    for i, text in enumerate(chunks):
        db_session.add(
            ReviewChunk(
                review_id=review.id,
                movie_id=movie_id,
                chunk_index=i,
                content=text,
                token_count=5,
                embedding=vector,
            )
        )
    db_session.commit()


def test_explains_with_movie_data_reviews_and_seeds(ids, ana, llm, db_session) -> None:
    token, _ = ana
    add_review(db_session, ids["WALL·E"], ["The silent first act is a marvel.", "Sweet.", "x"])

    response = post(token, ids["WALL·E"], [ids["Toy Story"]])

    assert response.status_code == 200, response.text
    assert response.json() == {
        "movie_id": ids["WALL·E"],
        "reason": "Both are lonely robots.",
        "cached": False,
    }
    prompt = llm.prompts[0]
    assert "<liked>" in prompt and "Title: Toy Story" in prompt
    assert f'<candidate movie_id="{ids["WALL·E"]}">' in prompt
    assert prompt.count("<review>") == 2  # the 2 closest chunks only
    assert usage_rows(db_session) == 1


def test_the_same_request_again_hits_the_cache(ids, ana, llm, db_session) -> None:
    token, _ = ana
    first = post(token, ids["WALL·E"], [ids["Toy Story"]])
    second = post(token, ids["WALL·E"], [ids["Toy Story"]])

    assert second.json() == first.json() | {"cached": True}
    assert len(llm.prompts) == 1
    assert usage_rows(db_session) == 1  # no new llm_usage row


def test_an_answer_about_another_movie_is_rejected(ids, ana, llm, db_session) -> None:
    token, _ = ana
    llm.answer_id = ids["The Godfather"]  # not the candidate, not retrieved

    response = post(token, ids["WALL·E"], [ids["Toy Story"]])

    assert (response.status_code, response.json()["code"]) == (502, "llm_bad_answer")
    assert db_session.scalar(select(func.count()).select_from(ExplanationCache)) == 0
    assert usage_rows(db_session) == 1  # the call still cost tokens


def test_for_you_explains_from_the_closest_favourites(ids, ana, llm, add_history) -> None:
    token, user = ana
    add_history(user, ids["Toy Story"], rating=5)
    add_history(user, ids["The Godfather"], rating=5)
    add_history(user, ids["Alien"], rating=2)  # disliked: never a "liked" film

    response = post(token, ids["Toy Story 2"])

    assert response.status_code == 200, response.text
    liked = llm.prompts[0].split("</liked>")[0]
    assert liked.index("Title: Toy Story") < liked.index("Title: The Godfather")
    assert "Alien" not in liked


def test_for_you_without_favourites_is_a_400(ids, ana) -> None:
    token, _ = ana
    response = post(token, ids["WALL·E"])
    assert (response.status_code, response.json()["code"]) == (400, "no_history")


def test_daily_quota_returns_429(ids, ana, monkeypatch) -> None:
    token, _ = ana
    monkeypatch.setattr(get_settings(), "llm_daily_requests_per_user", 1)
    assert post(token, ids["WALL·E"], [ids["Toy Story"]]).status_code == 200
    assert post(token, ids["WALL·E"], [ids["Toy Story"]]).status_code == 200  # cached: free

    response = post(token, ids["Antz"], [ids["Toy Story"]])
    assert (response.status_code, response.json()["code"]) == (429, "llm_quota_exceeded")


def test_global_budget_returns_503(ids, ana, monkeypatch) -> None:
    token, _ = ana
    monkeypatch.setattr(get_settings(), "llm_global_daily_budget_usd", Decimal("0"))
    response = post(token, ids["WALL·E"], [ids["Toy Story"]])
    assert (response.status_code, response.json()["code"]) == (503, "llm_budget_exhausted")


def test_kill_switch_returns_503_before_anything(ids, ana, llm, monkeypatch) -> None:
    token, _ = ana
    monkeypatch.setattr(get_settings(), "llm_enabled", False)
    response = post(token, ids["WALL·E"], [ids["Toy Story"]])
    assert (response.status_code, response.json()["code"]) == (503, "llm_disabled")
    assert llm.prompts == []


def test_api_failure_returns_503(ids, ana, monkeypatch) -> None:
    token, _ = ana

    def broken():
        raise LlmUnavailableError("ANTHROPIC_API_KEY is not set")

    monkeypatch.setattr(explain, "get_llm", broken)
    response = post(token, ids["WALL·E"], [ids["Toy Story"]])
    assert (response.status_code, response.json()["code"]) == (503, "llm_unavailable")


def test_unknown_movie_is_404_and_anonymous_is_401(ids, ana) -> None:
    token, _ = ana
    assert post(token, 999_999, [ids["Toy Story"]]).json()["code"] == "movie_not_found"
    response = client.post("/rec/explain", json={"movie_id": ids["WALL·E"]})
    assert response.status_code == 401


def test_rate_limit_is_5_per_minute(ids, ana) -> None:
    token, _ = ana
    codes = [post(token, ids["WALL·E"], [ids["Toy Story"]]).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
