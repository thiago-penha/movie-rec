# Retrieval evaluation: how it works and how to read it (Phase 9)

`make eval` measures how well the recommender finds films people like, and compares
variants (methods, embedding models, document templates, priors). Results:
[docs/eval-results.md](../eval-results.md). Code: `services/recommender/src/recommender/evaluation/`.

## The idea: hide what someone loved, see if it comes back

We cannot ask users whether a recommendation is good, so we fake the question with data
they already gave us. Take someone's history, **hide 20% of the films they loved**, give the
recommender the other 80%, and look at its top 50: a good recommender ranks the hidden
films high, because they are the kind of film this person likes. This is a *hold-out*
test (the hidden part is "held out" of the input).

It is a proxy. A hidden film that does not come back may still have been a fine
recommendation the user simply has not seen; a film that comes back may be one they would
have found anyway. The numbers are good for **comparing variants on the same users**, not
as an absolute grade.

## The metrics

For each test user we get a ranked list and a set of hidden films. Then, averaged over
users:

| Metric | Question it answers | Example (hidden at ranks 2 and 30 of 4 hidden) |
|---|---|---|
| **Hit@10** | Did at least one hidden film reach the top 10? | 1 (rank 2 counts) |
| **Recall@10** | What share of the hidden films is in the top 10? | 1 / 4 = 25% |
| **Recall@50** | Same, in the top 50 | 2 / 4 = 50% |
| **MRR** | 1 / rank of the first hidden film (0 if none in the top 50) | 1 / 2 = 0.5 |

Hit@10 is the most intuitive ("would the first screen show something they love?"); MRR
rewards putting a hit *first*, not just somewhere in the top 10.

## The test users

| Source | Users | Strength | Bias to keep in mind |
|---|---|---|---|
| **Real history** (imported Letterboxd export) | 1 history × 10 random splits | Real ratings: the only test of the rating weights and of disliked films | One person: the numbers reflect one taste; well-known favourites make popularity look strong |
| **TMDB lists** | 100 public user lists (watchlists, "Seen", "Neo-noir", "Studio Ghibli", ...) | Many different tastes | No ratings (every film counts as liked); some lists are by theme or by person, not by taste |
| **Collections** | ~390 franchises (seed = the oldest film) | Objective ground truth for "similar to X" | Easy: sequels name the same characters in their overviews |

The lists come from `make eval-data` (ingestion, TMDB API): lists of 20–150 films found
through 300 popular movies, without streaming catalogs, media-server automation or charts
(a name filter, `NOT_A_TASTE` in `ingestion/eval_data.py`), near-copies removed. The file
is committed, so every run uses the same users. Real histories are read from the database.

## What is compared

- **Methods** (history hold-out): popularity baseline (most voted, not watched), the
  spec's taste vector, the centered taste vector (decision 025, the product), and the
  "because you liked" rows merged into one list by RRF.
- **Several seeds** ("similar to these 3 films", from the lists): centroid vs RRF.
- **Priors**: score = similarity + w_pop · log(1 + votes) + w_q · quality, swept over small
  weights (decision 020: similarity spreads only ~0.02–0.06 among the nearest films).
- **Embedding models × templates**: four 384-dim models and `multilingual-e5-base`;
  template v3 (product), v4 (no directors) and v4 + up to 3 same-director films
  (experiment 03); for the product's model also v1 (spec §6.1: title, year, cast) and
  overview only.
- **Text queries**: 12 plot descriptions in English and Portuguese (no titles); MRR of the
  described film. Shows whether a model handles Portuguese against English documents.
- **Cost**: parameters, max tokens (longer documents are cut), time to embed the catalog
  on CPU, time to embed one query.

## How it runs

- **Exact search in memory.** Every movie is scored with one matrix product, instead of the
  HNSW index in Postgres. Same ranking logic (the production weights, taste vector and RRF
  are imported), no approximate-search noise, and fast enough for many variants.
- **Vector cache.** Embedding 10k documents takes 3–30 minutes per model and template on
  CPU. Vectors are cached in `.eval-cache/` with a hash per document: later runs only embed
  what changed. Delete the folder to start over.
- **Fixed seed (9)** for every random choice: the same splits and seeds on every run.
- **Where it runs:** the ingestion container (it has the embedding models), with the
  recommender's code mounted in. No new service.
