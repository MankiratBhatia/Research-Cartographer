from __future__ import annotations

import json

import pytest
from eval import run_negatives as rn
from eval.negatives import (
    NegativeSet,
    TopicTerms,
    build_close_candidates,
    draw_close_negatives,
    load_terms,
    save_set,
    select_close_negatives,
    select_negatives,
)
from eval.pools import EvalDataError

from tests.test_negatives import LLM, LLM_TEXT, PLAIN_TEXT, make_pool, many, paper

# alpha's broad watch word is "retrieval"; its close test only watches the narrow "alpha rag".
TERMS = {
    "alpha": TopicTerms(
        "method",
        ["alpha rag"],
        ["alpha rag", "retrieval"],
        LLM,
        close_watch=["alpha rag"],
        neighbours=["nbr1", "nbr2"],
    ),
    "beta": TopicTerms("method", ["beta search"], ["beta"], LLM),
}


def pools():
    return {
        "alpha": make_pool("alpha", many("a", 20, "alpha rag over a language model")),
        "beta": make_pool("beta", many("b", 20, PLAIN_TEXT)),
    }


def neighbours():
    return {
        "nbr1": make_pool("nbr1", [*many("n1h", 15, LLM_TEXT), *many("n1e", 15, PLAIN_TEXT)]),
        "nbr2": make_pool("nbr2", [*many("n2h", 15, LLM_TEXT), *many("n2e", 15, PLAIN_TEXT)]),
    }


# ----------------------------------------------------------------------- selection
def test_close_negatives_come_only_from_the_designated_neighbours_and_split_evenly():
    neg = select_close_negatives("alpha", pools(), neighbours(), TERMS, n=10)
    assert neg.kind == "close"
    assert {n.source for n in neg.selected} == {"nbr1", "nbr2"}
    assert sum(n.source == "nbr1" for n in neg.selected) == 5
    assert not any(n.id.startswith("b") for n in neg.selected)  # the other target's pool is unused


def test_a_target_with_one_neighbour_takes_everything_from_it():
    terms = {
        **TERMS,
        "alpha": TopicTerms("method", ["alpha rag"], ["alpha rag"], LLM, neighbours=["nbr1"]),
    }
    neg = select_close_negatives("alpha", pools(), neighbours(), terms, n=10)
    assert {n.source for n in neg.selected} == {"nbr1"}
    assert len(neg.selected) == 10


def test_close_selection_uses_close_watch_not_the_broad_watch_list():
    nbrs = neighbours()
    broad = paper("n1_broad", "Dense retrieval at scale", "a study of retrieval")
    nbrs["nbr1"] = make_pool("nbr1", [*nbrs["nbr1"].papers, broad])
    # In the close test the broad word "retrieval" is allowed ...
    close = build_close_candidates("alpha", pools(), nbrs, TERMS)
    assert "n1_broad" not in {q.id for q in close.quarantined}
    # ... but the narrow term still quarantines.
    nbrs["nbr1"] = make_pool(
        "nbr1", [*nbrs["nbr1"].papers, paper("n1_hit", "Alpha RAG variant", "alpha rag again")]
    )
    close = build_close_candidates("alpha", pools(), nbrs, TERMS)
    assert any(
        r.startswith("watch-term:alpha rag")
        for q in close.quarantined
        if q.id == "n1_hit"
        for r in q.reasons
    )


def test_close_terms_fall_back_to_the_watch_list_when_there_is_no_close_watch():
    assert TERMS["beta"].close_terms() == ["beta"]
    assert TERMS["alpha"].close_terms() == ["alpha rag"]


def test_a_neighbour_paper_in_the_target_pool_or_two_pools_is_quarantined():
    nbrs = neighbours()
    shared = paper("shared1", "Neutral title", "neutral text")
    p = pools()
    p["alpha"] = make_pool("alpha", [*p["alpha"].papers, shared])
    nbrs["nbr1"] = make_pool("nbr1", [*nbrs["nbr1"].papers, shared])
    twin = paper("twin1", "Other neutral", "other text")
    nbrs["nbr1"] = make_pool("nbr1", [*nbrs["nbr1"].papers, twin])
    nbrs["nbr2"] = make_pool("nbr2", [*nbrs["nbr2"].papers, twin])
    cands = build_close_candidates("alpha", p, nbrs, TERMS)
    reasons = {q.id: q.reasons for q in cands.quarantined}
    assert "in-target-pool" in reasons["shared1"]
    assert "in-multiple-pools" in reasons["twin1"]


def test_a_short_neighbour_is_reported_and_not_refilled_from_the_other():
    nbrs = neighbours()
    nbrs["nbr1"] = make_pool("nbr1", many("n1e", 3, PLAIN_TEXT))
    neg = select_close_negatives("alpha", pools(), nbrs, TERMS, n=10)
    quota = neg.shortfall["nbr1"]
    assert quota == 2  # nbr1 was owed 5 and has only 3
    assert sum(n.source == "nbr1" for n in neg.selected) == 3
    assert sum(n.source == "nbr2" for n in neg.selected) == 5


