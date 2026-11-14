"""The Phase 5 report: `sweep.json`, `test-score.json` and `our-topics.json` turned into Markdown
(docs/EVALUATION_PROTOCOL_PHASE_5.md, sections 1.1, 1.2, 4.9, 12 and 13). Offline.

    python -m eval.merge_report [--out data/eval/phase5/report.md]

Every figure carries its evidence level (section 1.1) and evidence class (section 1.2). The
report states that merge precision on our topics is not verified and not estimated. It never
prints a figure computed on the regression suite (section 8.2): an input that carries one is
refused. A missing input is reported as "not run", never guessed. The report is written once
(an existing report is never overwritten).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "data" / "eval" / "phase5"
INPUTS = {
    "sweep": OUT_DIR / "sweep.json",
    "test": OUT_DIR / "test-score.json",
    "ours": OUT_DIR / "our-topics.json",
}
REPORT = OUT_DIR / "report.md"
REGRESSION_DIR = REPO_ROOT / "eval" / "regression"
TARGET = 0.90

VERIFIED = "Verified (other papers)"
DIAGNOSTIC = "Diagnostic"
NOT_MEASURED = "Not measured"
EXPERT = "Expert-annotated (SciCo)"
CORRECTED = "Expert-corrected (SciREX)"
DEFINITIONAL = "Definitional or automatic"

STATEMENT = (
    "**Merge precision on our topics is not verified and not estimated.** No pair from our "
    "topics has a human label (P5-D1, D2), and the AI-labelled estimate is deferred (P5-D6). "
    "The SciCo figures describe other papers; the shift indicators on our topics are "
    "diagnostic and no precision is derived from them (P5-D14)."
)

LIMITS_4_9 = (
    "SciCo mentions were judged in context; our labels are merged without context.",
    "Methods and tasks only. Datasets, techniques, architectures and problems are not covered.",
    "Mostly 2020 and earlier, from abstracts and SciREX papers, not this project's topics.",
    'SciCo\'s "same cluster" includes subtle variations, which is broader than strict '
    "synonymy; a merge of such a variation counts as correct.",
    "The surface forms are rebuilt from tokens (section 4.3).",
    "Annotator agreement (CoNLL F1 82.7) bounds how far the gold can be trusted.",
    "SciCo carries no mention types (section 17), so every key has kind `method` and the "
    "false-merge figures are conservative.",
)
LIMITS_12 = (
    "External pairs are in-context mentions; our labels are context-free.",
    "SciCo covers only tasks and methods; datasets are covered only as negatives (SciREX), and "
    "techniques, architectures and problems not at all.",
    "`t*` is tuned on SciCo and may not be the best threshold for our labels. It is fixed "
    "before any of our own results are seen, and is not re-tuned on them.",
    "Rebuilt surface forms (section 4.3) and underscore-derived SciREX labels (section 5) do "
    "not read exactly like model-written labels.",
    "Pairwise mode isolates the merge rule; topic-batch mode is what the product does. Both "
    "are reported, topic-batch as primary.",
    "The primary figure pools pairs, and a node of n labels holds n(n-1)/2 of them, so it is "
    "sensitive to a few large nodes and large topics. Node purity, per-label precision and the "
    "concentration figure are reported beside it for that reason.",
    "Each SciCo topic is scored with a fresh, empty set of concepts. The product keeps one set "
    "of concepts across topics, so merges into concepts created by an earlier topic are not "
    "evaluated.",
    "Concept strings recur across SciCo topics, so the test split is not independent of the "
    "development split at the level of strings. Only one number is tuned on development data, "
    "and the unseen-pair figures show what remains when recurring strings are set aside.",
    "Our topics get no precision estimate of any kind in Phase 5 (Tier 3 is deferred).",
    "External data is mostly 2020 and earlier; our topics are 2024 to 2026.",
)

# Keys only the regression suite produces; an input carrying one is refused (section 8.2).
REGRESSION_KEYS = frozenset({"disagree_with_experts", "regression", "regression_suite"})


class ReportRefused(RuntimeError):
    """An input would put a regression-suite figure in the report, or the report exists."""


# --------------------------------------------------------------------------- inputs


def _scan(value: Any, where: str) -> None:
    if isinstance(value, Mapping):
        for key, inner in value.items():
            if str(key) in REGRESSION_KEYS:
                raise ReportRefused(
                    f"{where} carries '{key}', a regression-suite figure; no figure computed "
                    "on the regression suite may be reported (section 8.2)"
                )
            _scan(inner, where)
    elif isinstance(value, list):
        for inner in value:
            _scan(inner, where)


def load_inputs(paths: Mapping[str, Path]) -> dict[str, dict[str, Any] | None]:
    loaded: dict[str, dict[str, Any] | None] = {}
    for name, path in paths.items():
        if path.resolve().is_relative_to(REGRESSION_DIR.resolve()):
            raise ReportRefused(f"{path} is the regression suite; it is never reported")
        if not path.exists():
            loaded[name] = None
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        _scan(data, str(path))
        if name != "sweep" and data.get("status") != "complete":
            raise ReportRefused(f"{path} is not complete (status {data.get('status')!r})")
        loaded[name] = data
    return loaded


# ------------------------------------------------------------------------ formatting


def _num(x: float | None, digits: int = 3) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def estimate(e: Mapping[str, Any] | None) -> str:
    if not e or e.get("value") is None:
        return "undefined (no denominator)"
    return f"{_num(e['value'])} ({_num(e['low'])} to {_num(e['high'])})"


def sample(e: Mapping[str, Any] | None) -> str:
    if not e:
        return ""
    return f"{e['numerator']:,.0f} / {e['denominator']:,.0f}; {e['topics']} units"


def verdict(e: Mapping[str, Any] | None, target: float = TARGET) -> str:
    """Section 13's vocabulary for a lower-is-worse figure."""
    if not e or e.get("value") is None:
        return "not measured"
    if e["low"] is not None and e["low"] >= target:
        return "met (with confidence)"
    if e["value"] >= target:
        return "met (point estimate only)"
    return "missed"


