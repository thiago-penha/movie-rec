"""Recommendations from the user's Letterboxd history (spec §6.3). No LLM.

The idea: each watched movie is a vector, and the user's taste is a weighted sum of
them. Loved movies pull the sum towards their direction, disliked ones push it away.
Searching near that "taste vector" finds unwatched movies that sit where the user's
favourites are, and away from what they rated low.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from sqlalchemy.orm import Session

from common.models import Movie
from recommender import repository
from recommender.schemas import Filters
from recommender.similar import CANDIDATES, Result, similar, with_prior

# Letterboxd ratings go from 0.5 to 5 stars. 2.75 sits between 2.5 and 3: 3 stars and up
# pull towards a movie, 2.5 and below push away from it (spec §6.3).
NEUTRAL_RATING = 2.75
LIKED_BONUS = 0.5
# Watched but not rated: a mild "this is the kind of thing I watch".
UNRATED_WEIGHT = 0.25
# "Because you liked X" rows: how many rows and how many movies in each.
ROWS = 5
ROW_SIZE = 10
# Popularity prior for the main list only: score = cosine + 0.005 * log(1 + votes).
# Picked by the Phase 9 evaluation (decision 027): same Hit@10 on TMDB lists, MRR +11%,
# real history 60% -> 80% Hit@10; by eye it swaps a few obscure titles for well-known
# ones near the same taste. Not used for "similar to X": it lowered the collections score.
TASTE_POPULARITY_PRIOR = 0.005


def movie_weight(rating: float | None, liked: bool) -> float:
    """How much one watched movie counts in the taste vector (negative = push away)."""
    weight = UNRATED_WEIGHT if rating is None else rating - NEUTRAL_RATING
    return weight + (LIKED_BONUS if liked else 0.0)


def taste_vector(weights: Sequence[float], vectors: Sequence[np.ndarray]) -> np.ndarray | None:
    """normalize(Σ wᵢ·vᵢ), or None when the weights cancel out (nothing to search near)."""
    # weights (n,) @ vectors (n, 384) = the weighted sum, in one matrix product.
    total = np.asarray(weights) @ np.stack(vectors)
    norm = np.linalg.norm(total)
    # Back to length 1, like the stored vectors, so cosine scores stay comparable.
    return total / norm if norm > 1e-9 else None


@dataclass
class Watched:
    movie_id: int
    weight: float
    watched_date: date | None
    vector: np.ndarray


@dataclass
class Row:
    """'Because you liked <seed>': movies similar to one of the user's favourites."""

    seed: Movie
    results: list[Result]


@dataclass
class ForYou:
    results: list[Result]  # near the taste vector
    rows: list[Row]


def for_user(session: Session, user_id: uuid.UUID, k: int) -> ForYou:
    """The user's taste-vector list and "because you liked" rows, all watched excluded."""
    # Every watched movie, also those without a vector, is excluded (decision 006).
    watched_ids = repository.watched_movie_ids(session, user_id)
    entries = [
        # pgvector returns plain lists; numpy arrays for the arithmetic below.
        Watched(movie_id, movie_weight(rating, liked), watched_date, np.asarray(vector))
        for movie_id, rating, liked, watched_date, vector in repository.watched_history(
            session, user_id
        )
    ]
    # Two Letterboxd entries matched to one movie must not count twice: keep the one
    # with the highest weight (sorted ascending, so the last one written wins).
    history = list({e.movie_id: e for e in sorted(entries, key=lambda e: e.weight)}.values())
    if not history:
        return ForYou([], [])

    # Mean-centering (decision 025). E5 vectors share one big common direction (the
    # catalog mean has length ~0.91 out of 1), so a plain sum of 150 films points at the
    # middle of the whole catalog and finds generic "hub" movies. Subtracting the mean
    # keeps only what makes this user's films different from any film. Searching with the
    # centered vector still works on the stored ones: for unit vectors v, v·t and
    # (v - mean)·t differ by the same constant (mean·t) for every movie, so the order is
    # the same as ranking the centered vectors.
    mean = np.asarray(repository.catalog_mean(session))
    taste = taste_vector([e.weight for e in history], [e.vector - mean for e in history])
    results = []
    if taste is not None:
        # Fetch more than k so the prior can lift a popular movie from just below the top
        # k (it also re-sorts: the search may return rows slightly out of order). The
        # similarity is the cosine to the centered taste vector: low numbers (~0.1-0.3),
        # only meaningful for ordering.
        found = repository.search(
            session, taste, exclude_ids=watched_ids, filters=Filters(), limit=max(k, CANDIDATES)
        )
        results = with_prior(found, TASTE_POPULARITY_PRIOR)[:k]

    # The favourites: highest weight first, the most recently watched on ties (many
    # 5-star films). A row needs more than "watched it": rated above 3 stars, or liked.
    favourites = sorted(
        (e for e in history if e.weight > UNRATED_WEIGHT),
        key=lambda e: (e.weight, e.watched_date or date.min),
        reverse=True,
    )[:ROWS]
    seeds = repository.movies_by_id(session, [e.movie_id for e in favourites])
    rows = [
        Row(
            seeds[e.movie_id],
            similar(
                session,
                [e.movie_id],
                k=ROW_SIZE,
                strategy="rrf",  # ignored for one seed
                filters=Filters(),
                exclude_ids=watched_ids,
            ),
        )
        for e in favourites
    ]
    return ForYou(results, rows)
