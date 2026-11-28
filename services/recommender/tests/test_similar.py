from common.models import Movie
from recommender.similar import RRF_K, rrf, with_prior


def test_rrf_sums_one_over_k_plus_rank_across_lists() -> None:
    scores = rrf([[1, 2, 3], [3, 1]])

    assert scores[1] == 1 / (RRF_K + 1) + 1 / (RRF_K + 2)
    assert scores[2] == 1 / (RRF_K + 2)
    assert scores[3] == 1 / (RRF_K + 3) + 1 / (RRF_K + 1)


def test_rrf_prefers_a_movie_high_in_both_lists_over_a_winner_of_one() -> None:
    # 2 is 2nd in both lists; 1 and 3 are 1st in one list and absent from the other.
    scores = rrf([[1, 2], [3, 2]])

    assert max(scores, key=scores.get) == 2


def test_prior_weight_zero_keeps_similarity_order_and_a_large_one_favours_votes() -> None:
    niche = Movie(id=1, vote_count=100)
    popular = Movie(id=2, vote_count=40_000)
    candidates = [(niche, 0.92), (popular, 0.90)]

    assert [result.movie.id for result in with_prior(candidates, 0.0)] == [1, 2]
    # log(1 + 40000) - log(1 + 100) = 6.0, so 0.02 adds 0.12: far more than the 0.02 gap.
    boosted = with_prior(candidates, 0.02)
    assert [result.movie.id for result in boosted] == [2, 1]
    # The prior changes the order, never the similarity the UI shows.
    assert [result.similarity for result in boosted] == [0.90, 0.92]
