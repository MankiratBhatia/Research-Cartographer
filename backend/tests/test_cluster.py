"""Theme clustering (plan section 12.1, amended): Ward linkage, k by merged silhouette, numpy."""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.landscape.cluster import (
    K_MAX,
    K_MIN,
    MIN_POINTS,
    MIN_THEMES,
    ClusteringError,
    ClusteringResult,
    agglomerate,
    choose_k,
    cluster_papers,
    cosine_distances,
    mean_silhouette,
    merge_singletons,
    silhouettes,
    ward_cost,
)
from app.landscape.dto import ClusteringDTO

DIM = 16


def unit(vector: np.ndarray) -> np.ndarray:
    return vector / np.linalg.norm(vector)


def prepared(items: list[tuple[str, np.ndarray]]) -> np.ndarray:
    """The vectors as `cluster_papers` sees them: float64, re-normalised."""
    matrix = np.stack([np.array(v, dtype=np.float64) for _, v in items])
    return matrix / np.linalg.norm(matrix, axis=1)[:, None]


def blobs(
    sizes: list[int], seed: int = 7, noise: float = 0.05
) -> tuple[list[np.ndarray], list[list[np.ndarray]]]:
    """Tight blobs around random unit centres: (centres, points per blob)."""
    rng = np.random.default_rng(seed)
    centres = [unit(rng.normal(size=DIM)) for _ in sizes]
    points = [
        [unit(centre + noise * rng.normal(size=DIM)) for _ in range(size)]
        for centre, size in zip(centres, sizes, strict=True)
    ]
    return centres, points


def three_blob_items(seed: int = 7) -> tuple[list[tuple[str, np.ndarray]], dict[str, int]]:
    """30 papers from 3 blobs, shuffled into rank order; also each paper's blob."""
    _, points = blobs([10, 10, 10], seed=seed)
    flat = [(b, v) for b, group in enumerate(points) for v in group]
    order = np.random.default_rng(seed + 1).permutation(len(flat))
    items = [(f"p{i:02d}", flat[o][1]) for i, o in enumerate(order)]
    blob_of = {f"p{i:02d}": flat[o][0] for i, o in enumerate(order)}
    return items, blob_of


# A hand-checked distance matrix: clusters {0, 1} and {2, 3}.
HAND = [
    [0.0, 0.2, 1.0, 1.2],
    [0.2, 0.0, 0.8, 1.0],
    [1.0, 0.8, 0.0, 0.4],
    [1.2, 1.0, 0.4, 0.0],
]


def two_blobs_and_a_stray(seed: int = 3) -> list[tuple[str, np.ndarray]]:
    """Two blobs of 10 and one random point: k = 3 merges back to 2 themes."""
    _, (a, b) = blobs([10, 10], seed=seed)
    stray = unit(np.random.default_rng(seed + 100).normal(size=DIM))
    return [
        *[(f"a{i}", v) for i, v in enumerate(a)],
        *[(f"b{i}", v) for i, v in enumerate(b)],
        ("x", stray),
    ]


def majority_and_isolated(seed: int = 1) -> list[tuple[str, np.ndarray]]:
    """One tight blob of 30 and six isolated random points."""
    _, (majority,) = blobs([30], seed=seed)
    rng = np.random.default_rng(seed)
    isolated = [unit(rng.normal(size=DIM)) for _ in range(6)]
    return [
        *[(f"m{i}", v) for i, v in enumerate(majority)],
        *[(f"i{i}", v) for i, v in enumerate(isolated)],
    ]


def assert_identities(result: ClusteringResult) -> None:
    silhouettes_by_k = dict(result.candidate_silhouettes)
    themes_by_k = dict(result.candidate_themes)
    assert result.silhouette == silhouettes_by_k[result.k_before_merge]
    assert result.k == themes_by_k[result.k_before_merge] == len(result.clusters)
    dto = result.to_dto()
    assert dto.silhouette == dto.candidate_silhouettes[dto.k_before_merge]
    assert dto.k == dto.candidate_themes[dto.k_before_merge]


