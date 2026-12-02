# "Similar to X": notes from Phase 4

`POST /rec/similar`, full catalog (9,998 movies, template v3). Code:
`services/recommender/src/recommender/similar.py` and `repository.py`.

## One seed

*Interstellar*: Star Trek, Mission to Mars, WALL·E, 2001: A Space Odyssey, Independence Day,
65, Passengers, The Midnight Sky, Silent Running, Star Trek IV. Scores 0.920 → 0.911.

With `max_runtime_min: 120`, still 10 results (all ≤ 120 min): the long ones drop out and
*Battlefield Earth*, *Enemy Mine*, *In Time* come in.

## Two seeds: RRF vs centroid (*Toy Story* + *Alien*)

| # | `rrf` | `centroid` |
|---|---|---|
| 1 | Enemy Mine | Prometheus |
| 2 | Toy Story 2 | Alien: Covenant |
| 3 | Alien: Covenant | Pitch Black |
| 4 | Toy Story 3 | Toy Story 2 |
| 5 | Prometheus | Enemy Mine |
| 6 | Toy Story 4 | Ratchet & Clank |
| 7 | Aliens | Lightyear |
| 8 | Toy Story 5 | The Chronicles of Riddick |
| 9 | Pitch Black | Dinosaur |
| 10 | Meet the Robinsons | Star Trek II: The Wrath of Khan |

- **RRF** alternates the two neighbourhoods: 4 Toy Story films, 3 Alien films. *Enemy Mine*
  comes first because it is in **both** lists (an alien and a human stranded together),
  and RRF rewards that more than being first in one list.
- **Centroid** lands between the two, as expected: animated or family sci-fi (*Ratchet &
  Clank*, *Lightyear*, *Dinosaur*) and the Alien side dominates. It finds "the movie that is
  a bit of both", RRF gives "some of each". Neither is wrong; they answer different
  questions.
- RRF scores (~0.015–0.020) only order the results; they are not similarities.

## Popularity prior: why the default weight is 0

The spec proposed `score = similarity + 0.02 * log(1 + vote_count)`, to keep obscure movies
from crowding the top. Measured on the 50 nearest movies of three seeds:

| Seed | Similarity, 1st → 50th | Prior with w = 0.02, min → max |
|---|---|---|
| Interstellar | 0.920 → 0.901 (spread 0.02) | 0.123 → 0.199 (spread 0.08) |
| Parasite | 0.919 → 0.876 (spread 0.04) | 0.119 → 0.186 (spread 0.07) |
| Toy Story | 0.937 → 0.876 (spread 0.06) | 0.121 → 0.194 (spread 0.07) |

E5 squeezes similarities into a narrow band (see embeddings.md), so the prior's spread is
larger than the similarity's: the ranking would become "most voted first". The catalog is
already only movies with ≥ 200 votes, so obscure noise is limited anyway. The API ranks by
similarity only.

**Phase 9 result** ([evaluation.md](evaluation.md), [eval-results](../eval-results.md)): on
TMDB franchises, even w = 0.005 lowered how often a sequel reaches the top 10 (91.2% →
89.9%; w = 0.01: 81.7%), so "similar to X" keeps w = 0. The For You list uses w = 0.005,
where it helped ([history-recs.md](history-recs.md)).

## Speed

- p95 13 ms for one seed, 22 ms for two seeds with a runtime filter (100 requests each, on
  a laptop, logged by the service). The first request after a start takes ~150–200 ms.
- `EXPLAIN ANALYZE` with the runtime filter: `Index Scan using
  ix_movie_embeddings_embedding_hnsw`, 77 rows read to return 50, 8.7 ms. The filter is
  checked on the index's candidates; `hnsw.iterative_scan` keeps walking the graph until
  enough rows pass, so strict filters still return k results.

## Notes

-
