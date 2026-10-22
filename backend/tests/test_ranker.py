from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.ranking.config import RankingConfig
from app.ranking.models import Candidate
from app.ranking.ranker import Ranker, assign_role, mmr_select, seminal_threshold
from app.storage.models import PaperRole

NOW = datetime(2026, 10, 1, tzinfo=UTC)
YEAR = timedelta(days=365.25)
WEIGHTS = {"semantic": 0.45, "lexical": 0.20, "recency": 0.15, "influence": 0.20}
CONFIG = RankingConfig(weights=WEIGHTS)


def unit(*values: float) -> np.ndarray:
    v = np.array(values, dtype=np.float64)
    return v / np.linalg.norm(v)


def cand(
    n: int,
    vector: np.ndarray,
    *,
    title: str | None = None,
    age: float | None = 1.5,
    citations: int | None = None,
    abstract: str = "generic abstract text",
) -> Candidate:
    return Candidate(
        id=f"2401.{n:05d}",
        title=title or f"Paper {n}",
        abstract=abstract,
        published_at=None if age is None else NOW - age * YEAR,
        citation_count=citations,
        vector=vector,
    )


def ids(result) -> list[str]:  # type: ignore[no-untyped-def]
    return [p.paper_id for p in result.papers]


QUERY = unit(1, 0, 0)


# ===================================================================== MMR
def test_mmr_does_not_pick_a_duplicate_before_a_dissimilar_lower_scored_paper():
    final = np.array([0.90, 0.88, 0.70])
    vectors = np.array([unit(1, 0), unit(1, 0), unit(0, 1)])  # first two identical
    picks = mmr_select(final, vectors, 3, 0.7)
    assert [i for i, _ in picks] == [0, 2, 1]
    assert picks[0][1] == 0.0
    assert picks[2][1] == pytest.approx(0.3)  # (1 - lambda) * cosine 1.0


def test_mmr_with_lambda_one_is_a_plain_sort_by_score():
    final = np.array([0.5, 0.9, 0.7])
    vectors = np.array([unit(1, 0), unit(1, 0), unit(1, 0)])
    assert [i for i, _ in mmr_select(final, vectors, 3, 1.0)] == [1, 2, 0]


def test_mmr_clamps_k_and_handles_empty_and_ties_deterministically():
    final = np.array([0.5, 0.5])
    vectors = np.array([unit(1, 0), unit(0, 1)])
    assert [i for i, _ in mmr_select(final, vectors, 10, 0.7)] == [0, 1]
    assert mmr_select(final, vectors, 0, 0.7) == []


# ================================================================ Ranker.rank
def pool() -> list[Candidate]:
    return [
        cand(1, unit(1, 0.1, 0), age=4.0, citations=900, abstract="topic basics and topic theory"),
        cand(2, unit(1, 0.12, 0), age=3.0, citations=700, abstract="a topic study"),
        cand(3, unit(0.3, 1, 0), age=1.0, citations=200, abstract="unrelated words"),
        cand(4, unit(0, 0, 1), age=0.3, citations=5, abstract="more unrelated words"),
        cand(5, unit(0.8, 0.5, 0.2), age=2.5, citations=80, abstract="topic adjacent work"),
    ]


def test_ranking_is_deterministic():
    ranker = Ranker(CONFIG)
    first = ranker.rank(["topic"], QUERY[None, :], pool(), now=NOW)
    second = ranker.rank(["topic"], QUERY[None, :], pool(), now=NOW)
    assert ids(first) == ids(second)
    assert [p.final_score for p in first.papers] == [p.final_score for p in second.papers]


def test_ranks_are_consecutive_and_k_limits_the_list():
    result = Ranker(CONFIG).rank(["topic"], QUERY[None, :], pool(), now=NOW, k=3)
    assert [p.rank for p in result.papers] == [1, 2, 3]
    assert result.stats.pool_size == 5 and result.stats.selected == 3


def test_diversify_false_is_a_plain_sort_by_fused_score():
    result = Ranker(CONFIG).rank(["topic"], QUERY[None, :], pool(), now=NOW, diversify=False)
    scores = [p.final_score for p in result.papers]
    assert scores == sorted(scores, reverse=True)
    assert all(p.breakdown.mmr_penalty == 0.0 for p in result.papers)


