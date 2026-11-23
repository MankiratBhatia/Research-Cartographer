"""Sentence embeddings for papers and queries (plan §8.3).

Policy, all of it enforced here so no caller can get it wrong:

- Documents are embedded as `"{title}. {abstract}"`; queries get the model's retrieval
  instruction prefix. The prefix is for queries *only* — adding it to documents (or
  forgetting it on queries) silently degrades retrieval.
- Every vector is L2-normalised, so the dot product of two vectors is their cosine.
- Identical text yields an identical vector: duplicates inside a call are encoded once
  and results are kept in a small in-memory cache, so repeats never reach the model.

The persistent cache (`paper_embeddings`) lives in storage and is driven by
`app.pipeline`; this module has no database dependency. The heavy `sentence_transformers`
import is deferred until the model is first needed, so importing `app.ml` stays cheap
and tests can inject a fake backend instead of downloading a model.

Dependency rule: may import only `app.config` and `app.ml.*`.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

import numpy as np
import structlog

from app.config import get_settings

log = structlog.get_logger(__name__)

# bge-*-v1.5 retrieval instruction; applies to queries only.
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
DEFAULT_BATCH_SIZE = 32  # CPU-friendly (plan §8.3)
MAX_SEQ_LENGTH = 512
_MEMORY_CACHE_SIZE = 4096


def paper_text(title: str, abstract: str) -> str:
    """The text that represents a paper: title and abstract, never truncated in storage."""
    return f"{title.strip()}. {abstract.strip()}"


def text_hash(text: str) -> str:
    """Stable fingerprint of the embedded text; a changed hash means re-embed."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EncoderBackend(Protocol):
    """What `Embedder` needs from a model. Vectors need not be normalised."""

    @property
    def dim(self) -> int: ...

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray: ...

    def count_truncated(self, texts: list[str]) -> int:
        """How many of `texts` exceed the model's token limit."""
        ...


class SentenceTransformerBackend:
    """CPU `sentence-transformers` model, loaded on construction."""

    def __init__(self, model_name: str, max_seq_length: int = MAX_SEQ_LENGTH) -> None:
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(model_name, device="cpu")
        self._model.max_seq_length = max_seq_length
        self._max_seq_length = max_seq_length

    @property
    def dim(self) -> int:
        # Renamed in newer sentence-transformers; the old name still works but warns.
        getter = getattr(self._model, "get_embedding_dimension", None)
        dim = getter() if getter is not None else self._model.get_sentence_embedding_dimension()
        if dim is None:
            raise RuntimeError("embedding model did not report its dimension")
        return int(dim)

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        vectors = self._model.encode(
            texts,
            batch_size=batch_size,
            convert_to_numpy=True,
            normalize_embeddings=False,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)

    def count_truncated(self, texts: list[str]) -> int:
        ids = self._model.tokenizer(texts, truncation=False, add_special_tokens=True)["input_ids"]
        return sum(1 for seq in ids if len(seq) > self._max_seq_length)


def _l2_normalise(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    safe = np.where(norms == 0.0, 1.0, norms)  # a zero vector stays zero, never NaN
    return np.asarray(vectors / safe, dtype=np.float32)


class Embedder:
    def __init__(
        self,
        model_name: str,
        *,
        backend: EncoderBackend | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
        query_prefix: str | None = None,
    ) -> None:
        self.model_name = model_name
        self._backend = backend
        self._batch_size = batch_size
        self._query_prefix = (
            query_prefix
            if query_prefix is not None
            else (BGE_QUERY_PREFIX if "bge" in model_name.lower() else "")
        )
        self._memory: OrderedDict[str, np.ndarray] = OrderedDict()

    @property
    def backend(self) -> EncoderBackend:
        if self._backend is None:
            log.info("embedder.loading_model", model=self.model_name)
            self._backend = SentenceTransformerBackend(self.model_name)
        return self._backend

    @property
    def dim(self) -> int:
        return self.backend.dim

    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray:
        """Embed `texts` as a `(len(texts), dim)` float32 array of unit vectors.

        `is_query=True` prepends the retrieval prefix; documents are embedded as given.
        """
        if not texts:
            return np.empty((0, self.dim), dtype=np.float32)
        prepared = [self._query_prefix + t for t in texts] if is_query else list(texts)

        vectors: dict[str, np.ndarray] = {}
        missing: list[str] = []
        for text in dict.fromkeys(prepared):
            cached = self._memory.get(text)
            if cached is None:
                missing.append(text)
            else:
                vectors[text] = cached
                self._memory.move_to_end(text)

        if missing:
            truncated = self.backend.count_truncated(missing)
            if truncated:
                log.info("embedder.truncated", truncated=truncated, of=len(missing))
            raw = np.asarray(self.backend.encode(missing, self._batch_size), dtype=np.float32)
            for text, vector in zip(missing, _l2_normalise(raw), strict=True):
                vectors[text] = vector
                self._memory[text] = vector
            while len(self._memory) > _MEMORY_CACHE_SIZE:
                self._memory.popitem(last=False)

        return np.stack([vectors[p] for p in prepared]).astype(np.float32, copy=False)


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    """The process-wide embedder for the configured model (the model loads on first use)."""
    return Embedder(get_settings().embedding_model)
