"""Open problems (plan section 12.5): the extracted limitations of usable papers, grouped by
embedding cosine. Extracted and cited, never generated: every shown text is a stored
limitation, verbatim, with a verified quote. Pure code, no LLM.

The rules (the application's declared rules of `docs/EVALUATION_PROTOCOL_PHASE_6.md`,
section 3):

- Items: for each USABLE paper (contract C3) in rank order, its `insights.limitations[i]` in
  list order. The text is used exactly as stored (no trimming, case folding or
  normalisation) and embedded as a document (`is_query=False`) by the injected embedder.
- Quotes: a limitation's evidence is a stored span of its insight whose `field` is exactly
  `limitations[i]` (grounding names a kept item's spans by its index in the stored list) and
  whose quote is not blank. When several qualify, the one with the smallest
  `evidence_span_id` is shown (fixed here). A limitation with no such span is DROPPED before
  grouping (it never reaches a group and never shows without a quote) and is reported in
  `unquoted`. Grounding keeps a limitation only with a located quote, so this happens only
  when stored data is inconsistent.
- Cosine: the vectors are copied to float64; cos(a, b) = fsum(a * b) / (sqrt(fsum(a * a)) *
  sqrt(fsum(b * b))), clipped to [-1, 1]. `math.fsum` is correctly rounded, so the value
  does not depend on BLAS or summation order, and the matrix is symmetric by construction.
- Grouping: greedy complete linkage. Each item, in item order, joins the existing group whose
  MINIMUM cosine to its members is highest, if that minimum is >= `threshold`; otherwise it
  starts a new group. So no group holds a pair below the threshold, and a chain A~B, B~C with
  A !~ C does not put all three together. Ties between groups (equal minimum, compared
  exactly): the group created first (fixed here).
- `frequency` = distinct papers among the members. Members are listed in item order (paper
  rank, then list order).
- Representative: the member with the highest mean cosine to the other members (exact
  comparison); ties by item order (paper rank, then list order). A one-member group's
  representative is its member. The problem's `text` is the representative's text verbatim.
- Order: frequency descending, then the best member paper rank, then the earliest member
  (item order). One-member groups are included and rank below larger ones by this order.
  `rank` is 1-based. The first `limit` groups are shown (5 by the protocol).

Dependency rule: pure; numpy, the standard library and `app.landscape.*` only. No session,
settings, clock or network; the embedder is injected.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from app.landscape.dto import OpenProblemDTO, ProblemMemberDTO

TOP_PROBLEMS = 5  # frozen by the Phase 6 protocol


class DocumentEmbedder(Protocol):
    """What `app.ml.embedder.Embedder` offers: unit vectors, one row per text."""

    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray: ...


@dataclass(frozen=True)
class LimitationSpan:
    evidence_span_id: int
    field: str  # as stored, e.g. "limitations[2]"; spans of other fields are ignored
    quote: str


@dataclass(frozen=True)
class ProblemPaper:
    paper_id: str
    rank: int  # 1-based selection rank
    usable: bool  # an `ok` insight in the extract checkpoint (contract C3)
    insight_id: int | None  # required when usable
    limitations: tuple[str, ...] = ()  # `insights.limitations`, as stored
    spans: tuple[LimitationSpan, ...] = ()  # the insight's evidence spans


@dataclass(frozen=True)
class OpenProblems:
    problems: tuple[OpenProblemDTO, ...]  # at most `limit`, by rank
    groups: int  # every group formed, before the cap
    limitations: int  # limitations grouped (each with a quote)
    unquoted: tuple[tuple[str, int], ...]  # (paper id, list index) dropped for lack of a span


@dataclass(frozen=True)
class _Item:
    rank: int
    member: ProblemMemberDTO


def find_open_problems(
    papers: Sequence[ProblemPaper],
    embedder: DocumentEmbedder,
    *,
    threshold: float,
    limit: int = TOP_PROBLEMS,
) -> OpenProblems:
    """Group the usable papers' quoted limitations (rules in the module docstring)."""
    if not 0.0 < threshold <= 1.0:
        raise ValueError(f"threshold must be in (0, 1], got {threshold}")
    if limit < 1:
        raise ValueError(f"limit must be >= 1, got {limit}")
    items, unquoted = _items(papers)
    if not items:
        return OpenProblems(problems=(), groups=0, limitations=0, unquoted=unquoted)

    vectors = _vectors(embedder, [item.member.text for item in items])
    cos = cosine_matrix(vectors)
    groups = group_greedy(cos, threshold)

    ordered = sorted(
        groups,
        key=lambda g: (-_frequency(items, g), items[g[0]].rank, g[0]),
    )
    problems = []
    for rank, group in enumerate(ordered[:limit], start=1):
        representative = items[representative_of(cos, group)].member
        problems.append(
            OpenProblemDTO(
                rank=rank,
                text=representative.text,
                representative=representative,
                frequency=_frequency(items, group),
                members=[items[i].member for i in group],
            )
        )
    return OpenProblems(
        problems=tuple(problems), groups=len(groups), limitations=len(items), unquoted=unquoted
    )


