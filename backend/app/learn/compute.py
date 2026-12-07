"""The compute catalogue `compute_v1` (`contract_v1` section 6): every number in an Example.

Each function takes the record's `inputs` (a mapping, keys below) and returns its outputs with
the exact formula of the contract. `evaluate` dispatches by name; `round_outputs` rounds every
float of an output to the record's declared precision (ints, ids and structure unchanged).

| Function | Input keys | Output |
|---|---|---|
| `dot` | `a`, `b` | float |
| `norm` | `a` | float |
| `cosine` | `a`, `b` (both non-zero) | float |
| `bm25` | `query`, `documents`, optional `k1` (1.5), `b` (0.75) | one float per document |
| `rrf` | `lists`, optional `k` (60) | `[{"id", "score"}]`, score descending, ties by id ascending |
| `recall_at_k` | `ranking`, `relevant`, `k` | float |
| `precision_at_k` | `ranking`, `relevant`, `k` | float |
| `reciprocal_rank` | `ranking`, `relevant` | float |
| `ndcg_at_k` | `ranking`, `relevant`, `k` | float |
| `chunk_spans` | `n`, `size`, `overlap` | `{"spans": [[s, e], ...], "count": c}` |
| `softmax` | `x` | one float per entry |
| `attention_weights` | `q`, `K` | one float per key |

Contract section 12, C8 (2026-12-07) fixes the input keys of the table above, that `rrf`
compares ids as strings for its tie-break, and the edge cases: `recall_at_k` with an empty
relevant set, `precision_at_k` with k < 1 and a zero vector in `cosine` are refused
(`ComputeError`), never given a made-up value; `ndcg_at_k`'s ideal ranking places
min(k, |relevant|) relevant items first, and the result is 0 when the relevant set is empty or
none of them is ranked in the top k.

A bad input (missing key, wrong shape, unequal lengths) raises `ComputeError`, so a record the
verifier cannot recompute is never shown.

Dependency rule: standard library only.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

COMPUTE_VERSION = "compute_v1"

ComputeFunction = Literal[
    "dot",
    "norm",
    "cosine",
    "bm25",
    "rrf",
    "recall_at_k",
    "precision_at_k",
    "reciprocal_rank",
    "ndcg_at_k",
    "chunk_spans",
    "softmax",
    "attention_weights",
]

BM25_K1 = 1.5
BM25_B = 0.75
RRF_K = 60


class ComputeError(ValueError):
    """A compute record's inputs cannot be computed by its function."""


def _vector(inputs: Mapping[str, Any], key: str) -> list[float]:
    value = inputs.get(key)
    if not isinstance(value, list) or not value:
        raise ComputeError(f"{key} must be a non-empty list of numbers")
    if any(isinstance(v, bool) or not isinstance(v, int | float) for v in value):
        raise ComputeError(f"{key} must hold numbers only")
    return [float(v) for v in value]


def _int(inputs: Mapping[str, Any], key: str, *, minimum: int = 0) -> int:
    value = inputs.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ComputeError(f"{key} must be an integer >= {minimum}")
    return value


def _number(inputs: Mapping[str, Any], key: str, default: float) -> float:
    value = inputs.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ComputeError(f"{key} must be a number")
    return float(value)


def _ids(value: Any, key: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(v, str | int) for v in value):
        raise ComputeError(f"{key} must be a list of ids")
    return [str(v) for v in value]


def _known(inputs: Mapping[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(inputs) - allowed)
    if extra:
        raise ComputeError(f"unknown inputs {extra}")


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        raise ComputeError("vectors of unequal length")
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def norm(a: Sequence[float]) -> float:
    return math.sqrt(math.fsum(x * x for x in a))


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    na, nb = norm(a), norm(b)
    if na == 0.0 or nb == 0.0:
        raise ComputeError("cosine of a zero vector")
    return dot(a, b) / (na * nb)


def bm25(
    query: Sequence[str],
    documents: Sequence[Sequence[str]],
    k1: float = BM25_K1,
    b: float = BM25_B,
) -> list[float]:
    """Contract section 6: idf ln(1 + (N - n + 0.5)/(n + 0.5)); a repeated query token once."""
    n_docs = len(documents)
    if n_docs == 0:
        return []
    counts = [Counter(doc) for doc in documents]
    lengths = [len(doc) for doc in documents]
    avgdl = sum(lengths) / n_docs
    terms = list(dict.fromkeys(query))
    scores: list[float] = []
    for tf, length in zip(counts, lengths, strict=True):
        total = 0.0
        for term in terms:
            f = tf.get(term, 0)
            if not f:
                continue
            n_t = sum(1 for c in counts if term in c)
            idf = math.log(1.0 + (n_docs - n_t + 0.5) / (n_t + 0.5))
            total += idf * f * (k1 + 1.0) / (f + k1 * (1.0 - b + b * length / avgdl))
        scores.append(total)
    return scores


def rrf(lists: Sequence[Sequence[str]], k: float = RRF_K) -> list[dict[str, Any]]:
    scores: dict[str, float] = {}
    for ranking in lists:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"id": item, "score": score} for item, score in ordered]


def recall_at_k(ranking: Sequence[str], relevant: Sequence[str], k: int) -> float:
    rel = set(relevant)
    if not rel:
        raise ComputeError("recall needs at least one relevant item")
    return len(rel & set(ranking[:k])) / len(rel)


def precision_at_k(ranking: Sequence[str], relevant: Sequence[str], k: int) -> float:
    if k < 1:
        raise ComputeError("precision needs k >= 1")
    return len(set(relevant) & set(ranking[:k])) / k


