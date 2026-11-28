"""The text we embed for each movie: the movie's "document".

One document per movie: metadata is short, so no chunking. Keywords and genres are
included because overviews describe the plot, while the "feel" of a movie
(`time travel`, `dystopia`, `coming of age`) often lives in keywords.

v2 leaves out the year and the title (experiment 01, docs/learning/embeddings.md):
- the year made same-year movies look similar (14.5% of neighbours shared the year,
  2.6% without it; chance is 2.9%). The year is still a column for filters and the
  explore mode, it is just not part of what "similar" means.
- title words dominated ("City of God" -> "Godzilla", "Gods of Egypt"). Without the
  title, shared title words among neighbours halved (17.7% -> 9.4%); sequels still
  cluster, because their overviews name the same characters.
Movies are still found by title: that is a text search on movies.title, not a vector.

v3 also leaves out the cast (experiment 02): five actor names made movies from the same
country look alike (59% of non-US neighbours shared a country, chance 9.7%), mostly through
names that only *look* alike ("Lee", "Kim", "Park"): 70% of Korean neighbours shared nobody.
Directors stay: they carry style (without them the Ghibli films fall apart). The cast is
still a column, for filters and the planned director/actor rows.
"""

import hashlib

from common.models import Movie

# Bump when the template changes: Phase 9 compares versions, and a new version makes
# every movie's hash change, so `embed --all` re-embeds them.
TEXT_VERSION = "v3"


def _join(items: list[str]) -> str:
    return ", ".join(items)


def build_document(movie: Movie) -> str:
    """Genres: ... Directed by ... Keywords: ... {tagline} {overview}

    Empty parts are left out instead of producing "Genres: ." noise. The "passage: "
    prefix is added by common.embeddings, not here.
    """
    parts = []
    if movie.genres:
        parts.append(f"Genres: {_join(movie.genres)}.")
    if movie.directors:
        parts.append(f"Directed by {_join(movie.directors)}.")
    if movie.keywords:
        parts.append(f"Keywords: {_join(movie.keywords)}.")
    if movie.tagline:
        parts.append(movie.tagline)
    if movie.overview:
        parts.append(movie.overview)
    else:
        # No plot to describe the movie (1 movie in 10k): the title is better than nothing.
        parts.insert(0, f"{movie.title}.")
    return " ".join(parts)


def document_hash(document: str) -> str:
    """Fingerprint of what gets embedded. Same hash = same vector, so skip the model."""
    # The version is part of the hash, so a template change re-embeds everything even
    # for movies whose text happens to come out the same.
    return hashlib.sha256(f"{TEXT_VERSION}\n{document}".encode()).hexdigest()