def cosine_matrix(vectors: np.ndarray) -> list[list[float]]:
    """Pairwise cosine by exact-rounded sums, clipped to [-1, 1]; symmetric, unit diagonal."""
    rows = [row.tolist() for row in vectors]
    norms = [math.sqrt(math.fsum(v * v for v in row)) for row in rows]
    n = len(rows)
    cos = [[1.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            dot = math.fsum(a * b for a, b in zip(rows[i], rows[j], strict=True))
            value = min(1.0, max(-1.0, dot / (norms[i] * norms[j])))
            cos[i][j] = cos[j][i] = value
    return cos


def group_greedy(cos: Sequence[Sequence[float]], threshold: float) -> list[list[int]]:
    """Greedy complete linkage over items 0..n-1 in order; groups in creation order."""
    groups: list[list[int]] = []
    for i in range(len(cos)):
        best: tuple[float, int] | None = None
        for g, members in enumerate(groups):  # creation order: strict `>` keeps the first
            nearest = min(cos[i][j] for j in members)
            if nearest >= threshold and (best is None or nearest > best[0]):
                best = (nearest, g)
        if best is None:
            groups.append([i])
        else:
            groups[best[1]].append(i)
    return groups


def representative_of(cos: Sequence[Sequence[float]], group: Sequence[int]) -> int:
    """The member with the highest mean cosine to the others; ties to the earliest item."""
    if len(group) == 1:
        return group[0]
    best: tuple[float, int] | None = None
    for i in group:  # item order: strict `>` keeps the earliest on a tie
        mean = math.fsum(cos[i][j] for j in group if j != i) / (len(group) - 1)
        if best is None or mean > best[0]:
            best = (mean, i)
    assert best is not None
    return best[1]


def _items(
    papers: Sequence[ProblemPaper],
) -> tuple[list[_Item], tuple[tuple[str, int], ...]]:
    if len({p.paper_id for p in papers}) != len(papers):
        raise ValueError("duplicate paper ids")
    if len({p.rank for p in papers}) != len(papers):
        raise ValueError("paper ranks must be distinct")
    items: list[_Item] = []
    unquoted: list[tuple[str, int]] = []
    for paper in sorted(papers, key=lambda p: p.rank):
        if not paper.usable:
            continue
        if paper.insight_id is None:
            raise ValueError(f"usable paper {paper.paper_id} has no insight id")
        for index, text in enumerate(paper.limitations):
            span = _span_for(paper.spans, index)
            if span is None:
                unquoted.append((paper.paper_id, index))
                continue
            member = ProblemMemberDTO(
                paper_id=paper.paper_id,
                insight_id=paper.insight_id,
                text=text,
                quote=span.quote,
                evidence_span_id=span.evidence_span_id,
            )
            items.append(_Item(rank=paper.rank, member=member))
    return items, tuple(unquoted)


def _span_for(spans: Sequence[LimitationSpan], index: int) -> LimitationSpan | None:
    field = f"limitations[{index}]"
    found = [s for s in spans if s.field == field and s.quote.strip()]
    return min(found, key=lambda s: s.evidence_span_id) if found else None


def _vectors(embedder: DocumentEmbedder, texts: list[str]) -> np.ndarray:
    raw = np.array(embedder.encode(texts, is_query=False), dtype=np.float64)  # a fresh copy
    if raw.ndim != 2 or raw.shape[0] != len(texts) or raw.shape[1] == 0:
        raise ValueError(f"the embedder returned shape {raw.shape} for {len(texts)} texts")
    if not np.all(np.isfinite(raw)):
        raise ValueError("the embedder returned non-finite values")
    if np.any(np.linalg.norm(raw, axis=1) == 0.0):
        raise ValueError("the embedder returned a zero vector")
    return raw


def _frequency(items: Sequence[_Item], group: Sequence[int]) -> int:
    return len({items[i].member.paper_id for i in group})
