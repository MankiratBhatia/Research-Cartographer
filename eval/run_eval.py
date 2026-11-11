"""Retrieval evaluation: `python -m eval.run_eval --suite retrieval` (plan §17.3).

Runs offline against frozen pools (`eval/pools/`) and fully graded gold files
(`eval/gold/`). For each topic it ranks the pool with six methods and scores them:

    arxiv_order    the order arXiv returned (the free baseline)
    bm25_only      lexical signal alone
    semantic_only  embedding similarity alone
    rrf            Reciprocal Rank Fusion of the two single-signal rankings
    hybrid         weighted fusion, no MMR (config weights)
    hybrid_mmr     weighted fusion + MMR

It then tunes the fusion weights with **leave-one-topic-out**: weights for topic T are
chosen on the other topics only, so the reported number is never fit to its own answer
key. The done criterion is relative (see `verdict`), not an absolute nDCG.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import sys
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ranking.config import RankingConfig, load_ranking_config  # noqa: E402
from app.ranking.models import RankResult  # noqa: E402
from app.ranking.ranker import Ranker  # noqa: E402
from eval.metrics import (  # noqa: E402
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
from eval.pools import (  # noqa: E402
    GOLD_DIR,
    POOLS_DIR,
    REPORTS_DIR,
    SOURCE_AI_AUDITED,
    SOURCE_EVIDENCE_VERIFIED,
    EvalDataError,
    Gold,
    Pool,
    load_gold,
    load_pool,
)

METHODS = ("arxiv_order", "bm25_only", "semantic_only", "rrf", "hybrid", "hybrid_mmr")
SINGLE_SIGNAL = ("bm25_only", "semantic_only")
NDCG_K, RECALL_K, DIVERSITY_K = 20, 40, 40
RELEVANT_GRADE = 2  # MRR and recall treat grade >= 2 as relevant when must_include is empty
RRF_K = 60  # Cormack et al. 2009
PRECISION_K = COVERAGE_K = 40
FIX_VARIANTS = ("current", "foundations", "centred_mmr", "both")
FOUNDATION_SLOTS_TESTED = 3  # ranks 1-3, as approved
MAX_NDCG_DROP = 0.02
MAX_PRECISION_DROP = 1 / 40  # one paper in the top 40
MIN_SHARE_DROP = 0.05  # centred MMR must lower the biggest subtopic's share by this much
RANDOM_SEEDS = 20
# Baseline gates (a topic's labels must pass these before any variant is judged on it).
MAX_UNCERTAIN_SHARE = 0.15
MAX_AUDIT_NO = 1
MAX_RANGE_WIDTH = 0.05
MIN_KAPPA = 0.6  # below this the agreement is flagged, not hidden
# A rule-based checker reads every paper, so its bar is agreement over the whole pool.
MIN_CHECKER_AGREEMENT = 0.85
MIN_CHECKER_PAPERS = 20


# ------------------------------------------------------------------------- rankings
def rrf(rankings: Sequence[Sequence[str]], k: int = RRF_K) -> list[str]:
    """Reciprocal Rank Fusion: score = sum over rankings of 1 / (k + rank). Ties by first list."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, pid in enumerate(ranking, start=1):
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (k + position)
    first = {pid: i for i, pid in enumerate(rankings[0])} if rankings else {}
    return sorted(scores, key=lambda pid: (-scores[pid], first.get(pid, len(first)), pid))


def _full_result(pool: Pool, config: RankingConfig, *, diversify: bool) -> RankResult:
    candidates = pool.candidates()
    return Ranker(config).rank(
        pool.query_variants,
        pool.query_vectors,
        candidates,
        now=pool.frozen_at,
        k=len(candidates),
        diversify=diversify,
    )


def _full_order(pool: Pool, config: RankingConfig, *, diversify: bool) -> list[str]:
    return [p.paper_id for p in _full_result(pool, config, diversify=diversify).papers]


def method_rankings(pool: Pool, config: RankingConfig) -> dict[str, list[str]]:
    """A full ordering of the pool under every method."""
    pool_ids = {p.id for p in pool.papers}

    def only(name: str) -> RankingConfig:
        return config.with_weights({s: float(s == name) for s in config.weights})

    bm25 = _full_order(pool, only("lexical"), diversify=False)
    semantic = _full_order(pool, only("semantic"), diversify=False)
    return {
        "arxiv_order": [pid for pid in pool.arxiv_order if pid in pool_ids],
        "bm25_only": bm25,
        "semantic_only": semantic,
        "rrf": rrf([semantic, bm25]),
        "hybrid": _full_order(pool, config, diversify=False),
        "hybrid_mmr": _full_order(pool, config, diversify=True),
    }


# --------------------------------------------------------------------------- scoring
def foundation_ids(gold: Gold, pool_ids: Collection[str] | None = None) -> list[str]:
    """Papers that must be found as foundations: confirmed ones, else (old gold) must-include.

    A foundation the search never retrieved cannot be ranked, so with `pool_ids` those are left
    out: they are a search-recall problem, reported separately, not a ranking failure.
    """
    ids = gold.foundational or gold.must_include
    return ids if pool_ids is None else [i for i in ids if i in pool_ids]


