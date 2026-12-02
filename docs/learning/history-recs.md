# Recommendations from history: notes from Phase 8

`GET /rec/me/recommendations`. Code: `services/recommender/src/recommender/history.py`.

## The taste vector

Each watched movie gets a weight (spec §6.3):

| History entry | Weight |
|---|---|
| rated r stars | r − 2.75 (5★ → 2.25, 3★ → 0.25, 2.5★ → −0.25, 0.5★ → −2.25) |
| liked | +0.5 on top |
| watched, not rated | 0.25 |

taste = normalize(Σ wᵢ · vᵢ). A negative weight subtracts a movie's direction, so a film
rated low pushes its neighbours down the list. On the 30-movie test catalog, rating *Alien*
1★ moves the other three horror films from ranks 17 / 14 / 22 to 26 / 24 / 25 (out of 27).

## The problem: every sum points at the middle of the catalog

The first version followed the spec literally. With the real export (157 watched, 156
positive weights) the "because you liked" rows looked right, but the main list did not:

> Frontier(s), Irreversible, Holy Motors, Prey, The Air I Breathe, Bird on a Wire, Closer,
> Gone Baby Gone, Dark City, Thelma & Louise

Four of those ten are also in the top 10 for a search near the **average of the whole
catalog**. They are "hubs": movies close to the centre of everything, not to this user.

Why: E5 vectors are **anisotropic**. They all share one large common direction. The average
of the ~10k catalog vectors has length **0.913** (it would be 1.0 if every vector were
identical, ~0 if they pointed everywhere). A weighted sum of 157 such vectors keeps that
shared part and averages away most of the rest: the taste vector had cosine **0.997** with
the catalog mean.

## The fix: mean-centering

Subtract the catalog mean μ from every vector before summing:
taste = normalize(Σ wᵢ · (vᵢ − μ)). What is left is what makes these films different from
any film. Same history:

> Once Upon a Time in America, I Stand Alone, In the Heat of the Night, Pain and Glory,
> Malcolm X, Irreversible, Do the Right Thing, A Bronx Tale, The Room Next Door, Rising Sun

0 of 10 in common with the catalog-mean list.

**The stored vectors and the HNSW index stay as they are.** For unit vectors v, the search
ranks by v · t. Since v · t = (v − μ) · t + μ · t, and μ · t is the same number for every
movie, ranking by v · t is ranking by (v − μ) · t. Searching the normal index with the
centered taste vector gives the centered ranking.

The side effect: the cosine between a movie and the centered taste vector is small (~0.2),
because the shared direction is gone. It is only useful for ordering, so the "For you" grid
does not show a "% similar" bar. The "because you liked" rows use one movie's own vector
(no averaging, no hub problem) and keep the bar.

μ comes from pgvector's `avg(embedding)` on every request (~30 ms for 10k vectors), so a
growing catalog never leaves it stale.

## A small popularity bonus (Phase 9)

The evaluation ([evaluation.md](evaluation.md)) hides some of the films a user loved and
checks whether the list finds them. Adding `0.005 · log(1 + votes)` to each score kept the
same hit rate on 100 TMDB lists, ranked the first hit higher (MRR 0.193 → 0.214) and
helped the real history most (60% → 80% Hit@10). Why so small: among the nearest films
the scores differ by only a few hundredths, and log(1 + votes) goes from ~5.3 (200 votes)
to ~10.5 (35k votes), so 0.005 moves a film by at most ~0.026, enough to break near-ties,
not to rank by popularity. Same history, top 10 now:

> Once Upon a Time in America, Pain and Glory, In the Heat of the Night, Irreversible,
> Léon: The Professional, I Stand Alone, Malcolm X, A Bronx Tale, Changeling, Do the Right Thing

The search fetches 50 candidates instead of k, so the bonus can lift a film from just
below the cut. The "because you liked" rows keep pure similarity: on franchises the bonus
made "similar to X" worse.

## Latency

| History | Median | Max |
|---|---|---|
| 157 films (real export), HTTP | 107 ms | 135 ms (p95) |
| 1,000 random films, `for_user()` | 217 ms | 251 ms |

For 1,000 films the time goes to reading and decoding the 1,000 vectors (~86 ms), the
catalog mean (~30 ms) and six vector searches (~12 ms each).