def test_mmr_demotes_a_near_duplicate_in_the_ranked_output():
    # Papers 1-3 are about equally relevant to the query; 2 is a near-copy of 1.
    # Paper 4 is irrelevant and sets the bottom of the pool's score range.
    query = unit(1, 1, 0)[None, :]
    candidates = [
        cand(1, unit(1, 0.30, 0), citations=500),
        cand(2, unit(1, 0.31, 0), citations=490),
        cand(3, unit(0.3, 1, 0), citations=480),
        cand(4, unit(0, 0, 1), citations=1),
    ]
    diverse = Ranker(CONFIG).rank(["t"], query, candidates, now=NOW)
    plain = Ranker(CONFIG).rank(["t"], query, candidates, now=NOW, diversify=False)
    assert set(ids(plain)[:2]) == {"2401.00001", "2401.00002"}  # the pair leads a plain sort
    leader, near_copy_id = ids(plain)[:2]
    assert ids(diverse)[:2] == [leader, "2401.00003"]  # MMR swaps the copy for paper 3
    near_copy = next(p for p in diverse.papers if p.paper_id == near_copy_id)
    assert near_copy.breakdown.mmr_penalty > 0.2


def test_semantic_score_is_the_best_match_over_query_variants():
    candidates = [cand(1, unit(1, 0, 0)), cand(2, unit(0, 1, 0)), cand(3, unit(0, 0, 1))]
    only_first = Ranker(CONFIG).rank(["a"], unit(1, 0, 0)[None, :], candidates, now=NOW, k=3)
    both = Ranker(CONFIG).rank(
        ["a", "b"], np.stack([unit(1, 0, 0), unit(0, 1, 0)]), candidates, now=NOW, k=3
    )
    sem = {p.paper_id: p.breakdown.semantic for p in both.papers}
    sem_one = {p.paper_id: p.breakdown.semantic for p in only_first.papers}
    assert sem["2401.00002"] == pytest.approx(1.0) and sem_one["2401.00002"] == pytest.approx(0.0)
    assert sem["2401.00003"] == pytest.approx(0.0)


def test_lexical_signal_rewards_the_exact_term():
    candidates = [
        cand(1, unit(1, 0, 0), abstract="about grpo and policy optimization"),
        cand(2, unit(1, 0, 0), abstract="about something else entirely"),
    ]
    result = Ranker(CONFIG).rank(["grpo"], QUERY[None, :], candidates, now=NOW, k=2)
    by_id = {p.paper_id: p for p in result.papers}
    assert by_id["2401.00001"].breakdown.lexical == 1.0
    assert by_id["2401.00002"].breakdown.lexical == 0.0


# ============================================================ degenerate signals
def test_influence_is_dropped_and_weights_rescaled_when_no_paper_has_citations():
    candidates = [
        cand(i, unit(1, i / 10, 0), age=float(i), citations=None, abstract="topic " * i)
        for i in range(1, 5)
    ]
    result = Ranker(CONFIG).rank(["topic"], QUERY[None, :], candidates, now=NOW)

    assert result.stats.dropped_signals == {"influence": "no data"}
    assert result.stats.citation_coverage == 0.0
    weights = result.stats.effective_weights
    assert weights["influence"] == 0.0 and sum(weights.values()) == pytest.approx(1.0)
    assert weights["semantic"] == pytest.approx(0.45 / 0.80)
    for paper in result.papers:
        assert paper.breakdown.influence is None
        assert paper.breakdown.dropped == {"influence": "no data"}
        assert paper.role is not PaperRole.SEMINAL


def test_a_lone_candidate_drops_every_constant_signal_without_nan():
    result = Ranker(CONFIG).rank(["t"], QUERY[None, :], [cand(1, unit(1, 0, 0))], now=NOW)
    assert len(result.papers) == 1
    assert not np.isnan(result.papers[0].final_score)
    assert set(result.stats.dropped_signals) == {"semantic", "lexical", "recency", "influence"}


