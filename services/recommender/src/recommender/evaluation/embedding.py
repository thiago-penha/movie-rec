"""Embedding models and document templates compared in Phase 9, with a vector cache.

Embedding 10k documents takes minutes per model on CPU, so vectors are cached on disk
(EVAL_CACHE, a folder mounted into the container) together with a hash of each document:
a later run only embeds movies whose text changed or that joined the catalog.

Needs sentence-transformers, so it runs in the ingestion image (`make eval`).
"""

import gc
import hashlib
import logging
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import numpy as np

from common.models import Movie

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

CACHE = Path(os.environ.get("EVAL_CACHE", ".eval-cache"))
BATCH_SIZE = 64


@dataclass(frozen=True)
class Model:
    name: str
    # Each family was trained with its own prefixes; leaving them out lowers quality.
    passage_prefix: str = ""
    query_prefix: str = ""


E5 = {"passage_prefix": "passage: ", "query_prefix": "query: "}
MODELS = [
    Model("intfloat/multilingual-e5-small", **E5),  # the product's model
    Model(
        "BAAI/bge-small-en-v1.5",
        # bge adds an instruction to queries only; documents go in as they are.
        query_prefix="Represent this sentence for searching relevant passages: ",
    ),
    Model("sentence-transformers/all-MiniLM-L6-v2"),
    Model("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"),
    Model("intfloat/multilingual-e5-base", **E5),  # 768 dimensions: does bigger pay off?
]
PRODUCT_MODEL = MODELS[0]


def _v3(movie: Any) -> str:
    # The product's template, imported from the ingestion code so the two never drift.
    from ingestion.documents import build_document

    return build_document(movie)


def _v4(movie: Movie) -> str:
    """v3 without the directors (experiment 03)."""
    return _v3(SimpleNamespace(**{**_fields(movie), "directors": []}))


def _v1(movie: Movie) -> str:
    """The spec's first template (§6.1): title, year and cast included."""
    parts = [f"{movie.title} ({movie.year})." if movie.year else f"{movie.title}."]
    if movie.genres:
        parts.append(f"Genres: {', '.join(movie.genres)}.")
    if movie.directors:
        parts.append(f"Directed by {', '.join(movie.directors)}.")
    if movie.top_cast:
        parts.append(f"Starring {', '.join(movie.top_cast)}.")
    if movie.keywords:
        parts.append(f"Keywords: {', '.join(movie.keywords)}.")
    parts += [text for text in (movie.tagline, movie.overview) if text]
    return " ".join(parts)


def _overview(movie: Movie) -> str:
    return movie.overview or movie.title


def _fields(movie: Movie) -> dict[str, Any]:
    names = ("title", "genres", "directors", "keywords", "tagline", "overview")
    return {name: getattr(movie, name) for name in names}


TEMPLATES: dict[str, Callable[[Movie], str]] = {
    "v3": _v3,
    "v4": _v4,
    "v1": _v1,
    "overview": _overview,
}


def load(model: Model) -> "SentenceTransformer":
    from sentence_transformers import SentenceTransformer

    logger.info("loading %s", model.name)
    return SentenceTransformer(model.name, device="cpu")


def unload(encoder: "SentenceTransformer") -> None:
    """Free the model's memory before the next one (e5-base alone is ~1 GB)."""
    del encoder
    gc.collect()


def encode(encoder: "SentenceTransformer", texts: Sequence[str]) -> np.ndarray:
    return encoder.encode(
        list(texts),
        batch_size=BATCH_SIZE,
        normalize_embeddings=True,  # length 1: cosine = dot product
        convert_to_numpy=True,
        show_progress_bar=False,
    ).astype(np.float32)


@dataclass
class CatalogVectors:
    vectors: np.ndarray
    # Time to embed the whole catalog, from the last run that embedded it all.
    full_embed_seconds: float


def catalog_vectors(
    encoder: "SentenceTransformer",
    model: Model,
    template: str,
    movies: Sequence[Movie],
) -> CatalogVectors:
    """Vectors of every movie's document, from the cache where the text has not changed."""
    docs = [model.passage_prefix + TEMPLATES[template](movie) for movie in movies]
    hashes = np.array([hashlib.sha1(doc.encode()).hexdigest() for doc in docs])
    path = CACHE / f"{model.name.replace('/', '__')}--{template}.npz"
    vectors = None
    seconds = 0.0
    todo = list(range(len(docs)))
    if path.exists():
        # Read each array once: every cached["..."] access re-reads it from the file.
        with np.load(path) as cached:
            old_hashes, old_vectors = cached["hashes"], cached["vectors"]
            seconds = float(cached["full_embed_seconds"])
        position = {h: i for i, h in enumerate(old_hashes)}
        hits = [position.get(h) for h in hashes]
        todo = [i for i, hit in enumerate(hits) if hit is None]
        vectors = np.zeros((len(docs), old_vectors.shape[1]), np.float32)
        found = [i for i, hit in enumerate(hits) if hit is not None]
        vectors[found] = old_vectors[[hits[i] for i in found]]
    if todo:
        logger.info(
            "%s / %s: embedding %d of %d documents", model.name, template, len(todo), len(docs)
        )
        start = time.monotonic()
        fresh = encode(encoder, [docs[i] for i in todo])
        elapsed = time.monotonic() - start
        if vectors is None:
            vectors = np.zeros((len(docs), fresh.shape[1]), np.float32)
        vectors[todo] = fresh
        if len(todo) == len(docs):
            seconds = elapsed
        CACHE.mkdir(parents=True, exist_ok=True)
        np.savez(path, hashes=hashes, vectors=vectors, full_embed_seconds=seconds)
    return CatalogVectors(vectors, seconds)