def _figure(report: Mapping[str, Any], name: str, mode: str, threshold: float) -> Any:
    for f in report["figures"]:
        if f["name"] == name and f["mode"] == mode and abs(f["threshold"] - threshold) < 1e-9:
            return f["estimate"]
    return None


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return lines


# --------------------------------------------------------------------------- sections


def _systems(data: Mapping[str, dict[str, Any] | None], paths: Mapping[str, Path]) -> list[str]:
    rows = []
    for name, payload in data.items():
        if payload is None:
            rows.append([name, str(paths[name].name), "not run", "", "", ""])
            continue
        s = payload.get("system", {})
        digest = hashlib.sha256(paths[name].read_bytes()).hexdigest()[:16]
        rows.append(
            [
                name,
                f"{paths[name].name} (sha256 {digest}…)",
                str(s.get("git_commit", ""))[:12],
                str(s.get("threshold")),
                str(s.get("aliases_sha256", ""))[:12],
                "yes" if s.get("working_tree_clean") else "no",
            ]
        )
    return _table(["Input", "File", "Commit", "Threshold", "Alias table", "Clean tree"], rows)


def _verdicts(data: Mapping[str, dict[str, Any] | None]) -> list[str]:
    test, ours = data["test"], data["ours"]
    rows = [
        [
            "Merge precision ≥ 0.90, our topics",
            "none available",
            "**not verified**: no human labels on our topics (P5-D1, D2)",
        ]
    ]  # noqa: E501
    if test:
        sc = test["scico_test"]
        primary = _figure(sc, "merge_precision", sc["primary_mode"], sc["t_star"])
        rows.append(
            [
                "Merge precision ≥ 0.90, other papers (SciCo test, topic-batch, `t*`)",
                f"section 4 ({VERIFIED})",
                f"**{verdict(primary)}**: {estimate(primary)}; reported beside the plan's target, "
                "never in its place",
            ]
        )
        rows.append(
            [
                "False merges of distinct entities, other papers",
                f"section 5 ({VERIFIED})",
                f"reported, no target: {estimate(test['scirex']['false_merge_rate'])}",
            ]
        )
        rows.append(
            [
                "Acronym recall",
                f"section 6 ({DIAGNOSTIC})",
                f"diagnostic, no target: {estimate(test['acronyms']['recall'])}",
            ]
        )
    else:
        rows.append(["Merge precision ≥ 0.90, other papers", "section 4", "not run"])
        rows.append(["False merges of distinct entities, other papers", "section 5", "not run"])
        rows.append(["Acronym recall", "section 6", "not run"])
    rows.append(
        [
            "Merge precision, our topics (estimate)",
            "none in Phase 5 (Tier 3 deferred, P5-D6)",
            "**not measured**; the shift indicators are diagnostic only",
        ]
    )
    rows.append(
        ["Regression suite", "section 8.2", "passes or fails in CI; never a verdict on any target"]
    )
    traps = len(test["trap_embedding_merges"]) if test else None
    across = (
        sum(
            m["creator_kind"] is not None
            for m in ours["checks"]["embedding_merges_across_kind"]["fresh_per_topic"]
        )
        if ours
        else None
    )
    if traps is None or across is None:
        kind_verdict = "not measured (an input is missing)"
    elif traps == 0 and across == 0:
        kind_verdict = (
            "met, if the application unit tests pass in CI: the evaluator's checks find 0"
        )
    else:
        kind_verdict = f"**missed**: {traps} trap pairs and {across} mentions on our topics"
    rows.append(["Never merges across kind", "unit tests; section 8", kind_verdict])
    if ours:
        nodes = ours["checks"]["concept_nodes"]
        rows.append(
            [
                "≤ 120 concept nodes after pruning",
                "section 8",
                "**not measured for RAG** (no RAG graph in these inputs; the plan names RAG). "
                f"`test-1`: {nodes['over_limit_after_own_build']} of {nodes['topics']} topics "
                f"over {nodes['limit']} after their own build, "
                f"{nodes['over_limit_after_all_builds']} after all builds",
            ]
        )
        prov = ours["checks"]["edges_without_provenance"]
        ok = prov["global_after_all_builds"] == 0 and prov["topics_with_any_after_own_build"] == 0
        rows.append(
            [
                "Zero edges without provenance",
                "section 8",
                ("met" if ok else "**missed**")
                + f": {prov['global_after_all_builds']} global edges without an insight after all "
                f"builds; {prov['topics_with_any_after_own_build']} topics with any after their "
                "own build",
            ]
        )
    else:
        rows.append(["≤ 120 concept nodes after pruning", "section 8", "not run"])
        rows.append(["Zero edges without provenance", "section 8", "not run"])
    rows.append(["≥ 90% recognisable ML terms", "none available", "**not measured** (D2)"])
    return _table(["Target", "Measured by", "Verdict"], rows)


