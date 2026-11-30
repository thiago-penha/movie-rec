# Experiment 03: director names in the vector, or same-director films by exact name?

*November 2026, Phase 8. Model `intfloat/multilingual-e5-small`, full catalog (10,026 movies).
Result: dropping the directors from the document and adding up to 3 films by the same
director (exact name) halves the Korean clustering and keeps the real director links, but
loses some style links. v3 stays for now; Phase 9 re-tests both (decision 026).*

## What we noticed

"Because you liked *Parasite*" (template v3) showed only Korean films: Bong Joon Ho's own
films (a real link), Korean thrillers by Park Chan-wook and Kim Jee-woon, and *The Air I
Breathe*, an American film by **Jieho Lee**. [Experiment 02](experiment-02-country-clustering.md)
removed the cast for this reason but kept the directors, because without them the Ghibli
films fell apart. A director's name still reaches the vector as sub-word tokens ("Lee",
"Kim", "Park"), so it can mean "sounds Korean" as well as "same person".

## Idea

Keep the two meanings apart:
- the **vector** describes the film's content only (template v4: genres, keywords, tagline,
  overview; no names at all);
- "same director" comes from an **exact** match on `movies.directors`, as a second ranking
  fused with the vector ranking by Reciprocal Rank Fusion (the `rrf` the recommender already
  uses for several seeds). Bong Joon Ho's films come back; "Lee" means nothing.

## Method

Same as experiment 02: the 10 nearest neighbours of every movie, exact (in memory).

- **Variants:**
  - **v3:** the stored vectors.
  - **v4:** v3 without "Directed by ...".
  - **v4 + same director:** RRF (k = 60) of the v4 top 50 and every film sharing a director,
    ordered by v4 similarity.
  - **v4 + same director, at most 3:** the director list cut to its 3 most similar films,
    so a director with 30 films (Spielberg) cannot take over the list.
- **Numbers** (non-US movies unless said otherwise; chance of sharing a country 9.7%):
  share a country; *same country, no shared director* (country links that do not come from
  the same person: names that look alike, or content such as "Seoul" in the overview);
  share a director (all movies); genre overlap (Jaccard); same-country neighbours as a
  multiple of chance per country.
- **Probes:** the six of experiment 02, plus *Jurassic Park* (Spielberg) and *Pulp Fiction*
  (Tarantino): directors with many films in the catalog.
- 79% of the movies have another film by one of their directors in the catalog.
- Script: [experiments/03_director_names.py](experiments/03_director_names.py).

## Results

| Variant | Share a country (non-US) | Same country, no shared director | Share a director | Genre overlap | KR | JP | BR |
|---|---|---|---|---|---|---|---|
| v3 | 45.3% | 33.2% | 12.3% | 0.53 | ×32 | ×14.5 | ×24 |
| v4 | **31.8%** | 28.6% | 2.4% | **0.56** | **×10.5** | ×10.2 | ×17 |
| v4 + same director | 42.4% | **22.6%** | **28.8%** | 0.52 | ×18.5 | ×12.2 | ×22 |
| v4 + same director, at most 3 | 39.2% | 24.7% | 20.1% | 0.54 | ×16.6 | ×11.4 | ×21 |

Top 10 (\* = same director as the probe):

