"""Ranking metrics and the hold-out split (spec §7.6).

A "user" here is a set of movies they liked. We hide some of them, ask the recommender for
a ranked list from the rest, and check where the hidden ones land:
- Hit@10: did at least one hidden movie make the top 10? (1 or 0 per user)
- Recall@k: what share of the hidden movies is in the top k?
- MRR (mean reciprocal rank): 1 / rank of the first hidden movie in the top 50, else 0.
  Rewards putting a hit first (1.0) much more than tenth (0.1).
Every number is averaged over users, so a user with 100 hidden movies counts as much as
one with 3.
"""

import random
from collections.abc import Sequence

MRR_DEPTH = 50
HOLDOUT_FRACTION = 0.2
METRICS = ("Hit@10", "R@10", "R@50", "MRR")


def hit_rate(ranked: Sequence[int], hidden: set[int], k: int) -> float:
    return float(any(item in hidden for item in ranked[:k]))


def recall(ranked: Sequence[int], hidden: set[int], k: int) -> float:
    return len(set(ranked[:k]) & hidden) / len(hidden)


def reciprocal_rank(ranked: Sequence[int], hidden: set[int], k: int = MRR_DEPTH) -> float:
    for rank, item in enumerate(ranked[:k], start=1):
        if item in hidden:
            return 1 / rank
    return 0.0


def evaluate(ranked: Sequence[int], hidden: set[int]) -> dict[str, float]:
    return {
        "Hit@10": hit_rate(ranked, hidden, 10),
        "R@10": recall(ranked, hidden, 10),
        "R@50": recall(ranked, hidden, 50),
        "MRR": reciprocal_rank(ranked, hidden),
    }


def mean(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    """Per-metric average over users (empty input: zeros)."""
    return {m: sum(row[m] for row in rows) / len(rows) if rows else 0.0 for m in METRICS}


def split(eligible: Sequence[int], rng: random.Random) -> set[int]:
    """The movies to hide: HOLDOUT_FRACTION of `eligible`, at least one.

    `eligible` are the movies we may hide (for a real history, the ones rated 4★ or more:
    a recommender should find what the user loved, not what they disliked).
    """
    count = max(1, round(len(eligible) * HOLDOUT_FRACTION))
    return set(rng.sample(sorted(eligible), count))
