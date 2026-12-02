"""Evaluation data from TMDB for Phase 9 (spec §7.6): public user lists and collections.

- **Lists as synthetic users.** A list someone curated on TMDB ("Neo-noir", "Films that
  made me cry") is one coherent taste, like a user's history without ratings. The
  evaluation hides part of each list and checks whether the recommender finds it.
- **Collections as "similar to X" cases.** The films of a franchise should be near each
  other: weak ground truth, but objective.

Only movies already in the catalog are kept, so the file does not depend on later imports.
`python -m ingestion.cli eval-data` prints the JSON; `make eval-data` saves it next to the
evaluation code, where it is committed so every run uses the same users.
"""

import asyncio
import json
import logging
import random
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from common.models import Movie
from ingestion.ingest import tmdb_token
from ingestion.tmdb_client import TmdbClient

logger = logging.getLogger(__name__)

SEED = 9  # fixed: the same discovery movies, so the same lists, on every run
# Lists are found through the movies they contain: page 1 of the lists of these movies,
# drawn from the 3,000 most voted (obscure films are rarely in curated lists).
DISCOVERY_POOL = 3000
DISCOVERY_MOVIES = 300
# Bigger lists are dumps ("All dual audio movies", "radarr"), not one person's taste.
LIST_SIZE = (20, 150)
# Lists that are a catalog, not a taste, seen in the first fetch: numbered chunks of one
# dump ("ZEX 07".."ZEX 33"), streaming catalogs by genre, media-server automation, weekly
# charts, a studio's releases, a year. Matched on the name, case-insensitively.
NOT_A_TASTE = re.compile(
    r"\b(zex|mitx) \d|paramount\+|disney\+|prime video|netflix|hulu|nuvio|jellyseerr|radarr"
    r"|\bplex\b|1080p|\bdub|popular movies|trending|\bnew\b.*movies|movies ?(in )?\d{4}"
    r"|in theatres|this.week|buena vista|^\s*\d{4}\s*$",
    re.IGNORECASE,
)
MIN_IN_CATALOG = 15  # enough to hide 20% and still keep a history
MAX_LISTS = 100
MAX_OVERLAP = 0.7  # Jaccard; near-copies of one list count once
# Most voted movies checked for a collection: franchises are mostly among them.
COLLECTION_POOL = 2000


def jaccard(a: set[int], b: set[int]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def pick_lists(
    candidates: list[tuple[int, str, list[int]]], catalog: set[int]
) -> list[dict[str, Any]]:
    """Taste lists with enough catalog movies, near-copies dropped, at most MAX_LISTS.

    candidates: (list id, name, TMDB movie ids), in the order to consider them.
    """
    kept: list[dict[str, Any]] = []
    for list_id, name, movies in candidates:
        if NOT_A_TASTE.search(name):
            continue
        in_catalog = list(dict.fromkeys(m for m in movies if m in catalog))  # dedupe, keep order
        if len(in_catalog) < MIN_IN_CATALOG:
            continue
        if any(jaccard(set(in_catalog), set(k["tmdb_ids"])) > MAX_OVERLAP for k in kept):
            continue
        kept.append({"id": list_id, "name": name, "tmdb_ids": in_catalog})
        if len(kept) == MAX_LISTS:
            break
    return kept


async def _lists(
    tmdb: TmdbClient, discovery: list[int], catalog: set[int], rng: random.Random
) -> list[dict[str, Any]]:
    pages = await asyncio.gather(*(tmdb.movie_lists(t) for t in discovery), return_exceptions=True)
    names = {
        entry["id"]: entry["name"]
        for page in pages
        if not isinstance(page, BaseException)
        for entry in page
        if LIST_SIZE[0] <= entry["item_count"] <= LIST_SIZE[1]
        and not NOT_A_TASTE.search(entry["name"])  # skip fetching what pick_lists drops
    }
    ids = sorted(names)
    rng.shuffle(ids)
    # Fetch three times what we need: many lists are private now or mostly outside the catalog.
    ids = ids[: MAX_LISTS * 3]
    logger.info("%d candidate lists, fetching %d", len(names), len(ids))
    items = await asyncio.gather(*(tmdb.list_movie_ids(i) for i in ids), return_exceptions=True)
    candidates = [
        (list_id, names[list_id], movies)
        for list_id, movies in zip(ids, items, strict=True)
        if isinstance(movies, list)
    ]
    return pick_lists(candidates, catalog)


async def _collections(
    tmdb: TmdbClient, movies: list[int], catalog: set[int]
) -> list[dict[str, Any]]:
    found = await asyncio.gather(*(tmdb.collection_id(t) for t in movies), return_exceptions=True)
    ids = sorted({c for c in found if isinstance(c, int)})
    logger.info("%d collections among the %d most voted movies", len(ids), len(movies))
    parts = await asyncio.gather(
        *(tmdb.collection_movie_ids(c) for c in ids), return_exceptions=True
    )
    collections = []
    for collection_id, movie_ids in zip(ids, parts, strict=True):
        if isinstance(movie_ids, BaseException):
            continue
        in_catalog = [m for m in movie_ids if m in catalog]
        if len(in_catalog) >= 2:  # a seed and at least one film to find
            collections.append({"id": collection_id, "tmdb_ids": in_catalog})
    return collections


async def build(session: Session) -> dict[str, Any]:
    votes = dict(session.execute(select(Movie.tmdb_id, Movie.vote_count)).all())
    by_votes = sorted(votes, key=votes.get, reverse=True)
    catalog = set(votes)
    rng = random.Random(SEED)
    async with TmdbClient(tmdb_token()) as tmdb:
        lists = await _lists(
            tmdb, rng.sample(by_votes[:DISCOVERY_POOL], DISCOVERY_MOVIES), catalog, rng
        )
        collections = await _collections(tmdb, by_votes[:COLLECTION_POOL], catalog)
    logger.info("kept %d lists and %d collections", len(lists), len(collections))
    return {"lists": lists, "collections": collections}


def to_json(data: dict[str, Any]) -> str:
    """One list or collection per line: readable diffs, without one line per movie id."""
    sections = []
    for key, rows in data.items():
        body = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in rows)
        sections.append(f'  "{key}": [\n{body}\n  ]')
    return "{\n" + ",\n".join(sections) + "\n}\n"