def test_recency_is_not_stretched_so_the_oldest_paper_keeps_a_real_score():
    # The paper that introduced a young topic is ~2.5 years old; the newest is weeks old.
    candidates = [
        cand(1, unit(1, 0.1, 0), age=2.5, citations=None),
        cand(2, unit(1, 0.2, 0), age=0.1, citations=None),
    ]
    result = Ranker(CONFIG).rank(["t"], QUERY[None, :], candidates, now=NOW, k=2)
    rec = {p.paper_id: p.breakdown.recency for p in result.papers}
    assert rec["2401.00001"] is not None and rec["2401.00001"] > 0.5  # not min-maxed to 0


def test_missing_publication_dates_do_not_crash_ranking():
    candidates = [cand(1, unit(1, 0, 0), age=None), cand(2, unit(0.9, 0.1, 0), age=2.0)]
    result = Ranker(CONFIG).rank(["t"], QUERY[None, :], candidates, now=NOW)
    assert len(result.papers) == 2


# ==================================================================== inputs
def test_empty_pool_returns_an_empty_result():
    result = Ranker(CONFIG).rank(["t"], QUERY[None, :], [], now=NOW)
    assert result.papers == [] and result.stats.pool_size == 0


def test_mismatched_embedding_dimensions_are_rejected():
    with pytest.raises(ValueError, match="same dimension"):
        Ranker(CONFIG).rank(["t"], unit(1, 0)[None, :], pool(), now=NOW)


def test_no_query_vectors_drops_the_semantic_signal():
    result = Ranker(CONFIG).rank(["topic"], np.empty((0, 3)), pool(), now=NOW)
    assert result.stats.dropped_signals["semantic"] == "no data"


def test_breakdown_serialises_to_the_stored_shape():
    result = Ranker(CONFIG).rank(["topic"], QUERY[None, :], pool(), now=NOW)
    data = result.papers[0].breakdown.as_dict()
    assert {"semantic", "lexical", "recency", "influence", "mmr_penalty"} <= set(data)
    assert set(data["weights"]) == set(WEIGHTS) and data["dropped"] == {}


# ===================================================================== roles
def role(**overrides: object) -> PaperRole:
    args: dict[str, object] = {
        "title": "A Method",
        "rank": 1,
        "age_years": 3.0,
        "influence": np.nan,
        "threshold": None,
        "config": CONFIG,
    }
    args.update(overrides)
    return assign_role(**args)  # type: ignore[arg-type]


@pytest.mark.parametrize("title", ["A Survey of RAG", "Overview of PEFT", "A systematic review"])
def test_survey_titles_get_the_survey_role_first(title: str):
    assert role(title=title, age_years=0.2, influence=9.0, threshold=1.0) is PaperRole.SURVEY


def test_seminal_needs_high_influence_and_age_at_least_two_years():
    assert role(influence=5.0, threshold=4.0, age_years=2.0) is PaperRole.SEMINAL
    assert role(influence=3.0, threshold=4.0, age_years=5.0) is PaperRole.CORE
    assert role(influence=5.0, threshold=4.0, age_years=1.0) is PaperRole.RECENT


def test_no_threshold_means_no_seminal_even_for_old_papers():
    assert role(influence=np.nan, threshold=None, age_years=9.0) is PaperRole.CORE


def test_recent_core_and_peripheral():
    assert role(age_years=1.0) is PaperRole.RECENT
    assert role(age_years=5.0, rank=20) is PaperRole.CORE
    assert role(age_years=5.0, rank=21) is PaperRole.PERIPHERAL
    assert role(age_years=np.nan, rank=3) is PaperRole.CORE


def test_seminal_threshold_requires_enough_citation_coverage():
    influence = np.array([1.0, 2.0, 3.0, np.nan])
    assert seminal_threshold(influence, 0.75, CONFIG) == pytest.approx(np.quantile([1, 2, 3], 0.85))
    assert seminal_threshold(influence, 0.1, CONFIG) is None
    assert seminal_threshold(np.array([np.nan]), 0.0, CONFIG) is None


