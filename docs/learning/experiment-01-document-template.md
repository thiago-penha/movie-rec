# Experiment 01: what should the movie document contain?

*November 2026, Phase 3. Model `intfloat/multilingual-e5-small`. Result: template v2.*

## Background

Each movie becomes one text, its *document*, and the embedding model turns that text into
a vector. "Similar movies" are the movies whose vectors are closest. So the document decides
what "similar" means: anything in the text can make two movies look alike.

The first template (v1, spec §6.1) was:

```
{title} ({year}). Genres: {genres}. Directed by {directors}.
Starring {top_cast}. Keywords: {keywords}. {tagline} {overview}
```

## What we noticed

After embedding the full catalog with v1 (9,997 movies), we looked at the nearest neighbours
of a few well-known movies with `ingestion.cli neighbors`. Most made sense (franchises and
genres cluster), but two patterns did not:

- **Same-year movies.** *The Godfather (1972)* had *Roma (1972)* as a neighbour; *Interstellar
  (2014)* had *Extraterrestrial (2014)*, *Time Lapse (2014)* and *Predestination (2014)*;
  *Toy Story (1995)* had *Tommy Boy (1995)*.
- **Movies with similar titles.** *City of God* had *The Exorcism of God*, *Aguirre, the Wrath
  of God*, *The Hand of God* and *Godzilla*. Only *Elite Squad* was a real neighbour.

## Hypotheses

1. The year in the text makes movies from the same year look alike, although the year says
   nothing about what a movie is about.
2. Words of the title pull in movies with the same words, even when the plots have nothing
   in common.

Why could a few tokens matter that much? This model averages all its tokens into one vector
(*mean pooling*), so every token counts about equally wherever it sits. In a short document,
three or four title tokens are a noticeable share of the total. That is a guess, not
something this experiment proves.

## Method

- **Movies:** the 2,000 most voted movies in the catalog (enough to see patterns, ~2 minutes
  to embed per variant).
- **Variants of the document:** v1 (title + year), *no year*, *no year and no title*.
  Everything else (genres, directors, cast, keywords, tagline, overview) is the same.
- **For each variant:** embed all 2,000 documents, then find the 10 nearest neighbours of
  every movie (cosine similarity, computed in memory).
- **Two numbers over all 2,000 movies:**
  - *same year:* share of the 10 neighbours released in the same year as the movie. If
    neighbours were picked at random, this would be **2.9%** (computed from the real year
    distribution of these 2,000 movies: the sum of each year's share squared).
  - *shared title word:* share of the 10 neighbours whose title shares a word with the
    movie's title (ignoring words like "the", "of", "part", "2").
- **Six probe movies** to read the neighbours by eye: *Interstellar*, *The Godfather*,
  *City of God*, *Toy Story*, *Parasite*, *La La Land*.
- Script: [experiments/01_document_template.py](experiments/01_document_template.py).

## Results

| Variant | Same year in top 10 | Shared title word in top 10 |
|---|---|---|
| v1 (title + year) | **14.5%** | 17.4% |
| no year | 2.6% | 17.7% |
| no year, no title | 2.8% | **9.4%** |

Top 8 neighbours of the probes (from the 2,000 movies):

| Probe | v1 (title + year) | No year, no title (v2) |
|---|---|---|
| *City of God* | Sin City, **Godzilla**, The Godfather Part II, **Chicago**, The Road to El Dorado, **Gods of Egypt**, The Godfather, Gangs of New York | American Gangster, End of Watch, Once Upon a Time in America, The Secret in Their Eyes, Sicario, The Place Beyond the Pines, Irreversible, Sin City |
| *La La Land* | Crazy, Stupid, Love., **Zombieland**, First Man, Vanilla Sky, **Greenland**, The Holiday, Project Hail Mary, Michael | Crazy, Stupid, Love., The Notebook, Pretty Woman, Vanilla Sky, Blue Valentine, Notting Hill, The Princess Bride, First Man |
| *Toy Story* | Toy Story 2, 3, 4, Lightyear, **Bad Boys**, Big, The Boss Baby, Back to the Future | Toy Story 2, 3, 4, Meet the Robinsons, Antz, The Boss Baby, Lightyear, Big |
| *The Godfather* | Part II, Part III, The Irishman, GoodFellas, Scarface, A History of Violence, The Family, Donnie Brasco | Part II, Part III, The Irishman, The Family, Casino, GoodFellas, A Bronx Tale, Donnie Brasco |
| *Parasite* | The Host, Memories of Murder, I Saw the Devil, Train to Busan, Backrooms, **Dark Phoenix**, Oldboy, KPop Demon Hunters | Memories of Murder, I Saw the Devil, The Host, Train to Busan, Oldboy, Snowpiercer, The Handmaiden, KPop Demon Hunters |
| *Interstellar* | Passengers, Star Trek, **Arrival**, Stargate, **Ad Astra**, Predestination, Guardians of the Galaxy, Life | Star Trek, The Tomorrow War, Dune, Avengers: Infinity War, Avengers: Endgame, Armageddon, Passengers, Mickey 17 |

Bold in the v1 column marks unrelated neighbours that share the movie's year (*Chicago*,
*Bad Boys*, *Dark Phoenix*) or a title word (*Godzilla*, *Gods of Egypt*, *Zombieland*,
*Greenland*), except in the *Interstellar* row, where it marks good neighbours that v2 lost.
Related movies that also share the year or a word (*Gangs of New York*, *Sin City*,
*The Godfather Part II*) are not bold.

