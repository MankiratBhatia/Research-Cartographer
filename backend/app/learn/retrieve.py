"""Hybrid retrieval over passages (`contract_v1` section 5.10; plan section 6, decision A4-6 (a)).

A `Retriever` is built over one scope of candidates: the passages and abstract sentences of a
set of course papers, or, separately, the passages of allow-listed reference sources. Its
BM25 statistics come from that scope only, so the caller builds one retriever per scope
(`Retriever.scoped` builds a narrower one).

- **Query:** the sentence.
- **Ranks:** BM25 (`app.ml.bm25`, `k1` 1.5, `b` 0.75, its tokenizer and query handling) over the
  candidate's text (a passage, or the window of an abstract sentence), and the dot product of
  the candidate's stored vector with the query vector from the injected encoder (both
  L2-normalised by the app's embedder, so the dot product is the cosine). Each list ranks every
  candidate from 1; equal scores keep the candidate order.
- **Fusion:** RRF, `1 / (60 + rank)` summed over the two lists.
- **Order and ties:** candidates are kept sorted by `Candidate.sort_key` (passages by id
  ascending, then abstract sentences by paper id and start), and every tie, in a list or in the
  fused score, goes to the earlier candidate in that order.
- **Top:** 5.

**Long passages (A4-6 (a)).** One vector per passage; a passage longer than the model's 512
tokens is truncated by the model when its vector is made, while BM25 sees the whole passage.
They are counted, never split: `long_passages` holds the count from the injected counter.

Retrieval decides which candidates a rule sees; the verifier records them. It is not part of
the scoring contract (contract section 4).

Dependency rule: `app.learn.*`, `app.ml.bm25`, numpy and the standard library.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from app.ml.bm25 import BM25

RETRIEVE_VERSION = "retrieve_v1"
TOP = 5
RRF_K = 60
BM25_K1 = 1.5
BM25_B = 0.75


class QueryEncoder(Protocol):
    """What retrieval needs from the embedder: unit vectors for queries."""

    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray: ...


@dataclass(frozen=True)
class Candidate:
    """A passage, or one sentence of a paper's stored abstract.

    `text` is the whole container (the passage text, or the abstract); `start` and `end` mark
    the window retrieval reads (the whole passage, or the abstract sentence). Spans are searched
    inside the window but their boundary rules read the whole container (contract 5.2).
    """

    paper_id: str | None
    text: str
    passage_id: int | None = None
    source_id: int | None = None
    start: int = 0
    end: int | None = None

    def __post_init__(self) -> None:
        if self.passage_id is None and self.paper_id is None:
            raise ValueError("an abstract candidate names its paper")
        hi = len(self.text) if self.end is None else self.end
        if not 0 <= self.start <= hi <= len(self.text):
            raise ValueError("window outside the text")

    @property
    def is_abstract(self) -> bool:
        return self.passage_id is None

    @property
    def window_end(self) -> int:
        return len(self.text) if self.end is None else self.end

    @property
    def window(self) -> str:
        return self.text[self.start : self.window_end]

    @property
    def ref(self) -> int | str:
        """The id recorded in the verification log (`LogEntry.candidates`)."""
        if self.passage_id is not None:
            return self.passage_id
        return f"abstract:{self.paper_id}:{self.start}:{self.window_end}"

    @property
    def sort_key(self) -> tuple[int, int, str, int]:
        if self.passage_id is not None:
            return (0, self.passage_id, "", 0)
        return (1, 0, self.paper_id or "", self.start)


def _ranks(scores: np.ndarray) -> np.ndarray:
    """1-based rank of every index; equal scores keep index order."""
    order = np.argsort(-scores, kind="stable")
    ranks = np.empty(len(scores), dtype=np.int64)
    ranks[order] = np.arange(1, len(scores) + 1)
    return ranks


class Retriever:
    def __init__(
        self,
        candidates: Sequence[Candidate],
        vectors: np.ndarray,
        encoder: QueryEncoder,
        *,
        count_long: Callable[[Sequence[str]], int] | None = None,
    ) -> None:
        if vectors.ndim != 2 or vectors.shape[0] != len(candidates):
            raise ValueError("one vector per candidate")
        order = sorted(range(len(candidates)), key=lambda i: candidates[i].sort_key)
        self._candidates = [candidates[i] for i in order]
        refs = [c.ref for c in self._candidates]
        if len(set(refs)) != len(refs):
            raise ValueError("candidates must be distinct")
        self._vectors = np.asarray(vectors[order], dtype=np.float64)
        self._encoder = encoder
        self._count_long = count_long
        self._bm25 = BM25([c.window for c in self._candidates], k1=BM25_K1, b=BM25_B)
        self.long_passages = (
            count_long([c.window for c in self._candidates if not c.is_abstract])
            if count_long is not None
            else 0
        )

    @property
    def candidates(self) -> list[Candidate]:
        return list(self._candidates)

    def __len__(self) -> int:
        return len(self._candidates)

    def scoped(self, keep: Callable[[Candidate], bool]) -> Retriever:
        """A retriever over the candidates `keep` accepts, with its own BM25 statistics."""
        idx = [i for i, c in enumerate(self._candidates) if keep(c)]
        return Retriever(
            [self._candidates[i] for i in idx],
            self._vectors[idx] if idx else np.zeros((0, self._vectors.shape[1])),
            self._encoder,
            count_long=self._count_long,
        )

    def for_papers(self, paper_ids: Collection[str]) -> Retriever:
        wanted = frozenset(paper_ids)
        return self.scoped(lambda c: c.paper_id in wanted)

    def search(self, sentence: str, top: int = TOP) -> list[Candidate]:
        """The `top` candidates for `sentence`, best first (module docstring)."""
        n = len(self._candidates)
        if n == 0:
            return []
        lexical = _ranks(self._bm25.scores([sentence]))
        query = np.asarray(self._encoder.encode([sentence], is_query=True), dtype=np.float64)
        dense = _ranks(self._vectors @ query[0])
        fused = 1.0 / (RRF_K + lexical) + 1.0 / (RRF_K + dense)
        order = np.argsort(-fused, kind="stable")
        return [self._candidates[int(i)] for i in order[:top]]


class HybridRetrieval:
    """The verifier's two retrieval scopes (contract 5.10): course-paper candidates, narrowed
    to a lesson's course papers (one BM25 index per paper set, cached), and the reference
    candidates of allow-listed sources."""

    def __init__(self, course: Retriever, reference: Retriever, *, top: int = TOP) -> None:
        self._course = course
        self._reference = reference
        self._top = top
        self._scoped: dict[frozenset[str], Retriever] = {}

    def course(self, sentence: str, paper_ids: frozenset[str]) -> list[Candidate]:
        scoped = self._scoped.get(paper_ids)
        if scoped is None:
            scoped = self._course.for_papers(paper_ids)
            self._scoped[paper_ids] = scoped
        return scoped.search(sentence, self._top)

    def reference(self, sentence: str) -> list[Candidate]:
        return self._reference.search(sentence, self._top)


class PaperRanker:
    """The rankings of `computed` blocks (`app.learn.blocks.ComputedRule`): one document per
    course paper (the caller passes its title and abstract, and its stored vector), ranked for
    a query by BM25 (`bm25`), by the dot product of unit vectors (`cosine`), or by RRF of the
    two complete rankings (`rrf`, k 60). Only the papers asked for are ranked, with BM25
    statistics over those papers alone; the top 5 are returned; every tie goes to the smaller
    paper id. Same rule as try-it (`app.learn.tryit`)."""

    def __init__(
        self,
        texts: Mapping[str, str],
        vectors: Mapping[str, np.ndarray],
        encoder: QueryEncoder,
        *,
        top: int = TOP,
    ) -> None:
        if set(texts) != set(vectors):
            raise ValueError("one text and one vector per paper")
        self._texts = dict(texts)
        self._vectors = {k: np.asarray(v, dtype=np.float64) for k, v in vectors.items()}
        self._encoder = encoder
        self._top = top

    def __call__(self, rule: str, query: str, paper_ids: Collection[str]) -> list[str]:
        ids = sorted(p for p in set(paper_ids) if p in self._texts)
        if not ids:
            return []
        lexical = _ranks(BM25([self._texts[p] for p in ids], k1=BM25_K1, b=BM25_B).scores([query]))
        if rule == "bm25":
            ranks = lexical.astype(np.float64)
            order = np.argsort(ranks, kind="stable")
        else:
            q = np.asarray(self._encoder.encode([query], is_query=True), dtype=np.float64)[0]
            dense = _ranks(np.array([float(self._vectors[p] @ q) for p in ids]))
            if rule == "cosine":
                order = np.argsort(dense, kind="stable")
            elif rule == "rrf":
                fused = 1.0 / (RRF_K + lexical) + 1.0 / (RRF_K + dense)
                order = np.argsort(-fused, kind="stable")
            else:
                raise ValueError(f"unknown ranking rule {rule!r}")
        return [ids[int(i)] for i in order[: self._top]]
