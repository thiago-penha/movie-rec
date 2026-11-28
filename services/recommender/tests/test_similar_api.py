"""POST /rec/similar against a real Postgres + pgvector, on 30 real movies.

fixtures/catalog_30.json holds 30 movies from the dev catalog with their real vectors
(template v3, multilingual-e5-small), so the tests check real neighbourhoods without
downloading the model. Groups: space sci-fi, Toy Story & Pixar-like animation, the
Alien films and other monsters, mob films, plus a few unrelated ones.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from common.config import get_settings
from common.models import Movie, MovieEmbedding
from recommender.main import app

FIXTURE = Path(__file__).parent / "fixtures" / "catalog_30.json"
client = TestClient(app)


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


def post_similar(**body) -> list[dict]:
    response = client.post("/rec/similar", json=body)
    assert response.status_code == 200, response.text
    return response.json()["results"]


def titles(results: list[dict]) -> list[str]:
    return [item["movie"]["title"] for item in results]


def test_one_seed_returns_k_movies_sorted_without_the_seed(ids) -> None:
    results = post_similar(movie_ids=[ids["Interstellar"]], k=10)

    assert len(results) == 10
    assert "Interstellar" not in titles(results)
    scores = [item["score"] for item in results]
    assert scores == sorted(scores, reverse=True)
    # The neighbourhood is real: the space films come before anything else.
    assert set(titles(results)[:3]) <= {
        "2001: A Space Odyssey", "WALL·E", "The Midnight Sky", "Mission to Mars",
        "Passengers", "Star Trek",
    }  # fmt: skip


def test_rrf_mixes_both_seed_neighbourhoods_and_centroid_differs(ids) -> None:
    seeds = [ids["Toy Story"], ids["Alien"]]

    rrf_results = post_similar(movie_ids=seeds, k=6, strategy="rrf")
    rrf_titles = titles(rrf_results)
    centroid_titles = titles(post_similar(movie_ids=seeds, k=6, strategy="centroid"))

    # rrf scores are tiny rank sums; similarity stays a real cosine for the UI.
    assert all(item["score"] < 0.05 < 0.5 < item["similarity"] for item in rrf_results)

    assert {"Toy Story 2", "Toy Story 3"} & set(rrf_titles)
    assert {"Aliens", "Alien: Covenant", "Prometheus"} & set(rrf_titles)
    assert rrf_titles != centroid_titles


def test_runtime_filter_still_returns_k_movies(ids) -> None:
    results = post_similar(movie_ids=[ids["Interstellar"]], k=10, filters={"max_runtime_min": 120})

    assert len(results) == 10
    assert all(item["movie"]["runtime_min"] <= 120 for item in results)


def test_year_and_genre_filters(ids) -> None:
    results = post_similar(
        movie_ids=[ids["Alien"]],
        k=50,
        filters={"min_year": 1980, "max_year": 2000, "exclude_genres": ["Animation"]},
    )

    assert results
    assert all(1980 <= item["movie"]["year"] <= 2000 for item in results)
    assert not any("Animation" in item["movie"]["genres"] for item in results)

    only_animation = post_similar(
        movie_ids=[ids["Alien"]], k=50, filters={"include_genres": ["Animation"]}
    )
    assert only_animation
    assert all("Animation" in item["movie"]["genres"] for item in only_animation)


def test_poster_url_is_built_from_poster_path(ids) -> None:
    movie = post_similar(movie_ids=[ids["Toy Story"]], k=1)[0]["movie"]

    assert movie["poster_url"].startswith("https://image.tmdb.org/t/p/w342/")


def test_unknown_seed_is_a_404_with_a_code(ids) -> None:
    response = client.post("/rec/similar", json={"movie_ids": [ids["Alien"], 999_999]})

    assert response.status_code == 404
    assert response.json()["code"] == "seed_not_found"


def test_request_limits_are_validated(migrated_db) -> None:
    assert client.post("/rec/similar", json={"movie_ids": []}).status_code == 422
    assert client.post("/rec/similar", json={"movie_ids": [1, 2, 3, 4, 5, 6]}).status_code == 422
    assert client.post("/rec/similar", json={"movie_ids": [1], "k": 51}).status_code == 422