## What the results say

- **Hypothesis 1 confirmed.** Removing the year drops same-year neighbours from 14.5% (five
  times chance) to 2.6%, the level of chance (2.9%). The other neighbours barely change.
- **Hypothesis 2 confirmed.** Removing the title halves shared title words (17.7% → 9.4%).
  What is left is mostly legitimate: sequels still cluster (*Toy Story 2, 3, 4*;
  *The Godfather Part II, III*), because their overviews name the same characters.
- **By eye:** 4 of 6 probes improve (*City of God* most of all, then *La La Land*, *Toy Story*;
  *The Godfather* stays very good), *Parasite* is the same, *Interstellar* gets a bit worse:
  it loses *Arrival* and *Ad Astra* and gains the *Avengers* movies (big space blockbusters
  rather than reflective sci-fi).

## Decision

Template **v2** = no year, no title (`ingestion/documents.py`, decision 018):

```
Genres: {genres}. Directed by {directors}. Starring {top_cast}.
Keywords: {keywords}. {tagline} {overview}
```

- If a movie has no overview, the title goes back in, so its document is not almost empty
  (1 movie of 9,998).
- The year stays in the database: it is a filter ("90s movies") and drives the planned
  explore mode (decades the user has not watched). It just is not part of what "similar" means.
- Movies are still found by their title: that is a text search on `movies.title`, not a
  vector search. Only what the vector "means" changed.

## Limits of this experiment

- Six probes judged by eye, and two proxy numbers. There is no ground truth yet: we know
  that same-year neighbours are noise, but not how much better the recommendations got.
- One model only. Another model might weigh titles differently.
- 2,000 movies, not the full catalog.

Phase 9 builds the real evaluation (hold-out of a real Letterboxd history, Hit-rate@10,
Recall, MRR). It should re-run v1 vs v2 there, together with other template ideas
(overview only, keywords weighted more, ...) and other models.

## Reproduce

```bash
docker compose run --rm -T ingestion python - < docs/learning/experiments/01_document_template.py
```

## After switching the full catalog to v2

`embed --all` re-embedded all 9,998 movies in 650 s (the version change makes every hash
differ). Same numbers, now over the whole catalog with the stored vectors:

| | Same year in top 10 | Shared title word in top 10 |
|---|---|---|
| v2, full catalog (9,998 movies) | 2.7% (chance: 2.4%) | 7.5% |

Top 8 neighbours in the full catalog:

- *City of God*: **Elite Squad**, American Gangster, District 13: Ultimatum, Brick Mansions,
  **The Secret Agent**, **The Second Mother**, Les Misérables (2019), Boyz n the Hood.
- *Toy Story*: Toy Story 2, 3, 4, 5, Small Fry, Hawaiian Vacation (two Toy Story shorts),
  Meet the Robinsons, Antz.
- *The Godfather*: Part II, Part III, The Irishman, Accattone, At War for Love, The Family,
  The Outsiders, Casino.
- *Parasite*: No Other Choice, Memories of Murder, I Saw the Devil, Sympathy for Mr. Vengeance,
  The Host, Joint Security Area, The Witch: Part 1, A Taxi Driver.
- *La La Land*: A Guy Thing, Crazy, Stupid, Love., The Notebook, Going the Distance,
  Pretty Woman, The Five-Year Engagement, Vanilla Sky, Blue Valentine.
- *Interstellar*: Star Trek, The Tomorrow War, Dune, Avengers: Infinity War, Avengers: Endgame,
  Armageddon, Mission to Mars, Passengers.

### New pattern to look at (run as [experiment 02](experiment-02-country-clustering.md))

**Neighbours cluster by country.** *Parasite* now returns only Korean films, *City of God*
three Brazilian ones (bold), *The Godfather* Italian ones (*Accattone*, *At War for Love*).
Hypothesis: the director and cast names in the document carry the country (Korean,
Portuguese, Italian names look alike to the model). That can be good (Korean thrillers for
someone who loved *Parasite*) or a bias (great non-Korean thrillers never show up).
Test: v2 vs v2 without cast names, measuring the share of neighbours from the same country
(`movies.countries`) the same way as the year above.

**Still weak:** *Interstellar* leans to space blockbusters (*Avengers*) rather than reflective
sci-fi (*Arrival*, *Ad Astra*, *Solaris*); *La La Land* finds romances but no musicals.
