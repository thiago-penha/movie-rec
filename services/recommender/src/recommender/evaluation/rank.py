"""Rankings over the whole catalog in memory, mirroring the recommender's logic.

The product searches an HNSW index in Postgres; here every movie is scored with one matrix
product (exact search). Same ranking ideas, without approximate-search noise, and fast
enough to try many variants. The weights, the taste vector and RRF are the production
functions themselves (recommender.history, recommender.similar).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from recommender.history import ROWS, UNRATED_WEIGHT, movie_weight, taste_vector
from recommender.similar import CANDIDATES, rrf

# Films by the same director fused with a seed's neighbours (experiment 03): at most 3,
# so "similar to X" does not turn into "more by this director".
SAME_DIRECTOR_CAP = 3
# Bayesian average for the quality prior (spec Phase 9): a movie's vote average is pulled
# towards the catalog mean until it has about this many votes.
QUALITY_MIN_VOTES = 500


@dataclass
class Catalog:
    """Every movie that has a vector, as parallel arrays. A movie is its row number."""

    movie_ids: list[int]
    tmdb_ids: list[int]
    titles: list[str]
    votes: np.ndarray
    vote_average: np.ndarray
    directors: list[list[str]]
    row_of_tmdb: dict[int, int] = field(init=False)
    films_by: dict[str, list[int]] = field(init=False)  # director -> rows

    def __post_init__(self) -> None:
        self.row_of_tmdb = {tmdb_id: row for row, tmdb_id in enumerate(self.tmdb_ids)}
        self.films_by = {}
        for row, names in enumerate(self.directors):
            for name in names:
                self.films_by.setdefault(name, []).append(row)

    def popularity_prior(self) -> np.ndarray:
        return np.log1p(self.votes)

    def quality_prior(self) -> np.ndarray:
        """Vote average shrunk towards the catalog mean for movies with few votes
        ((v·R + m·C) / (v + m)), scaled to 0–1. A 9.0 from 12 votes is mostly luck."""
        v, r = self.votes, self.vote_average
        c = float(np.mean(r))
        bayes = (v * r + QUALITY_MIN_VOTES * c) / (v + QUALITY_MIN_VOTES)
        spread = bayes.max() - bayes.min()
        return (bayes - bayes.min()) / spread if spread > 0 else np.zeros_like(bayes)


def best(scores: np.ndarray, n: int) -> list[int]:
    """Rows of the n highest finite scores, highest first (-inf marks excluded movies)."""
    n = min(n, len(scores))
    # argpartition finds the n best in O(N) without sorting everything; only they get sorted.
    top = np.argpartition(-scores, n - 1)[:n]
    top = top[np.argsort(-scores[top])]
    return [int(row) for row in top if np.isfinite(scores[row])]


@dataclass
class Entry:
    """One watched movie in a history."""

    row: int
    rating: float | None
    liked: bool
    watched_date: date | None = None

    @property
    def weight(self) -> float:
        return movie_weight(self.rating, self.liked)


@dataclass
class Priors:
    popularity: float = 0.0
    quality: float = 0.0


class Ranker:
    """Rankings for one set of catalog vectors (one embedding model and template)."""

    def __init__(
        self,
        catalog: Catalog,
        vectors: np.ndarray,
        *,
        same_director: bool = False,
        priors: Priors | None = None,
    ) -> None:
        self.catalog = catalog
        self.vectors = vectors
        self.mean = vectors.mean(axis=0)
        self.same_director = same_director
        priors = priors or Priors()
        # Added to every cosine score, like with_prior() in the product.
        self.bonus = np.zeros(len(vectors))
        if priors.popularity:
            self.bonus += priors.popularity * catalog.popularity_prior()
        if priors.quality:
            self.bonus += priors.quality * catalog.quality_prior()

    def _top(self, scores: np.ndarray, exclude: Collection[int], n: int) -> list[int]:
        scores = scores + self.bonus
        scores[list(exclude)] = -np.inf
        return best(scores, n)

    def popularity(self, exclude: Collection[int], n: int) -> list[int]:
        """Baseline: the most voted movies not watched yet."""
        scores = self.catalog.votes.astype(np.float64)
        scores[list(exclude)] = -np.inf
        return best(scores, n)

    def taste(
        self, history: Sequence[Entry], exclude: Collection[int], n: int, *, centered: bool
    ) -> list[int]:
        """Near the taste vector (spec §6.3), plain or mean-centered (decision 025)."""
        vectors = self.vectors[[e.row for e in history]]
        if centered:
            vectors = vectors - self.mean
        taste = taste_vector([e.weight for e in history], vectors)
        return [] if taste is None else self._top(self.vectors @ taste, exclude, n)

    def _seed_ranking(self, seed: int, exclude: set[int], n: int) -> list[int]:
        # Fuse the full candidate list, then cut to n, as the product does with k.
        near = self._top(self.vectors @ self.vectors[seed], exclude, max(n, CANDIDATES))
        if not self.same_director:
            return near[:n]
        # Exact-name director links (experiment 03), the most similar first, capped.
        same = {r for d in self.catalog.directors[seed] for r in self.catalog.films_by[d]}
        same = sorted(same - exclude, key=lambda r: -float(self.vectors[r] @ self.vectors[seed]))
        fused = rrf([near, same[:SAME_DIRECTOR_CAP]])
        return sorted(fused, key=fused.get, reverse=True)[:n]

    def similar(
        self, seeds: Sequence[int], exclude: Collection[int], n: int, *, strategy: str = "rrf"
    ) -> list[int]:
        """'Similar to X' for one or several seeds (spec §6.2), seeds always excluded."""
        exclude = set(exclude) | set(seeds)
        if len(seeds) == 1:
            return self._seed_ranking(seeds[0], exclude, n)
        if strategy == "centroid":
            centroid = self.vectors[list(seeds)].mean(axis=0)
            return self._top(self.vectors @ (centroid / np.linalg.norm(centroid)), exclude, n)
        fused = rrf([self._seed_ranking(seed, exclude, CANDIDATES) for seed in seeds])
        return sorted(fused, key=fused.get, reverse=True)[:n]

    def rows(self, history: Sequence[Entry], exclude: Collection[int], n: int) -> list[int]:
        """The "because you liked" rows as one ranking: RRF of the favourites' neighbours.

        Favourites as in recommender.history: weight above an unrated watch, highest first,
        the latest watched on ties.
        """
        favourites = sorted(
            (e for e in history if e.weight > UNRATED_WEIGHT),
            key=lambda e: (e.weight, e.watched_date or date.min),
            reverse=True,
        )[:ROWS]
        if not favourites:
            return []
        fused = rrf([self.similar([e.row], exclude, CANDIDATES) for e in favourites])
        return sorted(fused, key=fused.get, reverse=True)[:n]
