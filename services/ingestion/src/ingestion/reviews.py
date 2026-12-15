"""TMDB reviews for RAG explanations (Phase 10, spec §7.1-7.2): fetch, chunk, embed.

Explanations quote what reviewers wrote ("the score", "the pacing") so the LLM has
concrete facts to cite instead of inventing them. A review can be one line or several
thousand words, so it is cut into chunks of ~250 tokens; each chunk gets a vector, and
the recommender picks the 2 chunks of a movie closest to what the user asked for.
"""

import asyncio
import html
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from common.embeddings import embed_passages, get_model
from common.models import Movie, MovieReview, ReviewChunk
from ingestion.ingest import tmdb_token
from ingestion.tmdb_client import TmdbClient

logger = logging.getLogger(__name__)

REVIEWS_PER_MOVIE = 5  # spec §7.2: bounds storage, embedding time and prompt size
# Chunk size in tokens of the embedding model. E5 reads at most 512; 256 leaves room
# and still holds a full thought. The overlap repeats the last ~40 tokens of a chunk at
# the start of the next, so a sentence cut at the boundary is whole in one of them.
MAX_TOKENS = 256
OVERLAP_TOKENS = 40
MIN_TOKENS = 20  # shorter chunks ("Great movie!") say nothing worth quoting
EMBED_BATCH = 256  # chunks per model call + commit

# Sentence ends: ., ! or ? followed by whitespace, or a line break.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


def clean(text: str) -> str:
    """Plain text from a TMDB review: no HTML tags, entities or Markdown markup."""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # [label](url) -> label
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#>`~]+", "", text)  # emphasis, headings, quotes, code
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _units(text: str, count: Callable[[str], int]) -> list[tuple[str, int]]:
    """Sentences with their token counts; a sentence too long for a chunk becomes words."""
    units = []
    for sentence in filter(None, (s.strip() for s in _SENTENCE_END.split(text))):
        n = count(sentence)
        if n <= MAX_TOKENS:
            units.append((sentence, n))
        else:
            units += [(word, count(word)) for word in sentence.split()]
    return units


def chunk(text: str, count: Callable[[str], int]) -> list[tuple[str, int]]:
    """Split text into (chunk, token count), ≤ MAX_TOKENS each, OVERLAP_TOKENS shared.

    Greedy: add sentences until the next would not fit, then start the next chunk with
    the last sentences of this one (up to OVERLAP_TOKENS). Counts add up per sentence,
    a close estimate of the whole chunk's count (joining adds no tokens in practice).
    """
    chunks: list[tuple[str, int]] = []
    current: list[tuple[str, int]] = []
    size = 0
    for unit in _units(text, count):
        if current and size + unit[1] > MAX_TOKENS:
            chunks.append((" ".join(u for u, _ in current), size))
            overlap: list[tuple[str, int]] = []
            for previous in reversed(current):
                if sum(n for _, n in overlap) + previous[1] > OVERLAP_TOKENS:
                    break
                overlap.insert(0, previous)
            # The overlap must leave room for the new unit, or the chunk would overflow.
            while overlap and sum(n for _, n in overlap) + unit[1] > MAX_TOKENS:
                overlap.pop(0)
            current = overlap
            size = sum(n for _, n in current)
        current.append(unit)
        size += unit[1]
    if current:
        chunks.append((" ".join(u for u, _ in current), size))
    return [(text, n) for text, n in chunks if n >= MIN_TOKENS]


def review_row(movie_id: int, review: dict[str, Any]) -> dict[str, Any]:
    written = review.get("created_at")
    return {
        "movie_id": movie_id,
        "source": "tmdb",
        "source_id": review["id"],
        "author": review.get("author") or "",
        "content": review.get("content") or "",
        "rating": (review.get("author_details") or {}).get("rating"),
        "written_at": datetime.fromisoformat(written.replace("Z", "+00:00")) if written else None,
    }