| Probe | v3 | v4 + same director, at most 3 |
|---|---|---|
| *Parasite* | No Other Choice, Memories of Murder\*, Mickey 17\*, Mother\*, Sympathy for Mr. Vengeance, **The Air I Breathe**, Okja\*, Pandora, I Saw the Devil, A Tale of Two Sisters (8 Korean) | Memories of Murder\*, No Other Choice, Cheap Thrills, Mickey 17\*, The Occupant, Mother\*, Heathers, Digger, The Yellow Sea, I Care a Lot (4 Korean) |
| *Amélie* | A Very Long Engagement\*, The Party 2, Crush, Paris 13th District, The Party, ... | A Very Long Engagement\*, The Party 2, The Party, **The City of Lost Children\***, Crush, **Delicatessen\***, French Kiss, ... |
| *Interstellar* | Star Trek, Mission to Mars, WALL·E, 2001, Independence Day, 65, Passengers, The Midnight Sky, ... | Mission to Mars, **Tenet\***, The Wandering Earth II, **The Prestige\***, Passengers, **Inception\***, 65, 2001, The Midnight Sky, Prometheus |
| *Spirited Away* | Totoro\*, Kiki\*, A Letter to Momo, Castle in the Sky\*, Howl\*, Dark Water, Monster, When Marnie Was There, Bubble, Ponyo\* | Totoro\*, Kiki\*, Castle in the Sky\*, A Letter to Momo, Bubble, **The Nutcracker and the Four Realms**, Hotarubi no Mori e, **Barbie and the Secret Door**, **Miraculous**, The Boy and the Beast |
| *The Godfather* | Part III\*, Part II\*, The Irishman, The Cotton Club\*, A Bronx Tale, Accattone, Gomorrah, ... | Part III\*, Part II\*, The Best of Youth, The Cotton Club\*, 22 Bullets, Road to Perdition, The Equalizer 3, ... |
| *City of God* | Vitória, Elite Squad, Hobo with a Shotgun, Frontier(s), Irreversible, ... | Vitória, Blindness\*, The Man Who Copied, The Constant Gardener\*, Boyz n the Hood, The Two Popes\*, ... |

Without the cap, the director list takes up to half of the top 10: *Interstellar* gets
five Nolan films (also *Oppenheimer*, *Insomnia*), *Jurassic Park* four Spielberg films,
and *Amélie* gets *Alien Resurrection* (Jeunet). The cap of 3 keeps the best of them.

## What the results say

- **Director names still cluster by country.** Without them (v4), Korean neighbours of
  Korean films drop from ×32 to ×10.5 of chance. *The Air I Breathe* leaves *Parasite*'s
  list in v4. It still shows up near *Pulp Fiction* in every variant: it is a generic crime
  film close to many others, not only a "Lee".
- **v4 alone has the least country bias and the best genre overlap**, but loses almost every
  director link (2.4% share a director): *Parasite* loses Bong Joon Ho, *Spirited Away*
  gets *Barbie* and *Miraculous*.
- **Same director by exact name brings the real links back without the name tokens.**
  *Parasite* keeps three Bong Joon Ho films and gets thematic neighbours from other
  countries (*The Occupant*, *I Care a Lot*: class and con stories). *Amélie* gets
  Jeunet's *City of Lost Children* and *Delicatessen*, which v3 did not find.
- **The cap matters.** Uncapped, the list turns into "more from this director" (and brings
  *Alien Resurrection* to *Amélie*). At most 3 keeps it "similar to X, plus a few by the
  same director".
- **Not everything improves.** *Spirited Away* is worse than v3: three Miyazaki films, then
  *Barbie* and *Miraculous* at 8 and 9, where v3 had only Japanese animation. Its document
  without "Miyazaki" reads like any family fantasy. *City of God*'s Meirelles films
  (*Blindness*, *The Two Popes*) share the director, not the style.

## Decision

**Keep v3 for now; re-test in Phase 9** (decision 026).

On these numbers, *v4 + same director, at most 3* is the best balance: country bias down
(KR ×32 → ×16.6, non-US 45.3% → 39.2%), more real director links (12.3% → 20.1%), genre
overlap as good or better, and the probes better or equal except *Spirited Away*. It was
not adopted, for two reasons:
- the director's name in the vector also carries **style**, not only the country: the
  Ghibli films hold together because of it, and an exact-name list cannot replace that
  for films by *different* directors in the same style;
- the same-director list changes what the rows mean: "similar to X" becomes partly "more by
  this director", which the planned "directors you love" rows (spec §14.1) cover already.

Phase 9 compares v3 and *v4 + same director, at most 3* with the hold-out evaluation (real
histories instead of eight probes), together with the embedding model comparison: another
model may weigh names differently, so the two questions are answered together.

## Limits

- Same as experiments 01 and 02: proxy numbers and eight probes, no ground truth.
- "Same country, no shared director" mixes names that look alike with legitimate content
  (cities, history in the overview); only the difference between variants is informative.
- The fusion here ranks on the whole catalog; the recommender also applies filters and
  excludes watched films, which can only remove candidates from both lists.

## Reproduce

```bash
docker compose run --rm -T ingestion python - \
    < docs/learning/experiments/03_director_names.py   # ~10 minutes
```
