from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pytest
from eval.negatives import (
    NegativeSet,
    TopicTerms,
    build_candidates,
    draw_negatives,
    mentions,
    save_set,
    select_negatives,
)
from eval.pools import EvalDataError, Pool, PoolPaper

FROZEN = datetime(2026, 10, 1, tzinfo=UTC)
LLM = ["language model", "llm", "reasoning", "inference"]
TERMS = {
    "alpha": TopicTerms("method", ["alpha tuning", "ALPHA"], ["alpha"], LLM),
    "beta": TopicTerms("method", ["beta search"], ["beta"], LLM),
    "gamma": TopicTerms("field", ["gamma imaging"], ["gamma"], ["image", "pixel"]),
}


def paper(pid: str, title: str, abstract: str = "") -> PoolPaper:
    return PoolPaper(pid, title, abstract, FROZEN, None)


def make_pool(slug: str, papers: list[PoolPaper], *, seed: int = 0) -> Pool:
    rng = np.random.default_rng(seed)
    papers = sorted(papers, key=lambda p: p.id)
    return Pool(
        slug=slug,
        topic=slug,
        frozen_at=FROZEN,
        model="fake",
        query_variants=[slug],
        arxiv_order=[p.id for p in papers],
        papers=papers,
        paper_vectors=rng.normal(size=(len(papers), 4)),
        query_vectors=rng.normal(size=(1, 4)),
    )


def many(prefix: str, n: int, abstract: str) -> list[PoolPaper]:
    return [paper(f"{prefix}{i:03d}", f"{prefix} study {i}", abstract) for i in range(n)]


LLM_TEXT = "a language model for reasoning and inference"  # two context words: a hard negative
PLAIN_TEXT = "a different subject entirely"  # none: an easy negative


def make_pools(seed: int = 0) -> dict[str, Pool]:
    return {
        "alpha": make_pool("alpha", many("a", 20, "alpha tuning of a language model"), seed=seed),
        "beta": make_pool(
            "beta", [*many("bh", 15, LLM_TEXT), *many("be", 15, PLAIN_TEXT)], seed=seed
        ),
        "gamma": make_pool(
            "gamma", [*many("gh", 15, LLM_TEXT), *many("ge", 15, PLAIN_TEXT)], seed=seed
        ),
    }


# ------------------------------------------------------------------------ matching
def test_mentions_ignores_case_hyphens_and_allows_a_plural():
    assert mentions("Retrieval-Augmented generation helps", "retrieval augmented")
    assert mentions("many diffusion models exist", "diffusion model")
    assert not mentions("prediffusion", "diffusion")
    assert not mentions("a cat", "cats are")


# ---------------------------------------------------------------------- quarantine
def test_a_paper_that_the_target_search_also_returned_is_quarantined():
    pools = make_pools()
    shared = paper("shared1", "Something neutral", "no key words here")
    pools["alpha"] = make_pool("alpha", [*pools["alpha"].papers, shared])
    pools["beta"] = make_pool("beta", [*pools["beta"].papers, shared])
    cands = build_candidates("alpha", pools, TERMS)
    reasons = {q.id: q.reasons for q in cands.quarantined}
    assert "in-target-pool" in reasons["shared1"]
    assert "in-multiple-pools" in reasons["shared1"]


def test_a_paper_in_two_other_pools_is_quarantined_too():
    pools = make_pools()
    twin = paper("twin1", "Neutral title", "neutral text")
    pools["beta"] = make_pool("beta", [*pools["beta"].papers, twin])
    pools["gamma"] = make_pool("gamma", [*pools["gamma"].papers, twin])
    cands = build_candidates("alpha", pools, TERMS)
    assert {q.id for q in cands.quarantined} == {"twin1"}
    assert cands.quarantined[0].reasons == ["in-multiple-pools"]


def test_a_paper_that_mentions_a_watch_term_is_quarantined_not_used():
    pools = make_pools()
    odd = paper("odd1", "Alpha methods for images", "uses alpha schedules")
    pools["gamma"] = make_pool("gamma", [*pools["gamma"].papers, odd])
    cands = build_candidates("alpha", pools, TERMS)
    reasons = {q.id: q.reasons for q in cands.quarantined}
    assert any(r.startswith("watch-term:alpha") for r in reasons["odd1"])
    neg = draw_negatives(cands, n=30)
    assert "odd1" not in neg.ids()


def test_a_paper_the_rule_checker_reads_as_relevant_is_quarantined():
    pools = make_pools()
    # No watch term, but it names the topic's other alias ("alpha tuning" is a watch-free
    # spelling here because the watch list holds only "alpha"); use a checker-only name.
    terms = dict(TERMS)
    terms["alpha"] = TopicTerms("method", ["ALPHA", "tuning of alpha"], ["zzz-never"], LLM)
    sneaky = paper("sneak1", "Tuning of alpha for ever", "tuning of alpha again")
    pools["beta"] = make_pool("beta", [*pools["beta"].papers, sneaky])
    cands = build_candidates("alpha", pools, terms)
    reasons = {q.id: q.reasons for q in cands.quarantined}
    assert reasons["sneak1"] == ["checker-relevant"]