def score_ranking(pool: Pool, gold: Gold, ranked: Sequence[str]) -> dict[str, float | None]:
    grades = gold.grades()
    in_pool = {p.id for p in pool.papers}
    must_in_pool = [pid for pid in gold.must_include if pid in in_pool]
    relevant = must_in_pool or [pid for pid, g in grades.items() if g >= RELEVANT_GRADE]
    index = {p.id: i for i, p in enumerate(pool.papers)}
    top = [index[pid] for pid in ranked[:DIVERSITY_K] if pid in index]
    covered, total = subtopic_coverage_at_k(ranked, grades, gold.subtopics, COVERAGE_K)
    must = must_include_ranks(ranked, foundation_ids(gold, in_pool))
    share = largest_subtopic_share_at_k(ranked, grades, gold.subtopics, COVERAGE_K)
    ranks = [r for r in must.values() if r is not None]
    return {
        f"ndcg@{NDCG_K}": ndcg_at_k(ranked, grades, NDCG_K),
        f"precision@{PRECISION_K}": precision_at_k(ranked, grades, PRECISION_K),
        f"off_topic_rate@{PRECISION_K}": off_topic_rate_at_k(ranked, grades, PRECISION_K),
        f"recall@{RECALL_K}": recall_at_k(ranked, relevant, RECALL_K),
        "mrr": reciprocal_rank(ranked, [pid for pid, g in grades.items() if g >= RELEVANT_GRADE]),
        f"diversity@{DIVERSITY_K}": mean_pairwise_cosine(pool.paper_vectors[top]),
        f"subtopic_coverage@{COVERAGE_K}": covered / total if total else None,
        f"subtopics_covered@{COVERAGE_K}": float(covered) if total else None,
        f"largest_subtopic_share@{COVERAGE_K}": share,
        f"foundational_recall@{COVERAGE_K}": (
            sum(r is not None and r <= COVERAGE_K for r in must.values()) / len(must)
            if must
            else None
        ),
        "foundational_best_rank": float(min(ranks)) if ranks else None,
        "foundational_mean_rank": float(np.mean(ranks)) if ranks else None,
    }


def random_baseline(
    pool: Pool, gold: Gold, *, seeds: int = RANDOM_SEEDS, seed: int = 0
) -> dict[str, float | None]:
    """Average metrics over random orderings: the floor any real ranking must clear."""
    rng = random.Random(seed)
    ids = [p.id for p in pool.papers]
    values: dict[str, list[float]] = {}
    for _ in range(seeds):
        order = list(ids)
        rng.shuffle(order)
        for metric, value in score_ranking(pool, gold, order).items():
            if value is not None:
                values.setdefault(metric, []).append(value)
    keys = score_ranking(pool, gold, ids)
    return {m: (float(np.mean(values[m])) if m in values else None) for m in keys}


def evaluate_topic(
    pool: Pool, gold: Gold, config: RankingConfig
) -> dict[str, dict[str, float | None]]:
    return {
        name: score_ranking(pool, gold, ranked)
        for name, ranked in method_rankings(pool, config).items()
    }


# ------------------------------------------------------------------- fix comparison
@dataclass(frozen=True)
class FixRun:
    ranked: list[str]  # the full ordering of the pool
    slotted: list[str]  # papers the ranker put in a foundation slot


def fix_configs(config: RankingConfig) -> dict[str, RankingConfig]:
    """The four variants under test, built from `config` with both fixes forced off first.

    So the comparison is the same whatever the YAML currently enables.
    """
    base = replace(config, foundation_slots=0, mmr_center=False)
    slots = FOUNDATION_SLOTS_TESTED
    return {
        "current": base,
        "foundations": replace(base, foundation_slots=slots),
        "centred_mmr": replace(base, mmr_center=True),
        "both": replace(base, foundation_slots=slots, mmr_center=True),
    }


def fix_runs(pool: Pool, config: RankingConfig) -> dict[str, FixRun]:
    out = {}
    for name, cfg in fix_configs(config).items():
        result = _full_result(pool, cfg, diversify=True)
        out[name] = FixRun(
            [p.paper_id for p in result.papers],
            [p.paper_id for p in result.papers if p.breakdown.foundation],
        )
    return out


def fix_rankings(pool: Pool, config: RankingConfig) -> dict[str, list[str]]:
    """A full ordering of the pool under each variant (the orderings do not depend on labels)."""
    return {name: run.ranked for name, run in fix_runs(pool, config).items()}


def score_fix(
    pool: Pool, gold: Gold, ranked: Sequence[str], slotted: Sequence[str] = ()
) -> dict[str, Any]:
    in_pool = {p.id for p in pool.papers}
    ids = foundation_ids(gold, in_pool)
    missing = [i for i in foundation_ids(gold) if i not in in_pool]
    ranks = must_include_ranks(ranked, ids)
    confirmers = gold.foundational_confirmed_by
    return {
        "metrics": score_ranking(pool, gold, ranked),
        "must_include_ranks": ranks,
        "foundational_ranks": ranks,
        "foundational_missing": missing,  # confirmed foundations the search never retrieved
        # Slots given to papers the gold does not confirm. Only countable if gold names some.
        "false_foundations": len(set(slotted) - set(ids)) if ids else None,
        "slotted": len(slotted),
        # Judging foundations with the same abstract signals the ranker uses proves nothing.
        "foundation_circular": bool(gold.foundational)
        and not all(confirmers.get(i) == "human" for i in gold.foundational),
        "top3": list(ranked[:3]),
    }


def evaluate_fixes(pool: Pool, gold: Gold, config: RankingConfig) -> dict[str, dict[str, Any]]:
    """Metrics and foundational ranks (in the full ordering) for each variant on one topic."""
    return {
        name: score_fix(pool, gold, run.ranked, run.slotted)
        for name, run in fix_runs(pool, config).items()
    }