# --- the plan's tests -------------------------------------------------------------------


def test_three_blobs_give_k_3_and_recover_the_blobs():
    items, blob_of = three_blob_items()
    result = cluster_papers(items)
    assert result.k == result.k_before_merge == 3
    assert len(result.clusters) == 3
    assert_identities(result)
    for cluster in result.clusters:
        assert len({blob_of[p] for p in cluster.paper_ids}) == 1
        assert len(cluster.paper_ids) == 10
    assert result.silhouette > 0.9


def test_a_singleton_cluster_is_merged_into_its_nearest_cluster():
    centres, points = blobs([8, 8, 8])
    # An outlier nearly orthogonal to every blob, but leaning toward blob 0.
    basis, _ = np.linalg.qr(np.stack(centres).T, mode="complete")
    outlier = unit(basis[:, 3] + 0.3 * centres[0])
    items = [(f"b{b}-{i}", v) for b, group in enumerate(points) for i, v in enumerate(group)]
    items.append(("outlier", outlier))
    vectors = prepared(items)

    # The Ward cut at k = 4 holds the outlier alone; the merge puts it into blob 0.
    cut4 = agglomerate(vectors, [4])[4]
    assert (len(items) - 1,) in cut4
    distances = cosine_distances(vectors)
    merged = merge_singletons(distances, cut4)
    assert all(len(members) >= 2 for members in merged)
    home = next(members for members in merged if len(items) - 1 in members)
    assert {items[p][0].split("-")[0] for p in home if p != len(items) - 1} == {"b0"}

    result = cluster_papers(items)
    assert dict(result.candidate_themes)[4] == 3
    assert result.k == 3
    assert all(len(c.paper_ids) >= 2 for c in result.clusters)
    assert_identities(result)
    # The silhouette is that of the merged assignment.
    assert result.silhouette == mean_silhouette(distances, [c.positions for c in result.clusters])


@pytest.mark.parametrize("dataset", ["three_blobs", "majority", "stray"])
def test_deterministic_across_runs_and_fresh_copies(dataset: str):
    items = {
        "three_blobs": three_blob_items()[0],
        "majority": majority_and_isolated(),
        "stray": two_blobs_and_a_stray(),
    }[dataset]
    first = cluster_papers(items)
    second = cluster_papers(items)
    copied = cluster_papers([(p, np.array(v, copy=True)) for p, v in items])
    as_lists = cluster_papers([(p, v.tolist()) for p, v in items])
    for other in (second, copied, as_lists):
        assert other == first
        assert repr(other) == repr(first)
        assert other.to_dto().model_dump_json() == first.to_dto().model_dump_json()


def test_the_input_is_not_modified():
    items, _ = three_blob_items()
    before = [v.copy() for _, v in items]
    cluster_papers(items)
    for original, (_, after) in zip(before, items, strict=True):
        assert np.array_equal(original, after)


# --- k selection ------------------------------------------------------------------------


def test_k_ties_go_to_the_smallest_k():
    three = {3: 3, 4: 3, 5: 3}
    assert choose_k({3: 0.5, 4: 0.5, 5: 0.4}, three) == 3
    assert choose_k({3: 0.5, 4: 0.5 + 5e-10}, {3: 3, 4: 4}) == 3  # within 1e-9 of the best
    assert choose_k({3: 0.5, 4: 0.5 + 2e-9}, {3: 3, 4: 4}) == 4  # outside it
    assert choose_k({5: 0.7, 3: 0.7, 4: 0.1}, three) == 3  # mapping order is irrelevant
    with pytest.raises(ValueError):
        choose_k({}, {})
    with pytest.raises(ValueError):
        choose_k({3: 0.5}, {4: 3})


