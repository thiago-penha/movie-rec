"""'Similar to X' for one or several seed movies (spec §6.2). No LLM."""

import math
from collections import defaultdict
from collections.abc import Sequence

import numpy as np
from sqlalchemy.orm import Session

from common.models import Movie
from recommender import repository
from recommender.schemas import Filters

# Candidates fetched per vector search, before re-ranking and trimming to k (spec §7.3).
CANDIDATES = 50
# The usual RRF constant (Cormack et al., 2009). It damps the difference between the
# first ranks, so being 1st instead of 3rd in one list does not outweigh a movie
# that is high in every list.
RRF_K = 60


class SeedNotFoundError(LookupError):
    def __init__(self, movie_ids: set[int]) -> None:
        super().__init__(f"no movie or no embedding for ids {sorted(movie_ids)}")
        self.movie_ids = movie_ids


def with_prior(candidates: list[tuple[Movie, float]], weight: float) -> list[tuple[Movie, float]]:
    """Add the popularity prior and sort, best first."""
    scored = [(movie, sim + weight * math.log1p(movie.vote_count)) for movie, sim in candidates]
    return sorted(scored, key=lambda pair: pair[1], reverse=True)


def rrf(rankings: Sequence[Sequence[int]]) -> dict[int, float]:
    """Reciprocal Rank Fusion: score = sum over lists of 1 / (RRF_K + rank), rank from 1.

    Uses only positions, not similarities, so lists on different scales can be merged,
    and each seed's neighbourhood keeps its best movies in the result.
    """
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, movie_id in enumerate(ranking, start=1):
            scores[movie_id] += 1 / (RRF_K + rank)
    return scores


def similar(
    session: Session,
    movie_ids: Sequence[int],
    *,
    k: int,
    strategy: str,
    filters: Filters,
    # Popularity prior: score = similarity + weight * log(1 + votes). The API keeps it
    # at 0 (decision 020): even 0.02 outweighs similarity. Phase 9 sweeps it here.
    prior_weight: float = 0.0,
) -> list[tuple[Movie, float]]:
    seeds = list(dict.fromkeys(movie_ids))  # dedupe, keep order
    vectors = repository.seed_vectors(session, seeds)
    if missing := set(seeds) - vectors.keys():
        raise SeedNotFoundError(missing)

    def search(vector: np.ndarray) -> list[tuple[Movie, float]]:
        found = repository.search(
            session, vector, exclude_ids=seeds, filters=filters, limit=CANDIDATES
        )
        return with_prior(found, prior_weight)

    if len(seeds) == 1 or strategy == "centroid":
        # Stored vectors have length 1; their average is shorter, so normalize it back.
        # (Cosine ignores length, but keeping unit vectors everywhere avoids surprises.)
        centroid = np.mean([vectors[seed] for seed in seeds], axis=0)
        return search(centroid / np.linalg.norm(centroid))[:k]

    rankings = [search(vectors[seed]) for seed in seeds]
    movies = {movie.id: movie for ranking in rankings for movie, _ in ranking}
    fused = rrf([[movie.id for movie, _ in ranking] for ranking in rankings])
    best = sorted(fused.items(), key=lambda pair: pair[1], reverse=True)[:k]
    return [(movies[movie_id], score) for movie_id, score in best]