def combine_status(low: str, high: str) -> str:
    """A verdict must hold at both ends of the uncertainty range."""
    if low == high:
        return low
    return "FAIL" if "FAIL" in (low, high) else low


def fix_verdicts(
    per_topic: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Judge each variant against `current` with the approved rules (see the plan, section 4).

    Rules every variant must meet (a miss is a FAIL):
      * mean nDCG@20 drops by at most 0.02 and mean precision@40 by at most one paper in 40;
      * it never gives a foundation slot to a paper the gold does not confirm;
      * it does not cover fewer subtopics, nor find fewer foundational papers.

    It must also gain something:
      * foundations: a confirmed foundational paper enters the top 40 or ranks higher;
      * centred MMR: at least one more subtopic, or the biggest subtopic's share drops by 5 points;
      * both: either gain.

    A gain that cannot be measured is "NOT EVALUABLE", never a pass: no confirmed foundational
    papers, a circular confirmation, or no tagged subtopics.
    """
    ndcg, prec = f"ndcg@{NDCG_K}", f"precision@{PRECISION_K}"
    covered, share = f"subtopics_covered@{COVERAGE_K}", f"largest_subtopic_share@{COVERAGE_K}"
    if not per_topic:
        return {}

    def agg(variant: str) -> dict[str, Any]:
        rows = [per_topic[t][variant] for t in per_topic]
        in_top = [
            sum(r is not None and r <= COVERAGE_K for r in row["foundational_ranks"].values())
            for row in rows
        ]
        best = [
            min((r for r in row["foundational_ranks"].values() if r is not None), default=None)
            for row in rows
        ]
        shares = [row["metrics"][share] for row in rows if row["metrics"][share] is not None]
        return {
            "ndcg": float(np.mean([row["metrics"][ndcg] for row in rows])),
            "precision": float(np.mean([row["metrics"][prec] for row in rows])),
            "covered": [row["metrics"][covered] or 0.0 for row in rows],
            "share": float(np.mean(shares)) if shares else None,
            "in_top": in_top,
            "best": best,
            "false": sum(row["false_foundations"] or 0 for row in rows),
            "has_foundation": any(row["foundational_ranks"] for row in rows),
            "circular": any(row["foundation_circular"] for row in rows),
            "has_subtopics": any(row["metrics"][covered] is not None for row in rows),
        }

    base = agg("current")
    present = set.intersection(*(set(per_topic[t]) for t in per_topic))
    out: dict[str, dict[str, Any]] = {"current": {"status": "BASELINE", "rules": {}, "detail": ""}}
    for name in (v for v in FIX_VARIANTS[1:] if v in present):
        mine = agg(name)
        rules = {
            "ndcg_drop_ok": base["ndcg"] - mine["ndcg"] <= MAX_NDCG_DROP + 1e-12,
            "precision_drop_ok": base["precision"] - mine["precision"]
            <= MAX_PRECISION_DROP + 1e-12,
            "no_false_foundations": mine["false"] == 0,
            "coverage_not_lower": all(
                m >= b for m, b in zip(mine["covered"], base["covered"], strict=True)
            ),
            "foundation_not_worse": all(
                m >= b for m, b in zip(mine["in_top"], base["in_top"], strict=True)
            ),
        }
        gains: dict[str, bool | None] = {}
        if name in ("foundations", "both"):
            if not mine["has_foundation"] or mine["circular"]:
                gains["foundation"] = None
            else:
                improved = any(
                    m > b or (m == b and mb is not None and bb is not None and mb < bb)
                    for m, b, mb, bb in zip(
                        mine["in_top"], base["in_top"], mine["best"], base["best"], strict=True
                    )
                )
                gains["foundation"] = improved
        if name in ("centred_mmr", "both"):
            if not mine["has_subtopics"]:
                gains["diversity"] = None
            else:
                more = sum(mine["covered"]) >= sum(base["covered"]) + 1
                flatter = (
                    mine["share"] is not None
                    and base["share"] is not None
                    and base["share"] - mine["share"] >= MIN_SHARE_DROP - 1e-12
                )
                gains["diversity"] = more or flatter
        measurable = [g for g in gains.values() if g is not None]
        failed = [r for r, ok in rules.items() if not ok]
        if failed:
            status, detail = "FAIL", "failed: " + ", ".join(failed)
        elif not measurable:
            why = "circular foundation evidence" if mine["circular"] else "nothing measurable"
            status, detail = "NOT EVALUABLE", f"gain cannot be measured ({why})"
        elif any(measurable):
            status, detail = "PASS", "all rules hold and a gain was measured"
        else:
            status, detail = "FAIL", "failed: gain (no measurable improvement)"
        out[name] = {
            "status": status,
            "rules": rules,
            "gains": gains,
            "detail": detail,
            "ndcg_change": mine["ndcg"] - base["ndcg"],
            "precision_change": mine["precision"] - base["precision"],
            "subtopics_covered_change": sum(mine["covered"]) - sum(base["covered"]),
            "foundational_in_top40": (
                f"{sum(mine['in_top'])}/"
                f"{sum(len(per_topic[t][name]['foundational_ranks']) for t in per_topic)}"
            ),
        }
    return out


# ------------------------------------------------------------------------- sensitivity
SENSITIVITY_RUNS = 200
LABEL_ERROR_RATE = 0.15
STABLE_AT = 0.95  # a verdict is stable if it survives at least this share of the reruns
TOP_SWING = 10
_PERTURBED_SOURCES = (SOURCE_AI_AUDITED, SOURCE_EVIDENCE_VERIFIED)


def perturb_gold(gold: Gold, rng: random.Random, rate: float) -> tuple[Gold, set[str]]:
    """A copy with plausible AI mistakes injected into the machine-made labels only.

    Each `ai-audited` or `evidence-verified` paper is, with probability `rate`, moved one grade
    up or down (clamped to 0-3); a paper that ends up graded 2 or 3 may also get a different
    subtopic. Human labels and uncertain papers are never touched. Returns the copy and the ids
    that were changed.
    """
    relevance, subtopics = dict(gold.relevance), dict(gold.subtopics)
    changed: set[str] = set()
    for pid in sorted(gold.grades()):
        if gold.source(pid) not in _PERTURBED_SOURCES or rng.random() >= rate:
            continue
        grade = relevance[pid]
        assert grade is not None
        options = [g for g in (grade - 1, grade + 1) if 0 <= g <= 3]
        new_grade = rng.choice(options)
        relevance[pid] = new_grade
        changed.add(pid)
        if gold.subtopic_vocab and new_grade >= 2 and rng.random() < 0.5:
            others = [t for t in gold.subtopic_vocab if t != subtopics.get(pid)]
            subtopics[pid] = rng.choice(others)
    return replace(gold, relevance=relevance, subtopics=subtopics), changed


def _machine_labelled(gold: Gold) -> bool:
    return any(gold.source(pid) in _PERTURBED_SOURCES for pid in gold.grades())


def fix_views(
    topics: Mapping[str, tuple[Pool, Gold]],
    runs: Mapping[str, Mapping[str, FixRun]],
    mode: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Per topic and variant scores with uncertain papers resolved at one end of their range."""
    return {
        slug: {
            name: score_fix(pool, gold.resolved(mode), run.ranked, run.slotted)
            for name, run in runs[slug].items()
        }
        for slug, (pool, gold) in topics.items()
    }


def sensitivity(
    topics: Mapping[str, tuple[Pool, Gold]],
    runs: Mapping[str, Mapping[str, FixRun]],
    *,
    runs_count: int = SENSITIVITY_RUNS,
    rate: float = LABEL_ERROR_RATE,
    seed: int = 0,
) -> dict[str, Any] | None:
    """Does each variant's verdict survive random mistakes in the machine-made labels?

    Rankings do not depend on labels, so each rerun only re-scores the fixed orderings against
    perturbed copies of the gold files, at both ends of the uncertainty range. Returns None when
    every label is human.
    """
    if not any(_machine_labelled(gold) for _, gold in topics.values()):
        return None

    def statuses(golds: Mapping[str, Gold]) -> dict[str, str]:
        both = {
            mode: fix_verdicts(fix_views({s: (topics[s][0], golds[s]) for s in topics}, runs, mode))
            for mode in ("low", "high")
        }
        return {
            n: combine_status(both["low"][n]["status"], both["high"][n]["status"])
            for n in both["low"]
        }

    baseline = statuses({slug: gold for slug, (_, gold) in topics.items()})
    rng = random.Random(seed)
    held = dict.fromkeys(baseline, 0)
    flips: Counter[str] = Counter()
    exposed: Counter[str] = Counter()
    for _ in range(runs_count):
        perturbed, changed = {}, set()
        for slug, (_, gold) in topics.items():
            perturbed[slug], moved = perturb_gold(gold, rng, rate)
            changed |= {f"{slug}:{pid}" for pid in moved}
        result = statuses(perturbed)
        flipped = any(result[n] != baseline[n] for n in baseline)
        for name in baseline:
            held[name] += result[name] == baseline[name]
        for key in changed:
            exposed[key] += 1
            flips[key] += flipped
    stability = {name: held[name] / runs_count for name in baseline}
    swing = sorted(
        ((key, flips[key] / exposed[key]) for key in exposed if exposed[key] >= TOP_SWING),
        key=lambda item: (-item[1], item[0]),
    )[:TOP_SWING]
    return {
        "runs": runs_count,
        "label_error_rate": rate,
        "baseline": baseline,
        "stability": stability,
        "stable": all(v >= STABLE_AT for v in stability.values()),
        "swing_papers": [{"paper": k, "flip_rate": round(r, 3)} for k, r in swing],
    }


# --------------------------------------------------------------------------- gates
def label_gates(
    gold: Gold,
    pool_ids: Sequence[str],
    *,
    ndcg_low: float,
    ndcg_high: float,
    stable: bool | None,
) -> dict[str, Any] | None:
    """The baseline gates for one topic. None for old gold files that record no labelling data.

    Hard gates must all pass before any ranking variant is judged on the topic. Warnings are
    reported but do not block.

    The independent check can come from a person (a completed audit with at most one "no") or
    from the rule-based checker (agreement of at least 85% over at least 20 papers). A completed
    human audit that fails blocks the baseline even if the checker is satisfied. The report says
    which kind of check the baseline has, because they are not equally strong.

    Uncertainty is a hard gate only when it could matter: a high share of uncertain papers is a
    warning while the baseline score range stays narrow, because the range is what uncertainty
    actually does to the numbers.
    """
    info = gold.labelling
    if not info:
        return None
    audit = info.get("audit") or {}
    checker = info.get("checker") or {}
    audit_done = bool(audit.get("sample")) and audit.get("pending") == 0
    human_ok = audit_done and (audit.get("no") or 0) <= MAX_AUDIT_NO
    human_failed = audit_done and not human_ok
    checker_ok = (
        checker.get("compared", 0) >= MIN_CHECKER_PAPERS
        and checker.get("agreement", 0.0) >= MIN_CHECKER_AGREEMENT
    )
    verified_by = [
        name for name, ok in (("human audit", human_ok), ("rule-based checker", checker_ok)) if ok
    ]
    trust = (
        "human-verified"
        if human_ok
        else "machine-verified (rule-based checker)"
        if checker_ok
        else "unverified"
    )
    share = gold.uncertain_share(pool_ids)
    range_ok = ndcg_high - ndcg_low <= MAX_RANGE_WIDTH + 1e-12
    hard: dict[str, dict[str, Any]] = {
        "evidence": {
            "value": info.get("quote_verified_rate"),
            "required": "every accepted label has a verified quote (100%)",
            "passed": info.get("quote_verified_rate") == 1.0,
        },
        "independent_check": {
            "value": {
                "human_audit": {
                    k: audit.get(k) for k in ("sample", "yes", "no", "cant_tell", "pending")
                },
                "checker_agreement": checker.get("agreement"),
                "checker_papers": checker.get("compared"),
            },
            "required": (
                f"a human audit with at most {MAX_AUDIT_NO} 'no', or the rule-based checker "
                f"agreeing on {MIN_CHECKER_AGREEMENT:.0%} of at least {MIN_CHECKER_PAPERS} papers"
            ),
            "passed": bool(verified_by) and not human_failed,
        },
        "uncertainty": {
            "value": round(share, 4),
            "required": (
                f"at most {MAX_UNCERTAIN_SHARE:.0%} uncertain, unless the range gate passes"
            ),
            "passed": share <= MAX_UNCERTAIN_SHARE or range_ok,
        },
        "range": {
            "value": round(ndcg_high - ndcg_low, 4),
            "required": f"baseline nDCG range no wider than {MAX_RANGE_WIDTH}",
            "passed": range_ok,
        },
        "stability": {
            "value": stable,
            "required": "sensitivity reruns keep every verdict",
            "passed": stable is not False,
        },
    }
    kappa = info.get("kappa")
    warnings = []
    if kappa is None or kappa < MIN_KAPPA:
        shown = "undefined" if kappa is None else f"{kappa:.2f}"
        warnings.append(f"two-pass agreement (kappa {shown}) is below {MIN_KAPPA}")
    if audit.get("cant_tell"):
        warnings.append(f"{audit['cant_tell']} audit answers were 'cannot tell'")
    if share > MAX_UNCERTAIN_SHARE and range_ok:
        warnings.append(
            f"{share:.0%} of the pool is uncertain (limit {MAX_UNCERTAIN_SHARE:.0%}); allowed "
            f"because the baseline score range is only {ndcg_high - ndcg_low:.3f}"
        )
    if trust != "human-verified":
        warnings.append(f"baseline is {trust}; no person has checked the labels")
    return {
        "hard": hard,
        "warnings": warnings,
        "kappa": kappa,
        "verified_by": verified_by,
        "trust": trust,
        "ready": all(g["passed"] for g in hard.values()),
    }


# ------------------------------------------------------------------------ tuning
def weight_grid() -> list[dict[str, float]]:
    """Plan §9.5: a small grid around the defaults, constrained to sum to 1.0."""
    grid: list[dict[str, float]] = []
    for sem, lex, rec in itertools.product(
        (0.35, 0.45, 0.55), (0.10, 0.20, 0.30), (0.05, 0.15, 0.25)
    ):
        inf = round(1.0 - sem - lex - rec, 10)
        if 0.0 <= inf <= 0.40:
            grid.append({"semantic": sem, "lexical": lex, "recency": rec, "influence": inf})
    return grid


def _hybrid_ndcg(pool: Pool, gold: Gold, config: RankingConfig) -> float:
    return ndcg_at_k(_full_order(pool, config, diversify=False), gold.grades(), NDCG_K)


def tune_weights(
    topics: Mapping[str, tuple[Pool, Gold]], config: RankingConfig
) -> dict[str, float]:
    """Grid-search the weights that maximise mean hybrid nDCG over `topics`. Ties keep the
    earliest grid entry (the grid is ordered, so this is deterministic)."""
    best, best_score = dict(config.weights), -1.0
    for weights in weight_grid():
        trial = config.with_weights(weights)
        score = float(np.mean([_hybrid_ndcg(p, g, trial) for p, g in topics.values()]))
        if score > best_score + 1e-12:
            best, best_score = weights, score
    return best


def leave_one_topic_out(
    topics: Mapping[str, tuple[Pool, Gold]], config: RankingConfig
) -> dict[str, dict[str, Any]]:
    """For each topic: tune on the others, score on it. Needs at least two topics."""
    out: dict[str, dict[str, Any]] = {}
    for held_out, (pool, gold) in topics.items():
        rest = {slug: pg for slug, pg in topics.items() if slug != held_out}
        weights = tune_weights(rest, config)
        out[held_out] = {
            "weights": weights,
            f"ndcg@{NDCG_K}": _hybrid_ndcg(pool, gold, config.with_weights(weights)),
        }
    return out


# ------------------------------------------------------------------------- verdict
@dataclass(frozen=True)
class Verdict:
    status: str  # PASS | FAIL | NOT EVALUATED
    detail: str


def verdict(
    per_topic: Mapping[str, Mapping[str, Mapping[str, float | None]]],
    held_out: Mapping[str, Mapping[str, Any]],
) -> Verdict:
    """Done criterion: held-out hybrid nDCG beats arXiv order AND the best single signal.

    "Beats" means a higher mean over topics and a win on at least half of the topics. With
    fewer than two graded topics there is no held-out number, so nothing is claimed.
    """
    if len(per_topic) < 2 or not held_out:
        return Verdict("NOT EVALUATED", "needs at least 2 fully graded gold topics")
    key = f"ndcg@{NDCG_K}"
    mine = {t: float(held_out[t][key]) for t in per_topic}
    singles = {
        name: {t: float(per_topic[t][name][key] or 0.0) for t in per_topic}
        for name in SINGLE_SIGNAL
    }
    best_single = max(singles, key=lambda n: float(np.mean(list(singles[n].values()))))
    rivals = {
        "arxiv_order": {t: float(per_topic[t]["arxiv_order"][key] or 0.0) for t in per_topic},
        best_single: singles[best_single],
    }
    parts, ok = [], True
    for name, theirs in rivals.items():
        wins = sum(mine[t] > theirs[t] for t in per_topic)
        delta = float(np.mean(list(mine.values())) - np.mean(list(theirs.values())))
        passed = delta > 0 and wins * 2 >= len(per_topic)
        ok &= passed
        parts.append(f"vs {name}: mean {delta:+.3f}, wins {wins}/{len(per_topic)}")
    return Verdict("PASS" if ok else "FAIL", "; ".join(parts))


# --------------------------------------------------------------------------- report
def _view(
    topics: Mapping[str, tuple[Pool, Gold]],
    config: RankingConfig,
    runs: Mapping[str, Mapping[str, FixRun]],
    mode: str,
) -> dict[str, Any]:
    """Everything computed with uncertain papers resolved at one end of their range."""
    resolved = {slug: (pool, gold.resolved(mode)) for slug, (pool, gold) in topics.items()}
    per_topic = {
        slug: evaluate_topic(pool, gold, config) for slug, (pool, gold) in resolved.items()
    }
    held_out = leave_one_topic_out(resolved, config) if len(resolved) >= 2 else {}
    means = (
        {
            method: {
                metric: mean([per_topic[t][method][metric] for t in per_topic])
                for metric in next(iter(per_topic.values()))[method]
            }
            for method in METHODS
        }
        if per_topic
        else {}
    )
    fixes = fix_views(topics, runs, mode)
    fix_means = (
        {
            name: {
                metric: mean([fixes[t][name]["metrics"][metric] for t in fixes])
                for metric in next(iter(fixes.values()))[name]["metrics"]
            }
            for name in FIX_VARIANTS
        }
        if fixes
        else {}
    )
    return {
        "per_topic": per_topic,
        "held_out": held_out,
        "means": means,
        "verdict": verdict(per_topic, held_out),
        "fixes": fixes,
        "fix_means": fix_means,
        "fix_verdicts": fix_verdicts(fixes),
    }


def _ranges(
    low: Mapping[str, Mapping[str, float | None]], high: Mapping[str, Mapping[str, float | None]]
) -> dict[str, dict[str, list[float] | None]]:
    out: dict[str, dict[str, list[float] | None]] = {}
    for name, metrics in low.items():
        out[name] = {}
        for metric, a in metrics.items():
            b = high[name][metric]
            out[name][metric] = None if a is None or b is None else [min(a, b), max(a, b)]
    return out


def build_report(
    topics: Mapping[str, tuple[Pool, Gold]],
    config: RankingConfig,
    skipped: Mapping[str, str],
    *,
    sensitivity_runs: int = SENSITIVITY_RUNS,
    label_error_rate: float = LABEL_ERROR_RATE,
    seed: int = 0,
) -> dict[str, Any]:
    runs = {slug: fix_runs(pool, config) for slug, (pool, _) in topics.items()}
    low = _view(topics, config, runs, "low")
    high = _view(topics, config, runs, "high")
    sens = sensitivity(topics, runs, runs_count=sensitivity_runs, rate=label_error_rate, seed=seed)

    gates: dict[str, Any] = {}
    for slug, (pool, gold) in topics.items():
        gate = label_gates(
            gold,
            [p.id for p in pool.papers],
            ndcg_low=low["fixes"][slug]["current"]["metrics"][f"ndcg@{NDCG_K}"],
            ndcg_high=high["fixes"][slug]["current"]["metrics"][f"ndcg@{NDCG_K}"],
            stable=None if sens is None else sens["stable"],
        )
        if gate is not None:
            gates[slug] = gate
    blocked = {
        slug: [n for n, g in gate["hard"].items() if not g["passed"]]
        for slug, gate in gates.items()
        if not gate["ready"]
    }
    baseline_ready = not blocked

    verdicts: dict[str, Any] = {}
    for name, entry in low["fix_verdicts"].items():
        other = high["fix_verdicts"][name]
        combined = combine_status(entry["status"], other["status"])
        verdicts[name] = {
            **entry,
            "status": combined,
            "status_low": entry["status"],
            "status_high": other["status"],
        }
        if combined != "BASELINE" and not baseline_ready:
            verdicts[name] = {
                **verdicts[name],
                "status": "NOT JUDGED",
                "detail": "baseline gates failed: "
                + "; ".join(f"{s}: {', '.join(g)}" for s, g in blocked.items()),
            }

    base_status = combine_status(low["verdict"].status, high["verdict"].status)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "config": {
            "weights": config.weights,
            "mmr_lambda": config.mmr_lambda,
            "half_life_years": config.half_life_years,
        },
        "topics": sorted(topics),
        "skipped": dict(skipped),
        "per_topic": low["per_topic"],
        "per_topic_high": high["per_topic"],
        "mean": low["means"],
        "mean_high": high["means"],
        "leave_one_topic_out": low["held_out"],
        "verdict": {"status": base_status, "detail": low["verdict"].detail},
        "baseline_random": {
            slug: random_baseline(pool, gold.resolved("low"), seed=seed)
            for slug, (pool, gold) in topics.items()
        },
        "label_provenance": {
            slug: {**gold.provenance(), "audit": gold.audit} for slug, (_, gold) in topics.items()
        },
        "uncertainty": {
            slug: {
                "uncertain": len(gold.plausible),
                "share": round(gold.uncertain_share([p.id for p in pool.papers]), 4),
            }
            for slug, (pool, gold) in topics.items()
        },
        "gates": gates,
        "baseline_ready": baseline_ready,
        "sensitivity": sens,
        "fix_comparison": {
            "variants": list(FIX_VARIANTS),
            "foundation_slots": FOUNDATION_SLOTS_TESTED,
            "per_topic": low["fixes"],
            "per_topic_high": high["fixes"],
            "mean": low["fix_means"],
            "mean_high": high["fix_means"],
            "ranges": _ranges(low["fix_means"], high["fix_means"]) if low["fix_means"] else {},
            "verdicts": verdicts,
            "caution": "A single graded topic is a sanity check, not proof."
            if len(topics) < 2
            else "",
        },
    }


