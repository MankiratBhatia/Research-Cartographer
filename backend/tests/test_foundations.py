from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.ranking.config import RankingConfig
from app.ranking.foundations import (
    ATTRIBUTION,
    CANDIDATE,
    CITATIONS,
    CONFIRMED,
    ORIGIN,
    assess_foundations,
    attribution_evidence,
    citation_evidence,
    find_foundations,
    method_name,
    origin_evidence,
)
from app.ranking.models import Candidate

START = datetime(2024, 2, 1, tzinfo=UTC)
VARIANTS = ["GRPO", "Group Relative Policy Optimization"]
WEIGHTS = {"semantic": 0.45, "lexical": 0.20, "recency": 0.15, "influence": 0.20}
CONFIG = RankingConfig(weights=WEIGHTS, foundation_slots=3)

CLAIM = "We introduce Group Relative Policy Optimization (GRPO), a variant of PPO."
CREDIT = "GRPO, introduced in MathReasoner, scores each sample against its group."
PASSING = "We study GRPO training dynamics."


def paper(
    n: int, months: float | None, abstract: str, title: str = "A paper on policy learning"
) -> Candidate:
    published = None if months is None else START + timedelta(days=30.44 * months)
    return Candidate(f"2401.{n:05d}", title, abstract, published, None, np.array([1.0, 0.0]))


def founder(n: int = 1, months: float = 0) -> Candidate:
    return paper(n, months, CLAIM, "MathReasoner: Math reasoning at scale")


def pool_with_credit(credit: int = 3) -> list[Candidate]:
    citing = [paper(10 + k, 12 + k, CREDIT) for k in range(credit)]
    return [founder(), *citing, paper(20, 14, PASSING)]


NO_INFLUENCE = np.full(5, np.nan)
AGES = np.full(5, 1.0)


def assess(pool, config=CONFIG, influence=None, threshold=None):
    n = len(pool)
    return assess_foundations(
        pool,
        VARIANTS,
        known_influence=np.full(n, np.nan) if influence is None else influence,
        ages=np.full(n, 3.0),
        threshold=threshold,
        config=config,
    )


# ============================================================== method names
@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("DeepSeekMath: Pushing the Limits of Mathematical Reasoning", "DeepSeekMath"),
        ("LoRA: Low-Rank Adaptation of Large Language Models", "LoRA"),
        ("Self-RAG: Learning to Retrieve", "Self-RAG"),
        ("RAG: Retrieval Augmented Generation", "RAG"),
        ("Revisiting: What we know", None),  # a title-case word is not a name
        ("Hybrid Group Relative Policy Optimization: A Multi-Sample Approach", None),  # too long
        ("Language Models are Few-Shot Learners", None),  # no colon
        (": nothing before the colon", None),
    ],
)
def test_method_names_must_be_short_and_distinctive(title, expected):
    assert method_name(title) == expected


# =============================================================== origin claim
def test_the_earliest_paper_claiming_to_introduce_the_topic_is_origin_evidence():
    pool = [paper(2, 12, PASSING), founder(), paper(3, 14, PASSING)]
    found = origin_evidence(pool, VARIANTS, min_lead_months=6)
    assert found is not None and found[0] == 1
    assert "origin claim" in found[1] and "We introduce Group Relative Policy" in found[1]
    assert "12 months" in found[1]


def test_an_early_mention_without_a_claim_is_not_origin_evidence():
    pool = [paper(1, 0, PASSING), paper(2, 12, PASSING)]
    assert origin_evidence(pool, VARIANTS, 6) is None


def test_a_claim_that_is_not_the_earliest_mention_does_not_count():
    pool = [paper(1, 0, PASSING), paper(2, 12, CLAIM)]
    assert origin_evidence(pool, VARIANTS, 6) is None


