from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import yaml
from eval import run_eval
from eval.metrics import (
    largest_subtopic_share_at_k,
    mean,
    mean_pairwise_cosine,
    must_include_ranks,
    ndcg_at_k,
    off_topic_rate_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    subtopic_coverage_at_k,
)
from eval.pools import (
    EvalDataError,
    Gold,
    Pool,
    PoolPaper,
    freeze_pool,
    load_gold,
    load_pool,
    save_pool,
    write_label_sheet,
)
from sqlalchemy.orm import Session

from app.ml.embedder import Embedder
from app.ranking.config import RankingConfig
from tests.test_embedder import FakeBackend
from tests.test_rank_pipeline import GRPO_QUERIES, seed_topic

FROZEN = datetime(2026, 10, 1, tzinfo=UTC)
CONFIG = RankingConfig(
    weights={"semantic": 0.45, "lexical": 0.20, "recency": 0.15, "influence": 0.20}
)


# ===================================================================== metrics
def test_ndcg_matches_a_hand_computed_value():
    relevance = {"a": 3, "b": 2, "c": 0}
    actual = (2**2 - 1) / math.log2(2) + (2**3 - 1) / math.log2(3)  # ranked b, a
    ideal = (2**3 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3)
    assert ndcg_at_k(["b", "a", "c"], relevance, 3) == pytest.approx(actual / ideal)
    assert ndcg_at_k(["a", "b", "c"], relevance, 3) == pytest.approx(1.0)


def test_ndcg_counts_relevant_papers_that_were_never_ranked():
    assert ndcg_at_k(["x", "y"], {"a": 3}, 2) == 0.0
    assert ndcg_at_k(["a", "x"], {"a": 3, "b": 3}, 2) == pytest.approx(1 / (1 + 1 / math.log2(3)))


def test_ndcg_edge_cases():
    assert ndcg_at_k(["a"], {}, 5) == 0.0
    assert ndcg_at_k([], {"a": 3}, 5) == 0.0
    with pytest.raises(ValueError):
        ndcg_at_k(["a"], {"a": 1}, 0)


def test_recall_and_reciprocal_rank():
    assert recall_at_k(["a", "b", "c"], {"a", "c", "z"}, 2) == pytest.approx(1 / 3)
    assert recall_at_k(["a"], [], 5) is None
    assert reciprocal_rank(["x", "y", "a"], {"a", "b"}) == pytest.approx(1 / 3)
    assert reciprocal_rank(["x"], {"a"}) == 0.0