def _cell(low: float | None, high: float | None = None) -> str:
    if low is None:
        return "n/a"
    if high is None or abs(low - high) < 5e-4:
        return f"{low:.3f}"
    return f"{min(low, high):.3f} to {max(low, high):.3f}"


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        f"# Retrieval evaluation, {report['generated_at'][:10]}",
        "",
        f"Topics: {', '.join(report['topics']) or 'none'}",
        f"Config: `{json.dumps(report['config'])}`",
        "",
        f"**Verdict: {report['verdict']['status']}**: {report['verdict']['detail']}",
    ]
    for slug, why in report["skipped"].items():
        lines.append(f"- skipped `{slug}`: {why}")
    lines += render_labels(report)
    if report["mean"]:
        high = report.get("mean_high") or report["mean"]
        metrics = list(next(iter(report["mean"].values())))
        lines += [
            "",
            "## Mean over topics (a range where uncertain papers could change the score)",
            "",
            "| method | " + " | ".join(metrics) + " |",
            "|---|" + "---|" * len(metrics),
        ]
        for method, values in report["mean"].items():
            cells = [_cell(values[m], high[method][m]) for m in metrics]
            lines.append(f"| {method} | " + " | ".join(cells) + " |")
        for slug, floor in (report.get("baseline_random") or {}).items():
            cells = [_cell(floor.get(m)) for m in metrics]
            lines.append(f"| random ({slug}, mean of {RANDOM_SEEDS}) | " + " | ".join(cells) + " |")
    if report["leave_one_topic_out"]:
        lines += [
            "",
            "## Leave-one-topic-out (weights tuned without the topic)",
            "",
            "| topic | default hybrid | tuned (held out) | tuned weights |",
            "|---|---|---|---|",
        ]
        for slug, tuned in report["leave_one_topic_out"].items():
            default = report["per_topic"][slug]["hybrid"][f"ndcg@{NDCG_K}"]
            lines.append(
                f"| {slug} | {default:.3f} | {tuned[f'ndcg@{NDCG_K}']:.3f} | "
                f"`{json.dumps(tuned['weights'])}` |"
            )
    lines += render_fix_comparison(report.get("fix_comparison"))
    return "\n".join(lines) + "\n"