def test_candidates_leaving_fewer_than_three_themes_are_passed_over():
    assert MIN_THEMES == 3
    assert choose_k({3: 0.9, 4: 0.5, 5: 0.6}, {3: 2, 4: 3, 5: 4}) == 5
    assert choose_k({3: 0.9, 4: 0.5}, {3: 1, 4: 3}) == 4


def test_when_no_candidate_leaves_three_themes_the_best_of_all_is_taken():
    assert choose_k({3: 0.4, 4: 0.9, 5: 0.9}, {3: 2, 4: 2, 5: 1}) == 4
    # End to end: two tight blobs of 2 and 3 papers; every cut merges back to 2 themes.
    _, (left, right) = blobs([2, 3], seed=3, noise=0.01)
    items = [("l0", left[0]), ("l1", left[1]), ("r0", right[0]), ("r1", right[1])]
    items.append(("r2", right[2]))
    result = cluster_papers(items)
    assert dict(result.candidate_themes) == {3: 2, 4: 2}
    assert result.k_before_merge == 3  # the silhouettes tie: the smallest k
    assert result.k == 2
    assert [c.paper_ids for c in result.clusters] == [("r0", "r1", "r2"), ("l0", "l1")]
    assert_identities(result)


def test_a_better_two_theme_cut_loses_to_a_three_theme_cut():
    result = cluster_papers(two_blobs_and_a_stray())
    silhouettes_by_k = dict(result.candidate_silhouettes)
    themes_by_k = dict(result.candidate_themes)
    assert themes_by_k[3] == 2  # the stray merges back into a blob
    assert silhouettes_by_k[3] == max(silhouettes_by_k.values())  # and that scores best
    assert result.k_before_merge != 3
    assert result.k >= 3
    best_eligible = max(s for k, s in silhouettes_by_k.items() if themes_by_k[k] >= 3)
    assert result.silhouette == best_eligible
    assert_identities(result)


def test_an_outlier_heavy_topic_does_not_collapse_to_one_theme():
    result = cluster_papers(majority_and_isolated())
    themes_by_k = dict(result.candidate_themes)
    assert any(t >= 3 for t in themes_by_k.values())
    assert result.k >= 3
    majority = max(result.clusters, key=lambda c: len(c.paper_ids))
    assert {f"m{i}" for i in range(30)} <= set(majority.paper_ids)
    assert_identities(result)


def test_candidates_cover_every_feasible_k():
    items, _ = three_blob_items()
    result = cluster_papers(items)
    feasible = list(range(K_MIN, K_MAX + 1))
    assert [k for k, _ in result.candidate_silhouettes] == feasible
    assert [k for k, _ in result.candidate_themes] == feasible
    assert all(1 <= t <= k for k, t in result.candidate_themes)
    assert result.to_dto() == ClusteringDTO(
        k=3,
        k_before_merge=3,
        silhouette=result.silhouette,
        candidate_silhouettes=dict(result.candidate_silhouettes),
        candidate_themes=dict(result.candidate_themes),
    )
    assert_identities(result)
    # Each candidate is the silhouette and size of its merged cut.
    vectors = prepared(items)
    distances = cosine_distances(vectors)
    cuts = agglomerate(vectors, feasible)
    for k in feasible:
        merged = merge_singletons(distances, cuts[k])
        assert dict(result.candidate_themes)[k] == len(merged)
        assert dict(result.candidate_silhouettes)[k] == mean_silhouette(distances, merged)


@pytest.mark.parametrize(("n", "ks"), [(4, [3]), (5, [3, 4]), (8, [3, 4, 5, 6, 7]), (9, None)])
def test_the_k_range_shrinks_for_few_points(n: int, ks: list[int] | None):
    rng = np.random.default_rng(n)
    items = [(f"p{i}", unit(rng.normal(size=DIM))) for i in range(n)]
    result = cluster_papers(items)
    expected = ks if ks is not None else list(range(K_MIN, K_MAX + 1))
    assert [k for k, _ in result.candidate_silhouettes] == expected
    assert [k for k, _ in result.candidate_themes] == expected
    assert_identities(result)


