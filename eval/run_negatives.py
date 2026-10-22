"""Known-negative evaluation: `python -m eval.run_negatives --sensitivity-runs 200`.

Slips papers from other topics into each topic's pool (see `eval/negatives.py`) and checks that
real papers outrank them. It is a **separate, exploratory report**. It does not feed the
approved baseline gates in `eval/run_eval.py`, never changes a labelled pool, and never
declares a variant better: negative intrusion and win rate are shown next to the existing
relevance and diversity metrics, and the pass rule below is a check, not a verdict.

Positives:
  * grpo, rag       the existing gold labels (grade >= 2), unchanged. Uncertain papers are
                    neither positives nor negatives.
  * other topics    **machine-derived and exploratory**: the topic is named in the title and
                    the rule checker agrees. There is no human or two-pass label behind them.

Reseeded draws show how much the result depends on *which* negatives were drawn. They all come
from the same five pools, so they are not independent evidence that a result generalises.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ranking.config import RankingConfig, load_ranking_config  # noqa: E402
from eval.checker import RELEVANT, RuleChecker, default_min_mentions  # noqa: E402
from eval.metrics import (  # noqa: E402
    best_negative_rank,
    intrusion_at_k,
    mean,
    pairwise_win_rate,
    spearman_known,
)
from eval.negatives import (  # noqa: E402
    NEIGHBOUR_POOLS_DIR,
    SETS_DIR,
    Candidates,
    NegativeSet,
    TopicTerms,
    build_candidates,
    build_close_candidates,
    draw_close_negatives,
    draw_negatives,
    load_pools,
    load_set,
    load_terms,
)
from eval.pools import (  # noqa: E402
    GOLD_DIR,
    REPORTS_DIR,
    EvalDataError,
    Gold,
    Pool,
    PoolPaper,
    load_gold,
)
from eval.run_eval import (  # noqa: E402
    RELEVANT_GRADE,
    fix_rankings,
    method_rankings,
    score_ranking,
)
from eval.truth import Truth, load_truth  # noqa: E402

K = 40
RANDOM_SEEDS = 20
SENSITIVITY_RUNS = 200
MAX_EXTRA_INTRUSION = 1  # the proposed check: at most one extra negative in the top 40 ...
MAX_WIN_RATE_DROP = 0.01  # ... and at most 0.01 lost win rate, both versus `current`
BASELINES = ("bm25_only", "semantic_only", "rrf", "hybrid", "hybrid_mmr")  # arxiv_order: n/a
VARIANTS = ("current", "foundations", "centred_mmr", "both")
ALONGSIDE = (
    "ndcg@20",
    "precision@40",
    "off_topic_rate@40",
    "subtopic_coverage@40",
    "diversity@40",
)
SATURATED_WIN_RATE = 0.99
INFORMATIVE_WIN_RATE = 0.99  # decided in advance for the close test
EXPLORATORY = "machine-derived positives (exploratory)"
GOLD_BACKED = "existing gold labels"


# ----------------------------------------------------------------------------- inputs
@dataclass(frozen=True)
class TopicInput:
    pool: Pool
    gold: Gold  # the gold for labelled topics; a positives-only stand-in otherwise
    positives: set[str]
    positives_source: str


def machine_positives(pool: Pool, terms: TopicTerms) -> set[str]:
    """Papers that name the topic in the title and pass the rule checker. Exploratory only."""
    checker = RuleChecker(terms.names, min_mentions=default_min_mentions(terms.kind))
    found = set()
    for paper in pool.papers:
        result = checker.check(paper.title, paper.abstract)
        if result.label == RELEVANT and result.signals.get("in_title"):
            found.add(paper.id)
    return found


def topic_input(
    pool: Pool, terms: TopicTerms, gold_dir: Path = GOLD_DIR
) -> TopicInput:
    gold_path = gold_dir / f"{pool.slug}.yaml"
    if gold_path.exists():
        gold = load_gold(gold_path)
        ids = {p.id for p in pool.papers}
        if not gold.unlabelled(list(ids)):
            positives = {pid for pid, g in gold.grades().items() if g >= RELEVANT_GRADE} & ids
            return TopicInput(pool, gold, positives, GOLD_BACKED)
    positives = machine_positives(pool, terms)
    stand_in = Gold(
        topic=pool.topic,
        must_include=[],
        relevance={pid: RELEVANT_GRADE for pid in positives},
        expected_themes=[],
    )
    return TopicInput(pool, stand_in, positives, EXPLORATORY)


def mixed_pool(pool: Pool, neg: NegativeSet, pools: Mapping[str, Pool]) -> Pool:
    """The topic's pool plus its negatives (their own embeddings, from their source pool)."""
    rows: dict[str, tuple[PoolPaper, np.ndarray]] = {
        p.id: (p, v) for p, v in zip(pool.papers, pool.paper_vectors, strict=True)
    }
    for n in neg.selected:
        source = pools[n.source]
        index = next(i for i, p in enumerate(source.papers) if p.id == n.id)
        rows.setdefault(n.id, (source.papers[index], source.paper_vectors[index]))
    ordered = sorted(rows)
    return replace(
        pool,
        papers=[rows[i][0] for i in ordered],
        paper_vectors=np.stack([rows[i][1] for i in ordered]),
        arxiv_order=[],  # arXiv never returned the negatives for this topic: baseline is n/a
    )