def render_labels(report: Mapping[str, Any]) -> list[str]:
    provenance = report.get("label_provenance")
    if not provenance:
        return []
    lines = ["", "## Label quality", ""]
    machine = False
    for slug, info in provenance.items():
        human = info.get("human", 0)
        machine_n = info.get("ai-audited", 0) + info.get("evidence-verified", 0)
        machine |= machine_n > 0
        unc = (report.get("uncertainty") or {}).get(slug, {})
        text = f"- `{slug}`: {human} human-reviewed, {machine_n} machine-labelled"
        if machine_n and info.get("evidence-verified"):
            text += " (evidence-verified)"
        if unc.get("uncertain"):
            text += f", {unc['uncertain']} uncertain ({unc['share']:.0%}), scored as a range"
        audit = info.get("audit") or {}
        if audit.get("reviewed") is not None:
            text += (
                f" (audit: {audit['reviewed']}/{audit['sample']} reviewed, "
                f"{audit['corrections']} corrected)"
            )
        lines.append(text)
    for slug, gate in (report.get("gates") or {}).items():
        lines += [
            "",
            f"### Baseline gates for `{slug}`: {'READY' if gate['ready'] else 'NOT READY'}",
            "",
        ]
        for name, g in gate["hard"].items():
            lines.append(
                f"- {'pass' if g['passed'] else '**FAIL**'} {name}: {g['value']} "
                f"(needs: {g['required']})"
            )
        for warning in gate["warnings"]:
            lines.append(f"- warning: {warning}")
    if machine:
        lines += [
            "",
            "_Absolute scores partly rest on machine-made labels, so treat them as provisional._",
        ]
    sens = report.get("sensitivity")
    if sens:
        lines += [
            "",
            "### Sensitivity to label mistakes",
            "",
            f"{sens['runs']} reruns with {sens['label_error_rate']:.0%} of the machine-made "
            "labels moved by one grade (human labels and uncertain papers untouched).",
            f"**Stable: {'yes' if sens['stable'] else 'NO'}** (a verdict must hold in at least "
            f"{STABLE_AT:.0%} of the reruns).",
            "",
        ]
        for name, share in sens["stability"].items():
            lines.append(
                f"- {name}: verdict `{sens['baseline'][name]}` held in {share:.0%} of reruns"
            )
        if not sens["stable"] and sens["swing_papers"]:
            lines += ["", "Review these papers first; their labels swing the result most:"]
            lines += [
                f"- {w['paper']} (flips the result in {w['flip_rate']:.0%} of the reruns "
                "where it was changed)"
                for w in sens["swing_papers"]
            ]
    return lines


