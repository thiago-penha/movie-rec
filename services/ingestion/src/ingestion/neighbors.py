"""Nearest movies to a movie, for exploring the embeddings from the command line.

The recommender service gets its own, fuller version in Phase 4 (filters, several
seeds, popularity prior). This one is the bare vector search.
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from common.config import get_settings
from common.models import Movie, MovieEmbedding


@dataclass
class Neighbor:
    title: str
    year: int | None
    similarity: float


def find_movie(session: Session, title: str) -> Movie | None:
    """Best title match: exact (any case) first, then closest spelling, then most voted.

    Searches the English title and the original one, so "Cidade de Deus" finds
    "City of God". similarity() comes from pg_trgm: the share of 3-letter chunks two
    strings have in common, so "interstelar" still finds "Interstellar".
    """
    similarity = func.greatest(
        func.similarity(Movie.title, title), func.similarity(Movie.original_title, title)
    )
    exact = func.lower(title).in_([func.lower(Movie.title), func.lower(Movie.original_title)])
    return session.scalars(
        select(Movie)
        .where(similarity > 0.3)
        .order_by(exact.desc(), similarity.desc(), Movie.vote_count.desc())
        .limit(1)
    ).first()


def nearest(session: Session, movie: Movie, k: int = 10) -> list[Neighbor]:
    model_name = get_settings().embedding_model
    vector = session.scalar(
        select(MovieEmbedding.embedding).where(
            MovieEmbedding.movie_id == movie.id, MovieEmbedding.model_name == model_name
        )
    )
    if vector is None:
        raise LookupError(f"{movie.title!r} has no embedding yet; run `embed --all`")

    # `<=>` (cosine_distance) is 0 for the same direction and 2 for opposite ones, so
    # 1 - distance is the cosine similarity. ORDER BY distance + LIMIT is the query
    # shape the HNSW index can answer without comparing against every row.
    distance = MovieEmbedding.embedding.cosine_distance(vector)
    rows = session.execute(
        select(Movie.title, Movie.year, (1 - distance).label("similarity"))
        .join(MovieEmbedding, MovieEmbedding.movie_id == Movie.id)
        .where(MovieEmbedding.model_name == model_name, Movie.id != movie.id)
        .order_by(distance)
        .limit(k)
    )
    return [Neighbor(title, year, similarity) for title, year, similarity in rows]
