# Experiment 02: do people's names cluster neighbours by country?

*November 2026, Phase 3. Model `intfloat/multilingual-e5-small`, template v2, full catalog
(9,998 movies). Result: yes, mostly through names that merely look alike. Template v3 drops
the cast (decision 019).*

## What we noticed

After switching to v2 ([experiment 01](experiment-01-document-template.md)), the neighbours
of non-US movies came mostly from the same country: *Parasite* returned eight Korean films,
*City of God* three Brazilian ones, *The Godfather* two Italian ones.

## Hypotheses

The country can reach the vector in three ways:

1. **The same people.** Song Kang-ho is in 12 of the 129 Korean films. Sharing an actor or
   director is a real, useful link (the planned director/actor rows are built on it).
2. **Names that look alike.** The model splits names into sub-word tokens. "Lee", "Kim" and
   "Park" appear across many different Korean films, so their documents look alike even
   when nobody is shared. This says nothing about the movie: it is a bias.
3. **Places in the text.** About a third of each country's movies name the country or a
   city in their keywords or overview (*Parasite*: "seoul, south korea"). That is content.

## Method

- **Variants:** v2 (the stored vectors), v2 without cast, v2 without cast and directors.
  Everything else is the same.
- **For each variant:** the 10 nearest neighbours of every movie, exact (in memory).
- **Numbers:**
  - *share a country:* share of the neighbours that share at least one production country
    (`movies.countries`) with the movie. *Chance* is the same share for random pairs. Shown
    for all movies and for non-US movies only: 74% of the catalog is US, so "all" is
    high by default and hides the effect.
  - *per country:* share of neighbours from the same country, divided by that country's share
    of the catalog. ×1 means no clustering.
  - Two quality checks, so that we do not "fix" the bias by breaking something else:
    *share a director* and *genre overlap* (Jaccard: shared genres / all genres of the pair).
- **To separate 1 from 2:** for the v2 vectors, the share of same-country neighbours that
  share **no** person (director or top-5 cast) with the movie (SQL below).
- **Probes:** *Parasite*, *City of God*, *The Godfather*, *Amélie*, *Spirited Away*,
  *Interstellar* (a US control).
- Script: [experiments/02_country_clustering.py](experiments/02_country_clustering.py).

## Results

| Variant | Share a country, non-US (chance 9.7%) | Share a country, all (chance 58.4%) | Share a director | Genre overlap |
|---|---|---|---|---|
| v2 | **59.4%** | 83.4% | 10.2% | 0.51 |
| v2 without cast | 45.3% | 77.0% | **12.3%** | 0.53 |
| v2 without cast or directors | 31.8% | 71.4% | 2.4% | **0.56** |

Neighbours from the same country, as a multiple of chance:

| Country (movies) | v2 | without cast | without cast or directors |
|---|---|---|---|
| KR (129) | ×54 | ×32 | ×11 |
| IN (88) | ×34 | ×15 | ×8 |
| BR (52) | ×34 | ×21 | ×16 |
| MX (72) | ×20 | ×15 | ×11 |
| JP (394) | ×18 | ×15 | ×10 |
| ES (273) | ×12 | ×8 | ×4 |
| IT (502) | ×10 | ×9 | ×5 |
| FR (1233) | ×3.6 | ×2.7 | ×2.1 |
| DE (632) | ×2.5 | ×2.3 | ×1.8 |
| GB (1509) | ×1.8 | ×1.8 | ×1.6 |
| US (7399) | ×1.2 | ×1.2 | ×1.1 |

Same-country neighbours (v2) that share **no** person with the movie:
KR 70%, BR 67%, FR 64%, JP 62%, IT 51%.

Top 8 neighbours:

| Probe | v2 | Without cast | Without cast or directors |
|---|---|---|---|
| *Parasite* | 8 Korean films (**Memories of Murder**, I Saw the Devil, **The Host**, ...) | No Other Choice, **Memories of Murder**, **Mickey 17**, **Mother**, Sympathy for Mr. Vengeance, The Air I Breathe, **Okja**, Pandora | No Other Choice, Cheap Thrills, The Occupant, Heathers, Digger, The Yellow Sea, I Care a Lot, Rocco and His Brothers |
| *City of God* | Elite Squad, American Gangster, District 13, Brick Mansions, The Secret Agent, The Second Mother, ... | Elite Squad, Hobo with a Shotgun, Frontier(s), Irreversible, The Man Who Copied, End of Watch, Sin City, Boyz n the Hood | The Man Who Copied, Boyz n the Hood, Menace II Society, Elite Squad, King of New York, Miller's Crossing, Trash, Get Rich or Die Tryin' |
| *The Godfather* | Part II, III, The Irishman, Accattone, At War for Love, The Family, The Outsiders, Casino | Part III, II, The Irishman, The Cotton Club, A Bronx Tale, Accattone, Gomorrah, The Best of Youth | Part III, II, The Best of Youth, 22 Bullets, Road to Perdition, The Equalizer 3, Rocco and His Brothers, A Bronx Tale |
| *Amélie* | 7 French films (A Very Long Engagement, Delicacy, The 400 Blows, ...) | A Very Long Engagement, The Party 2, Crush, Paris 13th District, The Party, A Perfect Plan, Vanilla Sky, Heartbeats | The Party 2, The Party, Crush, French Kiss, Enchanted, Heartbeats, The Dreamers, Angel-A |
| *Spirited Away* | Totoro, Howl's Moving Castle, A Letter to Momo, Maquia, Bubble, Dark Water, Kiki, Princess Kaguya | Totoro, Kiki, A Letter to Momo, Castle in the Sky, Howl's Moving Castle, Dark Water, Monster, When Marnie Was There | A Letter to Momo, Totoro, Bubble, **The Nutcracker and the Four Realms**, Hotarubi no Mori e, **Barbie and the Secret Door**, **Miraculous**, The Boy and the Beast |
| *Interstellar* | Star Trek, The Tomorrow War, Dune, Avengers: Infinity War, Avengers: Endgame, Armageddon, Mission to Mars, Passengers | Star Trek, Mission to Mars, **WALL·E**, **2001: A Space Odyssey**, Independence Day, 65, Passengers, **The Midnight Sky** | Mission to Mars, The Wandering Earth II, Passengers, 65, **2001: A Space Odyssey**, **The Midnight Sky**, Prometheus, The Cloverfield Paradox |

