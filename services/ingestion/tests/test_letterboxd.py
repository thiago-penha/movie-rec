"""Matching Letterboxd rows to movies: scoring rules, then the whole job with TMDB mocked."""

import json
import uuid
from functools import partial
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy import select
from tenacity import wait_none

from common import jobs
from common.models import Job, LetterboxdImport, Movie, User, UserMovie
from ingestion import letterboxd
from ingestion.letterboxd import (
    Candidate,
    best_match,
    match_import,
    match_score,
    normalize_title,
    title_similarity,
)
from ingestion.tmdb_client import BASE_URL, TmdbClient
from ingestion.worker import run_once

INTERSTELLAR = json.loads(
    (Path(__file__).parent / "fixtures" / "interstellar_details.json").read_text(encoding="utf-8")
)


# --- Title normalization and scoring (no database) -----------------------------------


def test_normalize_title_ignores_case_accents_punctuation_and_ampersands() -> None:
    assert normalize_title("Amélie") == "amelie"
    assert normalize_title("Lock, Stock & Two Smoking Barrels") == normalize_title(
        "Lock, Stock and Two Smoking Barrels"
    )
    assert normalize_title("  WALL·E ") == normalize_title("wall e")


def test_title_similarity() -> None:
    assert title_similarity("Amélie", "AMELIE") == 1.0
    assert 0.8 < title_similarity("Alien", "Aliens") < 1.0
    assert title_similarity("Alien", "Up") < 0.5


def movie(title: str, year: int | None, votes: int = 0, original: str = "") -> Candidate:
    return Candidate(
        key=hash((title, year)), titles=(title, original or title), year=year, votes=votes
    )


@pytest.mark.parametrize(
    ("name", "year", "candidate", "expected"),
    [
        ("Interstellar", 2014, movie("Interstellar", 2014), 1.0),
        ("Parasite", 2020, movie("Parasite", 2019), 0.95),  # a year apart: still the film
        ("Parasite", 2021, movie("Parasite", 2019), None),  # two years: not the film
        ("Aliens", 1979, movie("Alien", 1979), 0.909),  # close title, same year
        ("Aliens", 1986, movie("Alien", 1979), None),  # close title, other year
        ("City of God", 2002, movie("Cidade de Deus", 2002, original="Cidade de Deus"), None),
        ("Cidade de Deus", 2002, movie("City of God", 2002, original="Cidade de Deus"), 1.0),
        ("Up", None, movie("Up", 2009), 0.9),  # no year: only an identical title counts
        ("Upp", None, movie("Up", 2009), None),
        # Found on a real export: 0.8 similar to the original title, a year apart.
        ("Paper Tiger", 2026, movie("The Tank", 2025, original="Der Tiger"), None),
        ("Glass Onion", 2022, movie("Glass Onion: A Knives Out Mystery", 2022), 0.9),
        ("Glass Onion", 2021, movie("Glass Onion: A Knives Out Mystery", 2022), None),
        ("Alien", 1979, movie("Alien: Covenant", 2017), None),
        # TMDB's year-filtered search vouches for a premiere before the main release...
        ("Turtles Can Fly", 2004, Candidate(8340, ("Turtles Can Fly",), 2006, 0, True), 1.0),
        ("Turtles Can Fly", 2004, Candidate(8340, ("Turtles Can Fly",), 2006), None),
        # ...but not for a year after it: the 2021 series is not the 1974 film.
        (
            "Scenes from a Marriage",
            2021,
            Candidate(1, ("Scenes from a Marriage",), 1974, 0, True),
            None,
        ),
    ],
)
def test_match_score(name, year, candidate, expected) -> None:
    assert match_score(name, year, candidate) == expected


def test_remakes_pick_the_year_then_the_most_voted() -> None:
    dune_1984 = movie("Dune", 1984, votes=3000)
    dune_2021 = movie("Dune", 2021, votes=12000)

    assert best_match("Dune", 1984, [dune_2021, dune_1984]) is dune_1984
    assert best_match("Dune", 2021, [dune_1984, dune_2021]) is dune_2021
    assert best_match("Dune", None, [dune_1984, dune_2021]) is dune_2021


# --- The whole job ---------------------------------------------------------------------

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def add_movie(session, tmdb_id: int, title: str, year: int, votes: int = 1000) -> int:
    row = Movie(
        tmdb_id=tmdb_id,
        title=title,
        original_title=title,
        year=year,
        overview="",
        original_language="en",
        popularity=1.0,
        vote_average=7.0,
        vote_count=votes,
    )
    session.add(row)
    session.flush()
    return row.id