# --- silhouette -------------------------------------------------------------------------


def test_silhouette_matches_a_hand_computed_example():
    scores = silhouettes(HAND, [(0, 1), (2, 3)])
    # point 0: a = 0.2, b = (1.0 + 1.2) / 2 = 1.1, s = 0.9 / 1.1
    # point 1: a = 0.2, b = (0.8 + 1.0) / 2 = 0.9, s = 0.7 / 0.9
    # point 2: a = 0.4, b = (1.0 + 0.8) / 2 = 0.9, s = 0.5 / 0.9
    # point 3: a = 0.4, b = (1.2 + 1.0) / 2 = 1.1, s = 0.7 / 1.1
    expected = [0.9 / 1.1, 0.7 / 0.9, 0.5 / 0.9, 0.7 / 1.1]
    assert scores == pytest.approx(expected, abs=1e-12)
    assert mean_silhouette(HAND, [(0, 1), (2, 3)]) == pytest.approx(sum(expected) / 4)


def test_silhouette_conventions():
    # A singleton point scores 0; the others see it as a neighbouring cluster.
    scores = silhouettes(HAND, [(0, 1), (2,), (3,)])
    assert scores[2] == scores[3] == 0.0
    # point 0: a = 0.2, b = min(1.0, 1.2) = 1.0
    assert scores[0] == pytest.approx(0.8)
    # One cluster: no b, every score is 0.
    assert silhouettes(HAND, [(0, 1, 2, 3)]) == [0.0] * 4
    # a = b = 0 (duplicates everywhere): 0, not a division by zero.
    zeros = [[0.0] * 4 for _ in range(4)]
    assert silhouettes(zeros, [(0, 1), (2, 3)]) == [0.0] * 4


def test_ward_cost_matches_a_hand_computed_example():
    vectors = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 0.0], [-1.0, 0.0]])
    # {0} vs {1}: 1 * 1 / 2 * ||(1, -1)||^2 = 0.5 * 2 = 1
    assert ward_cost(vectors, (0,), (1,)) == 1.0
    # {0} vs {1, 2}: mean(B) = (0.5, 0.5); 1 * 2 / 3 * ||(0.5, -0.5)||^2 = 2/3 * 0.5 = 1/3
    assert ward_cost(vectors, (0,), (1, 2)) == pytest.approx(1 / 3, abs=1e-15)
    # {0, 1} vs {3}: mean(A) = (0.5, 0.5); 2 / 3 * ||(1.5, 0.5)||^2 = 2/3 * 2.5 = 5/3
    assert ward_cost(vectors, (0, 1), (3,)) == pytest.approx(5 / 3, abs=1e-15)
    # Means are not re-normalised: {0, 3} has mean (0, 0); vs {1}: 2 / 3 * 1 = 2/3
    assert ward_cost(vectors, (0, 3), (1,)) == pytest.approx(2 / 3, abs=1e-15)
    # Identical clusters cost nothing; the cost is symmetric.
    assert ward_cost(vectors, (0,), (2,)) == 0.0
    assert ward_cost(vectors, (1, 2), (0,)) == ward_cost(vectors, (0,), (1, 2))


def test_ward_cost_of_two_unit_points_is_their_cosine_distance():
    rng = np.random.default_rng(5)
    vectors = np.stack([unit(rng.normal(size=DIM)) for _ in range(6)])
    d = cosine_distances(vectors)
    for i in range(6):
        for j in range(i + 1, 6):
            assert ward_cost(vectors, (i,), (j,)) == pytest.approx(d[i][j], abs=1e-12)