Bold, per row:
- *Parasite*: films by Bong Joon-ho, the director of *Parasite*. None is left once the
  directors are removed.
- *Spirited Away*: bad neighbours, which appear only once the directors are removed.
- *Interstellar*: reflective sci-fi, missing from v2's top 8 (where the blockbusters are).

## What the results say

- **The bias is real and large.** For non-US movies, 59% of neighbours share a country,
  six times chance. For Korean films it is ×54.
- **Names cause more than half of it.** Removing all names takes non-US from 59.4% to 31.8%
  (chance 9.7%): 56% of the excess goes away. Cast and directors contribute about equally
  (−14 points each).
- **Mostly names that look alike, not the same people (hypothesis 2).** 70% of the Korean
  neighbours share nobody with the movie. So the vector learnt "this cast sounds Korean",
  which says nothing about the film.
- **What is left is content (hypothesis 3).** Without any name, Korean films are still ×11:
  the overviews and keywords name Seoul, Busan, Korean history. That part is legitimate.
- **Cast and directors are not the same kind of signal:**
  - *Without cast*, quality looks **better**: genre overlap goes up, *Interstellar* finally
    finds *2001*, *WALL·E*, *The Midnight Sky* (instead of *Avengers*), and *The Godfather*
    finds *Gomorrah* and *A Bronx Tale*. Same-director neighbours go up (10.2% → 12.3%):
    with the cast gone, the director carries more weight.
  - *Without directors too*, some probes break: *Spirited Away* gets *Barbie* and
    *Miraculous*, because "Miyazaki" was what tied the Ghibli films together.
    *Parasite* gets good thematic neighbours from other countries (*The Occupant*,
    *I Care a Lot*: class and con stories), but loses Bong Joon-ho's own films.
- **Interpretation (a guess, not proven):** a director shapes a film's style, so
  "same director" is a useful neighbour. Five actor names mostly add noise: the country,
  and for Hollywood movies "famous stars", which pulls blockbusters together.

## Possible fixes

| # | Fix | Effect | Cost |
|---|---|---|---|
| A | **Template v3: drop the cast** from the document, keep directors. Cast stays a column. | Non-US country share 59% → 45%; probes better or equal; director links kept. | Change one line + tests, re-embed (~9 min). |
| B | Drop cast and directors. | Least country bias (32%), but Ghibli and auteur neighbours break. | Same as A. |
| C | Keep names in the vector; at ranking time, give an explicit bonus for a **shared** director or actor (exact match, not "sounds alike"). | Keeps hypothesis 1 (real links) without hypothesis 2 (noise). Pairs well with A. | Recommender phase, a few lines in the score. |
| D | Diversity at ranking time (for example, at most N movies from one country in the top 10, or MMR: penalise candidates too similar to the ones already picked). | Hides the bias in the results without removing it from the vector. | Recommender phase. |

**Decision: A** (template v3, `ingestion/documents.py`). It removes the noise at its source
and the probes say it does not hurt. C is only a reranking bonus: it reorders the top ~50
movies similar to X, so a McConaughey film that is not already close to *Interstellar*
never gets in just because he is in it. C was dropped: the planned "directors and actors
you love" rows (spec §14.1) already recommend by shared people. D can wait: with A, the
remaining country signal comes from content, and the explore mode already lets the user ask
for other countries.

## Limits

- Same as experiment 01: proxy numbers and six probes, no ground truth. Phase 9 (hold-out of
  the Letterboxd history) should re-check v2 vs v3.
- Production countries are a rough label: *City of God* is BR/FR/DE because of co-producers.
- The "no shared person" share only uses the top-5 cast: two films can share a sixth actor.

## Reproduce

```bash
docker compose run --rm -T ingestion python - \
    < docs/learning/experiments/02_country_clustering.py   # ~30 min
```

Same-country neighbours that share no person (run on the stored v2 vectors before the
switch to v3; on v3 vectors it measures v3 instead):

```sql
with src as (
  select m.id, c, m.directors || m.top_cast as people, e.embedding
  from movies m join movie_embeddings e on e.movie_id = m.id, unnest(m.countries) c
  where c in ('KR','JP','IT','FR','BR')
), nb as (
  select s.c, n.countries, s.people && n.people as shares_person
  from src s cross join lateral (
    select m2.countries, m2.directors || m2.top_cast as people
    from movie_embeddings e2 join movies m2 on m2.id = e2.movie_id
    where e2.movie_id <> s.id order by e2.embedding <=> s.embedding limit 10) n
)
select c, round(100.0 * avg((not shares_person)::int) filter (where c = any(countries)), 0)
from nb group by c order by c;
```
