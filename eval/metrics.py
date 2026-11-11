"""Retrieval metrics for the ranking evaluation (plan §17.1). Pure functions, no I/O.

All take a ranked list of paper ids (best first). Relevance grades are integers 0-3.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Collection, Mapping, Sequence

import numpy as np


def ndcg_at_k(ranked: Sequence[str], relevance: Mapping[str, int], k: int) -> float:
    """Normalised discounted cumulative gain with exponential gains `2**grade - 1`.

    Papers missing from `relevance` count as grade 0. The ideal ordering is taken over all
    graded papers, so a ranking that buries a grade-3 paper is penalised even if it is
    not in the top k. Returns 0.0 when nothing is relevant.
    """
    if k < 1:
        raise ValueError("k must be >= 1")

    def dcg(grades: Sequence[int]) -> float:
        # `2**g` is typed Any (a negative int exponent gives a float); the sum is a float.
        return float(sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades[:k])))

    actual = dcg([relevance.get(pid, 0) for pid in ranked])
    ideal = dcg(sorted(relevance.values(), reverse=True))
    return actual / ideal if ideal > 0 else 0.0


def recall_at_k(ranked: Sequence[str], relevant: Collection[str], k: int) -> float | None:
    """Share of `relevant` ids found in the top k; None when there are none to find."""
    if not relevant:
        return None
    return len(set(ranked[:k]) & set(relevant)) / len(set(relevant))


def precision_at_k(
    ranked: Sequence[str], relevance: Mapping[str, int], k: int, min_grade: int = 2
) -> float:
    """Share of the top k that are graded relevant (`grade >= min_grade`)."""
    if k < 1:
        raise ValueError("k must be >= 1")
    top = ranked[:k]
    return sum(relevance.get(pid, 0) >= min_grade for pid in top) / len(top) if top else 0.0


def subtopic_coverage_at_k(
    ranked: Sequence[str],
    relevance: Mapping[str, int],
    subtopics: Mapping[str, str | None],
    k: int,
    min_grade: int = 2,
) -> tuple[int, int]:
    """`(covered, total)`: distinct subtopics among relevant papers in the top k vs in the pool.

    Only papers graded `>= min_grade` count, so padding the list with off-topic papers that
    carry some tag cannot raise coverage. `total` is 0 when no relevant paper has a subtopic.
    """
    tags = {
        pid: tag for pid, tag in subtopics.items() if tag and relevance.get(pid, 0) >= min_grade
    }
    covered = {tags[pid] for pid in ranked[:k] if pid in tags}
    return len(covered), len(set(tags.values()))


def must_include_ranks(
    ranked: Sequence[str], must_include: Collection[str]
) -> dict[str, int | None]:
    """1-based position of each must-include paper in `ranked`, None if it is absent."""
    position = {pid: i for i, pid in enumerate(ranked, start=1)}
    return {pid: position.get(pid) for pid in must_include}


def off_topic_rate_at_k(ranked: Sequence[str], relevance: Mapping[str, int], k: int) -> float:
    """Share of the top k graded 0 (a mention only, or unrelated). Unlabelled papers count as 0."""
    if k < 1:
        raise ValueError("k must be >= 1")
    top = ranked[:k]
    return sum(relevance.get(pid, 0) == 0 for pid in top) / len(top) if top else 0.0


def largest_subtopic_share_at_k(
    ranked: Sequence[str],
    relevance: Mapping[str, int],
    subtopics: Mapping[str, str | None],
    k: int,
    min_grade: int = 2,
) -> float | None:
    """Share of the top k's relevant, tagged papers that belong to the single biggest subtopic.

    Lower is more varied; 1.0 means one subtopic fills the list. None when none is tagged.
    """
    tags = Counter(
        subtopics[pid]
        for pid in ranked[:k]
        if subtopics.get(pid) and relevance.get(pid, 0) >= min_grade
    )
    total = sum(tags.values())
    return max(tags.values()) / total if total else None


def reciprocal_rank(ranked: Sequence[str], relevant: Collection[str]) -> float:
    """1 / rank of the first relevant paper (0.0 if none appears)."""
    wanted = set(relevant)
    for position, pid in enumerate(ranked, start=1):
        if pid in wanted:
            return 1.0 / position
    return 0.0


def mean_pairwise_cosine(vectors: np.ndarray) -> float:
    """Average cosine between all pairs of (unit-length) vectors; lower means more diverse."""
    n = len(vectors)
    if n < 2:
        return 0.0
    sims = vectors @ vectors.T
    return float((sims.sum() - np.trace(sims)) / (n * (n - 1)))


def mean(values: Sequence[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return float(np.mean(known)) if known else None


# ----------------------------------------------------------------- known-negative metrics
def intrusion_at_k(ranked: Sequence[str], negatives: Collection[str], k: int) -> int:
    """How many known negatives sit in the top k (lower is better)."""
    if k < 1:
        raise ValueError("k must be >= 1")
    bad = set(negatives)
    return sum(pid in bad for pid in ranked[:k])


def best_negative_rank(ranked: Sequence[str], negatives: Collection[str]) -> int | None:
    """1-based rank of the highest-ranked known negative (higher is better); None if absent."""
    bad = set(negatives)
    for position, pid in enumerate(ranked, start=1):
        if pid in bad:
            return position
    return None


def pairwise_win_rate(
    ranked: Sequence[str], positives: Collection[str], negatives: Collection[str]
) -> float | None:
    """Share of (positive, negative) pairs where the positive is ranked higher (AUC-like).

    Papers missing from `ranked` are ignored; None when there is no pair to compare. 0.5 is
    what a random ordering scores, 1.0 means every positive outranks every negative.
    """
    position = {pid: i for i, pid in enumerate(ranked)}
    pos = sorted(position[p] for p in set(positives) if p in position)
    neg = sorted(position[n] for n in set(negatives) if n in position)
    if not pos or not neg:
        return None
    wins = 0
    for p in pos:
        # negatives ranked below (a larger position than) this positive
        wins += len(neg) - _count_le(neg, p)
    return wins / (len(pos) * len(neg))


def _count_le(sorted_values: Sequence[int], x: int) -> int:
    lo, hi = 0, len(sorted_values)
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_values[mid] <= x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _average_ranks(values: Sequence[float]) -> np.ndarray:
    order = np.argsort(values, kind="stable")
    ranks = np.empty(len(values), dtype=float)
    i = 0
    while i < len(values):
        j = i
        while j + 1 < len(values) and values[order[j + 1]] == values[order[i]]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman_known(
    ranked: Sequence[str], counts: Mapping[str, int | None]
) -> tuple[float | None, int]:
    """Spearman correlation between a paper's rank and its citation count, and how many papers
    it used. Papers whose count is unknown (None) are left out: a missing count is not zero.
    Positive means better-ranked papers tend to be more cited. None when under 3 papers."""
    pairs = [(i, counts[pid]) for i, pid in enumerate(ranked) if counts.get(pid) is not None]
    n = len(pairs)
    if n < 3:
        return None, n
    ranks = _average_ranks([-float(i) for i, _ in pairs])  # higher = ranked better
    cites = _average_ranks([float(c) for _, c in pairs if c is not None])
    if ranks.std() == 0 or cites.std() == 0:
        return None, n
    return float(np.corrcoef(ranks, cites)[0, 1]), n