def test_mean_pairwise_cosine():
    same = np.array([[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
    orth = np.array([[1.0, 0.0], [0.0, 1.0]])
    assert mean_pairwise_cosine(same) == pytest.approx(1.0)
    assert mean_pairwise_cosine(orth) == pytest.approx(0.0)
    assert mean_pairwise_cosine(orth[:1]) == 0.0
    assert mean([1.0, None, 3.0]) == 2.0 and mean([None]) is None


# ======================================================================== rrf
def test_rrf_rewards_agreement_between_rankings():
    assert run_eval.rrf([["a", "b", "c"], ["b", "a", "d"]]) == ["a", "b", "c", "d"]
    assert run_eval.rrf([["a", "b"], ["b", "a"]]) == ["a", "b"]  # exact tie: first list wins
    assert run_eval.rrf([]) == []


def test_weight_grid_is_valid_and_contains_the_defaults():
    grid = run_eval.weight_grid()
    assert {"semantic": 0.45, "lexical": 0.20, "recency": 0.15, "influence": 0.20} in [
        {k: round(v, 10) for k, v in g.items()} for g in grid
    ]
    for weights in grid:
        assert sum(weights.values()) == pytest.approx(1.0)
        assert min(weights.values()) >= 0.0
        RankingConfig(weights=weights)  # passes the config validation too


# =================================================================== gold files
def write_gold(path: Path, relevance: dict[str, int | None]) -> Path:
    path.write_text(yaml.safe_dump({"topic": "t", "relevance": relevance}), encoding="utf-8")
    return path


def test_gold_loading_validates_grades_and_reports_unlabelled(tmp_path: Path):
    gold = load_gold(write_gold(tmp_path / "t.yaml", {"1": 3, "2": None, "3": 0}))
    assert gold.unlabelled(["1", "2", "3", "4"]) == ["2", "4"]
    assert gold.grades() == {"1": 3, "3": 0}
    with pytest.raises(EvalDataError, match="grade"):
        load_gold(write_gold(tmp_path / "bad.yaml", {"1": 7}))
    with pytest.raises(EvalDataError):
        load_gold(tmp_path / "missing.yaml")
    (tmp_path / "list.yaml").write_text("- nope\n", encoding="utf-8")
    with pytest.raises(EvalDataError):
        load_gold(tmp_path / "list.yaml")


# ============================================================ synthetic topics
def unit(*values: float) -> np.ndarray:
    v = np.array(values, dtype=np.float64)
    return v / np.linalg.norm(v)


def synthetic_topic(slug: str, seed: int) -> tuple[Pool, Gold]:
    """12 papers: 5 close to the query (graded 3,3,2,2,1) and 7 distractors (grade 0).

    arXiv order is deliberately bad: distractors first.
    """
    rng = np.random.default_rng(seed)
    query = unit(1.0, 0.0, 0.0, 0.0)
    papers, vectors, grades = [], [], {}
    for i in range(12):
        relevant = i < 5
        noise = rng.normal(0, 0.15 if relevant else 0.4, 4)
        vec = unit(*(query + noise)) if relevant else unit(*(rng.normal(0, 1, 4) + [0, 1.5, 0, 0]))
        pid = f"2401.{seed:02d}{i:03d}"
        papers.append(
            PoolPaper(
                pid,
                f"Paper {i} on {slug}",
                f"{slug} study number {i}" if relevant else f"unrelated study {i}",
                FROZEN - timedelta(days=100 * (i + 1)),
                None,
            )
        )
        vectors.append(vec)
        grades[pid] = (3, 3, 2, 2, 1)[i] if relevant else 0
    ids = [p.id for p in papers]
    pool = Pool(
        slug=slug,
        topic=slug,
        frozen_at=FROZEN,
        model="fake",
        query_variants=[slug],
        arxiv_order=[*ids[5:], *ids[:5]],
        papers=papers,
        paper_vectors=np.stack(vectors),
        query_vectors=query[None, :],
    )
    return pool, Gold(slug, [], dict(grades), [])  # type: ignore[arg-type]


@pytest.fixture
def topics() -> dict[str, tuple[Pool, Gold]]:
    return {s: synthetic_topic(s, i) for i, s in enumerate(["alpha", "beta", "gamma"], start=1)}


def test_hybrid_beats_the_bad_arxiv_order_on_synthetic_topics(topics):
    pool, gold = topics["alpha"]
    scores = run_eval.evaluate_topic(pool, gold, CONFIG)
    assert set(scores) == set(run_eval.METHODS)
    assert scores["hybrid"]["ndcg@20"] > scores["arxiv_order"]["ndcg@20"] + 0.2
    assert scores["semantic_only"]["ndcg@20"] > scores["arxiv_order"]["ndcg@20"]
    assert 0.0 <= scores["hybrid_mmr"]["diversity@40"] <= 1.0


def test_mmr_lowers_the_mean_pairwise_similarity_of_the_selected_list(topics):
    pool, gold = topics["beta"]
    scores = run_eval.evaluate_topic(pool, gold, replace(CONFIG, mmr_lambda=0.3))
    assert scores["hybrid_mmr"]["diversity@40"] <= scores["hybrid"]["diversity@40"] + 1e-9


def test_method_rankings_are_full_permutations_of_the_pool(topics):
    pool, _ = topics["alpha"]
    ids = sorted(p.id for p in pool.papers)
    for name, ranked in run_eval.method_rankings(pool, CONFIG).items():
        assert sorted(ranked) == ids, name


# ==================================================================== tuning
def test_leave_one_topic_out_tunes_without_the_held_out_topic(topics):
    result = run_eval.leave_one_topic_out(topics, CONFIG)
    assert set(result) == set(topics)
    for held_out, entry in result.items():
        rest = {s: pg for s, pg in topics.items() if s != held_out}
        assert entry["weights"] == run_eval.tune_weights(rest, CONFIG)  # never saw `held_out`
        assert 0.0 <= entry["ndcg@20"] <= 1.0
        RankingConfig(weights=entry["weights"])


def test_tuning_is_deterministic(topics):
    assert run_eval.tune_weights(topics, CONFIG) == run_eval.tune_weights(topics, CONFIG)


# =================================================================== verdict
def fake_scores(arxiv: float, bm25: float, semantic: float) -> dict:
    return {
        "arxiv_order": {"ndcg@20": arxiv},
        "bm25_only": {"ndcg@20": bm25},
        "semantic_only": {"ndcg@20": semantic},
    }


def test_verdict_passes_when_held_out_hybrid_beats_both_baselines():
    per_topic = {"a": fake_scores(0.3, 0.5, 0.6), "b": fake_scores(0.4, 0.5, 0.6)}
    held_out = {"a": {"ndcg@20": 0.8}, "b": {"ndcg@20": 0.7}}
    assert run_eval.verdict(per_topic, held_out).status == "PASS"


def test_verdict_fails_when_the_best_single_signal_is_better():
    per_topic = {"a": fake_scores(0.3, 0.5, 0.9), "b": fake_scores(0.4, 0.5, 0.9)}
    held_out = {"a": {"ndcg@20": 0.8}, "b": {"ndcg@20": 0.7}}
    result = run_eval.verdict(per_topic, held_out)
    assert result.status == "FAIL" and "semantic_only" in result.detail


def test_verdict_makes_no_claim_with_fewer_than_two_topics():
    per_topic = {"a": fake_scores(0.3, 0.5, 0.6)}
    assert run_eval.verdict(per_topic, {}).status == "NOT EVALUATED"


# ============================================================ pools on disk
def test_pool_round_trips_through_disk(tmp_path: Path, topics):
    pool, _ = topics["alpha"]
    path = save_pool(pool, tmp_path)
    loaded = load_pool(path)
    assert loaded.slug == "alpha" and loaded.frozen_at == FROZEN
    assert [p.id for p in loaded.papers] == [p.id for p in pool.papers]
    assert loaded.arxiv_order == pool.arxiv_order
    assert np.allclose(loaded.paper_vectors, pool.paper_vectors, atol=1e-6)
    assert loaded.papers[0].published_at == pool.papers[0].published_at


def test_loading_a_pool_with_missing_vectors_fails_clearly(tmp_path: Path, topics):
    path = save_pool(topics["alpha"][0], tmp_path)
    path.with_suffix(".npz").unlink()
    with pytest.raises(EvalDataError):
        load_pool(path)


def test_load_topics_skips_pools_without_complete_gold(tmp_path: Path, topics):
    pools, golds = tmp_path / "pools", tmp_path / "gold"
    golds.mkdir()
    for pool, _ in topics.values():
        save_pool(pool, pools)
    write_gold(golds / "alpha.yaml", topics["alpha"][1].relevance)  # complete
    partial = dict(topics["beta"][1].relevance)
    partial[next(iter(partial))] = None
    write_gold(golds / "beta.yaml", partial)  # one paper ungraded
    # gamma has no gold file at all

    loaded, skipped = run_eval.load_topics(pools, golds)
    assert list(loaded) == ["alpha"]
    assert "1 of 12" in skipped["beta"] and skipped["gamma"] == "no gold file"


def test_main_writes_json_and_markdown_reports(tmp_path: Path, topics, capsys):
    pools, golds = tmp_path / "pools", tmp_path / "gold"
    golds.mkdir()
    for slug, (pool, gold) in topics.items():
        save_pool(pool, pools)
        write_gold(golds / f"{slug}.yaml", gold.relevance)
    report_path = tmp_path / "out" / "r.json"

    code = run_eval.main(
        [
            "--suite",
            "retrieval",
            "--pools-dir",
            str(pools),
            "--gold-dir",
            str(golds),
            "--report",
            str(report_path),
        ]
    )

    assert code == 0
    report = json.loads(report_path.read_text())
    assert report["topics"] == ["alpha", "beta", "gamma"]
    assert report["verdict"]["status"] in {"PASS", "FAIL"}
    assert set(report["mean"]) == set(run_eval.METHODS)
    assert "Leave-one-topic-out" in report_path.with_suffix(".md").read_text()
    assert "Verdict" in capsys.readouterr().out


def test_main_exits_nonzero_when_nothing_is_graded(tmp_path: Path, capsys):
    (tmp_path / "pools").mkdir()
    code = run_eval.main(["--pools-dir", str(tmp_path / "pools"), "--gold-dir", str(tmp_path)])
    assert code == 1 and "nothing to evaluate" in capsys.readouterr().err


# ======================================================= freezing and label sheet
def test_freeze_pool_snapshots_a_stored_topic(db_session: Session, tmp_path: Path):
    seed_topic(db_session, "GRPO", 5, GRPO_QUERIES)
    embedder = Embedder("BAAI/bge-small-en-v1.5", backend=FakeBackend())

    pool = freeze_pool(db_session, "GRPO", embedder, now=FROZEN)

    assert pool.slug == "grpo" and pool.frozen_at == FROZEN
    assert pool.query_variants == ["GRPO", "Group Relative Policy Optimization"]
    assert len(pool.papers) == 5 and pool.paper_vectors.shape == (5, 8)
    assert pool.query_vectors.shape == (2, 8)
    assert pool.arxiv_order == [f"2401.{n:05d}" for n in range(1, 6)]
    assert load_pool(save_pool(pool, tmp_path)).slug == "grpo"


def test_label_sheet_lists_every_paper_ungraded_and_never_overwrites(
    db_session: Session, tmp_path: Path
):
    seed_topic(db_session, "GRPO", 4)
    path = tmp_path / "grpo.yaml"

    assert write_label_sheet(db_session, "GRPO", path) == 4
    gold = load_gold(path)
    assert sorted(gold.relevance) == [f"2401.{n:05d}" for n in range(1, 5)]
    assert set(gold.relevance.values()) == {None}
    assert len(gold.unlabelled(list(gold.relevance))) == 4  # nothing is graded for you

    path.write_text(path.read_text() + "# my notes\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="already exists"):
        write_label_sheet(db_session, "GRPO", path)
    assert "# my notes" in path.read_text()


# ===================================================== precision / coverage / must-include
def test_precision_at_k_counts_graded_relevant_in_the_top_k():
    grades = {"a": 3, "b": 2, "c": 1, "d": 0}
    assert precision_at_k(["a", "c", "b", "d"], grades, 4) == 0.5  # a and b are >= 2
    assert precision_at_k(["a", "x"], grades, 5) == 0.5  # fewer than k returned: divide by shown
    assert precision_at_k([], grades, 3) == 0.0
    assert precision_at_k(["c"], grades, 1, min_grade=1) == 1.0
    with pytest.raises(ValueError):
        precision_at_k(["a"], grades, 0)


def test_subtopic_coverage_counts_only_relevant_papers():
    grades = {"a": 3, "b": 2, "c": 2, "d": 0, "e": 1}
    tags = {"a": "algo", "b": "theory", "c": "algo", "d": "vision", "e": "agents"}
    # total = distinct tags of grade>=2 papers = {algo, theory}; d (0) and e (1) are ignored
    assert subtopic_coverage_at_k(["a", "d", "e", "c", "b"], grades, tags, 2) == (1, 2)
    assert subtopic_coverage_at_k(["a", "b"], grades, tags, 2) == (2, 2)
    assert subtopic_coverage_at_k(["d", "e"], grades, tags, 5) == (0, 2)
    assert subtopic_coverage_at_k(["a"], grades, {}, 5) == (0, 0)


def test_must_include_ranks_report_position_or_none():
    assert must_include_ranks(["x", "y", "z"], ["z", "q"]) == {"z": 3, "q": None}
    assert must_include_ranks([], []) == {}


# ============================================================ gold: new file format
def write_yaml(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_new_gold_format_loads_grades_subtopics_and_must_include(tmp_path: Path):
    path = write_yaml(
        tmp_path / "g.yaml",
        {
            "topic": "t",
            "must_include": ["1"],
            "subtopic_vocab": ["algo", "theory"],
            "papers": {
                "1": {"grade": 3, "subtopic": "algo"},
                "2": {"grade": 0, "subtopic": None},
                "3": {"grade": None, "subtopic": None},
            },
        },
    )
    gold = load_gold(path)
    assert gold.must_include == ["1"] and gold.subtopic_vocab == ["algo", "theory"]
    assert gold.grades() == {"1": 3, "2": 0}
    assert gold.subtopics["1"] == "algo" and gold.subtopics["2"] is None
    assert gold.unlabelled(["1", "2", "3"]) == ["3"]


def test_new_gold_format_rejects_unknown_subtopics_and_bad_grades(tmp_path: Path):
    bad_tag = {"subtopic_vocab": ["algo"], "papers": {"1": {"grade": 2, "subtopic": "algoo"}}}
    with pytest.raises(EvalDataError, match="subtopic_vocab"):
        load_gold(write_yaml(tmp_path / "a.yaml", bad_tag))
    with pytest.raises(EvalDataError, match="grade"):
        load_gold(write_yaml(tmp_path / "b.yaml", {"papers": {"1": {"grade": 9}}}))
    with pytest.raises(EvalDataError, match="mapping"):
        load_gold(write_yaml(tmp_path / "c.yaml", {"papers": {"1": 3}}))
    with pytest.raises(EvalDataError, match="not both"):
        load_gold(write_yaml(tmp_path / "d.yaml", {"papers": {}, "relevance": {}}))


def test_old_relevance_format_still_loads_without_subtopics(tmp_path: Path):
    gold = load_gold(write_yaml(tmp_path / "old.yaml", {"relevance": {"1": 3, "2": None}}))
    assert gold.grades() == {"1": 3} and gold.subtopics == {} and gold.subtopic_vocab == []


def test_subtopics_are_free_text_when_no_vocabulary_is_declared(tmp_path: Path):
    gold = load_gold(
        write_yaml(tmp_path / "f.yaml", {"papers": {"1": {"grade": 2, "subtopic": "x"}}})
    )
    assert gold.subtopics == {"1": "x"}


# ======================================================== four-variant fix comparison
def founder_topic() -> tuple[Pool, Gold]:
    """A founder (DeepSeekMath-like) that is mostly about something else, 5 close papers that
    credit it, and 3 distractors. Subtopics: algo x3 + theory x2 among the relevant papers."""
    define = "We introduce Group Relative Policy Optimization (GRPO) for maths reasoning."
    cite = "GRPO, introduced in MathReasoner, scores samples against their group."
    rows = [
        (
            "2402.00001",
            "MathReasoner: Math reasoning at scale",
            define,
            2.7,
            unit(0.3, 1, 0, 0),
            3,
            "algo",
        ),
        (
            "2505.00002",
            "GRPO analysed",
            f"{cite} A group relative policy study.",
            1.3,
            unit(1, 0.10, 0, 0),
            2,
            "algo",
        ),
        (
            "2506.00003",
            "GRPO revisited",
            f"{cite} A policy optimization theory.",
            1.0,
            unit(1, 0.11, 0, 0),
            2,
            "theory",
        ),
        (
            "2507.00004",
            "More GRPO",
            f"{cite} Training of policies.",
            0.8,
            unit(1, 0.12, 0, 0),
            2,
            "algo",
        ),
        (
            "2508.00005",
            "GRPO bounds",
            "GRPO group policy convergence",
            0.6,
            unit(1, 0.13, 0, 0),
            2,
            "theory",
        ),
        (
            "2509.00006",
            "GRPO tweaks",
            "GRPO group relative variants",
            0.4,
            unit(1, 0.09, 0, 0),
            2,
            "algo",
        ),
        ("2510.00007", "Unrelated A", "reward models", 0.3, unit(0, 0, 1, 0), 0, None),
        ("2511.00008", "Unrelated B", "image captioning", 0.2, unit(0, 0, 0, 1), 0, None),
        ("2512.00009", "Unrelated C", "speech synthesis", 0.1, unit(0, 0, 1, 1), 0, None),
    ]
    papers = [
        PoolPaper(i, t, a, FROZEN - age * timedelta(days=365.25), None) for i, t, a, age, *_ in rows
    ]
    pool = Pool(
        slug="founder",
        topic="grpo",
        frozen_at=FROZEN,
        model="fake",
        query_variants=["GRPO", "Group Relative Policy Optimization"],
        arxiv_order=[p.id for p in papers],
        papers=papers,
        paper_vectors=np.stack([r[4] for r in rows]),
        query_vectors=unit(1, 0, 0, 0)[None, :],
    )
    gold = Gold(
        "grpo",
        ["2402.00001"],
        {r[0]: r[5] for r in rows},
        [],
        subtopics={r[0]: r[6] for r in rows},
        subtopic_vocab=["algo", "theory"],
        foundational=["2402.00001"],
        foundational_confirmed_by={"2402.00001": "human"},
    )
    return pool, gold


@pytest.fixture
def small_cutoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """The synthetic pool has 9 papers, so judge "top 40" as top 3 to make ranks matter."""
    monkeypatch.setattr(run_eval, "COVERAGE_K", 3)


def test_variant_configs_force_both_fixes_off_for_current_whatever_the_yaml_says():
    on = replace(CONFIG, foundation_slots=3, mmr_center=True)
    configs = run_eval.fix_configs(on)
    assert list(configs) == ["current", "foundations", "centred_mmr", "both"]
    assert [(c.foundation_slots, c.mmr_center) for c in configs.values()] == [
        (0, False),
        (3, False),
        (0, True),
        (3, True),
    ]


def test_foundations_rescue_the_founder_and_current_buries_it(small_cutoff):
    pool, gold = founder_topic()
    result = run_eval.evaluate_fixes(pool, gold, CONFIG)

    assert result["current"]["foundational_ranks"]["2402.00001"] > 3
    assert result["foundations"]["foundational_ranks"]["2402.00001"] == 1
    assert result["both"]["foundational_ranks"]["2402.00001"] == 1
    assert result["foundations"]["top3"][0] == "2402.00001"
    assert result["current"]["metrics"]["foundational_recall@3"] == 0.0
    assert result["foundations"]["metrics"]["foundational_recall@3"] == 1.0
    assert result["foundations"]["metrics"]["foundational_best_rank"] == 1.0
    assert result["current"]["false_foundations"] == 0 and result["current"]["slotted"] == 0
    assert result["foundations"]["false_foundations"] == 0 and result["foundations"]["slotted"] == 1


def test_a_slot_for_an_unconfirmed_paper_is_counted_as_a_false_foundation(small_cutoff):
    pool, gold = founder_topic()
    wrong = replace(
        gold, foundational=["2505.00002"], foundational_confirmed_by={"2505.00002": "human"}
    )
    result = run_eval.evaluate_fixes(pool, wrong, CONFIG)
    assert result["foundations"]["false_foundations"] == 1


def test_without_confirmed_foundations_slots_cannot_be_called_false(small_cutoff):
    pool, gold = founder_topic()
    none = replace(gold, foundational=[], must_include=[], foundational_confirmed_by={})
    result = run_eval.evaluate_fixes(pool, none, CONFIG)
    assert result["foundations"]["false_foundations"] is None
    assert result["foundations"]["foundational_ranks"] == {}
    assert result["foundations"]["metrics"]["foundational_recall@3"] is None


def test_verdicts_pass_for_foundations_on_the_founder_topic(small_cutoff):
    pool, gold = founder_topic()
    fixes = {"founder": run_eval.evaluate_fixes(pool, gold, CONFIG)}
    verdicts = run_eval.fix_verdicts(fixes)

    assert verdicts["current"]["status"] == "BASELINE"
    assert verdicts["foundations"]["status"] == "PASS", verdicts["foundations"]
    assert verdicts["foundations"]["foundational_in_top40"] == "1/1"
    assert set(verdicts["foundations"]["rules"].values()) == {True}
    assert verdicts["foundations"]["gains"] == {"foundation": True}


# --- the rules, on hand-made numbers
def fake_fix(
    ndcg: float = 0.6,
    covered: float = 3,
    hits: int | None = 0,
    *,
    precision: float = 0.5,
    share: float | None = 0.6,
    best: int | None = None,
    false: int | None = 0,
    circular: bool = False,
    subtopics: bool = True,
    wanted: int = 1,
) -> dict:
    k = run_eval.COVERAGE_K
    ranks = {} if hits is None else {f"p{i}": (1 if i < hits else 99) for i in range(wanted)}
    if best is not None and ranks:
        ranks["p0"] = best
    return {
        "metrics": {
            "ndcg@20": ndcg,
            "precision@40": precision,
            f"subtopics_covered@{k}": covered if subtopics else None,
            f"largest_subtopic_share@{k}": share if subtopics else None,
        },
        "must_include_ranks": ranks,
        "foundational_ranks": ranks,
        "false_foundations": false,
        "foundation_circular": circular,
    }


def verdicts_for(current: dict | None = None, **variants: dict) -> dict:
    return run_eval.fix_verdicts({"t": {"current": current or fake_fix(), **variants}})


def test_a_variant_that_loses_too_much_ndcg_fails():
    v = verdicts_for(foundations=fake_fix(0.57, hits=1))  # -0.03
    assert v["foundations"]["status"] == "FAIL" and "ndcg_drop_ok" in v["foundations"]["detail"]
    assert verdicts_for(foundations=fake_fix(0.58, hits=1))["foundations"]["status"] == "PASS"


def test_losing_more_than_one_paper_of_precision_fails():
    assert (
        verdicts_for(foundations=fake_fix(hits=1, precision=0.475))["foundations"]["status"]
        == "PASS"
    )
    v = verdicts_for(foundations=fake_fix(hits=1, precision=0.46))
    assert (
        v["foundations"]["status"] == "FAIL" and "precision_drop_ok" in v["foundations"]["detail"]
    )


def test_any_false_foundation_fails_the_variant():
    v = verdicts_for(foundations=fake_fix(hits=1, false=1))
    assert (
        v["foundations"]["status"] == "FAIL"
        and "no_false_foundations" in v["foundations"]["detail"]
    )


def test_a_variant_that_covers_fewer_subtopics_fails():
    v = verdicts_for(foundations=fake_fix(covered=2, hits=1))
    assert (
        v["foundations"]["status"] == "FAIL" and "coverage_not_lower" in v["foundations"]["detail"]
    )


def test_finding_fewer_foundational_papers_than_current_fails():
    v = verdicts_for(current=fake_fix(hits=1), centred_mmr=fake_fix(hits=0, covered=4))
    assert (
        v["centred_mmr"]["status"] == "FAIL"
        and "foundation_not_worse" in v["centred_mmr"]["detail"]
    )


def test_foundations_without_any_gain_fail_even_if_nothing_got_worse():
    v = verdicts_for(current=fake_fix(hits=1), foundations=fake_fix(hits=1))
    assert v["foundations"]["status"] == "FAIL" and "gain" in v["foundations"]["detail"]


def test_a_better_rank_for_a_foundation_already_in_the_top_40_is_a_gain():
    current, better = fake_fix(hits=1, best=30), fake_fix(hits=1, best=3)
    assert verdicts_for(current=current, foundations=better)["foundations"]["status"] == "PASS"
    worse = fake_fix(hits=1, best=35)
    assert verdicts_for(current=current, foundations=worse)["foundations"]["status"] == "FAIL"


def test_foundations_are_not_evaluable_without_confirmed_papers_or_with_circular_proof():
    none = verdicts_for(current=fake_fix(hits=None), foundations=fake_fix(hits=None, false=None))
    assert none["foundations"]["status"] == "NOT EVALUABLE"
    circular = verdicts_for(
        current=fake_fix(hits=0, circular=True), foundations=fake_fix(hits=1, circular=True)
    )
    assert circular["foundations"]["status"] == "NOT EVALUABLE"
    assert "circular" in circular["foundations"]["detail"]


def test_centred_mmr_needs_one_more_subtopic_or_a_five_point_drop_in_the_biggest_share():
    assert verdicts_for(centred_mmr=fake_fix(covered=4))["centred_mmr"]["status"] == "PASS"
    assert verdicts_for(centred_mmr=fake_fix(share=0.55))["centred_mmr"]["status"] == "PASS"
    flat = verdicts_for(centred_mmr=fake_fix(share=0.57))["centred_mmr"]
    assert flat["status"] == "FAIL" and "gain" in flat["detail"]


def test_centred_mmr_is_not_evaluable_without_tagged_subtopics():
    v = verdicts_for(current=fake_fix(subtopics=False), centred_mmr=fake_fix(subtopics=False))
    assert v["centred_mmr"]["status"] == "NOT EVALUABLE"


def test_both_passes_on_either_measured_gain_and_fails_if_either_part_regresses():
    only_diversity = verdicts_for(
        current=fake_fix(hits=None),
        both=fake_fix(hits=None, covered=4, false=None),
    )
    assert only_diversity["both"]["status"] == "PASS"
    assert only_diversity["both"]["gains"] == {"foundation": None, "diversity": True}
    regress = verdicts_for(current=fake_fix(hits=1), both=fake_fix(hits=0, covered=4))
    assert regress["both"]["status"] == "FAIL"


def test_a_verdict_must_hold_at_both_ends_of_the_uncertainty_range():
    assert run_eval.combine_status("PASS", "PASS") == "PASS"
    assert run_eval.combine_status("PASS", "FAIL") == "FAIL"
    assert run_eval.combine_status("NOT EVALUABLE", "FAIL") == "FAIL"
    assert run_eval.combine_status("BASELINE", "BASELINE") == "BASELINE"


# --- the report
def test_report_contains_the_fix_comparison_and_a_single_topic_caution(small_cutoff):
    pool, gold = founder_topic()
    report = run_eval.build_report({"founder": (pool, gold)}, CONFIG, {})
    fix = report["fix_comparison"]

    assert fix["variants"] == ["current", "foundations", "centred_mmr", "both"]
    assert set(fix["per_topic"]["founder"]) == set(fix["variants"])
    assert "sanity check" in fix["caution"]
    assert fix["verdicts"]["foundations"]["status"] == "PASS"
    text = run_eval.render_markdown(report)
    assert "Ranking fixes" in text and "Foundational-paper ranks" in text
    assert "2402.00001: 1" in text  # the founder's rank under foundations
    json.dumps(report)  # the whole report must stay JSON-serialisable


def test_two_graded_topics_drop_the_single_topic_caution(topics):
    report = run_eval.build_report(topics, CONFIG, {})
    assert report["fix_comparison"]["caution"] == ""
    assert set(report["fix_comparison"]["mean"]) == {
        "current",
        "foundations",
        "centred_mmr",
        "both",
    }


def test_default_methods_are_unchanged_by_the_new_switches(topics):
    pool, gold = topics["alpha"]
    plain = run_eval.method_rankings(pool, CONFIG)
    forced = run_eval.method_rankings(pool, replace(CONFIG, foundation_slots=0, mmr_center=False))
    assert plain == forced


def test_new_metrics_are_reported_per_method_and_none_when_not_defined(topics):
    pool, gold = topics["alpha"]  # synthetic gold has no subtopics and no foundations
    scores = run_eval.evaluate_topic(pool, gold, CONFIG)["hybrid"]
    assert scores["precision@40"] is not None and scores["off_topic_rate@40"] is not None
    assert scores["subtopic_coverage@40"] is None and scores["largest_subtopic_share@40"] is None
    assert scores["foundational_recall@40"] is None and scores["foundational_best_rank"] is None


def test_the_random_baseline_is_a_reproducible_floor_below_a_real_ranking(topics):
    pool, gold = topics["alpha"]
    floor = run_eval.random_baseline(pool, gold, seeds=30, seed=1)
    assert floor == run_eval.random_baseline(pool, gold, seeds=30, seed=1)
    real = run_eval.evaluate_topic(pool, gold, CONFIG)["hybrid"]
    assert floor["ndcg@20"] < real["ndcg@20"]
    assert 0.0 <= floor["precision@40"] <= 1.0


# --- uncertainty ranges and baseline gates
def with_uncertainty(gold: Gold) -> Gold:
    """Two relevant papers become uncertain between core (3) and mention (0)."""
    relevance = dict(gold.relevance)
    plausible = {}
    for pid in ("2505.00002", "2506.00003"):
        relevance[pid] = None
        plausible[pid] = ["core", "mention"]
    return replace(gold, relevance=relevance, plausible=plausible)


def good_labelling(**overrides) -> dict:
    audit = {"sample": 20, "yes": 19, "no": 1, "cant_tell": 0, "pending": 0}
    return {"quote_verified_rate": 1.0, "kappa": 0.8, "audit": audit, **overrides}


def test_uncertain_papers_turn_the_metrics_into_a_range(small_cutoff):
    pool, gold = founder_topic()
    report = run_eval.build_report({"founder": (pool, with_uncertainty(gold))}, CONFIG, {})
    low = report["fix_comparison"]["mean"]["current"]["ndcg@20"]
    high = report["fix_comparison"]["mean_high"]["current"]["ndcg@20"]
    assert low != high
    assert report["fix_comparison"]["ranges"]["current"]["ndcg@20"] == sorted([low, high])
    assert report["uncertainty"]["founder"]["uncertain"] == 2
    assert "to" in run_eval.render_markdown(report)  # a range is printed as "x to y"


def test_gold_without_uncertainty_has_equal_low_and_high_views(small_cutoff):
    pool, gold = founder_topic()
    report = run_eval.build_report({"founder": (pool, gold)}, CONFIG, {})
    assert report["fix_comparison"]["mean"] == report["fix_comparison"]["mean_high"]


def gates(gold: Gold, **overrides):
    defaults = {"ndcg_low": 0.6, "ndcg_high": 0.62, "stable": True}
    return run_eval.label_gates(gold, [f"p{i}" for i in range(100)], **{**defaults, **overrides})


def test_gold_without_labelling_data_has_no_gates():
    assert gates(Gold("t", [], {}, [])) is None


def test_all_gates_pass_for_good_labelling():
    gate = gates(Gold("t", [], {}, [], labelling=good_labelling()))
    assert gate["ready"] and all(g["passed"] for g in gate["hard"].values())
    assert gate["warnings"] == []


@pytest.mark.parametrize(
    ("labelling", "kwargs", "failing"),
    [
        (good_labelling(quote_verified_rate=0.98), {}, "evidence"),
        (
            good_labelling(audit={"sample": 20, "yes": 17, "no": 2, "cant_tell": 1, "pending": 0}),
            {},
            "independent_check",
        ),
        (
            good_labelling(audit={"sample": 20, "yes": 10, "no": 0, "cant_tell": 0, "pending": 10}),
            {},
            "independent_check",
        ),
        (good_labelling(audit={"sample": 0}), {}, "independent_check"),
        (good_labelling(), {"ndcg_high": 0.7}, "range"),
        (good_labelling(), {"stable": False}, "stability"),
    ],
)
def test_each_gate_blocks_when_it_fails(labelling, kwargs, failing):
    gate = gates(Gold("t", [], {}, [], labelling=labelling), **kwargs)
    assert not gate["ready"] and not gate["hard"][failing]["passed"]


def test_too_many_uncertain_papers_block_the_baseline_only_when_the_range_is_wide():
    plausible = {f"p{i}": ["core", "mention"] for i in range(16)}  # 16% of 100
    gold = Gold("t", [], {}, [], labelling=good_labelling(), plausible=plausible)
    wide = gates(gold, ndcg_high=0.7)
    assert not wide["hard"]["uncertainty"]["passed"] and not wide["ready"]
    narrow = gates(gold)  # default range 0.02
    assert narrow["hard"]["uncertainty"]["passed"] and narrow["ready"]
    assert any("16% of the pool is uncertain" in w for w in narrow["warnings"])
    fifteen = Gold(
        "t", [], {}, [], labelling=good_labelling(), plausible=dict(list(plausible.items())[:15])
    )
    assert gates(fifteen, ndcg_high=0.7)["hard"]["uncertainty"]["passed"]


# --- the independent check can be a person or the rule-based checker
def checker_labelling(agreement: float = 0.91, compared: int = 120, **overrides) -> dict:
    no_human = {"sample": 20, "yes": 0, "no": 0, "cant_tell": 0, "pending": 20}
    info = {"name": "rule-based checker v1", "compared": compared, "agreement": agreement}
    return good_labelling(audit=no_human, checker=info, **overrides)


def test_the_checker_can_provide_the_independent_check_without_any_human():
    gate = gates(Gold("t", [], {}, [], labelling=checker_labelling()))
    assert gate["hard"]["independent_check"]["passed"] and gate["ready"]
    assert gate["verified_by"] == ["rule-based checker"]
    assert gate["trust"] == "machine-verified (rule-based checker)"
    assert any("no person has checked" in w for w in gate["warnings"])


@pytest.mark.parametrize(("agreement", "compared"), [(0.84, 120), (0.99, 19)])
def test_a_checker_below_the_bar_or_with_too_few_papers_is_not_enough(agreement, compared):
    gate = gates(Gold("t", [], {}, [], labelling=checker_labelling(agreement, compared)))
    assert not gate["hard"]["independent_check"]["passed"] and gate["trust"] == "unverified"


def test_a_completed_human_audit_makes_the_baseline_human_verified():
    labelling = good_labelling(checker={"compared": 120, "agreement": 0.91})
    gate = gates(Gold("t", [], {}, [], labelling=labelling))
    assert gate["verified_by"] == ["human audit", "rule-based checker"]
    assert gate["trust"] == "human-verified" and gate["warnings"] == []


def test_a_failed_human_audit_blocks_even_when_the_checker_is_satisfied():
    failed = {"sample": 20, "yes": 15, "no": 3, "cant_tell": 2, "pending": 0}
    labelling = good_labelling(audit=failed, checker={"compared": 120, "agreement": 0.95})
    gate = gates(Gold("t", [], {}, [], labelling=labelling))
    assert not gate["hard"]["independent_check"]["passed"] and not gate["ready"]


def test_an_unfinished_human_audit_does_not_hide_a_good_checker():
    half = {"sample": 20, "yes": 8, "no": 0, "cant_tell": 0, "pending": 12}
    gate = gates(
        Gold(
            "t",
            [],
            {},
            [],
            labelling=good_labelling(audit=half, checker={"compared": 50, "agreement": 0.9}),
        )
    )
    assert gate["hard"]["independent_check"]["passed"] and gate["trust"].startswith(
        "machine-verified"
    )


def test_the_report_names_how_the_baseline_was_verified(small_cutoff):
    pool, gold = founder_topic()
    checked = replace(gold, labelling=checker_labelling())
    text = run_eval.render_markdown(run_eval.build_report({"founder": (pool, checked)}, CONFIG, {}))
    assert "machine-verified (rule-based checker)" in text


def test_low_agreement_and_unsure_audit_answers_warn_without_blocking():
    audit = {"sample": 20, "yes": 17, "no": 0, "cant_tell": 3, "pending": 0}
    gate = gates(Gold("t", [], {}, [], labelling=good_labelling(kappa=0.4, audit=audit)))
    assert gate["ready"]
    assert any("kappa 0.40" in w for w in gate["warnings"])
    assert any("3 audit answers" in w for w in gate["warnings"])
    undefined = gates(Gold("t", [], {}, [], labelling=good_labelling(kappa=None)))
    assert any("undefined" in w for w in undefined["warnings"])


def test_failed_gates_stop_every_variant_from_being_judged(small_cutoff):
    pool, gold = founder_topic()
    bad = replace(gold, labelling=good_labelling(quote_verified_rate=0.9))
    report = run_eval.build_report({"founder": (pool, bad)}, CONFIG, {})
    assert report["baseline_ready"] is False
    verdicts = report["fix_comparison"]["verdicts"]
    assert verdicts["current"]["status"] == "BASELINE"
    for name in ("foundations", "centred_mmr", "both"):
        assert verdicts[name]["status"] == "NOT JUDGED"
        assert "baseline gates failed" in verdicts[name]["detail"]
    assert "NOT READY" in run_eval.render_markdown(report)


def test_passing_gates_let_variants_be_judged(small_cutoff):
    pool, gold = founder_topic()
    good = replace(gold, labelling=good_labelling())
    report = run_eval.build_report({"founder": (pool, good)}, CONFIG, {})
    assert report["baseline_ready"] is True
    assert report["fix_comparison"]["verdicts"]["foundations"]["status"] == "PASS"
    assert "READY" in run_eval.render_markdown(report)


# ================================================== provenance and sensitivity check
def audited(gold: Gold, ids: set[str] | None = None, source: str = "ai-audited") -> Gold:
    """Mark labels as machine-made (default: all except the foundational papers)."""
    chosen = ids if ids is not None else set(gold.grades()) - set(gold.foundational)
    return replace(gold, sources=dict.fromkeys(chosen, source))


def test_provenance_counts_human_and_machine_labels():
    _, gold = founder_topic()
    mixed = audited(gold, {"2505.00002", "2506.00003"})
    assert mixed.provenance() == {"human": 7, "ai-audited": 2, "evidence-verified": 0}
    assert mixed.source("2402.00001") == "human" and mixed.source("2505.00002") == "ai-audited"


@pytest.mark.parametrize("source", ["ai-audited", "evidence-verified"])
def test_perturbation_only_moves_machine_labels_by_one_grade(source):
    import random

    _, gold = founder_topic()
    mixed = audited(gold, {"2505.00002", "2506.00003"}, source)

    none, moved_none = run_eval.perturb_gold(mixed, random.Random(0), 0.0)
    assert none.relevance == mixed.relevance and moved_none == set()

    everything, moved = run_eval.perturb_gold(mixed, random.Random(0), 1.0)
    assert moved == {"2505.00002", "2506.00003"}
    for pid, grade in mixed.relevance.items():
        if pid in moved:
            assert abs(everything.relevance[pid] - grade) == 1
        else:
            assert everything.relevance[pid] == grade  # human and untouched labels stay put
    assert run_eval.perturb_gold(mixed, random.Random(5), 0.5) == run_eval.perturb_gold(
        mixed, random.Random(5), 0.5
    )


def test_perturbation_never_touches_uncertain_papers_or_leaves_the_grade_range():
    import random

    _, gold = founder_topic()
    extremes = audited(with_uncertainty(gold), set(gold.grades()) - {"2505.00002", "2506.00003"})
    for seed in range(20):
        shifted, moved = run_eval.perturb_gold(extremes, random.Random(seed), 1.0)
        assert all(0 <= g <= 3 for g in shifted.grades().values())
        assert shifted.plausible == extremes.plausible and not moved & set(extremes.plausible)


def sens_inputs(gold_override=None):
    pool, gold = founder_topic()
    gold = gold_override or gold
    return {"founder": (pool, gold)}, {"founder": run_eval.fix_runs(pool, CONFIG)}


def test_sensitivity_is_skipped_when_every_label_is_human():
    topics, runs = sens_inputs()
    assert run_eval.sensitivity(topics, runs, runs_count=5) is None


def test_with_no_label_errors_every_verdict_holds(small_cutoff):
    _, gold = founder_topic()
    topics, runs = sens_inputs(audited(gold, source="evidence-verified"))
    result = run_eval.sensitivity(topics, runs, runs_count=20, rate=0.0, seed=1)
    assert result["stability"] == dict.fromkeys(result["baseline"], 1.0) and result["stable"]


def test_sensitivity_reports_instability_and_the_papers_that_swing_it(
    small_cutoff, monkeypatch: pytest.MonkeyPatch
):
    _, gold = founder_topic()
    topics, runs = sens_inputs(audited(gold))
    original = {"snapshot": None}

    def fragile(per_topic):
        grades = tuple(sorted(per_topic["founder"]["current"]["metrics"].items(), key=str))
        original["snapshot"] = original["snapshot"] or grades
        status = "PASS" if grades == original["snapshot"] else "FAIL"
        return {"current": {"status": "BASELINE"}, "foundations": {"status": status}}

    monkeypatch.setattr(run_eval, "fix_verdicts", fragile)
    result = run_eval.sensitivity(topics, runs, runs_count=40, rate=1.0, seed=2)

    assert result["stable"] is False
    assert result["stability"]["foundations"] < run_eval.STABLE_AT
    assert result["swing_papers"] and all(
        w["paper"].startswith("founder:") for w in result["swing_papers"]
    )
    assert max(w["flip_rate"] for w in result["swing_papers"]) <= 1.0


def test_report_and_markdown_show_provenance_and_a_provisional_warning(small_cutoff):
    pool, gold = founder_topic()
    report = run_eval.build_report(
        {"founder": (pool, audited(gold))}, CONFIG, {}, sensitivity_runs=10, seed=3
    )
    assert report["label_provenance"]["founder"]["ai-audited"] == 8
    assert report["sensitivity"]["runs"] == 10
    text = run_eval.render_markdown(report)
    assert "Label quality" in text and "1 human-reviewed, 8 machine-labelled" in text
    assert "provisional" in text and "Sensitivity to label mistakes" in text
    json.dumps(report)


def test_all_human_labels_produce_no_sensitivity_section_or_warning(small_cutoff):
    pool, gold = founder_topic()
    report = run_eval.build_report({"founder": (pool, gold)}, CONFIG, {})
    assert report["sensitivity"] is None
    text = run_eval.render_markdown(report)
    assert "provisional" not in text and "Sensitivity to label mistakes" not in text


# ============================================== off-topic rate and subtopic concentration
def test_off_topic_rate_is_the_share_of_grade_zero_papers_in_the_top_k():
    grades = {"a": 3, "b": 0, "c": 2, "d": 0}
    assert off_topic_rate_at_k(["a", "b", "c", "d"], grades, 4) == 0.5
    assert off_topic_rate_at_k(["a", "x"], grades, 5) == 0.5  # unlabelled counts as off-topic
    assert off_topic_rate_at_k([], grades, 3) == 0.0
    with pytest.raises(ValueError):
        off_topic_rate_at_k(["a"], grades, 0)


def test_largest_subtopic_share_counts_only_relevant_tagged_papers():
    grades = {"a": 3, "b": 2, "c": 2, "d": 3, "e": 1, "f": 0}
    tags = {"a": "x", "b": "x", "c": "y", "d": "x", "e": "z", "f": "z"}
    assert largest_subtopic_share_at_k(["a", "b", "c", "d", "e", "f"], grades, tags, 6) == 0.75
    assert largest_subtopic_share_at_k(["c", "e", "f"], grades, tags, 3) == 1.0
    assert largest_subtopic_share_at_k(["e", "f"], grades, tags, 2) is None  # nothing relevant
    assert largest_subtopic_share_at_k(["a"], grades, {}, 5) is None


# ============================================= foundations the search never retrieved
def test_a_foundation_missing_from_the_pool_is_reported_not_counted_against_the_ranker(
    small_cutoff,
):
    pool, gold = founder_topic()
    both = replace(
        gold,
        foundational=["2402.00001", "2005.11401"],  # the second was never retrieved
        foundational_confirmed_by={"2402.00001": "human", "2005.11401": "human"},
        must_include=["2402.00001", "2005.11401"],
    )
    result = run_eval.evaluate_fixes(pool, both, CONFIG)

    assert result["current"]["foundational_missing"] == ["2005.11401"]
    assert set(result["current"]["foundational_ranks"]) == {"2402.00001"}  # only rankable ones
    assert result["foundations"]["metrics"]["foundational_recall@3"] == 1.0  # not 0.5
    assert result["foundations"]["false_foundations"] == 0
    text = run_eval.render_markdown(run_eval.build_report({"founder": (pool, both)}, CONFIG, {}))
    assert "NOT IN POOL (search missed): 2005.11401" in text


def test_if_every_confirmed_foundation_is_missing_the_foundation_metrics_are_not_evaluable(
    small_cutoff,
):
    pool, gold = founder_topic()
    absent = replace(
        gold,
        foundational=["2005.11401"],
        foundational_confirmed_by={"2005.11401": "human"},
        must_include=["2005.11401"],
    )
    result = run_eval.evaluate_fixes(pool, absent, CONFIG)
    assert result["current"]["foundational_ranks"] == {}
    assert result["current"]["metrics"]["foundational_recall@3"] is None
    verdicts = run_eval.fix_verdicts({"founder": result})
    assert verdicts["foundations"]["status"] == "NOT EVALUABLE"