def test_clean_papers_are_not_quarantined():
    cands = build_candidates("alpha", make_pools(), TERMS)
    assert cands.quarantined == []


# --------------------------------------------------------------------- tiers/balance
def test_hard_and_easy_come_from_context_words_and_are_split_evenly():
    neg = select_negatives("alpha", make_pools(), TERMS, n=10)
    assert len(neg.ids("hard")) == len(neg.ids("easy")) == 5
    assert all(i.startswith(("bh", "gh")) for i in neg.ids("hard"))  # share >= 2 context words
    assert all(i.startswith(("be", "ge")) for i in neg.ids("easy"))  # share none


def test_each_tier_is_shared_evenly_across_the_sources_that_can_supply_it():
    llm = "a language model for reasoning and inference"
    pools = {
        "alpha": make_pool("alpha", many("a", 10, "alpha tuning"), seed=1),
        "beta": make_pool("beta", many("b", 20, llm)),
        "delta": make_pool("delta", many("d", 20, llm)),
    }
    terms = {**TERMS, "delta": TopicTerms("method", ["delta"], ["delta"], LLM)}
    neg = select_negatives("alpha", pools, terms, n=20)
    per_source = {
        s: sum(n.source == s for n in neg.selected if n.tier == "hard") for s in ("beta", "delta")
    }
    assert per_source == {"beta": 5, "delta": 5}


def test_a_short_source_is_reported_and_not_refilled_from_another():
    pools = make_pools()
    pools["gamma"] = make_pool("gamma", many("gh", 15, LLM_TEXT))  # gamma has no easy papers
    neg = select_negatives("alpha", pools, TERMS, n=10)
    quota = neg.shortfall["gamma/easy"]
    assert quota in (2, 3)  # gamma's share of the 5 easy slots
    assert len(neg.ids("easy")) == 5 - quota  # beta's share only: nothing was moved to beta
    assert {n.source for n in neg.selected if n.tier == "easy"} == {"beta"}


def test_odd_counts_hand_the_remainder_out_without_exceeding_the_total():
    neg = select_negatives("alpha", make_pools(), TERMS, n=9)
    assert len(neg.selected) == 9
    assert len(neg.ids("hard")) == 4 and len(neg.ids("easy")) == 5


def test_a_negative_is_never_in_the_target_pool_and_never_repeated():
    pools = make_pools()
    neg = select_negatives("alpha", pools, TERMS, n=20)
    target_ids = {p.id for p in pools["alpha"].papers}
    assert not set(neg.ids()) & target_ids
    assert len(set(neg.ids())) == len(neg.ids())


# --------------------------------------------------------------------- determinism
def test_the_same_seed_gives_the_same_negatives_and_another_seed_differs():
    pools = make_pools()
    first = select_negatives("alpha", pools, TERMS, n=10, seed=3)
    assert first == select_negatives("alpha", pools, TERMS, n=10, seed=3)
    assert first.ids() != select_negatives("alpha", pools, TERMS, n=10, seed=4).ids()


def test_draws_from_prebuilt_candidates_match_a_one_shot_selection():
    pools = make_pools()
    cands = build_candidates("alpha", pools, TERMS)
    assert draw_negatives(cands, n=10, seed=2) == select_negatives(
        "alpha", pools, TERMS, n=10, seed=2
    )


# ------------------------------------------------------------------------ leakage
def test_selection_ignores_embeddings_and_any_ranker_score():
    """Only ids and text may matter: scrambling every vector must not change the draw."""
    base = select_negatives("alpha", make_pools(seed=0), TERMS, n=12, seed=5)
    scrambled = select_negatives("alpha", make_pools(seed=99), TERMS, n=12, seed=5)
    assert base == scrambled


def test_selection_does_not_use_the_arxiv_order_either():
    pools = make_pools()
    reordered = {
        slug: Pool(**{**pool.__dict__, "arxiv_order": list(reversed(pool.arxiv_order))})
        for slug, pool in pools.items()
    }
    assert select_negatives("alpha", pools, TERMS, n=12) == select_negatives(
        "alpha", reordered, TERMS, n=12
    )


# --------------------------------------------------------------------------- errors
def test_unknown_target_and_single_pool_are_errors():
    pools = make_pools()
    with pytest.raises(EvalDataError):
        select_negatives("nope", pools, TERMS)
    with pytest.raises(EvalDataError):
        select_negatives("alpha", {"alpha": pools["alpha"]}, TERMS)


# ----------------------------------------------------------------------------- files
def test_a_set_round_trips_through_json_and_writes_the_review_file(tmp_path):
    pools = make_pools()
    pools["gamma"] = make_pool(
        "gamma", [*pools["gamma"].papers, paper("odd1", "Alpha of images", "alpha")]
    )
    neg = select_negatives("alpha", pools, TERMS, n=10)
    path = save_set(neg, pools, tmp_path)
    assert NegativeSet.from_json(__import__("json").loads(path.read_text())) == neg
    review = (tmp_path / "alpha.ambiguous.csv").read_text()
    assert "arXiv:odd1" in review and "watch-term:alpha" in review