def test_an_old_highly_cited_paper_is_labelled_seminal_end_to_end():
    candidates = [
        cand(1, unit(1, 0.1, 0), age=6.0, citations=9000),
        cand(2, unit(1, 0.3, 0), age=5.0, citations=40),
        cand(3, unit(0.5, 1, 0), age=4.0, citations=30),
        cand(4, unit(0.2, 0.2, 1), age=3.0, citations=20),
        cand(5, unit(0.1, 0.9, 0.3), age=0.4, citations=3),
    ]
    result = Ranker(CONFIG).rank(["t"], QUERY[None, :], candidates, now=NOW, k=5)
    roles = {p.paper_id: p.role for p in result.papers}
    assert roles["2401.00001"] is PaperRole.SEMINAL
    assert roles["2401.00005"] is PaperRole.RECENT


# ========================================================= centred MMR (off by default)
def test_centring_returns_unit_vectors_with_the_shared_direction_removed():
    from app.ranking.ranker import centre_vectors

    vectors = np.array([unit(10, 1, 0), unit(10, 0, 1), unit(10, -1, 0), unit(10, 0, -1)])
    centred = centre_vectors(vectors)
    assert np.allclose(np.linalg.norm(centred, axis=1), 1.0)
    assert (vectors @ vectors.T)[0, 1] > 0.98  # nearly identical before ...
    assert (centred @ centred.T)[0, 1] == pytest.approx(0.0, abs=1e-6)  # ... orthogonal after


def test_centring_keeps_identical_and_degenerate_vectors_finite():
    from app.ranking.ranker import centre_vectors

    same = centre_vectors(np.array([unit(1, 0), unit(1, 0)]))
    assert np.isfinite(same).all() and not same.any()  # no differences left, no NaN
    assert np.isfinite(centre_vectors(np.array([unit(1, 0)]))).all()


def test_centred_redundancy_prefers_a_different_subtopic_where_raw_mmr_cannot():
    from app.ranking.ranker import centre_vectors

    # A, B (near-copy of A) and C (different direction) all share a large common component.
    vectors = np.array([unit(10, 1, 0), unit(10, 1.1, 0), unit(10, 0, 1), unit(10, -1, -1)])
    final = np.array([0.95, 0.94, 0.90, 0.2])
    raw = [i for i, _ in mmr_select(final, vectors, 3, 0.7)]
    centred = [i for i, _ in mmr_select(final, centre_vectors(vectors), 3, 0.7)]
    assert raw[:2] == [0, 1]  # the shared component hides that B is a copy of A
    assert centred[:2] == [0, 2]  # centred, C is the more different paper


def test_mmr_places_preselected_papers_first_and_compares_later_picks_with_them():
    final = np.array([0.9, 0.8, 0.79, 0.5])
    vectors = np.array([unit(1, 0), unit(0, 1), unit(0, 1), unit(1, 1)])
    picks = mmr_select(final, vectors, 3, 0.7, preselected=[3])
    assert [i for i, _ in picks] == [3, 0, 1]  # paper 2 duplicates paper 1, so it waits
    assert picks[0][1] == 0.0
    assert picks[1][1] == pytest.approx(0.3 * math.cos(math.pi / 4))  # penalty vs the reserved one


def test_preselected_are_truncated_to_k_and_deduplicated():
    final = np.array([0.9, 0.8, 0.7])
    vectors = np.array([unit(1, 0), unit(0, 1), unit(1, 1)])
    assert [i for i, _ in mmr_select(final, vectors, 2, 0.7, preselected=[2, 2, 1, 0])] == [2, 1]


def test_switches_off_give_exactly_todays_output():
    default = Ranker(CONFIG).rank(["topic"], QUERY[None, :], pool(), now=NOW)
    explicit = Ranker(replace(CONFIG, foundation_slots=0, mmr_center=False)).rank(
        ["topic"], QUERY[None, :], pool(), now=NOW
    )
    assert default == explicit
    assert all(p.breakdown.foundation is None for p in default.papers)


def test_centred_ranking_returns_the_same_papers_with_unique_ranks():
    on = Ranker(replace(CONFIG, mmr_center=True)).rank(["t"], QUERY[None, :], pool(), now=NOW, k=5)
    assert sorted(ids(on)) == sorted(c.id for c in pool())
    assert [p.rank for p in on.papers] == [1, 2, 3, 4, 5]