def render_fix_comparison(fix: Mapping[str, Any] | None) -> list[str]:
    if not fix or not fix["mean"]:
        return []
    lines = ["", "## Ranking fixes: current vs foundations vs centred MMR vs both", ""]
    if fix["caution"]:
        lines += [f"_{fix['caution']}_", ""]
    metrics = list(next(iter(fix["mean"].values())))
    high = fix.get("mean_high") or fix["mean"]
    lines += [
        "| variant | " + " | ".join(metrics) + " | verdict |",
        "|---|" + "---|" * (len(metrics) + 1),
    ]
    for name in fix["variants"]:
        cells = [_cell(fix["mean"][name][m], high[name][m]) for m in metrics]
        lines.append(f"| {name} | " + " | ".join(cells) + f" | {fix['verdicts'][name]['status']} |")
    lines += [
        "",
        "Rule results (vs `current`; a verdict must hold at both ends of the uncertainty range):",
        "",
    ]
    for name in fix["variants"][1:]:
        v = fix["verdicts"][name]
        lines.append(
            f"- **{name}**: {v['status']} (low {v.get('status_low', v['status'])}, high "
            f"{v.get('status_high', v['status'])}), {v['detail']} "
            f"(nDCG@20 {v['ndcg_change']:+.3f}, precision@40 {v['precision_change']:+.3f}, "
            f"subtopics {v['subtopics_covered_change']:+.0f}, "
            f"foundational in top 40: {v['foundational_in_top40']})"
        )
    lines += [
        "",
        "Foundational-paper ranks (position in the full ordering; `-` = not in the pool):",
        "",
    ]
    for slug, variants in fix["per_topic"].items():
        for name in fix["variants"]:
            run = variants[name]
            ranks = run["foundational_ranks"]
            shown = ", ".join(f"{pid}: {r if r is not None else '-'}" for pid, r in ranks.items())
            extra = ""
            if run["false_foundations"]:
                extra = f"; {run['false_foundations']} FALSE foundation slot(s)"
            if run["foundation_circular"]:
                extra += "; circular confirmation"
            if run.get("foundational_missing"):
                extra += f"; NOT IN POOL (search missed): {', '.join(run['foundational_missing'])}"
            lines.append(
                f"- {slug} / {name}: {shown or 'none confirmed (not evaluable)'}{extra}; "
                f"top 3 = {run['top3']}"
            )
    return lines


