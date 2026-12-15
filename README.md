# CineMatch

Movie recommendations from what you already love. Pick a few films, or upload your Letterboxd export, and CineMatch finds what to watch next using semantic vector search over ~10k movies, with grounded "why this movie" explanations from an LLM.

Built as a portfolio and learning project: a small service-based monorepo with PostgreSQL + pgvector, embeddings, RAG and a LangGraph agent.

> Status: Phase 10 ("why this movie?" explanations with Claude). Features arrive phase by phase.

## Architecture

```
                    ┌──────────────────────────────────────────────┐
 Browser ──HTTPS──▶ │ Caddy (reverse proxy, automatic TLS)         │
                    │   /            → frontend (static React)     │
                    │   /api/*       → api                         │
                    │   /rec/*       → recommender                 │
                    └───────┬──────────────────────┬───────────────┘
                            │                      │
                 ┌──────────▼─────────┐  ┌─────────▼────────────┐
                 │ services/api       │  │ services/recommender │
                 │ FastAPI            │  │ FastAPI + LangGraph  │
                 │ auth, users,       │  │ vector search, RAG,  │
                 │ Letterboxd upload  │  │ Claude calls         │
                 └──────────┬─────────┘  └─────────┬────────────┘
                            │ enqueue jobs         │ read movies/vectors
                            ▼                      ▼
                 ┌──────────────────────────────────────────────┐
                 │ PostgreSQL 16 + pgvector                     │
                 │ users, movies, embeddings, letterboxd data,  │
                 │ jobs queue, LLM usage                        │
                 └──────────▲───────────────────────────────────┘
                            │ poll jobs, write movies + vectors
                 ┌──────────┴─────────┐        ┌──────────────┐
                 │ services/ingestion │──────▶ │ TMDB API     │
                 │ background worker  │        └──────────────┘
                 │ sentence-transf.   │
                 └────────────────────┘
                 recommender ──────────────────▶ Anthropic API (Claude Haiku)
```

In development there is no Caddy: the Vite dev server proxies `/api` and `/rec` to the services.

## Running locally

