"""Run every Phase 9 comparison and write docs/eval-results.md. Entry point of `make eval`.

The first run embeds the catalog once per model and template (about 1.5 hours on CPU);
later runs read the vector cache and take a few minutes.
"""

import logging
import os
import random
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

from common.db import get_sessionmaker
from recommender.evaluation import embedding
from recommender.evaluation.datasets import (
    History,
    TmdbData,
    load_catalog,
    real_histories,
    text_queries,
    tmdb_data,
)
from recommender.evaluation.metrics import METRICS, evaluate, mean, split
from recommender.evaluation.rank import Catalog, Entry, Priors, Ranker
from recommender.history import TASTE_POPULARITY_PRIOR

logger = logging.getLogger("recommender.evaluation")

OUTPUT = Path(os.environ.get("EVAL_OUTPUT", "docs/eval-results.md"))
SEED = 9  # one fixed seed for every random choice: same users, same splits, same numbers
REAL_SPLITS = 10  # a real history is split 10 ways: one person, so average over splits
MULTI_SEEDS = 3  # "similar to these 3 films", the UI's several-seed case
DEPTH = 50  # every ranking is cut at 50, the deepest metric (R@50, MRR)
PRIOR_WEIGHTS = (0.0, 0.002, 0.005, 0.01)
PROBES = ("Spirited Away", "Parasite")


@dataclass
class User:
    """A history with some loved films hidden: what the recommender must find."""

    kind: str  # "real" or "list"
    history: list[Entry]
    hidden: set[int]
    exclude: set[int] = field(init=False)

    def __post_init__(self) -> None:
        self.exclude = {e.row for e in self.history}


@dataclass
class SeedCase:
    seeds: list[int]
    expected: set[int]


def users(histories: Sequence[History], tmdb: TmdbData) -> list[User]:
    out = []
    for history in histories:
        for i in range(REAL_SPLITS):
            hidden = split(history.loved, random.Random(SEED + i))
            out.append(User("real", [e for e in history.entries if e.row not in hidden], hidden))
    rng = random.Random(SEED)
    for _, items in tmdb.lists:
        hidden = split(items, rng)
        # A curated list has no ratings: every film counts as liked. Equal weights make
        # the taste vector a plain average; "liked" lets the rows pick favourites
        # (in list order, since there are no dates).
        out.append(User("list", [Entry(r, None, True) for r in items if r not in hidden], hidden))
    return out


def seed_cases(tmdb: TmdbData) -> tuple[list[SeedCase], list[SeedCase]]:
    """Collections: the oldest film is the seed, the rest must be found. Lists: 3 films
    are the seeds, the rest of the list must be found."""
    collections = [SeedCase([items[0]], set(items[1:])) for items in tmdb.collections]
    rng = random.Random(SEED)
    multi = []
    for _, items in tmdb.lists:
        seeds = rng.sample(items, MULTI_SEEDS)
        multi.append(SeedCase(seeds, set(items) - set(seeds)))
    return collections, multi


# --- Measuring -------------------------------------------------------------------------

Method = Callable[[Ranker, User], list[int]]
HOLDOUT_METHODS: dict[str, Method] = {
    "Popularity (baseline)": lambda r, u: r.popularity(u.exclude, DEPTH),
    "Taste vector (spec §6.3)": lambda r, u: r.taste(u.history, u.exclude, DEPTH, centered=False),
    "Taste vector, centered": lambda r, u: r.taste(u.history, u.exclude, DEPTH, centered=True),
    '"Because you liked" rows': lambda r, u: r.rows(u.history, u.exclude, DEPTH),
}
# Compared across models and priors without the prior, so only the vectors differ.
CENTERED = "Taste vector, centered"
PRODUCT = "Taste vector, centered + popularity prior (product)"


