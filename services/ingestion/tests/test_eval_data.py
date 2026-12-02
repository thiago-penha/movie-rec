"""Choosing TMDB lists as evaluation users (pure function, no network)."""

import json

from ingestion.eval_data import MIN_IN_CATALOG, pick_lists, to_json

CATALOG = set(range(1, 1000))


def films(start: int, count: int = MIN_IN_CATALOG) -> list[int]:
    return list(range(start, start + count))


def test_pick_lists_keeps_taste_lists_with_enough_catalog_movies() -> None:
    candidates = [
        (1, "Movies I love", films(1)),
        (2, "Too few here", films(100, MIN_IN_CATALOG - 1)),
        (3, "Mostly outside the catalog", films(990, MIN_IN_CATALOG)),  # 990..1004
        (4, "Paramount+ - Thriller Movies", films(200)),  # a streaming catalog
        (5, "ZEX 12", films(300)),  # one chunk of a dump
        (6, "Movies I love (copy)", films(2)),  # 14 of 16 shared with list 1
        (7, "Neo-noir", [400, 400, *films(401)]),  # a duplicate id counts once
    ]

    kept = pick_lists(candidates, CATALOG)

    assert [k["id"] for k in kept] == [1, 7]
    assert kept[1]["tmdb_ids"] == films(400, MIN_IN_CATALOG + 1)


def test_to_json_is_valid_json_with_one_row_per_line() -> None:
    data = {"lists": [{"id": 1, "tmdb_ids": [1, 2]}, {"id": 2, "tmdb_ids": [3]}], "collections": []}

    text = to_json(data)

    assert json.loads(text) == data
    assert '    {"id": 1, "tmdb_ids": [1, 2]},' in text.splitlines()
