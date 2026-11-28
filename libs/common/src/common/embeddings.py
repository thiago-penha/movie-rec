"""Text -> vector, the same way everywhere (ingestion now, recommender later).

Needs the `embeddings` extra: `cinematch-common[embeddings]`.

E5 models are trained with a prefix that says what a text is: "passage: " for the
documents we store and "query: " for what a user searches. Leaving it out, or using
the wrong one, silently lowers search quality, so only these two functions may call
the model.
"""

import logging
from functools import cache
from typing import TYPE_CHECKING

from common.config import get_settings
from common.models import EMBEDDING_DIM

if TYPE_CHECKING:  # importing sentence_transformers loads torch: ~2 s, only when needed
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

BATCH_SIZE = 64
# shortcut: these are E5's prefixes. Other model families use other ones (bge adds an
# instruction to queries only, MiniLM uses none); make them per model when the Phase 9
# model comparison starts.
PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "


@cache
def get_model() -> "SentenceTransformer":
    """Load the model once per process (~120 MB download the first time, then cached)."""
    from sentence_transformers import SentenceTransformer

    name = get_settings().embedding_model
    logger.info("loading embedding model %s", name)
    model = SentenceTransformer(name, device="cpu")
    dim = model.get_embedding_dimension()
    if dim != EMBEDDING_DIM:
        # The movie_embeddings column is vector(384); a different size cannot be stored.
        raise ValueError(f"{name} makes {dim}-dim vectors, the database expects {EMBEDDING_DIM}")
    return model


def _encode(texts: list[str]) -> list[list[float]]:
    vectors = get_model().encode(
        texts,
        batch_size=BATCH_SIZE,
        # Length 1 for every vector: cosine similarity becomes a plain dot product, and
        # the scores of different movies are comparable.
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,  # a progress bar per call floods the worker log
    )
    return vectors.tolist()


def embed_passages(texts: list[str]) -> list[list[float]]:
    """Embed documents to store (movie texts)."""
    return _encode([PASSAGE_PREFIX + text for text in texts])


def embed_query(text: str) -> list[float]:
    """Embed a search text (a user's request)."""
    return _encode([QUERY_PREFIX + text])[0]