def holdout(ranker: Ranker, all_users: Sequence[User], method: Method) -> dict[str, dict]:
    by_kind: dict[str, list] = {"real": [], "list": []}
    for user in all_users:
        by_kind[user.kind].append(evaluate(method(ranker, user), user.hidden))
    return {kind: mean(rows) for kind, rows in by_kind.items()}


def seeded(ranker: Ranker, cases: Sequence[SeedCase], strategy: str = "rrf") -> dict[str, float]:
    return mean(
        [
            evaluate(ranker.similar(c.seeds, set(), DEPTH, strategy=strategy), c.expected)
            for c in cases
        ]
    )


def text_search(
    encoder, model: embedding.Model, vectors: np.ndarray, queries
) -> tuple[dict[str, float], float]:
    """MRR of the described film, per language, and the time to embed one query (ms)."""
    mrr = {}
    for lang in ("en", "pt"):
        texts = [model.query_prefix + getattr(q, lang) for q in queries]
        q_vectors = embedding.encode(encoder, texts)
        ranks = [
            int(np.sum(vectors @ qv > vectors[q.row] @ qv)) + 1  # films scoring higher, + 1
            for q, qv in zip(queries, q_vectors, strict=True)
        ]
        mrr[lang] = statistics.mean(1 / r if r <= 50 else 0.0 for r in ranks)
    start = time.perf_counter()
    for q in queries:
        embedding.encode(encoder, [model.query_prefix + q.en])
    return mrr, (time.perf_counter() - start) * 1000 / len(queries)


# --- Report ----------------------------------------------------------------------------


def fmt(metric: str, value: float) -> str:
    return f"{value:.3f}" if metric == "MRR" else f"{value:.1%}"


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def metric_row(name: str, scores: dict[str, float]) -> list[str]:
    return [name, *(fmt(m, scores[m]) for m in METRICS)]


