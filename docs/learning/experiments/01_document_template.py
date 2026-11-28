"""Experiment 01: does the year or the title in the movie document hurt neighbours?

Write-up: docs/learning/experiment-01-document-template.md

Embeds the 2000 most voted movies with three document variants and compares their
nearest neighbours. Reads the database, writes nothing. ~7 minutes on CPU. Run from
the repo root (the script is piped in, because docs/ is not inside the image):

    docker compose run --rm -T ingestion python - \\
        < docs/learning/experiments/01_document_template.py
"""

import re
import time

import numpy as np
from sqlalchemy import select

from common.db import get_sessionmaker
from common.embeddings import embed_passages
from common.models import Movie

N_MOVIES = 2000
K = 10
PROBES = ["Interstellar", "The Godfather", "City of God", "Toy Story", "Parasite", "La La Land"]
# Words too common to count as "the same title word".
STOP_WORDS = {"the", "of", "a", "an", "and", "in", "on", "to", "for", "de"}
STOP_WORDS |= {"part", "ii", "iii", "2", "3", "4"}


def document(movie: Movie, *, year: bool, title: bool) -> str:
    """The v1 template (spec §6.1), with the year and/or the title optional."""
    parts = []
    if title:
        parts.append(f"{movie.title} ({movie.year})." if year and movie.year else f"{movie.title}.")
    if movie.genres:
        parts.append(f"Genres: {', '.join(movie.genres)}.")
    if movie.directors:
        parts.append(f"Directed by {', '.join(movie.directors)}.")
    if movie.top_cast:
        parts.append(f"Starring {', '.join(movie.top_cast)}.")
    if movie.keywords:
        parts.append(f"Keywords: {', '.join(movie.keywords)}.")
    if movie.tagline:
        parts.append(movie.tagline)
    if movie.overview:
        parts.append(movie.overview)
    return " ".join(parts)


def title_words(title: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", title.lower()) if word not in STOP_WORDS}


VARIANTS = {
    "v1 (title + year)": {"year": True, "title": True},
    "no year": {"year": False, "title": True},
    "no year, no title": {"year": False, "title": False},
}


def main() -> None:
    with get_sessionmaker()() as session:
        query = select(Movie).order_by(Movie.vote_count.desc()).limit(N_MOVIES)
        movies = list(session.scalars(query))

    # If two movies share a title, the most voted one is the probe.
    position = {movie.title: i for i, movie in reversed(list(enumerate(movies)))}
    words = [title_words(movie.title) for movie in movies]
    years = np.array([movie.year or -1 for movie in movies])

    summary = {}
    for name, flags in VARIANTS.items():
        start = time.monotonic()
        vectors = np.array(embed_passages([document(movie, **flags) for movie in movies]))
        similarity = vectors @ vectors.T  # unit vectors: dot product = cosine similarity
        np.fill_diagonal(similarity, -1)  # a movie is not its own neighbour
        top = np.argsort(-similarity, axis=1)[:, :K]

        same_year = float(np.mean(years[top] == years[:, None]))
        shared_word = float(
            np.mean([[bool(words[i] & words[j]) for j in row] for i, row in enumerate(top)])
        )
        summary[name] = (same_year, shared_word)

        print(f"\n=== {name}  (embedded in {time.monotonic() - start:.0f} s)")
        for probe in PROBES:
            i = position.get(probe)
            if i is None:
                print(f"  {probe}: not in the top {N_MOVIES}")
                continue
            neighbours = ", ".join(f"{movies[j].title} ({movies[j].year})" for j in top[i][:8])
            print(f"  {probe}: {neighbours}")

    print(f"\nShare of the top {K} neighbours of all {N_MOVIES} movies that...")
    for name, (same_year, shared_word) in summary.items():
        print(f"  {name:<20} same year {same_year:6.1%}   share a title word {shared_word:6.1%}")


main()