def latest(reviews: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The REVIEWS_PER_MOVIE most recent reviews.

    shortcut: TMDB's first page holds the 20 oldest; a movie with more than 20 reviews
    gets its most recent among those. Fetch the last page too if that ever matters.
    """
    return sorted(reviews, key=lambda r: r.get("created_at") or "", reverse=True)[
        :REVIEWS_PER_MOVIE
    ]


async def fetch_reviews(session: Session, movies: Iterable[tuple[int, int]]) -> int:
    """Store TMDB reviews of (movie_id, tmdb_id) pairs. Returns how many were new.

    Reviews already stored are skipped (unique source id), so a re-run only adds new ones.
    """
    new = 0
    rows: list[dict[str, Any]] = []

    async def fetch(movie_id: int, tmdb_id: int) -> tuple[int, list[dict[str, Any]]]:
        try:
            return movie_id, latest(await tmdb.movie_reviews(tmdb_id))
        except Exception as error:  # after retries; one movie does not stop the rest
            logger.error("reviews of tmdb_id=%s failed: %r", tmdb_id, error)
            return movie_id, []

    def flush() -> None:
        nonlocal new, rows
        if rows:
            statement = insert(MovieReview).values(rows).on_conflict_do_nothing()
            # RETURNING lists only the inserted rows (rowcount is -1 for this statement).
            new += len(session.execute(statement.returning(MovieReview.id)).all())
            session.commit()
            rows = []

    async with TmdbClient(tmdb_token()) as tmdb:
        pairs = list(movies)
        for done, next_done in enumerate(asyncio.as_completed([fetch(*p) for p in pairs]), 1):
            movie_id, reviews = await next_done
            rows += [review_row(movie_id, review) for review in reviews]
            if len(rows) >= 500:
                flush()
            if done % 1000 == 0:
                logger.info("reviews: %d / %d movies, %d new reviews", done, len(pairs), new)
        flush()
    return new


def embed_reviews(session: Session) -> int:
    """Chunk and embed every review that has no chunks yet. Returns chunks stored."""
    tokenizer = get_model().tokenizer

    def count(text: str) -> int:
        return len(tokenizer.tokenize(text))

    has_chunks = select(ReviewChunk.review_id).distinct()
    reviews = session.execute(
        select(MovieReview.id, MovieReview.movie_id, MovieReview.content).where(
            MovieReview.id.not_in(has_chunks)
        )
    ).all()
    logger.info("%d reviews without chunks", len(reviews))
    stored = 0
    batch: list[dict[str, Any]] = []

    def flush() -> None:
        nonlocal stored, batch
        vectors = embed_passages([row["content"] for row in batch])
        rows = [row | {"embedding": v} for row, v in zip(batch, vectors, strict=True)]
        session.execute(insert(ReviewChunk).values(rows).on_conflict_do_nothing())
        session.commit()
        stored += len(batch)
        batch = []
        logger.info("embedded %d chunks", stored)

    for rid, mid, content in reviews:
        batch += [
            {"review_id": rid, "movie_id": mid, "chunk_index": i, "content": text, "token_count": n}
            for i, (text, n) in enumerate(chunk(clean(content), count))
        ]
        # Commit whole reviews only: a review with some chunks counts as done, so a run
        # stopped mid-review must not leave one half embedded.
        if len(batch) >= EMBED_BATCH:
            flush()
    if batch:
        flush()
    return stored


@dataclass
class ReviewsReport:
    new_reviews: int
    chunks: int


async def update_reviews(session: Session) -> ReviewsReport:
    """Fetch reviews for every movie in the catalog, then chunk and embed the new ones."""
    movies = session.execute(select(Movie.id, Movie.tmdb_id)).all()
    logger.info("fetching reviews for %d movies", len(movies))
    new = await fetch_reviews(session, movies)
    return ReviewsReport(new, embed_reviews(session))
