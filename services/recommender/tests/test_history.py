"""Weights and the taste vector (spec §6.3): pure functions, no database."""

import numpy as np
import pytest

from recommender.history import movie_weight, taste_vector


@pytest.mark.parametrize(
    ("rating", "liked", "expected"),
    [
        (5.0, False, 2.25),
        (3.0, False, 0.25),  # 3 stars and up pull towards the movie...
        (2.5, False, -0.25),  # ...2.5 and below push away from it
        (0.5, False, -2.25),
        (4.0, True, 1.75),  # a like adds 0.5
        (None, False, 0.25),  # watched, never rated
        (None, True, 0.75),
        (1.0, True, -1.25),  # liked but rated low: still a push away
    ],
)
def test_movie_weight(rating, liked, expected) -> None:
    assert movie_weight(rating, liked) == pytest.approx(expected)


def test_taste_vector_is_the_normalized_weighted_sum() -> None:
    a, b = np.array([1.0, 0.0]), np.array([0.0, 1.0])

    taste = taste_vector([3.0, 1.0], [a, b])

    assert np.linalg.norm(taste) == pytest.approx(1.0)
    assert taste == pytest.approx(np.array([3.0, 1.0]) / np.sqrt(10))


def test_a_negative_weight_pushes_the_taste_away_from_a_movie() -> None:
    loved, disliked = np.array([1.0, 0.0]), np.array([0.6, 0.8])

    without = taste_vector([2.0], [loved])
    with_dislike = taste_vector([2.0, -1.0], [loved, disliked])

    # Cosine with the disliked movie drops once it is rated low.
    assert with_dislike @ disliked < without @ disliked


def test_weights_that_cancel_out_give_no_taste() -> None:
    v = np.array([0.6, 0.8])

    assert taste_vector([1.0, -1.0], [v, v]) is None
