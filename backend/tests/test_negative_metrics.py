from __future__ import annotations

import pytest
from eval.metrics import (
    best_negative_rank,
    intrusion_at_k,
    pairwise_win_rate,
    spearman_known,
)


def test_intrusion_counts_negatives_in_the_top_k_only():
    ranked = ["p1", "n1", "p2", "n2", "p3"]
    assert intrusion_at_k(ranked, {"n1", "n2"}, 2) == 1
    assert intrusion_at_k(ranked, {"n1", "n2"}, 5) == 2
    assert intrusion_at_k(ranked, set(), 5) == 0


def test_intrusion_rejects_a_bad_k():
    with pytest.raises(ValueError):
        intrusion_at_k(["a"], {"a"}, 0)


def test_best_negative_rank_is_one_based_and_none_when_absent():
    assert best_negative_rank(["p1", "p2", "n1"], {"n1"}) == 3
    assert best_negative_rank(["p1", "p2"], {"n1"}) is None
    assert best_negative_rank([], {"n1"}) is None


def test_win_rate_is_one_when_every_positive_outranks_every_negative():
    assert pairwise_win_rate(["p1", "p2", "n1", "n2"], {"p1", "p2"}, {"n1", "n2"}) == 1.0


def test_win_rate_is_zero_when_negatives_come_first():
    assert pairwise_win_rate(["n1", "p1"], {"p1"}, {"n1"}) == 0.0


def test_win_rate_counts_pairs_by_hand():
    # positives at 0 and 2, negatives at 1 and 3: pairs (p0,n1) win, (p0,n3) win,
    # (p2,n1) lose, (p2,n3) win -> 3 of 4
    assert pairwise_win_rate(["p1", "n1", "p2", "n2"], {"p1", "p2"}, {"n1", "n2"}) == 0.75


def test_win_rate_ignores_ungraded_papers_and_missing_ids():
    ranked = ["x", "p1", "y", "n1"]
    assert pairwise_win_rate(ranked, {"p1", "absent"}, {"n1"}) == 1.0


def test_win_rate_is_none_without_a_pair():
    assert pairwise_win_rate(["a", "b"], set(), {"a"}) is None
    assert pairwise_win_rate(["a", "b"], {"a"}, set()) is None
    assert pairwise_win_rate([], {"a"}, {"b"}) is None


def test_a_random_looking_ordering_scores_near_half():
    ranked = ["p", "n"] * 50
    ranked = [f"{x}{i}" for i, x in enumerate(ranked)]
    pos = {r for r in ranked if r.startswith("p")}
    neg = {r for r in ranked if r.startswith("n")}
    assert 0.45 < pairwise_win_rate(ranked, pos, neg) < 0.55


def test_spearman_is_positive_when_better_ranked_papers_are_more_cited():
    ranked = ["a", "b", "c", "d"]
    rho, n = spearman_known(ranked, {"a": 40, "b": 30, "c": 20, "d": 10})
    assert n == 4
    assert rho == pytest.approx(1.0)


def test_spearman_leaves_unknown_counts_out_instead_of_treating_them_as_zero():
    ranked = ["a", "b", "c", "d", "e"]
    counts = {"a": 50, "b": None, "c": 30, "d": None, "e": 10}
    rho, n = spearman_known(ranked, counts)
    assert n == 3
    assert rho == pytest.approx(1.0)
    # If None had been read as 0 the top-ranked "b" would drag the correlation down.
    assert spearman_known(ranked, {k: v or 0 for k, v in counts.items()})[0] != pytest.approx(1.0)


def test_spearman_needs_three_known_papers_and_some_variation():
    assert spearman_known(["a", "b"], {"a": 1, "b": 2}) == (None, 2)
    assert spearman_known(["a", "b", "c"], {"a": None, "b": None, "c": 5}) == (None, 1)
    assert spearman_known(["a", "b", "c"], {"a": 7, "b": 7, "c": 7})[0] is None
