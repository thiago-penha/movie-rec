"""embed_movies and neighbors against the test database, with a fake embedding function."""

import hashlib

import numpy as np
import pytest
from sqlalchemy import func, select, update

from common.models import EMBEDDING_DIM, Movie, MovieEmbedding
from ingestion import embed
from ingestion.embed import embed_movies
from ingestion.neighbors import find_movie, nearest


def fake_vector(text: str) -> list[float]:
    """Deterministic unit vector per text (seeded by a hash of the text)."""
    seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
    vector = np.random.default_rng(seed).standard_normal(EMBEDDING_DIM)
    return (vector / np.linalg.norm(vector)).tolist()


@pytest.fixture
def embedded_texts(monkeypatch) -> list[str]:
    seen: list[str] = []

    def fake_embed_passages(texts: list[str]) -> list[list[float]]:
        seen.extend(texts)
        return [fake_vector(text) for text in texts]

    monkeypatch.setattr(embed, "embed_passages", fake_embed_passages)
    return seen


def add_movies(session, titles: list[str]) -> list[Movie]:
    movies = [
        Movie(
            tmdb_id=i,
            title=title,
            original_title=title,
            overview=f"About {title}.",
            original_language="en",
            popularity=1.0,
            vote_average=7.0,
            vote_count=100 * i,
        )
        for i, title in enumerate(titles, start=1)
    ]
    session.add_all(movies)
    session.commit()
    return movies


def embedding_count(session) -> int:
    return session.scalar(select(func.count()).select_from(MovieEmbedding))


def test_embeds_every_movie_then_skips_unchanged_ones(db_session, embedded_texts) -> None:
    movies = add_movies(db_session, ["Alien", "Aliens", "Heat"])

    first = embed_movies(db_session)
    assert (first.embedded, first.unchanged) == (3, 0)
    assert embedding_count(db_session) == 3

    second = embed_movies(db_session)
    assert (second.embedded, second.unchanged) == (0, 3)  # the "0 to embed" criterion

    db_session.execute(update(Movie).where(Movie.id == movies[2].id).values(overview="Changed."))
    db_session.commit()
    third = embed_movies(db_session)
    assert (third.embedded, third.unchanged) == (1, 2)
    assert embedding_count(db_session) == 3  # updated in place, not duplicated


def test_embeds_only_the_given_movies(db_session, embedded_texts) -> None:
    movies = add_movies(db_session, ["Alien", "Aliens", "Heat"])

    report = embed_movies(db_session, [movies[0].id])

    assert report.embedded == 1
    assert embedding_count(db_session) == 1


def test_neighbors_finds_the_movie_by_approximate_title_and_excludes_it(
    db_session, embedded_texts
) -> None:
    add_movies(db_session, ["Interstellar", "Gravity", "The Martian", "Heat"])
    embed_movies(db_session)

    movie = find_movie(db_session, "interstelar")  # typo and lower case
    assert movie is not None and movie.title == "Interstellar"
    db_session.execute(
        update(Movie).where(Movie.title == "Heat").values(original_title="Fogo Contra Fogo")
    )
    db_session.commit()
    assert find_movie(db_session, "fogo contra fogo").title == "Heat"  # original title

    results = nearest(db_session, movie, k=10)

    titles = [neighbor.title for neighbor in results]
    assert sorted(titles) == ["Gravity", "Heat", "The Martian"]  # all others, not itself
    similarities = [neighbor.similarity for neighbor in results]
    assert similarities == sorted(similarities, reverse=True)