def _sweep(sweep: dict[str, Any] | None) -> list[str]:
    if sweep is None:
        return ["Not run."]
    sel = sweep["selection"]
    lines = [
        f"`t*` = **{sel['threshold']}** by section 4.7's rule. "
        + (
            "A grid threshold qualified."
            if sel["qualified"]
            else "**No grid threshold qualified: the 0.90 target was already missed on "
            "development data.**"
        ),
        "",
        f"Evidence: {VERIFIED}, class {EXPERT}, **development split** (train + validation), used "
        "only to choose the threshold; not a held-out result.",
        "",
    ]
    rows = [
        [
            f"{p['threshold']:.2f}",
            estimate(p["precision"]),
            sample(p["precision"]),
            estimate(p["recall"]),
        ]
        for p in sweep["points"]
    ]
    return lines + _table(["Threshold", "Precision (topic-batch)", "n", "Recall"], rows)


def _scico(test: dict[str, Any] | None) -> list[str]:
    if test is None:
        return ["Not run."]
    sc = test["scico_test"]
    rows = []
    for f in sc["figures"]:
        rows.append(
            [
                f["name"],
                f["mode"] + (" (primary)" if f["mode"] == sc["primary_mode"] else ""),
                f"{f['threshold']:.2f}",
                estimate(f["estimate"]),
                sample(f["estimate"]),
                VERIFIED,
                EXPERT,
            ]
        )
    for f in sc["unseen"]:
        rows.append(
            [
                f"{f['name']} (unseen pairs)",
                f["mode"],
                f"{f['threshold']:.2f}",
                estimate(f["estimate"]),
                sample(f["estimate"]),
                VERIFIED,
                EXPERT,
            ]
        )
    for f in sc["hard_20"]:
        rows.append(
            [
                f"{f['name']} (hard_20 topics)",
                f["mode"],
                f"{f['threshold']:.2f}",
                estimate(f["estimate"]),
                sample(f["estimate"]),
                VERIFIED,
                EXPERT,
            ]
        )
    out = _table(["Figure", "Mode", "Threshold", "Value (95% CI)", "n", "Level", "Class"], rows)
    c, b, u = sc["concentration"], sc["base_rate"], sc["unseen_base_rate"]
    out += [
        "",
        f"- Concentration ({DIAGNOSTIC}): {c['merged_pairs']:,} merged pairs; the 5 topics with "
        f"the most hold {_num(c['top_topics_share'])} of them; largest merged node "
        f"{c['largest_node']} keys.",
        f"- Order sensitivity ({DIAGNOSTIC}): topic-batch precision over shuffled orders "
        f"(seeds 1 to 5): {', '.join(_num(x) for x in sc['shuffle_precisions'])}.",
        f"- Order symmetry ({DIAGNOSTIC}, expected 0): {sc['asymmetric_pairs']} pairs.",
        f"- Base rate: {b['positives']:,} positive of {b['pairs']:,} pairs in {b['units']} topics "
        f"({b['hierarchical']:,} hierarchical); unseen pairs: {u['pairs']:,}.",
        "- Merges by stage (pairwise; precision of each stage's merges): "
        + "; ".join(f"{s} {estimate(e)} [{sample(e)}]" for s, e in sc["stages"].items()),
    ]
    return out