def test_cosine_distances_against_known_angles():
    vectors = np.array([[1.0, 0.0], [0.5, math.sqrt(3) / 2], [-1.0, 0.0], [1.0, 0.0]])
    d = cosine_distances(vectors)
    assert d[0][1] == pytest.approx(0.5)  # 60 degrees
    assert d[0][2] == 2.0  # opposite
    assert d[0][3] == 0.0  # duplicate
    assert all(d[i][i] == 0.0 for i in range(4))
    assert all(d[i][j] == d[j][i] for i in range(4) for j in range(4))


# --- tie-breaks -------------------------------------------------------------------------


def test_equal_ward_costs_merge_the_pair_with_the_smallest_keys():
    c, s = math.cos(0.3), math.sin(0.3)
    # (0, 1) and (2, 3) are mirror pairs in orthogonal planes: exactly equal costs.
    ties = np.array([[c, s, 0, 0], [c, -s, 0, 0], [0, 0, c, s], [0, 0, c, -s]])
    assert ward_cost(ties, (0,), (1,)) == ward_cost(ties, (2,), (3,))
    assert agglomerate(ties, [3]) == {3: [(0, 1), (2,), (3,)]}
    # Overlapping tie: (1, 2) and (2, 3) cost the same; (1, 2) has the smaller keys.
    overlapping = np.array([[-1.0, 0, 0, 0], [c, s, 0, 0], [1.0, 0, 0, 0], [c, 0, s, 0]])
    assert ward_cost(overlapping, (1,), (2,)) == ward_cost(overlapping, (2,), (3,))
    assert agglomerate(overlapping, [3]) == {3: [(0,), (1, 2), (3,)]}


def test_singleton_merge_ties_go_to_the_smallest_key_and_singletons_go_in_position_order():
    # Point 4 is equidistant from clusters {0, 1} and {2, 3}: it joins {0, 1}.
    d = [[0.0] * 5 for _ in range(5)]
    for i in range(5):
        for j in range(5):
            if i != j:
                d[i][j] = 0.1 if {i, j} in ({0, 1}, {2, 3}) else 0.9
    assert merge_singletons(d, [(2, 3), (4,), (0, 1)]) == [(0, 1, 4), (2, 3)]
    # Two singletons nearest to each other: the earlier one goes first and takes the other.
    pair = [[0.0, 0.1, 0.9, 0.9], [0.1, 0.0, 0.9, 0.9], [0.9, 0.9, 0.0, 0.3], [0.9, 0.9, 0.3, 0.0]]
    assert merge_singletons(pair, [(0, 1), (2,), (3,)]) == [(0, 1), (2, 3)]


def test_clusters_are_ordered_by_size_then_best_position():
    _, (big_a, big_b, small) = blobs([5, 5, 3], seed=11)
    # Rank order: small first, then a member of B, then a member of A; the rest after.
    ordered = [
        ("s0", small[0]),
        ("b0", big_b[0]),
        ("a0", big_a[0]),
        *[(f"a{i}", v) for i, v in enumerate(big_a[1:], start=1)],
        *[(f"b{i}", v) for i, v in enumerate(big_b[1:], start=1)],
        *[(f"s{i}", v) for i, v in enumerate(small[1:], start=1)],
    ]
    result = cluster_papers(ordered)
    assert [c.rank for c in result.clusters] == [1, 2, 3]
    assert [c.paper_ids[0] for c in result.clusters] == ["b0", "a0", "s0"]
    assert result.clusters[0].paper_ids == ("b0", "b1", "b2", "b3", "b4")
    assert [len(c.paper_ids) for c in result.clusters] == [5, 5, 3]
    for cluster in result.clusters:
        assert list(cluster.positions) == sorted(cluster.positions)
        assert cluster.paper_ids == tuple(ordered[p][0] for p in cluster.positions)
    position = {paper: i for i, (paper, _) in enumerate(ordered)}
    for cluster in result.clusters:
        for paper in cluster.paper_ids:
            assert result.theme_of[position[paper]] == cluster.rank