# ================================================================ foundation slots
def founder_pool() -> list[Candidate]:
    """A founder that is mostly about something else, plus papers closely about the topic."""
    define = "We introduce Group Relative Policy Optimization (GRPO) for maths."
    return [
        Candidate(
            "2402.00001",
            "MathReasoner: Math reasoning at scale",
            define,
            NOW - 2.7 * YEAR,
            None,
            unit(0.3, 1, 0),
        ),
        Candidate(
            "2505.00002",
            "GRPO analysed",
            "GRPO, introduced in MathReasoner, is a policy optimization study.",
            NOW - 1.3 * YEAR,
            None,
            unit(1, 0.1, 0),
        ),
        Candidate(
            "2506.00003",
            "GRPO revisited",
            "GRPO, introduced in MathReasoner, is a group relative policy.",
            NOW - 1.0 * YEAR,
            None,
            unit(1, 0.12, 0),
        ),
        Candidate(
            "2507.00004",
            "More GRPO",
            "GRPO, introduced in MathReasoner, trains policies.",
            NOW - 0.8 * YEAR,
            None,
            unit(1, 0.14, 0),
        ),
        Candidate(
            "2508.00005", "Unrelated RL", "reward models", NOW - 0.5 * YEAR, None, unit(0, 0, 1)
        ),
    ]


VARIANTS = ["GRPO", "Group Relative Policy Optimization"]


def test_a_founder_sinks_without_slots_and_leads_the_list_with_them():
    q = unit(1, 0, 0)[None, :]
    off = Ranker(CONFIG).rank(VARIANTS, q, founder_pool(), now=NOW, k=5)
    on = Ranker(replace(CONFIG, foundation_slots=1)).rank(VARIANTS, q, founder_pool(), now=NOW, k=5)

    assert {p.paper_id: p.rank for p in off.papers}["2402.00001"] > 1
    first = on.papers[0]
    assert (first.paper_id, first.rank, first.role) == ("2402.00001", 1, PaperRole.SEMINAL)
    assert first.breakdown.foundation and first.breakdown.foundation.startswith(
        "confirmed by origin + attribution"
    )
    assert sorted(ids(on)) == sorted(ids(off))  # same papers, none lost or duplicated
    assert all(p.breakdown.foundation is None for p in on.papers[1:])


def test_foundations_also_lead_when_mmr_is_off():
    q = unit(1, 0, 0)[None, :]
    on = Ranker(replace(CONFIG, foundation_slots=1)).rank(
        VARIANTS, q, founder_pool(), now=NOW, k=5, diversify=False
    )
    assert ids(on)[0] == "2402.00001"
    scores = [p.final_score for p in on.papers[1:]]
    assert scores == sorted(scores, reverse=True)


def test_later_picks_are_compared_with_the_reserved_foundation():
    q = unit(1, 0, 0)[None, :]
    on = Ranker(replace(CONFIG, foundation_slots=1)).rank(VARIANTS, q, founder_pool(), now=NOW, k=5)
    assert on.papers[0].breakdown.mmr_penalty == 0.0
    assert any(p.breakdown.mmr_penalty > 0.0 for p in on.papers[1:])


def test_slots_are_capped_by_the_list_length():
    q = unit(1, 0, 0)[None, :]
    on = Ranker(replace(CONFIG, foundation_slots=5)).rank(VARIANTS, q, founder_pool(), now=NOW, k=1)
    assert ids(on) == ["2402.00001"]


def test_a_founder_with_only_one_kind_of_evidence_gets_no_slot():
    # Same pool, but no other paper credits the founder by name: origin claim alone is not enough.
    uncited = [
        replace(c, abstract=c.abstract.replace("introduced in MathReasoner, ", ""))
        for c in founder_pool()
    ]
    q = unit(1, 0, 0)[None, :]
    off = Ranker(CONFIG).rank(VARIANTS, q, uncited, now=NOW, k=5)
    on = Ranker(replace(CONFIG, foundation_slots=3)).rank(VARIANTS, q, uncited, now=NOW, k=5)
    assert on == off
    assert all(p.breakdown.foundation is None for p in on.papers)