@pytest.fixture
def history(db_session):
    """A user, an import and its rows, plus the movies already in our catalog."""
    catalog = {
        "Interstellar": add_movie(db_session, 157336, "Interstellar", 2014),
        "Parasite": add_movie(db_session, 496243, "Parasite", 2019),
        "Amélie": add_movie(db_session, 194, "Amélie", 2001),
        "Up": add_movie(db_session, 14160, "Up", 2009),
        "Dune 1984": add_movie(db_session, 841, "Dune", 1984, votes=3000),
        "Dune 2021": add_movie(db_session, 438631, "Dune", 2021, votes=12000),
    }
    user = User(email="ana@example.com", password_hash="x", display_name="Ana")
    db_session.add(user)
    db_session.flush()
    letterboxd_import = LetterboxdImport(user_id=user.id, filename="export.zip", total_entries=10)
    db_session.add(letterboxd_import)
    db_session.flush()
    entries = [
        ("Interstellar", 2014),
        ("Parasite", 2020),  # Letterboxd a year off
        ("amelie", 2001),  # case and accent differ
        ("Up", 2009),  # a title too short for trigrams
        ("Dune", 2021),  # remake: pick the right one
        ("Cléo from 5 to 7", 1962),  # not in our catalog: found on TMDB
        ("Some Fan Edit", 2020),  # TMDB has results, none is this
        ("Nothing At All", 2020),  # TMDB has nothing
        ("Flaky Film", 2020),  # TMDB keeps failing for this one
        ("Lost Details", 2020),  # found by the search, but its details keep failing
    ]
    for i, (name, year) in enumerate(entries):
        db_session.add(
            UserMovie(
                user_id=user.id,
                import_id=letterboxd_import.id,
                lb_name=name,
                lb_year=year,
                lb_uri=f"https://boxd.it/{i}",
                watched=True,
            )
        )
    db_session.commit()
    return letterboxd_import.id, catalog


def mock_tmdb() -> None:
    def search(request: httpx.Request) -> httpx.Response:
        query = request.url.params["query"]
        if query == "Flaky Film":
            return httpx.Response(500)
        results = {
            "Cléo from 5 to 7": [
                {
                    "id": 499,
                    "title": "Cléo from 5 to 7",
                    "original_title": "Cléo de 5 à 7",
                    "release_date": "1962-04-11",
                }
            ],
            "Some Fan Edit": [
                {
                    "id": 1,
                    "title": "Some Other Movie",
                    "original_title": "X",
                    "release_date": "2020-01-01",
                }
            ],
            "Lost Details": [
                {
                    "id": 777,
                    "title": "Lost Details",
                    "original_title": "",
                    "release_date": "2020-05-01",
                }
            ],
        }.get(query, [])
        return httpx.Response(200, json={"results": results})

    respx.get(f"{BASE_URL}/search/movie").mock(side_effect=search)
    respx.get(f"{BASE_URL}/movie/777").mock(return_value=httpx.Response(500))
    cleo = INTERSTELLAR | {"id": 499, "title": "Cléo from 5 to 7", "release_date": "1962-04-11"}
    respx.get(f"{BASE_URL}/movie/499").mock(return_value=httpx.Response(200, json=cleo))


@respx.mock
async def test_the_job_matches_locally_then_on_tmdb(db_session, history, monkeypatch) -> None:
    monkeypatch.setattr(letterboxd, "tmdb_token", lambda: "t")
    # The client retries 500s with backoff; here it retries without waiting.
    monkeypatch.setattr(letterboxd, "TmdbClient", partial(TmdbClient, wait=wait_none()))
    mock_tmdb()
    import_id, catalog = history

    await match_import(db_session, import_id)

    db_session.expire_all()
    rows = {row.lb_name: row for row in db_session.scalars(select(UserMovie))}
    assert rows["Interstellar"].movie_id == catalog["Interstellar"]
    assert rows["Parasite"].movie_id == catalog["Parasite"]
    assert rows["amelie"].movie_id == catalog["Amélie"]
    assert rows["Up"].movie_id == catalog["Up"]
    assert rows["Dune"].movie_id == catalog["Dune 2021"]
    assert rows["Parasite"].match_confidence == 0.95

    cleo = db_session.scalar(select(Movie).where(Movie.tmdb_id == 499))
    assert cleo is not None  # joined the catalog
    assert rows["Cléo from 5 to 7"].movie_id == cleo.id
    assert rows["Some Fan Edit"].match_status == "ambiguous"
    assert rows["Nothing At All"].match_status == "not_found"
    assert rows["Flaky Film"].match_status == "pending"  # left for a later retry
    assert rows["Lost Details"].match_status == "pending"  # same: not a sticky "not_found"

    letterboxd_import = db_session.get(LetterboxdImport, import_id)
    assert (letterboxd_import.status, letterboxd_import.matched_entries) == ("done", 6)
    job = db_session.scalar(select(Job).where(Job.type == "embed_movies"))
    assert job.payload == {"movie_ids": [cleo.id]}  # the new film gets its vector


async def test_a_deleted_import_is_skipped(db_session) -> None:
    await match_import(db_session, uuid.uuid4())  # no error: the user deleted their data


def test_a_failed_match_shows_on_the_import_and_the_job_retries(
    db_session, history, monkeypatch
) -> None:
    def no_token() -> str:
        raise RuntimeError("TMDB_API_KEY is not set")

    monkeypatch.setattr(letterboxd, "tmdb_token", no_token)
    import_id, _ = history
    # Queued while no worker ran (e.g. it was down during the upload)...
    jobs.enqueue(db_session, "match_letterboxd_import", {"import_id": str(import_id)})

    assert run_once(db_session)  # ...and picked up when the worker runs.

    db_session.expire_all()
    letterboxd_import = db_session.get(LetterboxdImport, import_id)
    assert letterboxd_import.status == "failed"
    assert "retrying" in letterboxd_import.error
    job = db_session.scalar(select(Job))
    assert (job.status, job.attempts) == ("queued", 1)  # back in the queue, with backoff
