import pytest
from fastapi.testclient import TestClient

from api.main import app
from common.models import Movie

client = TestClient(app)


@pytest.fixture
def catalog(db_session) -> None:
    # (title, original title, votes): enough to check the ordering rules.
    for tmdb_id, (title, original, votes) in enumerate(
        [
            ("Interstellar", "Interstellar", 42_000),
            ("The Internship", "The Internship", 4_000),
            ("Interview with the Vampire", "Interview with the Vampire", 6_000),
            ("Interno", "Interno", 300),  # prefix match with few votes
            ("Winter's Bone", "Winter's Bone", 9_000),  # "inter" only inside a word
            ("The Matrix", "The Matrix", 26_000),
            ("Marriage Italian Style", "Matrimonio all'italiana", 300),
            ("Inception", "Inception", 38_000),
            ("City of God", "Cidade de Deus", 8_000),
            ("100% Wolf", "100% Wolf", 300),
            ("100 Rifles", "100 Rifles", 300),
        ],
        start=1,
    ):
        db_session.add(
            Movie(
                tmdb_id=tmdb_id,
                title=title,
                original_title=original,
                year=2000,
                overview="",
                original_language="en",
                popularity=1.0,
                vote_average=7.0,
                vote_count=votes,
                poster_path=f"/poster{tmdb_id}.jpg",
            )
        )
    db_session.commit()


def search(q: str, **params) -> list[str]:
    response = client.get("/api/movies/search", params={"q": q, **params})
    assert response.status_code == 200, response.text
    return [hit["title"] for hit in response.json()]


def test_prefix_matches_come_first_most_voted_first(catalog) -> None:
    results = search("inter")

    assert results[0] == "Interstellar"
    # A title word starting with "inter" is a prefix; "Winter" only contains it, so it
    # comes after every prefix match, even with more votes than some of them.
    assert results.index("Winter's Bone") > results.index("Interno")
    assert results.index("The Internship") < results.index("Interno")
    assert "Inception" not in results


def test_a_later_word_counts_as_a_prefix(catalog) -> None:
    # Found in the browser: "The Matrix" lost to a little-voted original title
    # starting with "Matri".
    assert search("matri")[:2] == ["The Matrix", "Marriage Italian Style"]


def test_exact_title_beats_more_voted_prefix_matches(catalog) -> None:
    assert search("interno")[0] == "Interno"


def test_typos_and_original_titles_are_found(catalog) -> None:
    assert search("interstelar")[0] == "Interstellar"
    assert search("cidade de deus")[0] == "City of God"


def test_like_wildcards_in_the_query_are_literal(catalog) -> None:
    # Unescaped, "%" and "_" would match every title. (Queries without letters or digits,
    # so the trigram fallback, which ignores symbols, cannot match anything either.)
    assert search("%") == ["100% Wolf"]
    assert search("_") == []


def test_hits_have_a_thumbnail_url_and_the_limit_applies(catalog) -> None:
    response = client.get("/api/movies/search", params={"q": "inter", "limit": 2})

    hits = response.json()
    assert len(hits) == 2
    assert hits[0]["poster_url"] == "https://image.tmdb.org/t/p/w92/poster1.jpg"


def test_query_is_validated(migrated_db) -> None:
    assert client.get("/api/movies/search", params={"q": ""}).status_code == 422
    assert client.get("/api/movies/search", params={"q": "a" * 101}).status_code == 422
    assert client.get("/api/movies/search", params={"q": "a", "limit": 21}).status_code == 422