def test_a_short_lead_a_tie_or_a_lone_mention_gives_no_origin():
    assert origin_evidence([founder(), paper(2, 3, PASSING)], VARIANTS, 6) is None
    assert origin_evidence([founder(), paper(2, 3, PASSING)], VARIANTS, 2) is not None
    assert origin_evidence([founder(), paper(2, 0, PASSING)], VARIANTS, 0) is None
    assert origin_evidence([founder(), paper(2, 12, "Unrelated text here.")], VARIANTS, 6) is None


def test_the_origin_rule_works_without_an_acronym():
    claim = paper(1, 0, "We propose diffusion models for image synthesis tasks.")
    later = paper(2, 12, "Diffusion models are widely used.")
    assert origin_evidence([claim, later], ["diffusion models"], 6) is not None


def test_papers_without_a_date_and_query_syntax_are_ignored():
    pool = [paper(1, None, CLAIM), paper(2, 0, PASSING), paper(3, 12, PASSING)]
    assert origin_evidence(pool, VARIANTS, 6) is None
    syntax = ['abs:"GRPO" AND (cat:cs.CL OR cat:cs.LG)', "all:grpo"]
    assert origin_evidence([founder(), paper(2, 12, PASSING)], syntax, 6) is None


def test_partial_words_are_not_mentions():
    pool = [paper(1, 0, "We introduce XGRPOS, a new thing."), paper(2, 12, "We use GRPOLike.")]
    assert origin_evidence(pool, VARIANTS, 6) is None


# ============================================================ in-pool attribution
def test_papers_credited_by_name_in_enough_other_papers_have_attribution_evidence():
    found = attribution_evidence(pool_with_credit(3), VARIANTS, min_papers=3)
    assert list(found) == [0] and "3 other papers" in found[0] and "MathReasoner" in found[0]


def test_too_few_credits_give_no_attribution():
    assert attribution_evidence(pool_with_credit(2), VARIANTS, min_papers=3) == {}


def test_the_name_must_appear_in_a_sentence_that_also_names_the_topic():
    apart = "MathReasoner was a big model. GRPO is a method for policy learning."
    pool = [founder(), *[paper(10 + k, 12, apart) for k in range(4)]]
    assert attribution_evidence(pool, VARIANTS, 3) == {}


def test_a_paper_cannot_credit_itself_and_generic_titles_collect_nothing():
    selfish = Candidate("2401.00001", "MathReasoner: Maths", CREDIT, START, None, np.array([1.0]))
    assert attribution_evidence([selfish], VARIANTS, 1) == {}
    generic = [
        paper(1, 0, CLAIM, "Revisiting: a study"),
        *[paper(10 + k, 12, "Revisiting GRPO.") for k in range(4)],
    ]
    assert attribution_evidence(generic, VARIANTS, 3) == {}


# ============================================================ citation evidence
def test_citation_evidence_needs_a_threshold_and_age():
    influence = np.array([5.0, 9.0, np.nan, 8.0, 9.5])
    ages = np.array([3.0, 4.0, 5.0, 1.0, 6.0])  # paper 3 too young, paper 2 has no data
    found = citation_evidence(influence, ages, 5.0, CONFIG)
    assert sorted(found) == [0, 1, 4]
    assert found[0].startswith("citations: top 15%")
    assert citation_evidence(influence, ages, None, CONFIG) == {}


# ================================================================= assessment
def kinds(assessments) -> dict[int, tuple[str, ...]]:
    return {a.index: a.evidence for a in assessments}


def test_one_kind_of_evidence_is_only_a_candidate():
    origin_only = assess([founder(), paper(2, 12, PASSING)])
    assert kinds(origin_only) == {0: (ORIGIN,)} and origin_only[0].status == CANDIDATE


def test_origin_plus_attribution_confirms_a_foundation():
    result = assess(pool_with_credit(3))
    assert kinds(result) == {0: (ORIGIN, ATTRIBUTION)} and result[0].status == CONFIRMED


