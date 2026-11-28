"""Movie search for the autocomplete box (spec §8.1)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from common.db import get_session
from common.models import Movie

THUMBNAIL_BASE_URL = "https://image.tmdb.org/t/p/w92"
# pg_trgm similarity below this is noise ("inter" vs "Alien"). Same as `neighbors`.
FUZZY_THRESHOLD = 0.3

router = APIRouter(prefix="/movies")


class MovieHit(BaseModel):
    id: int
    tmdb_id: int
    title: str
    year: int | None
    poster_url: str | None


def poster_url(poster_path: str | None) -> str | None:
    """Small poster for lists (TMDB serves images by size, w92 = 92 px wide)."""
    return f"{THUMBNAIL_BASE_URL}{poster_path}" if poster_path else None


def _escape_like(text: str) -> str:
    # The user's text goes inside a LIKE pattern: without this, "%" or "_" would act
    # as wildcards ("100%" would match every title containing "100").
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search(session: Session, q: str, limit: int) -> list[Movie]:
    """Exact title, then a title word starting with q, then containing q, then typos.

    Within the first three groups, the most voted movie wins: "inter" should show
    Interstellar first, not the shortest title that happens to start with "inter".
    Typos ("interstelar") are ordered by trigram similarity instead, because there the
    closest spelling is the best guess.
    Both the English and the original title count ("Cidade de Deus" -> City of God).
    """
    q = q.strip()
    pattern = _escape_like(q)
    titles = (Movie.title, Movie.original_title)

    exact = or_(*(func.lower(title) == q.lower() for title in titles))
    # A word starting with q counts as a prefix too: "matri" must rank "The Matrix"
    # with the prefixes, or a little-voted "Matrimonio ..." would beat it.
    starts = (f"{pattern}%", f"% {pattern}%")
    prefix = or_(*(title.ilike(s, escape="\\") for title in titles for s in starts))
    contains = or_(*(title.ilike(f"%{pattern}%", escape="\\") for title in titles))
    similarity = func.greatest(*(func.similarity(title, q) for title in titles))
    group = case((exact, 0), (prefix, 1), (contains, 2), else_=3)

    return list(
        session.scalars(
            select(Movie)
            .where(or_(contains, similarity > FUZZY_THRESHOLD))
            .order_by(
                group,
                case((group == 3, -similarity), else_=0),
                Movie.vote_count.desc(),
            )
            .limit(limit)
        )
    )


@router.get("/search", response_model=list[MovieHit])
def search_movies(
    q: Annotated[str, Query(min_length=1, max_length=100)],
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> list[MovieHit]:
    return [
        MovieHit(
            id=movie.id,
            tmdb_id=movie.tmdb_id,
            title=movie.title,
            year=movie.year,
            poster_url=poster_url(movie.poster_path),
        )
        for movie in search(session, q, limit)
    ]
