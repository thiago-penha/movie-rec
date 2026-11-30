"""Experiment 03: director names in the vector vs exact same-director candidates.

Write-up: docs/learning/experiment-03-director-names.md

Variants (full catalog, 10 nearest neighbours of every movie):
- v3: the stored vectors (genres, directors, keywords, tagline, overview).
- v4: the same text without "Directed by ...", embedded in memory.
- v4 + same director: Reciprocal Rank Fusion of the v4 ranking and the list of films by the
  same director(s) (exact name match), ordered by v4 similarity.
- v4 + same director, at most 3: the same, with the director list cut to 3 films.

Reads the database, writes nothing. ~12 minutes on CPU. Run from the repo root:

    docker compose run --rm -T ingestion python - \\
        < docs/learning/experiments/03_director_names.py
"""

import time
from collections import defaultdict

import numpy as np
from sqlalchemy import select

from common.config import get_settings
from common.db import get_sessionmaker
from common.embeddings import embed_passages
from common.models import Movie, MovieEmbedding

K = 10
CANDIDATES = 50  # vector neighbours fused with the director list, as in the recommender
RRF_K = 60
CHUNK = 1000  # rows of the similarity matrix at a time: 10k x 10k floats would be 400 MB
PROBES = [
    "Parasite",
    "City of God",
    "The Godfather",
    "Amélie",
    "Spirited Away",
    "Interstellar",
    "Jurassic Park",  # Spielberg: many films in the catalog
    "Pulp Fiction",
]
COUNTRIES = ["US", "GB", "FR", "JP", "KR", "IN", "IT", "ES", "DE", "BR", "MX"]


def document_v4(movie: Movie) -> str:
    """Template v3 (ingestion/documents.py) without the directors."""
    parts = []
    if movie.genres:
        parts.append(f"Genres: {', '.join(movie.genres)}.")
    if movie.keywords:
        parts.append(f"Keywords: {', '.join(movie.keywords)}.")
    if movie.tagline:
        parts.append(movie.tagline)
    if movie.overview:
        parts.append(movie.overview)
    else:
        parts.insert(0, f"{movie.title}.")
    return " ".join(parts)


def top_k(vectors: np.ndarray, k: int) -> np.ndarray:
    """Indices of the k nearest neighbours of every row, nearest first."""
    out = np.empty((len(vectors), k), dtype=np.int64)
    for start in range(0, len(vectors), CHUNK):
        sim = vectors[start : start + CHUNK] @ vectors.T  # unit vectors: dot = cosine
        rows = np.arange(len(sim))
        sim[rows, rows + start] = -1  # a movie is not its own neighbour
        idx = np.argpartition(-sim, k, axis=1)[:, :k]  # the k best, unordered
        order = np.argsort(-np.take_along_axis(sim, idx, axis=1), axis=1)
        out[start : start + CHUNK] = np.take_along_axis(idx, order, axis=1)
    return out


def fused(
    vectors: np.ndarray, near: np.ndarray, same_director: list[list[int]], cap: int | None
) -> np.ndarray:
    """RRF of each movie's vector ranking and its same-director films (by similarity)."""
    out = np.empty((len(vectors), K), dtype=np.int64)
    for i in range(len(vectors)):
        films = sorted(same_director[i], key=lambda j: -float(vectors[i] @ vectors[j]))[:cap]
        scores: dict[int, float] = defaultdict(float)
        for ranking in (near[i], films):
            for rank, j in enumerate(ranking, start=1):
                scores[int(j)] += 1 / (RRF_K + rank)
        out[i] = sorted(scores, key=scores.get, reverse=True)[:K]
    return out