def test_centroids_and_coherence():
    items, _ = three_blob_items()
    result = cluster_papers(items)
    vectors = dict(items)
    distances = cosine_distances(prepared(items))
    scores = silhouettes(distances, [c.positions for c in result.clusters])
    for cluster in result.clusters:
        mean = np.mean([vectors[p] for p in cluster.paper_ids], axis=0)
        assert np.array(cluster.centroid) == pytest.approx(unit(mean), abs=1e-12)
        assert np.linalg.norm(cluster.centroid) == pytest.approx(1.0)
        assert cluster.silhouette == pytest.approx(
            sum(scores[p] for p in cluster.positions) / len(cluster.positions)
        )


# --- edge cases -------------------------------------------------------------------------


@pytest.mark.parametrize("n", [0, 1, 2, 3])
def test_too_few_points_raise_clustering_error(n: int):
    rng = np.random.default_rng(0)
    with pytest.raises(ClusteringError) as error:
        cluster_papers([(f"p{i}", unit(rng.normal(size=DIM))) for i in range(n)])
    assert error.value.n_points == n
    assert error.value.minimum == MIN_POINTS == 4


def test_identical_vectors_tie_everywhere_and_may_leave_one_cluster():
    vector = unit(np.arange(1.0, DIM + 1))
    items = [(f"p{i}", vector.copy()) for i in range(6)]
    result = cluster_papers(items)
    # Every Ward cost is 0, so the key tie-break grows cluster 0 and each cut is {0..}, then
    # singletons, which all merge back: every candidate leaves 1 theme with silhouette 0.
    # No candidate leaves 3, so the best of all is taken and the tie goes to k = 3.
    assert dict(result.candidate_silhouettes) == {3: 0.0, 4: 0.0, 5: 0.0}
    assert dict(result.candidate_themes) == {3: 1, 4: 1, 5: 1}
    assert result.k_before_merge == 3
    assert result.k == 1
    assert result.silhouette == 0.0
    assert result.clusters[0].paper_ids == tuple(f"p{i}" for i in range(6))
    assert result.clusters[0].silhouette == 0.0
    assert_identities(result)


def test_duplicate_vectors_inside_blobs_are_fine():
    items, blob_of = three_blob_items()
    items = items + [(f"dup-{p}", v.copy()) for p, v in items[:3]]
    result = cluster_papers(items)
    assert result.k == 3
    for cluster in result.clusters:
        for paper in cluster.paper_ids:
            if paper.startswith("dup-"):
                assert paper.removeprefix("dup-") in cluster.paper_ids


def test_non_unit_vectors_are_rejected():
    rng = np.random.default_rng(1)
    items = [(f"p{i}", unit(rng.normal(size=DIM))) for i in range(5)]
    items[2] = ("p2", 2.0 * items[2][1])
    with pytest.raises(ValueError, match="unit length"):
        cluster_papers(items)
    items[2] = ("p2", np.zeros(DIM))
    with pytest.raises(ValueError, match="unit length"):
        cluster_papers(items)


def test_float32_unit_vectors_are_accepted():
    items, _ = three_blob_items()
    result = cluster_papers([(p, v.astype(np.float32)) for p, v in items])
    assert result.k == 3


def test_bad_shapes_and_values_are_rejected():
    rng = np.random.default_rng(2)
    items = [(f"p{i}", unit(rng.normal(size=DIM))) for i in range(5)]
    with pytest.raises(ValueError, match="dimension"):
        cluster_papers([*items, ("short", unit(rng.normal(size=DIM - 1)))])
    with pytest.raises(ValueError, match="one-dimensional"):
        cluster_papers([*items, ("matrix", np.eye(2) / math.sqrt(2))])
    with pytest.raises(ValueError, match="finite"):
        cluster_papers([*items, ("nan", np.full(DIM, np.nan))])
    with pytest.raises(ValueError, match="duplicate paper ids"):
        cluster_papers([*items, ("p0", items[0][1])])