# ------------------------------------------------------------------------------ scoring
def negative_metrics(
    ranked: Sequence[str], positives: set[str], neg: NegativeSet
) -> dict[str, float | int | None]:
    hard, easy = neg.ids("hard"), neg.ids("easy")
    return {
        f"intrusion@{K}": intrusion_at_k(ranked, neg.ids(), K),
        f"intrusion_hard@{K}": intrusion_at_k(ranked, hard, K),
        f"intrusion_easy@{K}": intrusion_at_k(ranked, easy, K),
        "win_rate": pairwise_win_rate(ranked, positives, neg.ids()),
        "win_rate_hard": pairwise_win_rate(ranked, positives, hard),
        "win_rate_easy": pairwise_win_rate(ranked, positives, easy),
        "best_negative_rank": best_negative_rank(ranked, neg.ids()),
    }


def rank_all(mixed: Pool, config: RankingConfig, *, variants_only: bool = False) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if not variants_only:
        out.update({k: v for k, v in method_rankings(mixed, config).items() if k in BASELINES})
    out.update(fix_rankings(mixed, config))
    return out


def rule_check(
    row: Mapping[str, Any], current: Mapping[str, Any]
) -> bool | None:
    """The proposed pass rule versus `current`. A check only; never a verdict."""
    if row.get("win_rate") is None or current.get("win_rate") is None:
        return None
    extra = row[f"intrusion@{K}"] - current[f"intrusion@{K}"]
    return bool(extra <= MAX_EXTRA_INTRUSION and row["win_rate"] - current["win_rate"] >= -MAX_WIN_RATE_DROP)