def probe_titles(catalog: Catalog, ranker: Ranker, title: str) -> str:
    rows = [r for r, t in enumerate(catalog.titles) if t == title]
    if not rows:
        return "(not in catalog)"
    seed = max(rows, key=lambda r: catalog.votes[r])
    return ", ".join(catalog.titles[r] for r in ranker.similar([seed], set(), 10))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for name in ("httpx", "httpx2", "sentence_transformers"):
        logging.getLogger(name).setLevel(logging.WARNING)
    started = time.monotonic()

    with get_sessionmaker()() as session:
        catalog, movies = load_catalog(session)
        histories = real_histories(session, catalog)
    tmdb = tmdb_data(catalog)
    queries = text_queries(catalog)
    everyone = users(histories, tmdb)
    collections, multi = seed_cases(tmdb)
    n_real = sum(u.kind == "real" for u in everyone)
    n_lists = len(everyone) - n_real
    logger.info(
        "%d movies, %d real histories (%d splits), %d lists, %d collections, %d queries",
        len(movies), len(histories), n_real, n_lists, len(collections), len(queries),
    )  # fmt: skip

    out: list[str] = []
    variant_rows: list[list[str]] = []
    cost_rows: list[list[str]] = []
    probe_lines: list[str] = []
    product: dict[str, dict] = {}  # hold-out scores of the shipped ranking

    for model in embedding.MODELS:
        encoder = embedding.load(model)
        templates = ["v3", "v4"] + (["v1", "overview"] if model == embedding.PRODUCT_MODEL else [])
        for template in templates:
            cv = embedding.catalog_vectors(encoder, model, template, movies)
            mrr, query_ms = text_search(encoder, model, cv.vectors, queries)
            if template == "v3":
                cost_rows.append(
                    [
                        f"`{model.name}`",
                        str(encoder.get_sentence_embedding_dimension()),
                        f"{sum(p.numel() for p in encoder.parameters()) / 1e6:.0f} M",
                        str(encoder.max_seq_length),
                        f"{cv.full_embed_seconds / 60:.1f} min",
                        f"{query_ms:.0f} ms",
                    ]
                )
            variants = [(template, False)] + (
                [("v4 + same director", True)] if template == "v4" else []
            )
            for label, same_director in variants:
                ranker = Ranker(catalog, cv.vectors, same_director=same_director)
                name = f"`{model.name.split('/')[1]}` {label}"
                taste = holdout(ranker, everyone, HOLDOUT_METHODS[CENTERED])
                rows = holdout(ranker, everyone, HOLDOUT_METHODS['"Because you liked" rows'])
                coll = seeded(ranker, collections)
                multi_rrf = seeded(ranker, multi)
                variant_rows.append(
                    [
                        name,
                        fmt("Hit@10", taste["list"]["Hit@10"]),
                        fmt("MRR", taste["list"]["MRR"]),
                        fmt("Hit@10", taste["real"]["Hit@10"]),
                        fmt("Hit@10", rows["list"]["Hit@10"]),
                        fmt("Hit@10", coll["Hit@10"]),
                        fmt("MRR", coll["MRR"]),
                        fmt("Hit@10", multi_rrf["Hit@10"]),
                        fmt("MRR", mrr["en"]) if not same_director else "",
                        fmt("MRR", mrr["pt"]) if not same_director else "",
                    ]
                )
                if label in ("v3", "v4 + same director"):
                    for probe in PROBES:
                        probe_lines.append(
                            f"- **{probe}**, {name}: {probe_titles(catalog, ranker, probe)}"
                        )

            if model == embedding.PRODUCT_MODEL and template == "v3":
                sections, product = product_sections(
                    catalog, cv.vectors, everyone, collections, multi
                )
                out += sections
        embedding.unload(encoder)

    baseline = holdout(
        Ranker(catalog, np.zeros((len(movies), 1))),
        everyone,
        HOLDOUT_METHODS["Popularity (baseline)"],
    )
    header = [
        "# Retrieval evaluation results",
        "",
        f"Generated by `make eval` on {date.today().isoformat()} in "
        f"{(time.monotonic() - started) / 60:.0f} min. Method and reading guide: "
        "[docs/learning/evaluation.md](learning/evaluation.md).",
        "",
        f"- **Catalog:** {len(movies):,} movies with a vector.",
        f"- **Real histories:** {len(histories)} imported Letterboxd export(s) with at least 10 "
        f"films rated 4★+, each split {REAL_SPLITS} ways ({n_real} test users). 20% of the 4★+ "
        "films are hidden; the rest of the history (all ratings) is the input.",
        f"- **TMDB lists:** {n_lists} public user lists as synthetic users (no ratings: every "
        "film counts as liked). 20% hidden.",
        f"- **Collections:** {len(collections)} franchises; seed = the oldest film, expected = "
        "the others.",
        f"- **Several seeds:** {MULTI_SEEDS} films of each list as seeds, expected = the rest.",
        f"- **Text queries:** {len(queries)} plot descriptions, in English and in Portuguese.",
        f"- Seed {SEED}; exact search over the whole catalog; rankings cut at {DEPTH}.",
        "",
        f"**Product vs the popularity baseline (Hit@10):** TMDB lists "
        f"{product['list']['Hit@10']:.1%} vs {baseline['list']['Hit@10']:.1%}, real history "
        f"{product['real']['Hit@10']:.1%} vs {baseline['real']['Hit@10']:.1%}. Product = "
        f"`{embedding.PRODUCT_MODEL.name.split('/')[1]}`, template v3, centered taste vector, "
        f"popularity prior {TASTE_POPULARITY_PRIOR}.",
        "",
    ]
    models_section = [
        "## Embedding models and templates",
        "",
        'Taste = the product\'s centered taste vector; rows = the "because you liked" rows; '
        'collections and several seeds use "similar to X" (RRF). Text MRR: the described film\'s '
        "reciprocal rank among all movies.",
        "",
        table(
            [
                "Variant",
                "Taste, lists Hit@10",
                "Taste, lists MRR",
                "Taste, real Hit@10",
                "Rows, lists Hit@10",
                "Collections Hit@10",
                "Collections MRR",
                "3 seeds Hit@10",
                "Text EN MRR",
                "Text PT MRR",
            ],
            variant_rows,
        ),  # fmt: skip
        "",
        "## Cost of each model",
        "",
        table(
            ["Model", "Dims", "Parameters", "Max tokens", "Embed catalog (CPU)", "One query"],
            cost_rows,
        ),
        "",
        "## Probes (similar to X, top 10, nothing excluded)",
        "",
        *probe_lines,
        "",
    ]
    report = "\n".join(header + out + models_section)
    OUTPUT.write_text(report, encoding="utf-8")
    print(report)


