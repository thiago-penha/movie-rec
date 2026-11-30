"""Fixtures shared by the recommender's API tests.

fixtures/catalog_30.json holds 30 movies from the dev catalog with their real vectors
(template v3, multilingual-e5-small), so the tests check real neighbourhoods without
downloading the model. Groups: space sci-fi, Toy Story & Pixar-like animation, the
Alien films and other monsters, mob films, plus a few unrelated ones.
"""

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from common.config import get_settings
from common.models import LetterboxdImport, Movie, MovieEmbedding, User, UserMovie

FIXTURE = Path(__file__).parent / "fixtures" / "catalog_30.json"


@pytest.fixture
def ids(db_session) -> dict[str, int]:
    """Load the fixture catalog; return {title: movie id}."""
    ids = {}
    for row in json.loads(FIXTURE.read_text(encoding="utf-8")):
        vector = row.pop("embedding")
        movie = Movie(**row, overview="")
        db_session.add(movie)
        db_session.flush()
        db_session.add(
            MovieEmbedding(
                movie_id=movie.id,
                model_name=get_settings().embedding_model,
                text_version="v3",
                embedding=vector,
                embedded_text_hash="fixture",
            )
        )
        ids[movie.title] = movie.id
    db_session.commit()
    return ids


@pytest.fixture
def ana(db_session) -> tuple[str, User]:
    """A user registered through the real api service: its token must work here too."""
    from api.auth import limiter
    from api.main import app as api_app

    limiter.reset()
    response = TestClient(api_app).post(
        "/api/auth/register",
        json={"email": "ana@example.com", "password": "correct horse", "display_name": "Ana"},
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"], db_session.scalar(select(User))


@pytest.fixture
def add_history(db_session):
    """add_history(user, movie_id, watched=..., rating=..., liked=..., watched_date=...)"""

    def add(
        user: User,
        movie_id: int,
        *,
        watched: bool = True,
        rating: float | None = None,
        liked: bool = False,
        watched_date: date | None = None,
    ) -> None:
        letterboxd_import = db_session.scalar(select(LetterboxdImport)) or LetterboxdImport(
            user_id=user.id, filename="export.zip"
        )
        db_session.add(letterboxd_import)
        db_session.flush()
        db_session.add(
            UserMovie(
                user_id=user.id,
                import_id=letterboxd_import.id,
                lb_name=f"movie {movie_id}",
                lb_uri=f"https://boxd.it/{movie_id}",
                watched=watched,
                in_watchlist=not watched,
                rating=rating,
                liked=liked,
                watched_date=watched_date,
                movie_id=movie_id,
                match_status="matched",
            )
        )
        db_session.commit()

    return add
