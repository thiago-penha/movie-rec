"""The evaluation harness (Phase 9): metrics, hold-out split and in-memory rankings."""

import random

import numpy as np
import pytest

from recommender.evaluation.metrics import evaluate, mean, reciprocal_rank, split
from recommender.evaluation.rank import Catalog, Entry, Priors, Ranker


def test_metrics_on_a_known_ranking() -> None:
    ranked = [5, 1, 7, 2] + list(range(100, 146))  # 50 items; hidden 1 at rank 2, 2 at rank 4
    hidden = {1, 2, 3, 4}

    scores = evaluate(ranked, hidden)

    assert scores == {"Hit@10": 1.0, "R@10": 0.5, "R@50": 0.5, "MRR": 0.5}
    assert reciprocal_rank(list(range(100, 160)) + [1], hidden) == 0.0  # beyond the top 50


def test_mean_averages_per_user() -> None:
    rows = [
        {"Hit@10": 1.0, "R@10": 0.2, "R@50": 1.0, "MRR": 1.0},
        {"Hit@10": 0.0, "R@10": 0.0, "R@50": 0.5, "MRR": 0.0},
    ]

    assert mean(rows) == {"Hit@10": 0.5, "R@10": 0.1, "R@50": 0.75, "MRR": 0.5}
    assert mean([])["MRR"] == 0.0


def test_split_hides_a_fifth_at_least_one_and_is_reproducible() -> None:
    assert len(split(list(range(50)), random.Random(1))) == 10
    assert len(split([7, 8], random.Random(1))) == 1
    assert split(list(range(50)), random.Random(3)) == split(list(range(50)), random.Random(3))


def unit(*xyz: float) -> np.ndarray:
    v = np.array(xyz, np.float32)
    return v / np.linalg.norm(v)


@pytest.fixture
def catalog() -> Catalog:
    """Six movies on 3 axes: 0-2 lean to x (one family), 3-5 lean to y."""
    return Catalog(
        movie_ids=[10, 11, 12, 13, 14, 15],
        tmdb_ids=[100, 101, 102, 103, 104, 105],
        titles=list("ABCDEF"),
        votes=np.array([10, 20, 30, 40, 50, 9000], np.float64),
        vote_average=np.array([7.0, 7.0, 7.0, 7.0, 7.0, 7.0]),
        directors=[["Ann"], ["Ann"], ["Bob"], ["Cid"], ["Ann"], ["Dee"]],
    )


VECTORS = np.stack(
    [
        unit(1, 0.10, 0.0),
        unit(1, 0.20, 0.0),
        unit(1, 0.15, 0.1),
        unit(0.1, 1, 0.0),
        unit(0.2, 1, 0.1),
        unit(0.3, 1, 0.2),
    ]
)


def test_taste_ranking_stays_in_the_loved_family_and_excludes_the_history(catalog) -> None:
    ranker = Ranker(catalog, VECTORS)
    history = [Entry(0, 5.0, False), Entry(1, 4.5, False)]

    ranked = ranker.taste(history, {0, 1}, 4, centered=True)

    assert ranked[0] == 2  # the last film of the x family
    assert not {0, 1} & set(ranked)


def test_a_popularity_prior_lifts_the_most_voted(catalog) -> None:
    plain = Ranker(catalog, VECTORS).similar([3], set(), 2)
    boosted = Ranker(catalog, VECTORS, priors=Priors(popularity=1.0)).similar([3], set(), 2)

    assert plain[0] == 4  # nearest to film 3
    assert boosted[0] == 5  # 9,000 votes win once the prior is large


def test_same_director_fusion_brings_in_the_directors_other_film(catalog) -> None:
    without = Ranker(catalog, VECTORS).similar([0], set(), 2)
    fused = Ranker(catalog, VECTORS, same_director=True).similar([0], set(), 2)

    assert 4 not in without  # Ann's y-family film is far from film 0 in the vectors
    assert 4 in fused  # ...but shares the director, so the fusion adds it


def test_rows_need_a_favourite(catalog) -> None:
    ranker = Ranker(catalog, VECTORS)

    assert ranker.rows([Entry(0, None, False)], {0}, 3) == []  # watched, not loved
    assert ranker.rows([Entry(0, 5.0, False)], {0}, 3)[0] in {1, 2}