def product_sections(
    catalog: Catalog,
    vectors: np.ndarray,
    everyone: Sequence[User],
    collections: Sequence[SeedCase],
    multi: Sequence[SeedCase],
) -> tuple[list[str], dict[str, dict]]:
    """Methods, several-seed strategies and priors, with the product's model and template.
    Also returns the shipped ranking's hold-out scores, for the report's headline."""
    ranker = Ranker(catalog, vectors)
    per_method = {
        name: holdout(ranker, everyone, method) for name, method in HOLDOUT_METHODS.items()
    }
    shipped = Ranker(catalog, vectors, priors=Priors(popularity=TASTE_POPULARITY_PRIOR))
    per_method[PRODUCT] = holdout(shipped, everyone, HOLDOUT_METHODS[CENTERED])
    setup = f"`{embedding.PRODUCT_MODEL.name.split('/')[1]}`, template v3"
    lines = [f"## History hold-out ({setup})", ""]
    for kind, title in (("list", "TMDB lists"), ("real", "Real history")):
        lines += [
            f"**{title}**",
            "",
            table(["Method", *METRICS], [metric_row(n, s[kind]) for n, s in per_method.items()]),
            "",
        ]

    lines += [
        f"## Similar to X ({setup})",
        "",
        table(
            ["Case", *METRICS],
            [
                metric_row("Collections, 1 seed", seeded(ranker, collections)),
                metric_row("Lists, 3 seeds, centroid", seeded(ranker, multi, "centroid")),
                metric_row("Lists, 3 seeds, rrf (product)", seeded(ranker, multi, "rrf")),
                metric_row(
                    "Lists, 1 of the 3 seeds",
                    seeded(ranker, [SeedCase(c.seeds[:1], c.expected) for c in multi]),
                ),
            ],
        ),
        "",
        f"## Popularity and quality priors ({setup})",
        "",
        "score = similarity + w_pop · log(1 + votes) + w_q · quality (Bayesian vote average, "
        "0–1). Taste = centered taste vector, TMDB lists.",
        "",
    ]
    prior_rows = []
    for kind, weight in [("pop", w) for w in PRIOR_WEIGHTS] + [("q", w) for w in PRIOR_WEIGHTS[1:]]:
        priors = Priors(popularity=weight) if kind == "pop" else Priors(quality=weight)
        r = Ranker(catalog, vectors, priors=priors)
        taste = holdout(r, everyone, HOLDOUT_METHODS[CENTERED])
        coll = seeded(r, collections)
        prior_rows.append(
            [
                f"w_{kind} = {weight}",
                fmt("Hit@10", taste["list"]["Hit@10"]),
                fmt("MRR", taste["list"]["MRR"]),
                fmt("Hit@10", taste["real"]["Hit@10"]),
                fmt("Hit@10", coll["Hit@10"]),
                fmt("MRR", coll["MRR"]),
            ]
        )
    lines += [
        table(
            [
                "Prior",
                "Taste, lists Hit@10",
                "Taste, lists MRR",
                "Taste, real Hit@10",
                "Collections Hit@10",
                "Collections MRR",
            ],
            prior_rows,
        ),  # fmt: skip
        "",
    ]
    return lines, per_method[PRODUCT]


if __name__ == "__main__":
    main()