Requirements: [Docker Desktop](https://www.docker.com/products/docker-desktop/), [uv](https://docs.astral.sh/uv/), Node.js ≥ 22.22 (24 LTS recommended) and GNU Make.
On Windows: `winget install astral-sh.uv ezwinports.make OpenJS.NodeJS.LTS`.

```bash
cp .env.example .env        # PowerShell: Copy-Item .env.example .env
make install                # Python + frontend dependencies
make up                     # db, api (:8000), recommender (:8001), ingestion
make dev-fe                 # frontend on http://localhost:5173
```

Check it works:

```bash
curl localhost:8000/api/health   # {"status":"ok","db":"ok"}
curl localhost:8001/rec/health   # {"status":"ok","db":"ok"}
```

In Windows PowerShell, `curl` is an alias for `Invoke-WebRequest`: type `curl.exe` instead.

Open http://localhost:5173: search a movie, pick up to 5, and press **Find similar**. The footer shows both services as **ok**. API docs: http://localhost:8000/api/docs and http://localhost:8001/rec/docs.

Other commands: `make test`, `make lint`, `make fmt`, `make logs`, `make down`. Run `make help` for the full list.

`make test` needs the database running (`make up`): integration tests use a separate `cinematch_test` database on the same Postgres, created automatically, so they never touch your dev data.

### Seeding the movie catalog

Needs a TMDB **API Read Access Token** (v4) in `.env` as `TMDB_API_KEY` (free: themoviedb.org → Settings → API).

```bash
docker compose run --rm ingestion python -m ingestion.cli seed --limit 200     # quick check, < 1 min
docker compose run --rm ingestion python -m ingestion.cli seed --limit 10000   # full catalog
```

The seed takes the most voted movies on TMDB (at least 200 votes) and upserts them on `tmdb_id`, so running it again updates movies instead of duplicating them. Full seed on a laptop (Nov 2026): **~6 min** (366 s) for 9,996 movies. TMDB discover stops at 10,000 results, and a few movies appear on two pages while the ranking shifts, so the catalog ends slightly under 10k.

### Embeddings

```bash
docker compose run --rm ingestion python -m ingestion.cli embed --all                     # ~12 min the first time, then only changed movies
docker compose run --rm ingestion python -m ingestion.cli neighbors "Interstellar" --k 10 # explore the nearest movies
```

The model (`intfloat/multilingual-e5-small`, ~120 MB) downloads once into the `hf-cache` Docker volume. Movies added on demand (`ingest_movie` job) are embedded automatically by the worker. Observations so far: [docs/learning/embeddings.md](docs/learning/embeddings.md).

### Similar movies

`POST /rec/similar` takes 1–5 movie ids (`movies.id`) and returns the nearest movies. With several seeds, `strategy` is `rrf` (default: each seed's neighbourhood keeps its best movies) or `centroid` (search near the average vector). Optional `filters`: `max_runtime_min`, `min_year`, `max_year`, `include_genres`, `exclude_genres`. Interactive docs: http://localhost:8001/rec/docs.

```powershell
curl.exe -s -X POST http://127.0.0.1:8001/rec/similar -H "content-type: application/json" `
  -d '{\"movie_ids\": [186], \"k\": 10, \"filters\": {\"max_runtime_min\": 120}}'
```

Ranking is by cosine similarity only: in the Phase 9 evaluation a popularity bonus made franchise neighbours worse here (see [docs/learning/similar-to-x.md](docs/learning/similar-to-x.md) and the evaluation below). Typical latency on a laptop: p95 13 ms for one seed, 22 ms for two seeds with a filter.

### Accounts

Register at http://localhost:5173/register (or `POST /api/auth/register`); the API returns a JWT that both services accept (`Authorization: Bearer <token>`). Logged in, "similar to" never returns a movie you have already watched (once your Letterboxd history is imported, Phase 7). Set a real `JWT_SECRET` in `.env` first: the services refuse the example value (see `.env.example` for a one-line generator).

### Importing your Letterboxd history

On Letterboxd: Settings → Data → Export your data. Then, logged in, open http://localhost:5173/import and drop the `.zip`. The API stores one row per film (watched, ratings, likes, watchlist, latest diary date and review) and queues a matching job; the ingestion worker matches each film to the catalog (or finds it on TMDB and adds it) while the page shows the progress. Uploading the ZIP again syncs the history; nothing is duplicated, and the file itself is not kept. "Delete imported history" removes it all.

### Recommendations from your history

Once the import is done, open http://localhost:5173/for-you (or `GET /rec/me/recommendations?k=20` with your token). The main list searches near your **taste vector**: every watched film's vector weighted by your rating (3★ and up pull towards it, 2.5★ and below push away, a like adds weight), with the catalog's average vector subtracted first so the list is about your taste, not about the middle of the catalog. A small popularity bonus (0.005 · log(1 + votes)) breaks near-ties in favour of better-known films, the setting the evaluation picked. Below it, "Because you liked X" rows for your top-rated films. Watched films never appear. How and why: [docs/learning/history-recs.md](docs/learning/history-recs.md).

### "Why this movie?"

Logged in, every recommended film has a **Why?** link: CineMatch retrieves the film's data, the films you liked (the ones you picked, or your closest favourites) and the two most relevant excerpts of its TMDB reviews, and asks Claude (Haiku) for a two-sentence reason based only on that text. How it works: [docs/learning/rag.md](docs/learning/rag.md).

Setup (optional: everything else works without it):

1. Create a key at https://platform.claude.com and **set a monthly spend limit and an email alert** there (Limits). That limit is the hard stop on cost.
2. In `.env`: `ANTHROPIC_API_KEY=...` and `LLM_ENABLED=true` (see `.env.example` for the quota, daily budget and prices).
3. Fetch and embed the reviews once (~10 min to fetch, ~1 h to embed on CPU): `docker compose run --rm ingestion python -m ingestion.cli reviews`.

Answers are cached, each user gets 20 explanations a day (cached ones are free), and the app stops calling Claude once the day's estimated cost reaches `LLM_GLOBAL_DAILY_BUDGET_USD`. Tests use a fake LLM: they never call Claude.

### Evaluation

`make eval` checks whether the recommendations find films people love: it hides 20% of the films someone rated 4★+ and looks for them in the top 10 (Hit@10) and how high the first one ranks (MRR). Test users: an imported Letterboxd history and 100 public TMDB lists; "similar to X" is checked on 387 TMDB franchises. Full tables, with 5 embedding models and 4 document templates: [docs/eval-results.md](docs/eval-results.md); how to read them: [docs/learning/evaluation.md](docs/learning/evaluation.md).

| For You main list, Hit@10 | TMDB lists | Real history |
|---|---|---|
| Most popular films not watched (baseline) | 10% | 90% |
| Taste vector as first specified (plain weighted sum) | 16% | 0% |
| Taste vector, catalog mean subtracted | 34% | 60% |
| ... + popularity bonus 0.005 (shipped) | 34% | 80% |

- Subtracting the catalog mean is what makes the taste vector work: the plain sum points at generic "hub" films.
- The one real history loves well-known classics, so popularity is hard to beat there; the small popularity bonus closes most of the gap without changing the lists' results.
- `multilingual-e5-small` with the v3 document (overview, genres, keywords, directors) stays: `bge-small-en-v1.5` ties, `multilingual-e5-base` is 3.5× slower to embed and not better, and removing director names did not help.
- Franchises are easy (91% of sequels in the top 10): sequels describe the same characters.

### Database migrations

`make up` applies migrations automatically (the one-shot `migrate` service runs `alembic upgrade head` before the other services start). After changing `libs/common/src/common/models.py`:

```bash
make migration id=0002 m="add reviews"   # writes db/migrations/versions/0002_add_reviews.py
make migrate                             # apply it
```

Always read the generated file: autogenerate does not detect everything (extensions, for example). To undo everything and redo it: `docker compose run --rm migrate sh -c "alembic downgrade base && alembic upgrade head"`.

## Repository layout

```
frontend/              React + TypeScript + Vite
services/api/          FastAPI: auth, users, Letterboxd upload, movie search
services/ingestion/    background worker: TMDB data, embeddings, matching
services/recommender/  FastAPI: vector search, RAG, LangGraph agent
libs/common/           shared Python package (config, db, models, job queue, embeddings)
db/                    Alembic migrations, run by the one-shot migrate service
```
