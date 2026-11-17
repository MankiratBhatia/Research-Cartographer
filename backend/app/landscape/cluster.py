"""Themes by clustering (plan section 12.1, as amended 2026-11-15): Ward linkage on the
unit vectors, k chosen by the silhouette of the assignment after singletons are merged.

The rule, for the selected papers' unit embeddings in rank order (position 0 = rank 1):

- Vectors are copied to float64 and re-normalised. Cosine distance(i, j) = 1 - x_i . x_j,
  the dot product being `math.fsum` of the element-wise products (correctly rounded, so it
  does not depend on BLAS or summation order), clipped to [0, 2]; the matrix is symmetric by
  construction with a zero diagonal.
- Agglomeration (Ward): start with one cluster per paper and repeatedly merge the pair with
  the smallest cost |A||B| / (|A| + |B|) * ||mean(A) - mean(B)||^2, the means being plain
  (not re-normalised) means of the unit vectors and the norm Euclidean. On unit vectors the
  squared Euclidean distance is exactly 2 x cosine distance, so this is Ward in the cosine
  geometry. Each mean is a per-dimension `math.fsum` over the members and each squared norm
  an `fsum` over dimensions, so a cost depends only on the two member sets. A cluster's key
  is its smallest input position.
- For every feasible k in [3, 8] (k <= n - 1): cut the dendrogram at k, merge singleton
  clusters one at a time into their nearest cluster by average cosine distance (the mean of
  the pairwise distances, `fsum`) until none is left, and take the mean silhouette of that
  merged assignment. Each candidate records its silhouette and its number of clusters.
- The chosen k (`k_before_merge`) has the best silhouette among the candidates that leave at
  least 3 clusters (among all candidates if none does); ties within 1e-9 of the best go to
  the smallest k. The final assignment is that candidate's merged one, so `k` and
  `silhouette` are its cluster count and silhouette. A cluster's coherence is the mean
  silhouette of its members.

Silhouette of a point i (cosine distance): a = mean distance to the other members of its
cluster, b = the smallest mean distance to the members of another cluster, s = (b - a) /
max(a, b). Conventions: a point in a singleton cluster has s = 0; s = 0 when a = b = 0
(duplicate vectors); with a single cluster there is no b and every s is 0, so that
candidate's silhouette and the cluster's coherence are 0.0.

Tie-breaks, all by input position (never by set or dict order):

- equal Ward costs: the pair whose (smaller key, larger key) is lexicographically smallest;
- equal silhouettes (within 1e-9) among eligible candidates: the smallest k;
- singleton merge order: the singleton with the smallest input position goes first;
- equal nearest-cluster distances for a singleton: the cluster with the smallest key;
- cluster (theme) order: size descending, then the smallest input position among members.

Costs and distances are compared exactly: each is a deterministic function of the inputs,
computed in one fixed way, so a tie is a real tie. Nothing is rounded here; any rounding is
the JSON writer's.

Dependency rule: pure; numpy, the standard library and `app.landscape.*` only. No
randomness, settings, session or network.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike

from app.landscape.dto import ClusteringDTO

K_MIN = 3
K_MAX = 8
MIN_POINTS = 4  # below this no k in [3, 8] has k <= n - 1
K_TIE_TOLERANCE = 1e-9
MIN_THEMES = 3  # a candidate leaving fewer clusters is chosen only if every one does
UNIT_TOLERANCE = 1e-4  # how far from length 1 an input vector may be

Members = tuple[int, ...]  # input positions, ascending
Distances = list[list[float]]


class ClusteringError(Exception):
    """Too few points to choose k in [3, 8]."""

    def __init__(self, n_points: int) -> None:
        super().__init__(f"clustering needs at least {MIN_POINTS} papers, got {n_points}")
        self.n_points = n_points
        self.minimum = MIN_POINTS


@dataclass(frozen=True)
class Cluster:
    rank: int  # 1-based: the theme rank
    paper_ids: tuple[str, ...]  # members in input (rank) order
    positions: tuple[int, ...]  # their input positions, ascending
    centroid: tuple[float, ...]  # mean of members, L2-normalised (all zeros if they cancel)
    silhouette: float  # mean silhouette of the members: the theme's coherence


@dataclass(frozen=True)
class ClusteringResult:
    clusters: tuple[Cluster, ...]  # by rank
    theme_of: tuple[int, ...]  # per input position, the rank of its cluster
    k: int  # final number of clusters
    k_before_merge: int  # the chosen cut
    silhouette: float  # of the final (merged) assignment
    candidate_silhouettes: tuple[tuple[int, float], ...]  # (k, merged silhouette), k ascending
    candidate_themes: tuple[tuple[int, int], ...]  # (k, clusters after the merge), k ascending

    def to_dto(self) -> ClusteringDTO:
        return ClusteringDTO(
            k=self.k,
            k_before_merge=self.k_before_merge,
            silhouette=self.silhouette,
            candidate_silhouettes=dict(self.candidate_silhouettes),
            candidate_themes=dict(self.candidate_themes),
        )


def cluster_papers(items: Sequence[tuple[str, ArrayLike]]) -> ClusteringResult:
    """Cluster `(paper_id, unit vector)` pairs given in rank order."""
    paper_ids, vectors = _validate(items)
    n = len(paper_ids)
    if n < MIN_POINTS:
        raise ClusteringError(n)
    distances = cosine_distances(vectors)
    feasible = range(K_MIN, min(K_MAX, n - 1) + 1)
    cuts = agglomerate(vectors, feasible)
    merged = {k: merge_singletons(distances, cuts[k]) for k in feasible}
    candidates = {k: mean_silhouette(distances, merged[k]) for k in feasible}
    themes = {k: len(merged[k]) for k in feasible}
    k_before = choose_k(candidates, themes)
    final = sorted(merged[k_before], key=lambda members: (-len(members), members[0]))
    scores = silhouettes(distances, final)

    clusters = []
    theme_of = [0] * n
    for rank, members in enumerate(final, start=1):
        for position in members:
            theme_of[position] = rank
        clusters.append(
            Cluster(
                rank=rank,
                paper_ids=tuple(paper_ids[p] for p in members),
                positions=members,
                centroid=_centroid(vectors, members),
                silhouette=math.fsum(scores[p] for p in members) / len(members),
            )
        )
    return ClusteringResult(
        clusters=tuple(clusters),
        theme_of=tuple(theme_of),
        k=len(final),
        k_before_merge=k_before,
        silhouette=candidates[k_before],
        candidate_silhouettes=tuple(sorted(candidates.items())),
        candidate_themes=tuple(sorted(themes.items())),
    )


def cosine_distances(vectors: np.ndarray) -> Distances:
    """1 - dot product, by exact-rounded sums, clipped to [0, 2]; symmetric, zero diagonal."""
    n = len(vectors)
    rows = [row.tolist() for row in vectors]
    distances = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            dot = math.fsum(a * b for a, b in zip(rows[i], rows[j], strict=True))
            value = min(2.0, max(0.0, 1.0 - dot))
            distances[i][j] = distances[j][i] = value
    return distances


def average_linkage(distances: Distances, a: Members, b: Members) -> float:
    """Mean pairwise distance between the members of `a` and of `b`."""
    return math.fsum(distances[i][j] for i in a for j in b) / (len(a) * len(b))


def ward_cost(vectors: np.ndarray, a: Members, b: Members) -> float:
    """|A||B| / (|A| + |B|) * ||mean(A) - mean(B)||^2 on the (unit) rows of `vectors`."""
    return _ward(_mean(vectors, a), _mean(vectors, b), len(a), len(b))


def agglomerate(vectors: np.ndarray, ks: Sequence[int] | range) -> dict[int, list[Members]]:
    """The Ward dendrogram cut at each k in `ks`: clusters sorted by key (smallest position)."""
    wanted = set(ks)
    clusters: list[Members] = [(i,) for i in range(len(vectors))]
    means: dict[Members, np.ndarray] = {c: _mean(vectors, c) for c in clusters}
    costs: dict[tuple[Members, Members], float] = {}  # a function of the two member sets
    cuts: dict[int, list[Members]] = {}
    if len(clusters) in wanted:
        cuts[len(clusters)] = list(clusters)
    lowest = min(wanted) if wanted else len(clusters)
    while len(clusters) > max(lowest, 1):
        best: tuple[float, int, int] | None = None
        # `clusters` is sorted by key, so scanning i < j in order and keeping only a strictly
        # smaller cost picks the lexicographically smallest (key, key) pair on a tie.
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                pair = (clusters[i], clusters[j])
                if pair not in costs:
                    costs[pair] = _ward(means[pair[0]], means[pair[1]], len(pair[0]), len(pair[1]))
                if best is None or costs[pair] < best[0]:
                    best = (costs[pair], i, j)
        assert best is not None
        _, i, j = best
        joined = tuple(sorted(clusters[i] + clusters[j]))
        means[joined] = _mean(vectors, joined)
        clusters[i] = joined  # key unchanged: order kept
        del clusters[j]
        if len(clusters) in wanted:
            cuts[len(clusters)] = list(clusters)
    return cuts


def silhouettes(distances: Distances, clusters: Sequence[Members]) -> list[float]:
    """The silhouette of every point (indexed by input position), conventions as above."""
    scores = [0.0] * len(distances)
    if len(clusters) < 2:
        return scores
    for c, members in enumerate(clusters):
        if len(members) < 2:
            continue
        for i in members:
            a = math.fsum(distances[i][j] for j in members if j != i) / (len(members) - 1)
            b = min(
                math.fsum(distances[i][j] for j in other) / len(other)
                for o, other in enumerate(clusters)
                if o != c
            )
            top = max(a, b)
            scores[i] = 0.0 if top == 0.0 else (b - a) / top
    return scores


def mean_silhouette(distances: Distances, clusters: Sequence[Members]) -> float:
    return math.fsum(silhouettes(distances, clusters)) / len(distances)


def choose_k(scores: Mapping[int, float], themes: Mapping[int, int]) -> int:
    """The best silhouette among candidates leaving >= 3 clusters (all, if none does);
    within `K_TIE_TOLERANCE` of the best, the smallest k."""
    if not scores:
        raise ValueError("no candidate k")
    if set(scores) != set(themes):
        raise ValueError("scores and themes must cover the same k")
    eligible = {k: s for k, s in scores.items() if themes[k] >= MIN_THEMES}
    pool = eligible or dict(scores)
    best = max(pool.values())
    return min(k for k, s in pool.items() if s >= best - K_TIE_TOLERANCE)


def merge_singletons(distances: Distances, clusters: Sequence[Members]) -> list[Members]:
    """Merge singleton clusters into their nearest cluster until none is left."""
    current = sorted(clusters, key=lambda members: members[0])
    while len(current) > 1:
        singles = [s for s, members in enumerate(current) if len(members) == 1]
        if not singles:
            break
        s = singles[0]  # `current` is sorted by key: the smallest input position
        nearest: tuple[float, int] | None = None
        for o in range(len(current)):  # key order: a strict `<` keeps the smallest key on a tie
            if o == s:
                continue
            d = average_linkage(distances, current[s], current[o])
            if nearest is None or d < nearest[0]:
                nearest = (d, o)
        assert nearest is not None
        o = nearest[1]
        merged = tuple(sorted(current[s] + current[o]))
        current = [m for x, m in enumerate(current) if x not in (s, o)] + [merged]
        current.sort(key=lambda members: members[0])
    return current


def _validate(items: Sequence[tuple[str, ArrayLike]]) -> tuple[list[str], np.ndarray]:
    paper_ids = [paper_id for paper_id, _ in items]
    if len(set(paper_ids)) != len(paper_ids):
        raise ValueError("duplicate paper ids")
    if not items:
        return paper_ids, np.empty((0, 0), dtype=np.float64)
    rows = [np.array(vector, dtype=np.float64) for _, vector in items]  # fresh copies
    if any(row.ndim != 1 for row in rows):
        raise ValueError("every vector must be one-dimensional")
    dims = {row.shape[0] for row in rows}
    if len(dims) != 1 or 0 in dims:
        raise ValueError(f"vectors must share one non-zero dimension, got {sorted(dims)}")
    matrix = np.stack(rows)
    if not np.all(np.isfinite(matrix)):
        raise ValueError("vectors must be finite")
    norms = np.linalg.norm(matrix, axis=1)
    bad = [paper_ids[i] for i in range(len(rows)) if abs(norms[i] - 1.0) > UNIT_TOLERANCE]
    if bad:
        raise ValueError(f"vectors must be unit length: {bad}")
    return paper_ids, matrix / norms[:, None]


def _mean(vectors: np.ndarray, members: Members) -> np.ndarray:
    """Plain per-dimension mean of the member rows, by `fsum` (order-independent)."""
    columns = vectors[list(members)].T.tolist()
    return np.array([math.fsum(column) / len(members) for column in columns], dtype=np.float64)


def _ward(mean_a: np.ndarray, mean_b: np.ndarray, size_a: int, size_b: int) -> float:
    squared = math.fsum(((mean_a - mean_b) ** 2).tolist())
    return size_a * size_b / (size_a + size_b) * squared


def _centroid(vectors: np.ndarray, members: Members) -> tuple[float, ...]:
    total = np.zeros(vectors.shape[1], dtype=np.float64)
    for position in members:  # fixed order: input positions ascending
        total = total + vectors[position]
    mean = total / len(members)
    norm = math.sqrt(math.fsum(float(v) * float(v) for v in mean))
    if norm == 0.0:
        return tuple(0.0 for _ in mean.tolist())
    return tuple(float(v) for v in (mean / norm).tolist())