def test_close_draws_are_deterministic_and_seed_dependent():
    a = select_close_negatives("alpha", pools(), neighbours(), TERMS, n=10, seed=1)
    assert a == select_close_negatives("alpha", pools(), neighbours(), TERMS, n=10, seed=1)
    assert (
        a.ids() != select_close_negatives("alpha", pools(), neighbours(), TERMS, n=10, seed=2).ids()
    )


def test_close_selection_ignores_embeddings():
    one = select_close_negatives("alpha", pools(), neighbours(), TERMS, n=10, seed=3)
    scrambled = {
        slug: make_pool(slug, list(pool.papers), seed=99) for slug, pool in neighbours().items()
    }
    assert one == select_close_negatives("alpha", pools(), scrambled, TERMS, n=10, seed=3)


def test_missing_neighbour_pools_are_an_error():
    with pytest.raises(EvalDataError):
        select_close_negatives("alpha", pools(), {}, TERMS)
    with pytest.raises(EvalDataError):
        select_close_negatives("nope", pools(), neighbours(), TERMS)


def test_draw_from_prebuilt_candidates_matches_the_one_shot_close_selection():
    cands = build_close_candidates("alpha", pools(), neighbours(), TERMS)
    assert draw_close_negatives(cands, n=10, seed=4) == select_close_negatives(
        "alpha", pools(), neighbours(), TERMS, n=10, seed=4
    )


# ------------------------------------------------------------------------ files/terms
def test_close_sets_are_saved_beside_and_never_over_the_standard_files(tmp_path):
    p, nbrs = pools(), neighbours()
    standard = select_negatives(
        "alpha",
        {**p, "gamma": make_pool("gamma", many("g", 20, PLAIN_TEXT))},
        {**TERMS, "gamma": TopicTerms("field", ["gamma"], ["gamma"], LLM)},
        n=6,
    )
    close = select_close_negatives("alpha", p, nbrs, TERMS, n=6)
    std_path = save_set(standard, {**p, **nbrs}, tmp_path)
    close_path = save_set(close, {**p, **nbrs}, tmp_path)
    assert std_path.name == "alpha.json" and close_path.name == "alpha.close.json"
    assert json.loads(std_path.read_text())["kind"] == "standard"
    assert NegativeSet.from_json(json.loads(close_path.read_text())) == close
    assert (tmp_path / "alpha.close.ambiguous.csv").exists()


def test_terms_file_reads_neighbours_and_close_watch(tmp_path):
    path = tmp_path / "terms.yaml"
    path.write_text(
        "topics:\n  a:\n    kind: method\n    names: [A]\n    watch: [a, broad]\n"
        "    close_watch: [a]\n    neighbours: [n1, n2]\n    context: [x]\n"
        "  b:\n    kind: field\n    names: [B]\n    watch: [b]\n    context: [y]\n"
    )
    terms = load_terms(path)
    assert terms["a"].neighbours == ["n1", "n2"] and terms["a"].close_terms() == ["a"]
    assert terms["b"].neighbours == [] and terms["b"].close_terms() == ["b"]


def test_the_real_terms_file_keeps_the_standard_watch_lists_and_adds_close_lists():
    terms = load_terms()
    assert "retrieval" in terms["rag"].watch  # unchanged: the committed 30-negative sets rely on it
    assert "retrieval" not in terms["rag"].close_terms()
    assert "policy optimization" in terms["grpo"].watch
    assert "policy optimization" not in terms["grpo"].close_terms()
    assert terms["grpo"].neighbours == ["ppo", "dpo"]


# ------------------------------------------------------------------------ informative
def row(intrusion=0, win_hard=1.0, win=1.0):
    return {"intrusion@40": intrusion, "win_rate_hard": win_hard, "win_rate": win}


def test_a_saturated_topic_is_not_informative():
    result = rn.informative({"a": row(), "b": row()})
    assert result["value"] is False


def test_one_leaking_method_or_a_low_hard_win_rate_makes_it_informative():
    assert rn.informative({"a": row(), "b": row(intrusion=1)})["value"] is True
    low = rn.informative({"a": row(), "b": row(win_hard=0.97)})
    assert low["value"] is True and low["methods_below_win_rate"] == ["b"]


def test_overall_win_rate_is_used_when_there_are_no_hard_pairs():
    assert rn.informative({"a": row(win_hard=None, win=0.95)})["value"] is True
    assert rn.informative({"a": row(win_hard=None, win=1.0)})["value"] is False


# ----------------------------------------------------------------------------- report
def test_the_close_report_says_it_is_separate_and_declares_no_winner():
    report = {
        "mode": "close",
        "generated": "2026-10-22",
        "seed": 0,
        "negatives_per_topic": 20,
        "topics": {},
    }
    text = rn.render_markdown(report)
    assert text.startswith("# Close-neighbour known-negative evaluation")
    assert "never merged" in text and "no variant is declared better" in text
    assert "informative" in text
