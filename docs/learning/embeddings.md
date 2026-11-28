# Embeddings: notes and observations

Model: `intfloat/multilingual-e5-small` (384 dims), ~10k movies. Notes from Phase 3
(Nov 2026). Experiments live next to this file (`experiment-NN-*.md`, scripts in
`experiments/`). Free notes go at the bottom.

| # | Question | Result |
|---|---|---|
| [01](experiment-01-document-template.md) | Does the year or the title in the document hurt neighbours? | Yes, both. Template v2 drops them. |
| [02](experiment-02-country-clustering.md) | Do cast and director names cluster neighbours by country? | Yes, mostly names that only look alike. Template v3 drops the cast. |

## How it works here, in short

- Each movie becomes one text ("document"): genres, directors, keywords, tagline, overview
  (template v3; v1 also had the title and year, see experiment 01; v2 the cast, see
  experiment 02).
  The model turns it into 384 numbers, normalized to length 1.
- Similar meaning → vectors pointing in a similar direction. "Similar movies" = smallest
  cosine distance (`<=>` in pgvector). With length-1 vectors, cosine similarity is a dot product.
- E5 needs a prefix: `passage: ` for stored documents, `query: ` for searches
  (`common/embeddings.py`). Wrong or missing prefixes silently lower quality.
- The HNSW index finds the nearest vectors without comparing against all rows:
  `EXPLAIN ANALYZE` shows `Index Scan using ix_movie_embeddings_embedding_hnsw`, 3.1 ms
  instead of 26.8 ms for a full scan + sort. The index is only used when the query
  vector is a known value (a parameter); joining it from another row forces a full scan.

## Costs

- Embedding all ~10k movies on CPU (Docker, ~6 of 12 cores busy): **11–12 min**, about
  15 movies/s (v1: ~12 min, v2: 650 s; v2 documents are a little shorter). Re-running
  skips everything (hash of the document): 1 s, model not loaded.
- One movie on demand (worker job): well under a second once the model is loaded.
- Ingestion image: ~1.5 GB of real content (torch CPU alone is 809 MB); the api image,
  without torch, is 312 MB. This is why only ingestion installs the `embeddings` extra.

## What looks right (v2, full catalog)

- Franchises cluster strongly: *The Godfather* → Part II, Part III; *Toy Story* → 2, 3, 4, 5
  and two Toy Story shorts. Sequels stay together without the title, through their overviews.
- Genre and mood neighbourhoods: *The Godfather* → *The Irishman*, *Casino*; *City of God* →
  *Elite Squad*, *American Gangster*, *Boyz n the Hood*; *La La Land* → *The Notebook*,
  *Crazy, Stupid, Love.*
- Weaker: *Interstellar* leans to space blockbusters (*Star Trek*, *Dune*, *Avengers*) more
  than reflective sci-fi (*Arrival*, *Ad Astra*, which v1 had).

## What looked wrong with v1, and what we did

1. **The year in the text pulled same-year movies** (*The Godfather (1972)* → *Roma (1972)*).
2. **Title words dominated** (*City of God* → *Godzilla*, *The Hand of God*).

Both tested in [experiment 01](experiment-01-document-template.md) and fixed by template v2
(no year, no title): same-year neighbours 14.5% → 2.6% (chance: 2.9%), shared title words
17.7% → 9.4%.

## Still open

3. **Cross-language free-text search is weak.** Portuguese queries against English
   documents: "um filme sobre buracos de minhoca e uma viagem para salvar a humanidade" does
   not find *Interstellar* (top: *Embrace of the Serpent*, *2012*, *Rio*). Decided: in Phase 11
   the LLM writes the search intent **in English** ("wormhole, saving humanity"), since all
   documents are English (TMDB default). Phase 9 then also compares English-only models.
   Not a problem for "similar to X", which compares movie vectors, not typed text.
4. **Scores are squeezed into a narrow band** (~0.81–0.94). Known E5 behaviour: only the
   ranking matters, not the absolute number. Do not use a fixed similarity threshold.

## Notes

-