def reciprocal_rank(ranking: Sequence[str], relevant: Sequence[str]) -> float:
    rel = set(relevant)
    for rank, item in enumerate(ranking, start=1):
        if item in rel:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranking: Sequence[str], relevant: Sequence[str], k: int) -> float:
    rel = set(relevant)
    dcg = math.fsum(
        1.0 / math.log2(i + 1) for i, item in enumerate(ranking[:k], start=1) if item in rel
    )
    ideal = math.fsum(1.0 / math.log2(i + 1) for i in range(1, min(k, len(rel)) + 1))
    return 0.0 if ideal == 0.0 else dcg / ideal


def chunk_spans(n: int, size: int, overlap: int) -> dict[str, Any]:
    if size < 1 or not 0 <= overlap < size:
        raise ComputeError("chunking needs size >= 1 and 0 <= overlap < size")
    spans: list[list[int]] = []
    start = 0
    while True:
        end = min(start + size, n)
        spans.append([start, end])
        if end == n:
            break
        start += size - overlap
    return {"spans": spans, "count": len(spans)}


def softmax(x: Sequence[float]) -> list[float]:
    top = max(x)  # shifting by the maximum leaves the result unchanged and avoids overflow
    exps = [math.exp(v - top) for v in x]
    total = math.fsum(exps)
    return [e / total for e in exps]


def attention_weights(q: Sequence[float], keys: Sequence[Sequence[float]]) -> list[float]:
    d = len(q)
    if any(len(key) != d for key in keys):
        raise ComputeError("every key has the query's dimension")
    return softmax([dot(q, key) / math.sqrt(d) for key in keys])


def _ranking_inputs(inputs: Mapping[str, Any], with_k: bool) -> tuple[list[str], list[str], int]:
    _known(inputs, {"ranking", "relevant", "k"} if with_k else {"ranking", "relevant"})
    ranking = _ids(inputs.get("ranking"), "ranking")
    relevant = _ids(inputs.get("relevant"), "relevant")
    k = _int(inputs, "k", minimum=0) if with_k else 0
    return ranking, relevant, k


def _tokens(value: Any, key: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        raise ComputeError(f"{key} must be a list of tokens")
    return list(value)


def _run_bm25(inputs: Mapping[str, Any]) -> list[float]:
    _known(inputs, {"query", "documents", "k1", "b"})
    docs = inputs.get("documents")
    if not isinstance(docs, list):
        raise ComputeError("documents must be a list of token lists")
    return bm25(
        _tokens(inputs.get("query"), "query"),
        [_tokens(d, "documents") for d in docs],
        k1=_number(inputs, "k1", BM25_K1),
        b=_number(inputs, "b", BM25_B),
    )


def _run_rrf(inputs: Mapping[str, Any]) -> list[dict[str, Any]]:
    _known(inputs, {"lists", "k"})
    lists = inputs.get("lists")
    if not isinstance(lists, list) or not lists:
        raise ComputeError("lists must be a non-empty list of rankings")
    return rrf([_ids(r, "lists") for r in lists], k=_number(inputs, "k", RRF_K))


def _two(inputs: Mapping[str, Any]) -> tuple[list[float], list[float]]:
    _known(inputs, {"a", "b"})
    return _vector(inputs, "a"), _vector(inputs, "b")


def _attention(inputs: Mapping[str, Any]) -> list[float]:
    _known(inputs, {"q", "K"})
    keys = inputs.get("K")
    if not isinstance(keys, list) or not keys:
        raise ComputeError("K must be a non-empty list of vectors")
    return attention_weights(_vector(inputs, "q"), [_vector({"k": k}, "k") for k in keys])


def _chunks(inputs: Mapping[str, Any]) -> dict[str, Any]:
    _known(inputs, {"n", "size", "overlap"})
    return chunk_spans(_int(inputs, "n"), _int(inputs, "size", minimum=1), _int(inputs, "overlap"))


def _single(inputs: Mapping[str, Any], key: str) -> list[float]:
    _known(inputs, {key})
    return _vector(inputs, key)


_DISPATCH: dict[str, Callable[[Mapping[str, Any]], Any]] = {
    "dot": lambda i: dot(*_two(i)),
    "norm": lambda i: norm(_single(i, "a")),
    "cosine": lambda i: cosine(*_two(i)),
    "bm25": _run_bm25,
    "rrf": _run_rrf,
    "recall_at_k": lambda i: recall_at_k(*_ranking_inputs(i, True)),
    "precision_at_k": lambda i: precision_at_k(*_ranking_inputs(i, True)),
    "reciprocal_rank": lambda i: reciprocal_rank(*_ranking_inputs(i, False)[:2]),
    "ndcg_at_k": lambda i: ndcg_at_k(*_ranking_inputs(i, True)),
    "chunk_spans": _chunks,
    "softmax": lambda i: softmax(_single(i, "x")),
    "attention_weights": _attention,
}


def evaluate(function: str, inputs: Mapping[str, Any]) -> Any:
    """The exact outputs of `function` on `inputs` (unrounded)."""
    run = _DISPATCH.get(function)
    if run is None:
        raise ComputeError(f"unknown compute function {function!r}")
    return run(inputs)


def round_outputs(value: Any, precision: int) -> Any:
    """Every float rounded to `precision` decimal places (Python's `round`)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return round(value, precision)
    if isinstance(value, list):
        return [round_outputs(v, precision) for v in value]
    if isinstance(value, dict):
        return {k: round_outputs(v, precision) for k, v in value.items()}
    return value


def flatten_numbers(value: Any) -> list[float]:
    """Every number in `value`, depth first, in order (ints and floats; not bools)."""
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, list):
        return [n for v in value for n in flatten_numbers(v)]
    if isinstance(value, dict):
        return [n for v in value.values() for n in flatten_numbers(v)]
    return []
