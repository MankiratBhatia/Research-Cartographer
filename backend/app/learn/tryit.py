"""Try it on the papers (L1): a lesson's fixed questions run through three searches.

For each question, over the course's papers (title plus abstract, one document per paper):

- keyword: BM25 (`app.ml.bm25`, k1 = `BM25_K1`, b = `BM25_B`);
- meaning: dot product of unit vectors from the embedder (the caller embeds the papers and the
  questions; this module never loads a model);
- both: reciprocal rank fusion of the two complete rankings, 1 / (`RRF_K` + rank) per list.

Each list keeps the `TOP` best; ties break on paper id, so the result depends only on the
inputs. This shows how the searches differ on the field's own papers. It is not an evaluation:
nobody has judged which papers are relevant to a question.

Dependency rule: may import `app.learn.*`, `app.ml.bm25`, numpy and the standard library.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from app.learn.dto import TryHitDTO, TryItDTO, TryQueryDTO
from app.ml.bm25 import BM25

# The settings below are part of a course's re-run key, so changing one rebuilds the courses.
# A change to anything else that decides the lists (this module's code, or the tokenizer of
# `app.ml.bm25`) needs a new TRY_VERSION.
TRY_VERSION = "try_v1"
TOP = 5
RRF_K = 60
BM25_K1 = 1.5
BM25_B = 0.75


def _order(scores: np.ndarray) -> list[int]:
    """Indices best first; equal scores keep index order (the ids are sorted)."""
    return [int(i) for i in np.argsort(-scores, kind="stable")]


def try_it(
    queries: Sequence[str],
    *,
    paper_ids: Sequence[str],
    texts: Sequence[str],
    doc_vectors: np.ndarray,
    query_vectors: np.ndarray,
    hits: Mapping[str, TryHitDTO],
    embedding_model: str,
) -> TryItDTO:
    """The three top lists for each query. `paper_ids` must be sorted and match `texts`,
    the rows of `doc_vectors` and the keys of `hits`; `query_vectors` has one row per query."""
    ids = list(paper_ids)
    if ids != sorted(ids) or len(set(ids)) != len(ids):
        raise ValueError("paper ids must be sorted and distinct")
    if len(texts) != len(ids) or doc_vectors.shape[0] != len(ids):
        raise ValueError("texts and vectors must match the paper ids")
    if query_vectors.shape[0] != len(queries):
        raise ValueError("one query vector per query")
    missing = [pid for pid in ids if pid not in hits]
    if missing:
        raise ValueError(f"no title for papers {missing[:5]}")

    bm25 = BM25(list(texts), k1=BM25_K1, b=BM25_B)
    out: list[TryQueryDTO] = []
    for query, qv in zip(queries, query_vectors, strict=True):
        keyword = _order(bm25.scores([query]))
        meaning = _order(np.asarray(doc_vectors @ qv, dtype=np.float64))
        fused = np.zeros(len(ids), dtype=np.float64)
        for ranking in (keyword, meaning):
            for rank, i in enumerate(ranking, start=1):
                fused[i] += 1.0 / (RRF_K + rank)
        both = _order(fused)
        top_k, top_m, top_b = keyword[:TOP], meaning[:TOP], both[:TOP]
        out.append(
            TryQueryDTO(
                query=query,
                keyword=[hits[ids[i]] for i in top_k],
                meaning=[hits[ids[i]] for i in top_m],
                both=[hits[ids[i]] for i in top_b],
                shared=len(set(top_k) & set(top_m)),
            )
        )
    return TryItDTO(
        papers=len(ids),
        top=TOP,
        bm25_k1=BM25_K1,
        bm25_b=BM25_B,
        embedding_model=embedding_model,
        rrf_k=RRF_K,
        queries=out,
    )
