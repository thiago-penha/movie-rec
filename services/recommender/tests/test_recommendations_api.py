"""GET /rec/me/recommendations on the 30-movie fixture catalog (see conftest.py)."""

from datetime import date

from fastapi.testclient import TestClient

from recommender.main import app

client = TestClient(app)


def recommendations(token: str, **params) -> dict:
    response = client.get(
        "/rec/me/recommendations", params=params, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200, response.text
    return response.json()


def titles(items: list[dict]) -> list[str]:
    return [item["movie"]["title"] for item in items]


def test_recommendations_need_a_login(migrated_db) -> None:
    response = client.get("/rec/me/recommendations")

    assert (response.status_code, response.json()["code"]) == (401, "not_authenticated")


def test_without_history_both_lists_are_empty(ids, ana) -> None:
    token, _ = ana

    assert recommendations(token) == {"results": [], "because_you_liked": []}


def test_watched_movies_never_come_back_and_rows_follow_the_favourites(
    ids, ana, add_history
) -> None:
    token, user = ana
    add_history(user, ids["Interstellar"], rating=5, watched_date=date(2025, 1, 1))
    add_history(user, ids["Toy Story"], rating=4, liked=True, watched_date=date(2025, 3, 1))
    add_history(user, ids["2001: A Space Odyssey"], rating=4.5, watched_date=date(2025, 2, 1))
    add_history(user, ids["Casino"], rating=2)  # disliked: no row for it
    add_history(user, ids["Star Trek"])  # watched, no rating: excluded, no row
    add_history(user, ids["WALL·E"], watched=False)  # watchlist only: may come back
    watched = {"Interstellar", "Toy Story", "2001: A Space Odyssey", "Casino", "Star Trek"}

    body = recommendations(token, k=50)

    assert len(body["results"]) == 30 - len(watched)  # everything else, nothing watched
    assert "WALL·E" in titles(body["results"])
    scores = [item["score"] for item in body["results"]]
    assert scores == sorted(scores, reverse=True)
    # Interstellar 2.25, then Toy Story and 2001 tied at 1.75: the latest watched first.
    rows = body["because_you_liked"]
    assert [row["movie"]["title"] for row in rows] == [
        "Interstellar",
        "Toy Story",
        "2001: A Space Odyssey",
    ]
    for row in rows:
        assert len(row["results"]) == 10
        assert not watched & set(titles(row["results"]))
    assert "Toy Story 2" in titles(rows[1]["results"])[:3]


def test_rating_a_genre_low_pushes_it_down(ids, ana, add_history) -> None:
    token, user = ana
    add_history(user, ids["Interstellar"], rating=5)
    add_history(user, ids["The Godfather"], rating=5)
    other_horror = ["Alien: Covenant", "Prometheus", "The Thing"]

    def horror_ranks() -> list[int]:
        ranked = titles(recommendations(token, k=50)["results"])
        return [ranked.index(title) for title in other_horror]

    before = horror_ranks()
    add_history(user, ids["Alien"], rating=1)  # a horror film, rated low
    after = horror_ranks()

    # Every other horror film moves down the list.
    assert all(a > b for a, b in zip(after, before, strict=True)), (before, after)
