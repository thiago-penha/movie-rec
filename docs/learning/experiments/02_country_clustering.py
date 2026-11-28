"""Experiment 02: do cast and director names cluster neighbours by country?

Write-up: docs/learning/experiment-02-country-clustering.md

Full catalog, three variants embedded in memory (the first run read the v2 vectors from
the database instead; they are v3 now). Reads the database, writes nothing. ~30 minutes
on CPU. Run from the
repo root (the script is piped in, because docs/ is not inside the image):

    docker compose run --rm -T ingestion python - \\
        < docs/learning/experiments/02_country_clustering.py
"""

import time

import numpy as np
from sqlalchemy import select

from common.db import get_sessionmaker
from common.embeddings import embed_passages
from common.models import Movie

K = 10
CHUNK = 1000  # rows of the similarity matrix at a time: 10k x 10k floats would be 400 MB
PROBES = ["Parasite", "City of God", "The Godfather", "Amélie", "Spirited Away", "Interstellar"]
COUNTRIES = ["US", "GB", "FR", "JP", "KR", "IN", "IT", "ES", "DE", "BR", "MX"]


def document(movie: Movie, *, cast: bool, directors: bool) -> str:
    """Template v2 (experiment 01), with cast and/or directors optional."""
    parts = []
    if movie.genres:
        parts.append(f"Genres: {', '.join(movie.genres)}.")
    if directors and movie.directors:
        parts.append(f"Directed by {', '.join(movie.directors)}.")
    if cast and movie.top_cast:
        parts.append(f"Starring {', '.join(movie.top_cast)}.")
    if movie.keywords:
        parts.append(f"Keywords: {', '.join(movie.keywords)}.")
    if movie.tagline:
        parts.append(movie.tagline)
    if movie.overview:
        parts.append(movie.overview)
    else:
        parts.insert(0, f"{movie.title}.")
    return " ".join(parts)


def top_k(vectors: np.ndarray) -> np.ndarray:
    """Indices of the K nearest neighbours of every row, nearest first."""
    out = np.empty((len(vectors), K), dtype=np.int64)
    for start in range(0, len(vectors), CHUNK):
        sim = vectors[start : start + CHUNK] @ vectors.T  # unit vectors: dot = cosine
        rows = np.arange(len(sim))
        sim[rows, rows + start] = -1  # a movie is not its own neighbour
        idx = np.argpartition(-sim, K, axis=1)[:, :K]  # the K best, unordered
        order = np.argsort(-np.take_along_axis(sim, idx, axis=1), axis=1)
        out[start : start + CHUNK] = np.take_along_axis(idx, order, axis=1)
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
    with get_sessionmaker()() as session:
        movies = list(session.scalars(select(Movie).order_by(Movie.id)))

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
    by_title = {
        movie.title: i for i, movie in sorted(enumerate(movies), key=lambda p: p[1].vote_count)
    }

    print(f"{n} movies, {len(has_country)} with countries, {len(non_us)} of them without US")
    print(
        f"chance of sharing a country: all {chance_shared(member, has_country):.1%}, "
        f"non-US {chance_shared(member, non_us):.1%}"
    )

    variants = {
        "v2": {"cast": True, "directors": True},
        "v2 without cast (= v3)": {"cast": False, "directors": True},
        "v2 without cast or directors": {"cast": False, "directors": False},
    }
    for name, flags in variants.items():
        start = time.monotonic()
        vectors = np.array(embed_passages([document(m, **flags) for m in movies]), np.float32)
        top = top_k(vectors)
        shared = (member[:, None, :] * member[top]).sum(axis=2) > 0  # [i, j]: share a country

        print(f"\n=== {name}  ({time.monotonic() - start:.0f} s)")
        all_rate, non_us_rate = shared[has_country].mean(), shared[non_us].mean()
        print(f"  share a country: all {all_rate:.1%}, non-US {non_us_rate:.1%}")
        same_director = np.mean(
            [[bool(directors[i] & directors[j]) for j in row] for i, row in enumerate(top)]
        )
        genre_overlap = np.mean(
            [[jaccard(genres[i], genres[j]) for j in row] for i, row in enumerate(top)]
        )
        print(
            f"  share a director {same_director:.1%}   genre overlap (Jaccard) {genre_overlap:.2f}"
        )
        for code in COUNTRIES:
            c = codes.index(code)
            from_c = np.flatnonzero(member[:, c] > 0)
            if len(from_c) == 0:
                continue
            same = member[top[from_c], c].mean()
            base = len(from_c) / n
            print(
                f"  {code}: {len(from_c):5} movies, neighbours from {code} {same:6.1%}"
                f" (base {base:5.1%}, x{same / base:.1f})"
            )
        for probe in PROBES:
            i = by_title.get(probe)
            if i is None:
                print(f"  {probe}: not found")
                continue
            names = ", ".join(
                f"{movies[j].title} [{'/'.join(movies[j].countries)}]" for j in top[i][:8]
            )
            print(f"  {probe} [{'/'.join(movies[i].countries)}]: {names}")


main()