def chance_shared(member: np.ndarray, rows: np.ndarray) -> float:
    """Share of random pairs (row movie, any other movie) that share at least one country."""
    total = 0.0
    for start in range(0, len(rows), CHUNK):
        chunk = rows[start : start + CHUNK]
        shares = (member[chunk] @ member.T) > 0
        shares[np.arange(len(chunk)), chunk] = False
        total += shares.sum()
    return total / (len(rows) * (len(member) - 1))


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def main() -> None:
    model = get_settings().embedding_model
    with get_sessionmaker()() as session:
        rows = session.execute(
            select(Movie, MovieEmbedding.embedding)
            .join(MovieEmbedding, MovieEmbedding.movie_id == Movie.id)
            .where(MovieEmbedding.model_name == model)
            .order_by(Movie.id)
        ).all()
    movies = [movie for movie, _ in rows]
    v3 = np.array([vector for _, vector in rows], np.float32)

    n = len(movies)
    codes = sorted({code for movie in movies for code in movie.countries})
    member = np.zeros((n, len(codes)), dtype=np.float32)  # member[i, c] = 1: movie i from c
    for i, movie in enumerate(movies):
        for code in movie.countries:
            member[i, codes.index(code)] = 1
    has_country = np.flatnonzero(member.sum(axis=1) > 0)
    non_us = np.flatnonzero((member.sum(axis=1) > 0) & (member[:, codes.index("US")] == 0))
    genres = [set(movie.genres) for movie in movies]
    directors = [set(movie.directors) for movie in movies]
    films_by = defaultdict(set)
    for i, movie in enumerate(movies):
        for name in movie.directors:
            films_by[name].add(i)
    same_director = [
        sorted(set().union(*(films_by[d] for d in directors[i])) - {i}) for i in range(n)
    ]
    by_title = {
        movie.title: i for i, movie in sorted(enumerate(movies), key=lambda p: p[1].vote_count)
    }

    print(f"{n} movies, {len(has_country)} with countries, {len(non_us)} of them without US")
    print(
        f"chance of sharing a country: all {chance_shared(member, has_country):.1%}, "
        f"non-US {chance_shared(member, non_us):.1%}"
    )
    with_peers = np.mean([bool(films) for films in same_director])
    print(f"movies with another film by the same director: {with_peers:.1%}")

    start = time.monotonic()
    v4 = np.array(embed_passages([document_v4(m) for m in movies]), np.float32)
    print(f"v4 embedded in {time.monotonic() - start:.0f} s")
    v4_near = top_k(v4, CANDIDATES)

    variants = {
        "v3 (stored)": top_k(v3, K),
        "v4 (no directors)": v4_near[:, :K],
        "v4 + same director": fused(v4, v4_near, same_director, cap=None),
        "v4 + same director, at most 3": fused(v4, v4_near, same_director, cap=3),
    }
    for name, top in variants.items():
        shared = (member[:, None, :] * member[top]).sum(axis=2) > 0  # [i, j]: share a country
        shares_director = np.array(
            [[bool(directors[i] & directors[j]) for j in row] for i, row in enumerate(top)]
        )
        # Same country, no shared director: the part of the country signal that comes
        # from names that look alike or from content, not from the same person.
        noise = (shared & ~shares_director)[non_us].mean()
        genre_overlap = np.mean(
            [[jaccard(genres[i], genres[j]) for j in row] for i, row in enumerate(top)]
        )

        print(f"\n=== {name}")
        print(
            f"  share a country: all {shared[has_country].mean():.1%}, "
            f"non-US {shared[non_us].mean():.1%}   same country, no shared director "
            f"(non-US) {noise:.1%}"
        )
        print(
            f"  share a director {shares_director.mean():.1%}   "
            f"genre overlap (Jaccard) {genre_overlap:.2f}"
        )
        for code in COUNTRIES:
            c = codes.index(code)
            from_c = np.flatnonzero(member[:, c] > 0)
            if len(from_c) == 0:
                continue
            same = member[top[from_c], c].mean()
            base = len(from_c) / n
            print(f"  {code}: {len(from_c):5} movies, x{same / base:.1f}")
        for probe in PROBES:
            i = by_title.get(probe)
            if i is None:
                print(f"  {probe}: not found")
                continue
            names = ", ".join(
                f"{movies[j].title} [{'/'.join(movies[j].countries)}]"
                + ("*" if directors[i] & directors[j] else "")
                for j in top[i]
            )
            print(f"  {probe} [{'/'.join(movies[i].countries)}]: {names}")
    print("\n* = same director as the probe")


main()
