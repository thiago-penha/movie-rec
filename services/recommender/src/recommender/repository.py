"""Vector search over the stored movie embeddings (spec §6.2)."""

import uuid
from collections.abc import Sequence

import numpy as np
from pgvector.sqlalchemy import Vector
from sqlalchemy import Row, func, select, text
from sqlalchemy.orm import Session

from common.config import get_settings
from common.models import EMBEDDING_DIM, Movie, MovieEmbedding, UserMovie
from recommender.schemas import Filters


def watched_movie_ids(session: Session, user_id: uuid.UUID) -> list[int]:
    """Movies the user has seen: never recommended back (decision 006). Watchlist-only
    rows (watched = false) are not excluded."""
    return list(
        session.scalars(
            select(UserMovie.movie_id).where(
                UserMovie.user_id == user_id,
                UserMovie.watched,
                UserMovie.movie_id.is_not(None),
            )
        )
    )


def watched_history(session: Session, user_id: uuid.UUID) -> list[Row]:
    """The user's watched, matched movies that have a vector, with what the taste vector
    needs: (movie_id, rating, liked, watched_date, embedding)."""
    return list(
        session.execute(
            select(
                UserMovie.movie_id,
                UserMovie.rating,
                UserMovie.liked,
                UserMovie.watched_date,
                MovieEmbedding.embedding,
            )
            .join(MovieEmbedding, MovieEmbedding.movie_id == UserMovie.movie_id)
            .where(
                UserMovie.user_id == user_id,
                UserMovie.watched,
                MovieEmbedding.model_name == get_settings().embedding_model,
            )
        )
    )


def catalog_mean(session: Session) -> list[float] | None:
    """The average of every stored vector: the direction all E5 vectors share.

    pgvector's avg() runs in the database (~30 ms for 10k vectors), so the catalog never
    travels to Python. type_: without it the result comes back as text, not an array.
    """
    return session.scalar(
        select(func.avg(MovieEmbedding.embedding, type_=Vector(EMBEDDING_DIM))).where(
            MovieEmbedding.model_name == get_settings().embedding_model
        )
    )


def movies_by_id(session: Session, movie_ids: Sequence[int]) -> dict[int, Movie]:
    return {
        movie.id: movie for movie in session.scalars(select(Movie).where(Movie.id.in_(movie_ids)))
    }


def seed_vectors(session: Session, movie_ids: Sequence[int]) -> dict[int, np.ndarray]:
    """Stored vectors of the seed movies. Movies without a vector are missing from the dict."""
    rows = session.execute(
        select(MovieEmbedding.movie_id, MovieEmbedding.embedding).where(
            MovieEmbedding.movie_id.in_(movie_ids),
            MovieEmbedding.model_name == get_settings().embedding_model,
        )
    )
    return {movie_id: vector for movie_id, vector in rows}


def search(
    session: Session,
    vector: np.ndarray,
    *,
    exclude_ids: Sequence[int],
    filters: Filters,
    limit: int,
) -> list[tuple[Movie, float]]:
    """The `limit` movies closest to `vector` that pass the filters, with their similarity."""
    # HNSW walks a graph and keeps the `ef_search` best candidates it has seen (default
    # 40). Filters are applied to those candidates afterwards, so a strict filter could
    # leave fewer than `limit` rows. iterative_scan (pgvector >= 0.8) keeps walking the
    # graph until enough rows pass. relaxed_order: rows may come slightly out of order,
    # the caller re-sorts them. SET LOCAL lasts until the end of this transaction.
    session.execute(text("SET LOCAL hnsw.ef_search = 100"))
    session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))

    distance = MovieEmbedding.embedding.cosine_distance(vector)
    query = (
        select(Movie, (1 - distance).label("similarity"))
        .join(MovieEmbedding, MovieEmbedding.movie_id == Movie.id)
        .where(
            MovieEmbedding.model_name == get_settings().embedding_model,
            Movie.id.not_in(exclude_ids),
        )
        # ORDER BY distance + LIMIT is the shape the HNSW index can answer.
        .order_by(distance)
        .limit(limit)
    )
    # NULL runtime/year never pass a runtime/year filter: unknown is not "<= 120".
    if filters.max_runtime_min is not None:
        query = query.where(Movie.runtime_min <= filters.max_runtime_min)
    if filters.min_year is not None:
        query = query.where(Movie.year >= filters.min_year)
    if filters.max_year is not None:
        query = query.where(Movie.year <= filters.max_year)
    if filters.include_genres:
        query = query.where(Movie.genres.overlap(filters.include_genres))
    if filters.exclude_genres:
        query = query.where(~Movie.genres.overlap(filters.exclude_genres))
    return [(movie, float(similarity)) for movie, similarity in session.execute(query)]