def test_citations_corroborate_attribution_but_not_nothing():
    pool = [paper(1, 0, "Some text."), *[paper(10 + k, 12, CREDIT) for k in range(3)]]
    pool[0] = paper(1, 0, "Some text.", "MathReasoner: Math reasoning at scale")
    influence = np.array([9.0, np.nan, np.nan, np.nan])
    both = assess(pool, influence=influence, threshold=5.0)
    assert kinds(both) == {0: (ATTRIBUTION, CITATIONS)} and both[0].status == CONFIRMED
    alone = assess([paper(1, 0, "Some text.")], influence=np.array([9.0]), threshold=5.0)
    assert kinds(alone) == {0: (CITATIONS,)} and alone[0].status == CANDIDATE


def test_better_supported_papers_come_first_then_earlier_ones():
    pool = pool_with_credit(3)
    influence = np.array([9.0, 9.0, np.nan, np.nan, np.nan])
    result = assess(pool, influence=influence, threshold=5.0)
    assert result[0].index == 0 and len(result[0].evidence) == 3  # origin, attribution, citations
    assert result[1].index == 1 and result[1].status == CANDIDATE  # citations only


# ============================================================== find_foundations
def test_confirmed_papers_take_the_slots_and_the_reason_lists_the_evidence():
    found = find_foundations(
        pool_with_credit(3),
        VARIANTS,
        known_influence=NO_INFLUENCE[:5],
        ages=AGES,
        threshold=None,
        config=CONFIG,
    )
    assert [f.index for f in found] == [0]
    assert found[0].reason.startswith("confirmed by origin + attribution:")
    assert (
        "We introduce Group Relative Policy" in found[0].reason
        and "MathReasoner" in found[0].reason
    )


def test_candidates_alone_never_take_a_slot():
    pool = [founder(), paper(2, 12, PASSING)]  # origin evidence only
    found = find_foundations(
        pool,
        VARIANTS,
        known_influence=np.full(2, np.nan),
        ages=np.full(2, 1.0),
        threshold=None,
        config=CONFIG,
    )
    assert found == []


def test_a_derived_variant_that_is_merely_the_earliest_mention_is_not_promoted():
    # The origin paper is missing from the pool; the earliest paper is a later variant.
    variant = paper(
        1,
        0,
        "We propose Median GRPO, a variant of GRPO with a median baseline.",
        "MedGRPO: a variant",
    )
    pool = [variant, paper(2, 12, PASSING), paper(3, 14, PASSING), paper(4, 15, PASSING)]
    found = find_foundations(
        pool,
        VARIANTS,
        known_influence=np.full(4, np.nan),
        ages=np.full(4, 1.0),
        threshold=None,
        config=CONFIG,
    )
    assert found == []  # origin claim only: nothing corroborates it


def test_a_field_with_no_origin_or_citations_leaves_the_slots_empty():
    pool = [paper(n, n, "Studies of circuits in neural networks.") for n in range(1, 6)]
    found = find_foundations(
        pool,
        ["mechanistic interpretability"],
        known_influence=np.full(5, np.nan),
        ages=np.full(5, 3.0),
        threshold=None,
        config=CONFIG,
    )
    assert found == []


def test_zero_slots_returns_nothing_and_slots_cap_the_result():
    off = RankingConfig(weights=WEIGHTS)
    args = {"known_influence": NO_INFLUENCE[:5], "ages": AGES, "threshold": None}
    assert find_foundations(pool_with_credit(3), VARIANTS, config=off, **args) == []
    one = RankingConfig(weights=WEIGHTS, foundation_slots=1)
    assert len(find_foundations(pool_with_credit(3), VARIANTS, config=one, **args)) <= 1


@pytest.mark.parametrize("months", [6.0, 7.0])
def test_lead_threshold_is_inclusive(months: float):
    assert origin_evidence([founder(), paper(2, months, PASSING)], VARIANTS, 6.0) is not None
