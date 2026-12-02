"""What the evaluation runs on: the catalog, real histories, TMDB lists and collections,
and the free-text queries."""

import json
import tomllib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from common.config import get_settings
from common.models import Movie, MovieEmbedding, UserMovie
from recommender.evaluation.rank import Catalog, Entry

DATA = Path(__file__).parent / "data"
# A real history needs this many 4★+ films to hide 20% of them and keep the rest.
MIN_LOVED = 10
LOVED = 4.0


def load_catalog(session: Session) -> tuple[Catalog, list[Movie]]:
    """Every movie with a vector for the product's model, ordered by id.

    The same movies are used for every model and template, so the numbers compare.
    """
    movies = list(
        session.scalars(
            select(Movie)
            .join(MovieEmbedding, MovieEmbedding.movie_id == Movie.id)
            .where(MovieEmbedding.model_name == get_settings().embedding_model)
            .order_by(Movie.id)
        )
    )
    catalog = Catalog(
        movie_ids=[m.id for m in movies],
        tmdb_ids=[m.tmdb_id for m in movies],
        titles=[m.title for m in movies],
        votes=np.array([m.vote_count for m in movies], np.float64),
        vote_average=np.array([m.vote_average for m in movies], np.float64),
        directors=[list(m.directors) for m in movies],
    )
    return catalog, movies


@dataclass
class History:
    entries: list[Entry]  # every watched movie in the catalog
    loved: list[int]  # rows rated 4★ or more: the ones that may be hidden


def real_histories(session: Session, catalog: Catalog) -> list[History]:
    """Imported Letterboxd histories with at least MIN_LOVED films rated 4★ or more."""
    row_of = {movie_id: row for row, movie_id in enumerate(catalog.movie_ids)}
    by_user: dict = {}
    rows = session.execute(
        select(
            UserMovie.user_id,
            UserMovie.movie_id,
            UserMovie.rating,
            UserMovie.liked,
            UserMovie.watched_date,
        ).where(UserMovie.watched, UserMovie.movie_id.is_not(None))
    )
    for user_id, movie_id, rating, liked, watched_date in rows:
        if movie_id in row_of:
            by_user.setdefault(user_id, {})[movie_id] = Entry(
                row_of[movie_id], rating, liked, watched_date
            )
    histories = []
    for entries in by_user.values():
        loved = [e.row for e in entries.values() if e.rating is not None and e.rating >= LOVED]
        if len(loved) >= MIN_LOVED:
            histories.append(History(list(entries.values()), loved))
    return histories


@dataclass
class TmdbData:
    lists: list[tuple[str, list[int]]]  # (name, rows)
    collections: list[list[int]]  # rows, oldest first


def tmdb_data(catalog: Catalog) -> TmdbData:
    """Lists and collections from data/tmdb.json (ingestion's `eval-data`), as rows."""
    raw = json.loads((DATA / "tmdb.json").read_text(encoding="utf-8"))

    def rows(tmdb_ids: list[int]) -> list[int]:
        return [catalog.row_of_tmdb[t] for t in tmdb_ids if t in catalog.row_of_tmdb]

    lists = [(entry["name"], rows(entry["tmdb_ids"])) for entry in raw["lists"]]
    collections = [rows(entry["tmdb_ids"]) for entry in raw["collections"]]
    return TmdbData(
        lists=[(name, items) for name, items in lists if len(items) >= 5],
        collections=[items for items in collections if len(items) >= 2],
    )


@dataclass
class TextQuery:
    row: int
    en: str
    pt: str


def text_queries(catalog: Catalog) -> list[TextQuery]:
    raw = tomllib.loads((DATA / "text_queries.toml").read_text(encoding="utf-8"))["query"]
    return [
        TextQuery(catalog.row_of_tmdb[q["tmdb_id"]], q["en"], q["pt"])
        for q in raw
        if q["tmdb_id"] in catalog.row_of_tmdb
    ]
