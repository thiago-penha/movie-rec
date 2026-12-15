"""Request and response models of the recommender API (spec §8.2)."""

from typing import Literal

from pydantic import BaseModel, Field

from common.models import Movie

POSTER_BASE_URL = "https://image.tmdb.org/t/p/w342"


class Filters(BaseModel):
    max_runtime_min: int | None = Field(None, gt=0)
    min_year: int | None = None
    max_year: int | None = None
    include_genres: list[str] = Field([], description="Keep movies with any of these genres.")
    exclude_genres: list[str] = Field([], description="Drop movies with any of these genres.")


class SimilarRequest(BaseModel):
    movie_ids: list[int] = Field(min_length=1, max_length=5)
    k: int = Field(10, ge=1, le=50)
    strategy: Literal["rrf", "centroid"] = Field(
        "rrf", description="How several seeds are combined. Ignored for one seed."
    )
    filters: Filters = Filters()


class ExplainRequest(BaseModel):
    movie_id: int
    seed_ids: list[int] = Field(
        [],
        max_length=5,
        description='The "similar to" seeds. Empty: explain from the user history.',
    )


class ExplainResponse(BaseModel):
    movie_id: int
    reason: str
    cached: bool = Field(description="Served from the cache: free, not counted in the quota.")


class MovieOut(BaseModel):
    id: int
    tmdb_id: int
    title: str
    year: int | None
    runtime_min: int | None
    genres: list[str]
    poster_url: str | None

    @classmethod
    def from_movie(cls, movie: Movie) -> "MovieOut":
        poster_url = f"{POSTER_BASE_URL}{movie.poster_path}" if movie.poster_path else None
        return cls(
            id=movie.id,
            tmdb_id=movie.tmdb_id,
            title=movie.title,
            year=movie.year,
            runtime_min=movie.runtime_min,
            genres=movie.genres,
            poster_url=poster_url,
        )


class SimilarItem(BaseModel):
    movie: MovieOut
    score: float = Field(
        description="One seed or centroid: cosine similarity. Taste list: cosine + "
        "popularity prior. rrf: fused rank score, only meaningful for ordering."
    )
    similarity: float = Field(
        description="Cosine similarity to the closest seed (or to the centroid, or to the "
        "user's taste vector): what the UI shows. E5 similarities sit in a narrow band "
        "(~0.8-0.95)."
    )


class SimilarResponse(BaseModel):
    results: list[SimilarItem]


class BecauseYouLiked(BaseModel):
    movie: MovieOut = Field(description="One of the user's favourites.")
    results: list[SimilarItem]


class RecommendationsResponse(BaseModel):
    results: list[SimilarItem] = Field(
        description="Near the taste vector: the user's whole history, weighted by rating."
    )
    because_you_liked: list[BecauseYouLiked]
