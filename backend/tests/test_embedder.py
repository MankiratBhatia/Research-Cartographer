from __future__ import annotations

import hashlib

import numpy as np
import pytest
import structlog
from structlog.testing import capture_logs

from app.ml import embedder as embedder_module
from app.ml.embedder import (
    BGE_QUERY_PREFIX,
    Embedder,
    paper_text,
    text_hash,
)

DIM = 8


class FakeBackend:
    """Deterministic stand-in for a model: a vector derived from the text's hash.

    Records every batch it is asked to encode, so tests can assert on cache behaviour.
    """

    def __init__(self, dim: int = DIM, truncate_over: int | None = None) -> None:
        self._dim = dim
        self._truncate_over = truncate_over
        self.calls: list[list[str]] = []

    @property
    def dim(self) -> int:
        return self._dim

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.calls.append(list(texts))
        out = np.zeros((len(texts), self._dim), dtype=np.float32)
        for i, text in enumerate(texts):
            digest = hashlib.sha256(text.encode()).digest()
            out[i] = np.frombuffer(digest[: self._dim], dtype=np.uint8).astype(np.float32) + 1.0
        return out * 3.7  # deliberately not unit length

    def count_truncated(self, texts: list[str]) -> int:
        limit = self._truncate_over
        return 0 if limit is None else sum(1 for t in texts if len(t) > limit)

    @property
    def encoded(self) -> list[str]:
        return [t for call in self.calls for t in call]


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def embedder(backend: FakeBackend) -> Embedder:
    return Embedder("BAAI/bge-small-en-v1.5", backend=backend)


def test_embeddings_are_l2_normalised(embedder: Embedder):
    vectors = embedder.encode(["alpha", "beta", "gamma"])
    assert vectors.shape == (3, DIM) and vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-6)


def test_identical_text_gives_identical_vector(embedder: Embedder):
    first = embedder.encode(["same text"])
    again = embedder.encode(["same text"])
    mixed = embedder.encode(["other", "same text"])
    assert np.array_equal(first, again)
    assert np.array_equal(first[0], mixed[1])


def test_cache_hit_does_not_reencode(embedder: Embedder, backend: FakeBackend):
    embedder.encode(["a", "b"])
    assert backend.encoded == ["a", "b"]

    embedder.encode(["b", "a"])  # fully cached
    assert backend.encoded == ["a", "b"]

    embedder.encode(["a", "c"])  # only the new text reaches the model
    assert backend.encoded == ["a", "b", "c"]


def test_duplicates_within_one_call_are_encoded_once(embedder: Embedder, backend: FakeBackend):
    vectors = embedder.encode(["x", "y", "x"])
    assert backend.encoded == ["x", "y"]
    assert np.array_equal(vectors[0], vectors[2])


def test_query_prefix_is_applied_only_to_queries(embedder: Embedder, backend: FakeBackend):
    embedder.encode(["topic"], is_query=True)
    embedder.encode(["topic"], is_query=False)
    assert backend.encoded == [BGE_QUERY_PREFIX + "topic", "topic"]


def test_query_and_document_vectors_differ_for_a_prefixed_model(embedder: Embedder):
    query = embedder.encode(["topic"], is_query=True)
    document = embedder.encode(["topic"])
    assert not np.array_equal(query, document)


def test_no_prefix_for_models_that_do_not_use_one(backend: FakeBackend):
    plain = Embedder("some/other-model", backend=backend)
    plain.encode(["topic"], is_query=True)
    assert backend.encoded == ["topic"]


def test_explicit_prefix_overrides_the_default(backend: FakeBackend):
    custom = Embedder("some/other-model", backend=backend, query_prefix="query: ")
    custom.encode(["topic"], is_query=True)
    assert backend.encoded == ["query: topic"]


def test_zero_vector_stays_zero_not_nan():
    class ZeroBackend(FakeBackend):
        def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
            return np.zeros((len(texts), self.dim), dtype=np.float32)

    vectors = Embedder("m", backend=ZeroBackend()).encode(["a"])
    assert not np.isnan(vectors).any() and not vectors.any()


def test_empty_input_returns_an_empty_matrix(embedder: Embedder, backend: FakeBackend):
    assert embedder.encode([]).shape == (0, DIM)
    assert backend.calls == []


def test_truncation_is_logged(monkeypatch: pytest.MonkeyPatch):
    # An earlier test may have configured logging above INFO (CI sets LOG_LEVEL=WARNING), which
    # would drop the event before it can be captured. Give the embedder an unfiltered logger.
    structlog.reset_defaults()
    monkeypatch.setattr(embedder_module, "log", structlog.get_logger("embedder-test"))
    truncating = Embedder("m", backend=FakeBackend(truncate_over=5))
    with capture_logs() as logs:
        truncating.encode(["short", "definitely too long"])
    assert any(e["event"] == "embedder.truncated" and e["truncated"] == 1 for e in logs)


def test_memory_cache_is_bounded(monkeypatch: pytest.MonkeyPatch, backend: FakeBackend):
    monkeypatch.setattr("app.ml.embedder._MEMORY_CACHE_SIZE", 2)
    small = Embedder("m", backend=backend)
    vectors = small.encode(["a", "b", "c", "d"])  # more than the cache holds
    assert vectors.shape == (4, DIM)  # the call still returns every vector
    small.encode(["a"])  # evicted earlier, so it is encoded again
    assert backend.encoded.count("a") == 2


def test_paper_text_joins_title_and_abstract():
    assert paper_text(" A Title ", " An abstract. ") == "A Title. An abstract."


def test_text_hash_is_stable_and_changes_with_the_text():
    assert text_hash("abc") == text_hash("abc")
    assert text_hash("abc") != text_hash("abd")