def informative(rows: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Pre-declared check: the test can tell methods apart only if some method lets a negative
    into the top 40, or has a hard-pair win rate below 0.99 (overall win rate if no hard pair)."""
    leaked = [m for m, r in rows.items() if r[f"intrusion@{K}"] > 0]
    weak = []
    for m, r in rows.items():
        win = r["win_rate_hard"] if r["win_rate_hard"] is not None else r["win_rate"]
        if win is not None and win < INFORMATIVE_WIN_RATE:
            weak.append(m)
    return {"value": bool(leaked or weak), "methods_with_intrusion": leaked, "methods_below_win_rate": weak}


def evaluate_topic(
    slug: str,
    item: TopicInput,
    neg: NegativeSet,
    pools: Mapping[str, Pool],
    config: RankingConfig,
    truth: Truth | None,
    seed: int,
) -> dict[str, Any]:
    mixed = mixed_pool(item.pool, neg, pools)
    rankings = rank_all(mixed, config)
    rows: dict[str, dict[str, Any]] = {}
    for name, ranked in rankings.items():
        alongside = score_ranking(mixed, item.gold, ranked)
        rows[name] = {
            **negative_metrics(ranked, item.positives, neg),
            **{m: alongside.get(m) for m in ALONGSIDE},
        }
    for name in VARIANTS:
        rows[name]["within_rule_vs_current"] = rule_check(rows[name], rows["current"])

    rng = random.Random(seed)
    ids = [p.id for p in mixed.papers]
    draws = []
    for _ in range(RANDOM_SEEDS):
        order = list(ids)
        rng.shuffle(order)
        draws.append(
            {**negative_metrics(order, item.positives, neg), **score_ranking(mixed, item.gold, order)}
        )
    random_row = {
        k: mean([d.get(k) for d in draws]) for k in [*draws[0]] if k in rows["current"] or k.startswith(("intrusion", "win", "best"))
    }

    own = {p.id for p in item.pool.papers}
    citation = None
    if truth is not None:
        own_ranking = [pid for pid in rankings["current"] if pid in own]
        rho, n_known = spearman_known(own_ranking, truth.counts)
        citation = {
            "coverage": truth.coverage(),
            "known": n_known,
            "spearman_rank_vs_citations": rho,
        }
    return {
        "topic": slug,
        "informative": informative(rows),
        "positives_source": item.positives_source,
        "positives": len(item.positives),
        "pool_size": len(item.pool.papers),
        "negatives": {
            "total": len(neg.selected),
            "hard": len(neg.ids("hard")),
            "easy": len(neg.ids("easy")),
            "by_source": {s: sum(n.source == s for n in neg.selected) for s in sorted({n.source for n in neg.selected})},
            "quarantined": len(neg.quarantined),
            "shortfall": neg.shortfall,
        },
        "methods": rows,
        "random": random_row,
        "citations": citation,
    }


# ------------------------------------------------------------------------- sensitivity
def sensitivity(
    items: Mapping[str, TopicInput],
    candidates: Mapping[str, Candidates],
    pools: Mapping[str, Pool],
    config: RankingConfig,
    runs: int,
    draw: Any = draw_negatives,
) -> dict[str, Any]:
    """Redraw the negatives `runs` times and recompute intrusion and win rate per variant."""
    per: dict[str, dict[str, list[dict[str, Any]]]] = {v: {s: [] for s in items} for v in VARIANTS}
    held: dict[str, dict[str, list[bool]]] = {v: {s: [] for s in items} for v in VARIANTS}
    for run in range(1, runs + 1):
        for slug, item in items.items():
            neg = draw(candidates[slug], seed=run)
            mixed = mixed_pool(item.pool, neg, pools)
            ranks = rank_all(mixed, config, variants_only=True)
            metrics = {v: negative_metrics(ranks[v], item.positives, neg) for v in VARIANTS}
            for v in VARIANTS:
                per[v][slug].append(metrics[v])
                if v != "current":
                    held[v][slug].append(bool(rule_check(metrics[v], metrics["current"])))
    out: dict[str, Any] = {"runs": runs, "variants": {}}
    for v in VARIANTS:
        topics = {}
        for slug in items:
            vals = per[v][slug]
            wins = [m["win_rate"] for m in vals if m["win_rate"] is not None]
            topics[slug] = {
                "intrusion@40_mean": mean([m[f"intrusion@{K}"] for m in vals]),
                "intrusion@40_max": max(m[f"intrusion@{K}"] for m in vals),
                "win_rate_mean": mean(wins),
                "win_rate_min": min(wins) if wins else None,
                "within_rule_share": (
                    None if v == "current" else sum(held[v][slug]) / len(held[v][slug])
                ),
            }
        out["variants"][v] = topics
    return out


# -------------------------------------------------------------------------- rendering
def _f(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def render_markdown(report: Mapping[str, Any]) -> str:
    close = report.get("mode") == "close"
    title = (
        "# Close-neighbour known-negative evaluation (exploratory)"
        if close
        else "# Known-negative evaluation (exploratory)"
    )
    where = (
        "Negatives come only from each topic's pre-chosen neighbouring research topics "
        "(`eval/pool_neighbours/`), so they share much of the target's vocabulary. This report "
        "is separate from the 30-negative report and is never merged into it. "
        "The test counts as **informative** for a topic only if some method lets a negative into "
        "the top 40, or has a hard-pair win rate below 0.99 (decided before running it). "
        if close
        else ""
    )
    out = [
        title,
        "",
        f"Generated {report['generated']}. Seed {report['seed']}, {report['negatives_per_topic']} "
        f"negatives per topic. {where}**Separate from the baseline gates; no variant is declared "
        "better here.** Intrusion and win rate are shown next to the existing relevance and "
        "diversity metrics. Positives for topics without gold labels are machine-derived and "
        "exploratory.",
        "",
        "- `intrusion@40`: known negatives in the top 40 (lower is better).",
        "- `win_rate`: share of (positive, negative) pairs ranked the right way round "
        "(0.5 = random, 1.0 = perfect). `best neg rank`: where the top negative sits.",
        "- `rule`: the proposed check versus `current` (at most +1 intrusion and at most "
        "-0.01 win rate). A check, not a verdict.",
        "",
    ]
    for slug, topic in report["topics"].items():
        neg = topic["negatives"]
        out += [
            f"## {slug}",
            "",
            f"Positives: {topic['positives']} ({topic['positives_source']}). "
            f"Pool {topic['pool_size']} + {neg['total']} negatives "
            f"(hard {neg['hard']}, easy {neg['easy']}); quarantined {neg['quarantined']}; "
            f"by source {neg['by_source']}; shortfall {neg['shortfall'] or 'none'}.",
            "",
            "| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank "
            "| ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for name, row in topic["methods"].items():
            rule = row.get("within_rule_vs_current")
            out.append(
                f"| {name} | {row['intrusion@40']} ({row['intrusion_hard@40']} / "
                f"{row['intrusion_easy@40']}) | {_f(row['win_rate'])} "
                f"({_f(row['win_rate_hard'])} / {_f(row['win_rate_easy'])}) "
                f"| {_f(row['best_negative_rank'])} | {_f(row['ndcg@20'])} "
                f"| {_f(row['precision@40'])} | {_f(row['off_topic_rate@40'])} "
                f"| {_f(row['subtopic_coverage@40'])} | {_f(row['diversity@40'])} "
                f"| {'n/a' if rule is None else ('ok' if rule else 'outside')} |"
            )
        rnd = topic["random"]
        out.append(
            f"| random (mean of {RANDOM_SEEDS}) | {_f(rnd.get('intrusion@40'), 1)} | "
            f"{_f(rnd.get('win_rate'))} | {_f(rnd.get('best_negative_rank'), 1)} "
            f"| {_f(rnd.get('ndcg@20'))} | {_f(rnd.get('precision@40'))} "
            f"| {_f(rnd.get('off_topic_rate@40'))} | {_f(rnd.get('subtopic_coverage@40'))} "
            f"| {_f(rnd.get('diversity@40'))} | |"
        )
        info = topic.get("informative")
        if close and info is not None:
            verdict = "informative" if info["value"] else "**not informative (saturated)**"
            out += [
                "",
                f"Informativeness (pre-declared rule): {verdict}. Methods with a negative in the "
                f"top {K}: {info['methods_with_intrusion'] or 'none'}; methods with hard win rate "
                f"below {INFORMATIVE_WIN_RATE}: {info['methods_below_win_rate'] or 'none'}.",
            ]
        rows = topic["methods"].values()
        hard_wins = [r["win_rate_hard"] for r in rows if r["win_rate_hard"] is not None]
        if hard_wins and min(hard_wins) >= SATURATED_WIN_RATE and all(
            r[f"intrusion@{K}"] == 0 for r in rows
        ):
            out += [
                "",
                f"**Saturated:** every method keeps all negatives out of the top {K} and wins at "
                f"least {SATURATED_WIN_RATE:.0%} of hard pairs, so this topic cannot tell the "
                "methods apart. A harder test needs negatives from closer neighbouring topics.",
            ]
        if topic["positives_source"] == EXPLORATORY:
            out += [
                "",
                "The ndcg, precision and off-topic columns here use only the strict machine-"
                "derived positives (topic in the title). They are not comparable to the gold-"
                "labelled topics.",
            ]
        cit = topic.get("citations")
        if cit:
            out += [
                "",
                f"Citation cross-check (optional): counts known for {cit['coverage']:.0%} of the "
                f"pool; Spearman of rank vs citations (known only, n={cit['known']}): "
                f"{_f(cit['spearman_rank_vs_citations'])}. Unknown counts are left out, not "
                "treated as zero.",
            ]
        out.append("")

    sens = report.get("sensitivity")
    if sens:
        out += [
            "## Sensitivity to which negatives were drawn",
            "",
            f"{sens['runs']} redraws of the negatives (seeds 1 to {sens['runs']}). They come from "
            "the same five pools, so this shows how much the result depends on the draw. It is "
            "**not independent evidence that a result generalises**.",
            "",
            "| variant | topic | intrusion@40 mean (max) | win rate mean (min) | draws within rule |",
            "|---|---|---|---|---|",
        ]
        for variant, topics in sens["variants"].items():
            for slug, s in topics.items():
                share = s["within_rule_share"]
                out.append(
                    f"| {variant} | {slug} | {_f(s['intrusion@40_mean'], 2)} ({s['intrusion@40_max']}) "
                    f"| {_f(s['win_rate_mean'])} ({_f(s['win_rate_min'])}) "
                    f"| {'n/a' if share is None else f'{share:.0%}'} |"
                )
        out.append("")
    out += [
        "## How to read this",
        "",
        "- A variant is **not** better or worse on these metrics alone; compare them with the "
        "baseline report, whose gates are still the authority.",
        "- Easy negatives (a different research area) are expected to be ranked low by any "
        "method. Look at the hard column.",
        "- Quarantined papers (possible cross-topic relevance) are listed in "
        "`eval/negative_sets/<topic>.ambiguous.csv` (`<topic>.close.ambiguous.csv` for the close "
        "test) and were not used.",
        "",
    ]
    return "\n".join(out)


# ------------------------------------------------------------------------------- main
def build_report(
    pools: Mapping[str, Pool],
    terms: Mapping[str, TopicTerms],
    config: RankingConfig,
    *,
    sets_dir: Path,
    gold_dir: Path,
    runs: int,
    seed: int,
    neighbour_pools: Mapping[str, Pool] | None = None,
) -> dict[str, Any]:
    """The standard report, or (with `neighbour_pools`) the close-neighbour one."""
    close = neighbour_pools is not None
    lookup = {**pools, **(neighbour_pools or {})}  # where a negative's own vectors live
    items = {slug: topic_input(pool, terms[slug], gold_dir) for slug, pool in sorted(pools.items())}
    topics: dict[str, Any] = {}
    for slug, item in items.items():
        set_path = sets_dir / (f"{slug}.close.json" if close else f"{slug}.json")
        if not set_path.exists():
            flag = " --close" if close else ""
            raise EvalDataError(f"no negative set for '{slug}'; run `python -m eval.negatives{flag}`")
        neg = load_set(set_path)
        topics[slug] = evaluate_topic(slug, item, neg, lookup, config, load_truth(slug), seed)
    report: dict[str, Any] = {
        "mode": "close" if close else "standard",
        "generated": datetime.now(UTC).strftime("%Y-%m-%d"),
        "seed": seed,
        "negatives_per_topic": next(iter(topics.values()))["negatives"]["total"],
        "topics": topics,
    }
    if runs > 0:
        if close:
            assert neighbour_pools is not None
            candidates = {
                slug: build_close_candidates(slug, pools, neighbour_pools, terms) for slug in items
            }
            report["sensitivity"] = sensitivity(
                items, candidates, lookup, config, runs, draw=draw_close_negatives
            )
        else:
            candidates = {slug: build_candidates(slug, pools, terms) for slug in items}
            report["sensitivity"] = sensitivity(items, candidates, lookup, config, runs)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Known-negative evaluation (exploratory).")
    parser.add_argument("--sensitivity-runs", type=int, default=SENSITIVITY_RUNS)
    parser.add_argument("--sets-dir", type=Path, default=SETS_DIR)
    parser.add_argument("--gold-dir", type=Path, default=GOLD_DIR)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--close", action="store_true", help="evaluate the close-neighbour negative sets"
    )
    parser.add_argument("--neighbours-dir", type=Path, default=NEIGHBOUR_POOLS_DIR)
    parser.add_argument("--report", type=Path, default=None, help="JSON path; a .md is written beside it")
    args = parser.parse_args(argv)
    try:
        report = build_report(
            load_pools(),
            load_terms(),
            load_ranking_config(),
            sets_dir=args.sets_dir,
            gold_dir=args.gold_dir,
            runs=args.sensitivity_runs,
            seed=args.seed,
            neighbour_pools=load_pools(args.neighbours_dir) if args.close else None,
        )
    except EvalDataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    name = "close-negatives" if args.close else "negatives"
    path = args.report or REPORTS_DIR / f"{name}-{report['generated']}"
    path = path.with_suffix(".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    markdown = render_markdown(report)
    path.with_suffix(".md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"wrote {path} and {path.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
