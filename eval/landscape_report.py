"""The Phase 6 report, rebuilt offline from a scoring run's `result.json`.

    python -m eval.landscape_report <result.json> [--paid <paid-score result.json>] [--yes]

It reads only recorded files (the scoring result, the optional P2 scoring result and Phase 4's
spend ledger for the extraction side of M9) and writes `report.md` beside the result. Every
figure carries its evidence level; nothing is reported as verified (P6-D1, P6-D2).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval import landscape_metrics as metrics  # noqa: E402
from eval.topic_runner import EVAL_ROOT  # noqa: E402

PHASE4_SPEND = EVAL_ROOT / "spend.json"
NOT_MEASURED = (
    "Not measured (P6-D1): coherent themes, accurate overview, citation correctness, "
    "factual consistency, real open problems, usefulness."
)


def extraction_cost(spend: Sequence[Mapping[str, Any]], run_id: str, topic_id: str) -> float | None:
    """A topic's recorded Phase 4 extraction cost, unknown costs at their worst case."""
    rows = [e for e in spend if e.get("run_id") == run_id and e.get("topic_id") == topic_id]
    if not rows:
        return None
    return sum(float(e["known_inr"]) + float(e["unknown_worst_inr"]) for e in rows)


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _interval(entry: Mapping[str, Any]) -> str:
    if entry.get("value") is None:
        return "not measured"
    return (
        f"{_fmt(entry['value'])} [{_fmt(entry['low'])}, {_fmt(entry['high'])}] "
        f"({_fmt(entry['numerator'], 0)}/{_fmt(entry['denominator'], 0)}, "
        f"{entry['topics']} topics, seed {entry.get('seed')})"
    )


def render(
    result: Mapping[str, Any],
    *,
    paid: Mapping[str, Any] | None = None,
    spend: Sequence[Mapping[str, Any]] = (),
    phase4_run: str = "test-1",
) -> str:
    split = result.get("split", "?")
    summary = result.get("summary", {})
    structural = summary.get("structural", {})
    lines = [
        "# Phase 6 evaluation report "
        f"({'held-out, scored once' if split == 'heldout' else 'DEVELOPMENT'})",
        "",
        "Evidence levels: no figure here is verified (other papers) or provisional; structural "
        "checks are structural verdicts under Diagnostic; rates are Diagnostic.",
        "",
        NOT_MEASURED,
        "",
    ]
    if summary.get("reply_codec_provisional"):
        lines += [
            "**The planted-error reply codec is provisional** (the label_v1 / overview_v1 "
            "output schemas are not in the contract): planted results below measure the codec "
            "as much as the validators and are not reported as findings.",
            "",
        ]
    if split != "heldout":
        lines += ["Development data only: no figure here is a held-out result.", ""]
    system = result.get("system", {})
    lines += [
        "## System",
        "",
        f"- commit {system.get('git', {}).get('commit')}, tracked changes "
        f"{len(system.get('git', {}).get('tracked_changes', []))}",
        f"- landscape model {system.get('landscape_model')}, max_tokens "
        f"{system.get('landscape_max_tokens')}, effort {system.get('landscape_effort')}",
        f"- prompts {system.get('prompts_sha256')}",
        f"- seeds {system.get('seeds')}",
        f"- snapshots {system.get('snapshots')}",
        "",
        "## Per topic (zero-spend build B0)",
        "",
        "| Topic | Group | Usable | Outcome | Themes | Silhouette | Failed checks "
        "| M9 bound (INR) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for topic in result.get("topics", []):
        checks = topic.get("checks", {})
        failed = [k for k, v in checks.items() if v["passed"] is False]
        s1 = checks.get("S1", {}).get("details", {})
        s3 = checks.get("S3", {}).get("details", {})
        outcome = "landscape" if checks else (topic.get("error") or {}).get("type", "-")
        bound = metrics.cost_bound(
            extraction_cost(spend, phase4_run, topic["topic"]), topic.get("landscape_worst_inr")
        )
        lines.append(
            f"| {topic['topic']} | {topic['group']} | {_fmt(topic.get('usable'))} | {outcome} | "
            f"{_fmt(s1.get('themes'))} | {_fmt(s3.get('evaluator'))} | "
            f"{', '.join(failed) or 'none'} | {_fmt(bound.get('bound_inr'), 2)} |"
        )
    mean = structural.get("S3_mean_silhouette_in_scope", {})
    lines += [
        "",
        "## Structural checks",
        "",
        f"- by check (passed / failed / not applicable): {structural.get('by_check')}",
        f"- S1 4 to 8 themes: {structural.get('S1_verdict')}; share in range "
        f"{_interval(structural.get('S1_share_in_range_all_built', {}))}",
        f"- S18 shown model text is plain: {structural.get('S18_verdict')}",
        f"- S19 usable flags: {structural.get('S19_verdict')}",
        f"- S3 mean silhouette (in scope): {_interval(mean)}; target 0.20: {mean.get('verdict')} "
        f"({mean.get('note')})",
        f"- S11 determinism: {summary.get('S11_passed')} of {summary.get('S11_compared')}",
        f"- S14 transactionality: {summary.get('S14_passed')} of {summary.get('S14_cases')}",
        f"- S15 abstention: {'passed' if result.get('S15', {}).get('passed') else 'failed'} "
        f"{result.get('S15', {}).get('failures')}",
        f"- B0 latency (diagnostic): {summary.get('latency_b0')}",
        "",
        "## Planted errors (Diagnostic of the safety net)",
        "",
        "| Type | Cases | Applicable | As expected | Share | Expected caught |",
        "|---|---|---|---|---|---|",
    ]
    for type_, row in summary.get("planted", {}).items():
        lines.append(
            f"| {type_} | {row['cases']} | {row['applicable']} | {row['as_expected']} | "
            f"{_fmt(row['share_as_expected'])} | {'yes' if row['expected_caught'] else 'no'} |"
        )
    lines += ["", "## Model replies (section 6.1)", ""]
    if paid is None:
        lines += [
            "Paid step P2 not run: raw vocabulary violation, retry, fallback, strip and template "
            "rates on real replies, real landscape cost and latency are **not measured**; "
            "citation validity is reported on template overviews only; every label shown in the "
            "held-out builds is a fallback label.",
        ]
    else:
        rates = paid.get("rates_in_scope", {})
        for key, value in rates.items():
            if isinstance(value, Mapping) and "value" in value:
                verdict = f"; verdict {value['verdict']}" if "verdict" in value else ""
                lines.append(f"- {key}: {_interval(value)}{verdict}")
        lines.append(f"- M7 events: {rates.get('M7_events')}")
        lines.append(f"- M10 latency: {paid.get('M10_latency')}")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the Phase 6 report offline.")
    parser.add_argument("result", type=Path)
    parser.add_argument("--paid", type=Path)
    parser.add_argument("--phase4-run", default="test-1")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)
    out = args.result.parent / "report.md"
    print(f"report from {args.result} -> {out}")
    if not args.yes:
        print("nothing written: re-run with --yes", file=sys.stderr)
        return 2
    result = json.loads(args.result.read_text(encoding="utf-8"))
    paid = json.loads(args.paid.read_text(encoding="utf-8")) if args.paid else None
    spend = json.loads(PHASE4_SPEND.read_text(encoding="utf-8")) if PHASE4_SPEND.exists() else []
    out.write_text(
        render(result, paid=paid, spend=spend, phase4_run=args.phase4_run), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
