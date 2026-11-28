"""common.embeddings with a fake model: no download, no torch inference."""

import math
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from common import embeddings
from common.models import EMBEDDING_DIM


class FakeModel:
    """Mimics SentenceTransformer.encode: deterministic, unnormalized unless asked."""

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim
        self.seen: list[str] = []

    def get_embedding_dimension(self) -> int:
        return self.dim

    def encode(
        self, texts, *, batch_size, normalize_embeddings, convert_to_numpy, show_progress_bar
    ):
        self.seen.extend(texts)
        vectors = np.array([[len(text) + i for i in range(self.dim)] for text in texts], float)
        if normalize_embeddings:
            vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors


@pytest.fixture
def fake_model(monkeypatch) -> FakeModel:
    model = FakeModel()
    monkeypatch.setattr(embeddings, "get_model", lambda: model)
    return model


def test_passages_and_queries_get_their_e5_prefix(fake_model) -> None:
    embeddings.embed_passages(["Interstellar (2014)."])
    embeddings.embed_query("um filme sobre buracos de minhoca")

    assert fake_model.seen == [
        "passage: Interstellar (2014).",
        "query: um filme sobre buracos de minhoca",
    ]


def test_vectors_have_the_column_size_and_unit_length(fake_model) -> None:
    vectors = embeddings.embed_passages(["a", "longer text"]) + [embeddings.embed_query("b")]

    for vector in vectors:
        assert isinstance(vector, list)  # plain floats, ready for the database driver
        assert len(vector) == EMBEDDING_DIM
        assert math.isclose(math.sqrt(sum(x * x for x in vector)), 1.0, rel_tol=1e-6)


def test_a_model_with_another_vector_size_is_refused(monkeypatch) -> None:
    # A stand-in module: get_model imports SentenceTransformer from it, and the real
    # package (which loads torch, ~8 s) is never imported by the tests.
    fake_package = SimpleNamespace(SentenceTransformer=lambda *a, **k: FakeModel(768))
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_package)
    embeddings.get_model.cache_clear()
    try:
        with pytest.raises(ValueError, match="768-dim"):
            embeddings.get_model()
    finally:
        embeddings.get_model.cache_clear()  # do not leave the fake cached for other tests
