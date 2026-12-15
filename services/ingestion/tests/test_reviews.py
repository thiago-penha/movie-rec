"""Review cleaning, chunking, fetching and embedding (TMDB mocked, fake model)."""

from types import SimpleNamespace

import numpy as np
import pytest
import respx
from sqlalchemy import func, select

from common.models import EMBEDDING_DIM, Movie, MovieReview, ReviewChunk
from ingestion import reviews
from ingestion.reviews import MAX_TOKENS, MIN_TOKENS, OVERLAP_TOKENS, chunk, clean, latest
from ingestion.tmdb_client import BASE_URL


def add_movie(session) -> Movie:
    movie = Movie(
        tmdb_id=348,
        title="Alien",
        original_title="Alien",
        overview="",
        original_language="en",
        popularity=1.0,
        vote_average=8.0,
        vote_count=1000,
    )
    session.add(movie)
    session.commit()
    return movie


def fake_vector(_text: str) -> list[float]:
    return (np.ones(EMBEDDING_DIM) / np.sqrt(EMBEDDING_DIM)).tolist()


def words(text: str) -> int:
    """Token counter for tests: one token per word."""
    return len(text.split())


def test_clean_strips_html_markdown_and_links() -> None:
    raw = "<p>**Great** score &amp; _pacing_.</p>\r\n\r\nSee [my blog](http://x.io) https://y.io"
    assert clean(raw) == "Great score & pacing.\nSee my blog"


def test_chunks_stay_under_the_limit_and_overlap() -> None:
    # 60 sentences of 10 words: 600 tokens, so at least 3 chunks.
    text = " ".join(f"Sentence {i} has exactly ten words in it, see?" for i in range(60))
    chunks = chunk(text, words)

    assert len(chunks) >= 3
    assert all(MIN_TOKENS <= n <= MAX_TOKENS for _, n in chunks)
    assert all(n == words(text) for text, n in chunks)
    for (first, _), (second, _) in zip(chunks, chunks[1:], strict=False):
        # The next chunk starts with the last sentences of the previous one.
        tail = first.split("? ")[-(OVERLAP_TOKENS // 10) :]
        assert second.startswith(tail[0])
    # Every sentence is kept somewhere.
    assert all(f"Sentence {i} " in " ".join(c for c, _ in chunks) for i in range(60))


def test_a_sentence_longer_than_a_chunk_is_split_into_words() -> None:
    text = " ".join(["word"] * (MAX_TOKENS * 2))
    chunks = chunk(text, words)
    assert [n for _, n in chunks][0] == MAX_TOKENS
    assert all(n <= MAX_TOKENS for _, n in chunks)


def test_short_reviews_give_no_chunk() -> None:
    assert chunk("Great movie!", words) == []


def test_latest_keeps_the_five_most_recent() -> None:
    page = [{"id": str(i), "created_at": f"2020-01-{i:02d}T00:00:00Z"} for i in range(1, 9)]
    assert [r["id"] for r in latest(page)] == ["8", "7", "6", "5", "4"]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def tmdb_review(review_id: str, text: str) -> dict:
    return {
        "id": review_id,
        "author": "someone",
        "author_details": {"rating": 8.0},
        "content": text,
        "created_at": "2021-03-04T05:06:07.000Z",
    }


@pytest.mark.anyio
@respx.mock
async def test_fetch_twice_stores_each_review_once(db_session, monkeypatch) -> None:
    monkeypatch.setattr(reviews, "tmdb_token", lambda: "t")
    movie = add_movie(db_session)
    respx.get(f"{BASE_URL}/movie/{movie.tmdb_id}/reviews").respond(
        json={"results": [tmdb_review("a", "Fine."), tmdb_review("b", "Also fine.")]}
    )
    respx.get(url__regex=rf"{BASE_URL}/movie/999/reviews").respond(404)

    first = await reviews.fetch_reviews(db_session, [(movie.id, movie.tmdb_id), (0, 999)])
    second = await reviews.fetch_reviews(db_session, [(movie.id, movie.tmdb_id)])

    assert (first, second) == (2, 0)
    stored = db_session.scalars(select(MovieReview)).all()
    assert {r.source_id for r in stored} == {"a", "b"}
    assert stored[0].rating == 8.0 and stored[0].written_at.year == 2021


def test_embed_reviews_chunks_new_reviews_only(db_session, monkeypatch) -> None:
    tokenizer = SimpleNamespace(tokenize=str.split)
    monkeypatch.setattr(reviews, "get_model", lambda: SimpleNamespace(tokenizer=tokenizer))
    monkeypatch.setattr(reviews, "embed_passages", lambda texts: [fake_vector(t) for t in texts])
    monkeypatch.setattr(reviews, "EMBED_BATCH", 2)  # several commits, whole reviews each
    movie = add_movie(db_session)
    long_text = " ".join(f"The <b>score</b> in part {i} is tense and cold." for i in range(80))
    db_session.add_all(
        [
            MovieReview(movie_id=movie.id, source_id="a", author="x", content=long_text),
            MovieReview(movie_id=movie.id, source_id="b", author="y", content="Meh."),
        ]
    )
    db_session.commit()

    stored = reviews.embed_reviews(db_session)

    chunks = db_session.scalars(select(ReviewChunk).order_by(ReviewChunk.chunk_index)).all()
    assert stored == len(chunks) >= 3  # "Meh." is too short to keep
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.movie_id == movie.id and "<b>" not in c.content for c in chunks)
    assert reviews.embed_reviews(db_session) == 0  # nothing new
    assert db_session.scalar(select(func.count()).select_from(ReviewChunk)) == len(chunks)