def _scirex(test: dict[str, Any] | None) -> list[str]:
    if test is None:
        return ["Not run."]
    sx = test["scirex"]
    rows = [
        ["False-merge rate (variant pairs excluded)", estimate(sx["false_merge_rate"]),
         sample(sx["false_merge_rate"]), VERIFIED, CORRECTED],
        ["Variant-pair merge rate (separate row)", estimate(sx["variant_merge_rate"]),
         sample(sx["variant_merge_rate"]), VERIFIED, CORRECTED],
    ]  # fmt: skip
    return _table(["Figure (pairwise, `t*`, document bootstrap)", "Value (95% CI)", "n", "Level",
                   "Class"], rows)  # fmt: skip


def _acronyms(test: dict[str, Any] | None) -> list[str]:
    if test is None:
        return ["Not run."]
    ac = test["acronyms"]
    rows = [
        ["Recall", estimate(ac["recall"]), sample(ac["recall"])],
        ["Recall without conflicting expansions", estimate(ac["recall_without_conflicting"]),
         sample(ac["recall_without_conflicting"])],
    ]  # fmt: skip
    return _table(["Figure", "Value (95% CI)", "n"], rows) + [
        "",
        f"Level {DIAGNOSTIC}, class {DEFINITIONAL}. Merges by stage: "
        + ", ".join(f"{k} {v}" for k, v in ac["stages"].items())
        + ". If the normaliser or alias table uses the parenthetical pattern or saw these pools, "
        "this recall is inflated.",
    ]


INDICATOR_ROWS = (
    ("Items", "items"),
    ("Embedding merges", "embedding_merges"),
    ("Similarity quartiles (embedding merges)", "similarity_quartiles"),
    ("Share within 0.02 of `t*`", "near_threshold_share"),
    ("Largest merged node (keys)", "largest_node"),
)


def _indicator_value(ind: Mapping[str, Any] | None, key: str) -> str:
    if ind is None:
        return "not run"
    value = ind.get(key)
    if isinstance(value, list):
        return ", ".join(_num(v) for v in value)
    if isinstance(value, float):
        return _num(value)
    return "n/a" if value is None else str(value)


def _shift(test: dict[str, Any] | None, ours: dict[str, Any] | None) -> list[str]:
    sc = test["shift_indicators_scico_test"] if test else None
    our = ours["shift_indicators"]["pooled"] if ours else None
    rows = [[label, _indicator_value(sc, key), _indicator_value(our, key)] for label, key in
            INDICATOR_ROWS]  # fmt: skip
    stages = sorted({*(sc or {}).get("stage_shares", {}), *(our or {}).get("stage_shares", {})})
    for s in stages:
        rows.append(
            [
                f"Share of items at stage `{s}`",
                _num((sc or {}).get("stage_shares", {}).get(s)),
                _num((our or {}).get("stage_shares", {}).get(s)),
            ]
        )
    kinds = sorted(
        {
            *(sc or {}).get("in_merged_node_by_kind", {}),
            *(our or {}).get("in_merged_node_by_kind", {}),
        }
    )
    for k in kinds:
        rows.append(
            [
                f"Share of `{k}` items in a merged node",
                _num((sc or {}).get("in_merged_node_by_kind", {}).get(k)),
                _num((our or {}).get("in_merged_node_by_kind", {}).get(k)),
            ]
        )
    return [
        f"Level {DIAGNOSTIC}, class {DEFINITIONAL}. Topic-batch at `t*`, a fresh concept set per "
        "topic on both sides. **No precision estimate for our topics is derived from these**, by "
        "re-weighting or otherwise (P5-D14). If the profiles differ clearly, the SciCo figures "
        "describe a different mix of merges.",
        "",
        *_table(["Indicator", "SciCo test", "Our topics (`test-1`)"], rows),
    ]


