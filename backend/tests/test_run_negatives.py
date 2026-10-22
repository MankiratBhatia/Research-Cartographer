from __future__ import annotations

import numpy as np
from eval import run_negatives as rn
from eval.negatives import select_negatives

from tests.test_negatives import PLAIN_TEXT, TERMS, make_pool, make_pools, paper


def test_the_mixed_pool_adds_negatives_with_their_own_vectors_and_keeps_rows_aligned():
    pools = make_pools()
    neg = select_negatives("alpha", pools, TERMS, n=6)
    mixed = rn.mixed_pool(pools["alpha"], neg, pools)
    assert len(mixed.papers) == 20 + 6
    assert [p.id for p in mixed.papers] == sorted(p.id for p in mixed.papers)
    for row, p in zip(mixed.paper_vectors, mixed.papers, strict=True):
        source = pools["alpha"] if p.id.startswith("a") else pools[neg.selected[0].source]
        if p.id in {q.id for q in source.papers}:
            index = [q.id for q in source.papers].index(p.id)
            assert np.allclose(row, source.paper_vectors[index])
    assert mixed.arxiv_order == []  # that baseline is not defined for papers arXiv never returned


def test_the_original_pool_is_not_modified():
    pools = make_pools()
    neg = select_negatives("alpha", pools, TERMS, n=6)
    before = len(pools["alpha"].papers)
    rn.mixed_pool(pools["alpha"], neg, pools)
    assert len(pools["alpha"].papers) == before


def test_machine_positives_need_the_topic_in_the_title_and_checker_agreement():
    pool = make_pool(
        "alpha",
        [
            paper("p1", "Alpha tuning explained", "x"),
            paper("p2", "A neutral title", "alpha tuning alpha tuning alpha tuning alpha tuning"),
            paper("p3", "Something else", PLAIN_TEXT),
        ],
    )
    assert rn.machine_positives(pool, TERMS["alpha"]) == {"p1"}


def test_the_rule_check_allows_one_extra_intrusion_and_a_tiny_win_rate_drop():
    current = {"intrusion@40": 2, "win_rate": 0.95}
    assert rn.rule_check({"intrusion@40": 3, "win_rate": 0.945}, current) is True
    assert rn.rule_check({"intrusion@40": 4, "win_rate": 0.95}, current) is False
    assert rn.rule_check({"intrusion@40": 2, "win_rate": 0.93}, current) is False
    assert rn.rule_check({"intrusion@40": 2, "win_rate": None}, current) is None


def test_negative_metrics_report_hard_and_easy_separately():
    pools = make_pools()
    neg = select_negatives("alpha", pools, TERMS, n=6)
    positives = {p.id for p in pools["alpha"].papers}
    ranked = [*sorted(positives), *neg.ids()]
    metrics = rn.negative_metrics(ranked, positives, neg)
    assert metrics["intrusion@40"] == 6 - max(0, 6 - (40 - len(positives)))
    assert metrics["win_rate"] == 1.0
    assert metrics["win_rate_hard"] == metrics["win_rate_easy"] == 1.0
    assert metrics["best_negative_rank"] == len(positives) + 1


def test_the_report_renders_without_declaring_a_winner():
    report = {
        "generated": "2026-10-22",
        "seed": 0,
        "negatives_per_topic": 30,
        "topics": {},
    }
    text = rn.render_markdown(report)
    assert "no variant is declared better" in text
    assert "not independent evidence" not in text  # no sensitivity block was given