def load_topics(
    pools_dir: Path, gold_dir: Path
) -> tuple[dict[str, tuple[Pool, Gold]], dict[str, str]]:
    """Pools that have a fully graded gold file; the rest are reported as skipped."""
    topics: dict[str, tuple[Pool, Gold]] = {}
    skipped: dict[str, str] = {}
    for path in sorted(pools_dir.glob("*.json")):
        pool = load_pool(path)
        gold_path = gold_dir / f"{pool.slug}.yaml"
        if not gold_path.exists():
            skipped[pool.slug] = "no gold file"
            continue
        gold = load_gold(gold_path)
        missing = gold.unlabelled([p.id for p in pool.papers])
        if missing:
            skipped[pool.slug] = f"{len(missing)} of {len(pool.papers)} papers not graded"
            continue
        topics[pool.slug] = (pool, gold)
    return topics, skipped


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline retrieval evaluation.")
    parser.add_argument("--suite", choices=["retrieval"], default="retrieval")
    parser.add_argument("--pools-dir", type=Path, default=POOLS_DIR)
    parser.add_argument("--gold-dir", type=Path, default=GOLD_DIR)
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="JSON report path (default eval/reports/<date>.json); a .md is written beside it",
    )
    parser.add_argument("--sensitivity-runs", type=int, default=SENSITIVITY_RUNS)
    parser.add_argument("--label-error-rate", type=float, default=LABEL_ERROR_RATE)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)

    try:
        topics, skipped = load_topics(args.pools_dir, args.gold_dir)
    except EvalDataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not topics:
        print("No fully graded gold topics found; nothing to evaluate.", file=sys.stderr)
        for slug, why in skipped.items():
            print(f"  {slug}: {why}", file=sys.stderr)
        return 1

    report = build_report(
        topics,
        load_ranking_config(),
        skipped,
        sensitivity_runs=args.sensitivity_runs,
        label_error_rate=args.label_error_rate,
        seed=args.seed,
    )
    path = args.report or REPORTS_DIR / f"{datetime.now(UTC):%Y-%m-%d}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    path.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    print(render_markdown(report))
    print(f"wrote {path} and {path.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