def _ours(ours: dict[str, Any] | None) -> list[str]:
    if ours is None:
        return ["Not run."]
    nodes = ours["checks"]["concept_nodes"]
    order = ", ".join(t["topic_id"] for t in ours["topic_order"])
    listed = ours["listed_not_scored"]
    out = [
        f"Level {DIAGNOSTIC} / automatic, class {DEFINITIONAL}. Built through the application's "
        "real path (`build_topic_graph`, then `load_topic_graph`) on a copy of the run's "
        f"database, threshold {ours['threshold']} passed explicitly.",
        "",
        f"- **The concept set is shared across topics**, as in the product, so the order matters. "
        f"Order used (the frame's): {order}.",
        f"- Concept nodes after pruning (limit {nodes['limit']}, a cap the serialiser applies): "
        f"after each topic's own build {nodes['after_own_build']}; after all builds "
        f"{nodes['after_all_builds']}.",
        "- Edges without provenance are counted in the database copy; a serialised graph cannot "
        "carry one (the DTO refuses it), so the DTO count is 0 by construction.",
        f"- Embedding merges across kind (contract C4 and the resolver): fresh per topic "
        f"{len(ours['checks']['embedding_merges_across_kind']['fresh_per_topic'])}, one shared "
        f"call {len(ours['checks']['embedding_merges_across_kind']['shared_one_call'])} "
        "(expected 0).",
    ]
    if listed:
        out += ["", "Listed, not scored:", ""]
        out += _table(
            ["Topic", "Text", "Reason"], [[t["topic_id"], t["text"], t["reason"]] for t in listed]
        )
    return out


def build_report(data: Mapping[str, dict[str, Any] | None], paths: Mapping[str, Path]) -> str:
    test, ours = data["test"], data["ours"]
    traps = "not run" if test is None else str(len(test["trap_embedding_merges"]))
    lines = [
        "# Phase 5 evaluation report: concept merging",
        "",
        STATEMENT,
        "",
        "## Inputs and system records",
        "",
        *_systems(data, paths),
        "",
        "## Evidence levels and classes",
        "",
        f"Levels (section 1.1): {VERIFIED}; Provisional (our topics); {DIAGNOSTIC}; "
        f"{NOT_MEASURED}. Classes (section 1.2): expert-annotated or expert-corrected (SciCo, "
        "SciREX); human-labelled (owner): **none in Phase 5**; AI-labelled: **none in Phase 5** "
        f"(Tier 3 deferred); {DEFINITIONAL.lower()}. Figures of different classes are never "
        "pooled.",
        "",
        "## Verdicts (section 13)",
        "",
        *_verdicts(data),
        "",
        "## Threshold selection on development data (section 4.7)",
        "",
        *_sweep(data["sweep"]),
        "",
        "## Tier 1: SciCo test split, scored once (section 4.8)",
        "",
        *_scico(test),
        "",
        "## SciREX: false merges of distinct entities (section 5)",
        "",
        *_scirex(test),
        "",
        "## Tier 2: author-defined acronyms (section 6)",
        "",
        *_acronyms(test),
        "",
        "## Automatic checks (section 8)",
        "",
        f"- Cross-kind trap pairs merged at the embedding stage ({DEFINITIONAL}; 5 pairs exist, "
        f"section 17): {traps} (expected 0). They test the rule, not accuracy.",
        "",
        *_ours(ours),
        "",
        "## Shift indicators (section 8.1)",
        "",
        *_shift(test, ours),
        "",
        "## Regression suite (section 8.2)",
        "",
        "The suite exists and is run in CI. No figure computed on it is reported here.",
        "",
        "## Limits stated with the figures",
        "",
        "Section 4.9:",
        "",
        *[f"- {x}" for x in LIMITS_4_9],
        "",
        "Section 12:",
        "",
        *[f"- {x}" for x in LIMITS_12],
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the Phase 5 evaluation report (offline).")
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise ReportRefused(f"{args.out} exists; reports are never overwritten (use --out)")
        data = load_inputs(INPUTS)
        text = build_report(data, INPUTS)
    except ReportRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
