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
from collections import Counter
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


def _interval(entry: Mapping[str, Any], *, mean: bool = False) -> str:
    """A bootstrapped figure. A pooled rate shows its counts; a mean of per-topic values
    (`mean=True`) shows no fraction, since its numerator is a sum of values, not a count."""
    if entry.get("value") is None:
        return "not measured"
    seed = f"seed {entry.get('seed')}"
    if entry.get("resamples") is not None:
        seed += f", {entry['resamples']} resamples"
    if mean:
        return (
            f"{_fmt(entry['value'])} [{_fmt(entry['low'])}, {_fmt(entry['high'])}] "
            f"(mean of {entry['topics']} topics, {seed})"
        )
    return (
        f"{_fmt(entry['value'])} [{_fmt(entry['low'])}, {_fmt(entry['high'])}] "
        f"({_fmt(entry['numerator'], 0)}/{_fmt(entry['denominator'], 0)}, "
        f"{entry['topics']} topics, {seed})"
    )


def _built(result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [t for t in result.get("topics", []) if t.get("checks")]


def _state(check: Mapping[str, Any] | None) -> str:
    if check is None:
        return "-"
    return {True: "pass", False: "FAIL", None: "n/a"}[check.get("passed")]


def _every(by_check: Mapping[str, Any], check: str, built: int) -> tuple[str, str]:
    """A check's recorded counts and the section 12 "every landscape" reading of them."""
    row = by_check.get(check)
    if not row:
        return "not in the result file", "not in the result file"
    passed, failed = row.get("passed", 0), row.get("failed", 0)
    na = row.get("not_applicable", 0)
    reading = f"{check} passed {passed}, failed {failed}, not applicable {na} of {built} built"
    if failed:
        return reading, "missed"
    if passed == built and built > 0:
        return reading, "met"
    return reading, "not determinable from the result file"


def s12_summary(result: Mapping[str, Any]) -> dict[str, Any]:
    """S12 from the per-topic `s12` records (it is not in `summary.structural.by_check`)."""
    built = _built(result)
    records = {t["topic"]: t.get("s12") for t in built}
    passed = [k for k, v in records.items() if v is not None and v.get("passed") is True]
    failed = {
        k: list(v.get("failures", []))
        for k, v in records.items()
        if v is not None and v.get("passed") is False
    }
    missing = [k for k, v in records.items() if v is None]
    reused = sum(
        1 for v in records.values() if v is not None and v.get("details", {}).get("reused")
    )
    return {
        "built": len(built),
        "passed": len(passed),
        "failed": failed,
        "missing": missing,
        "reused": reused,
    }


def s12_line(result: Mapping[str, Any]) -> str:
    s = s12_summary(result)
    failing = "; ".join(f"{k}: {', '.join(v) or 'no failure text'}" for k, v in s["failed"].items())
    line = (
        f"- S12 re-run (read from the per-topic `s12` records, not from the summary): "
        f"passed {s['passed']}, failed {len(s['failed'])} of {s['built']} built; "
        f"reused the current landscape {s['reused']}"
    )
    if failing:
        line += f"; failing: {failing}"
    if s["missing"]:
        line += f"; no `s12` record: {', '.join(s['missing'])}"
    return line


def _s12_verdict(result: Mapping[str, Any]) -> tuple[str, str]:
    s = s12_summary(result)
    reading = f"S12 passed {s['passed']}, failed {len(s['failed'])} of {s['built']} built"
    if s["failed"]:
        return reading, "missed"
    if s["missing"] or s["built"] == 0:
        return reading, "not determinable from the result file"
    return reading, "met"


def _planted_notes(result: Mapping[str, Any]) -> dict[str, list[str]]:
    """The recorded reasons (`detail`) of the cases that were not applicable, per type."""
    notes: dict[str, list[str]] = {}
    for case in result.get("planted", []):
        if case.get("applicable") is False:
            detail = case.get("detail") or "no reason recorded"
            bucket = notes.setdefault(case["type"], [])
            if detail not in bucket:
                bucket.append(detail)
    return notes


def fallback_usage(result: Mapping[str, Any]) -> dict[str, Any]:
    """Counts read from the stored documents of the B0 builds (no new figure)."""
    label_source: Counter[str] = Counter()
    basis: Counter[str] = Counter()
    overview: Counter[str] = Counter()
    events: Counter[str] = Counter()
    coverage_requests = 0
    themes = 0
    docs = 0
    for topic in _built(result):
        dto = topic.get("dto")
        if not dto:
            continue
        docs += 1
        for theme in dto.get("themes", []):
            themes += 1
            label_source[str(theme.get("label_source"))] += 1
            basis[str(theme.get("fallback_basis") or "none")] += 1
        overview[str(dto.get("overview_source"))] += 1
        llm = dto.get("coverage", {}).get("llm", {}) or {}
        coverage_requests += int(llm.get("requests") or 0)
        for event in llm.get("events", []) or []:
            events[f"{event.get('section')}/{event.get('kind')}"] += 1
    b0_requests = sum(int(t.get("requests") or 0) for t in result.get("topics", []))
    return {
        "documents": docs,
        "themes": themes,
        "label_source": dict(sorted(label_source.items())),
        "fallback_basis": dict(sorted(basis.items())),
        "overview_source": dict(sorted(overview.items())),
        "b0_requests": b0_requests,
        "coverage_requests": coverage_requests,
        "events": dict(sorted(events.items())),
        "all_fallback": themes > 0 and set(label_source) == {"fallback"},
        "all_template": docs > 0 and set(overview) == {"template"},
    }


def _fallback_section(result: Mapping[str, Any]) -> list[str]:
    f = fallback_usage(result)
    logged: Counter[str] = Counter(str(r.get("purpose")) for r in result.get("requests", []))
    lines = [
        "## Labels, overviews and requests in the B0 builds (read from the stored documents)",
        "",
        f"- landscapes {f['documents']}, themes {f['themes']}",
        f"- themes per `label_source`: {f['label_source']}",
        f"- themes per `fallback_basis`: {f['fallback_basis']}",
        f"- overviews per `overview_source`: {f['overview_source']}",
        f"- B0 requests (sum of the per-topic `requests`): {f['b0_requests']}; requests in the "
        f"documents' `coverage.llm.requests`: {f['coverage_requests']}; coverage events "
        f"(section/kind): {f['events']}",
        "- B0's provider is the stand-in that refuses every request (section 6.3), so all "
        f"{f['b0_requests']} B0 requests were refused; the request records carry no reply "
        "status of their own.",
    ]
    if f["all_fallback"] and f["all_template"]:
        lines.append(
            "- Every shown label is therefore a deterministic fallback and every overview a "
            "template: **real model-written labels and overviews were not evaluated**."
        )
    else:
        lines.append(
            "- Not every shown label is a fallback or not every overview a template: see the "
            "counts above."
        )
    lines += [
        f"- requests logged across every zero-spend step (B0 builds, re-runs, S14, planted), by "
        f"purpose: {dict(sorted(logged.items()))}",
        "",
        "### Open problems per topic (Diagnostic, no verdict)",
        "",
        "| Topic | Open problems shown | Largest group frequency | Limitations | Share of "
        "limitations grouped (S8) | Groups of size 2+ |",
        "|---|---|---|---|---|---|",
    ]
    for topic in _built(result):
        problems = (topic.get("dto") or {}).get("open_problems", []) or []
        s8 = topic["checks"].get("S8", {}).get("details", {})
        largest = max((int(p.get("frequency", 0)) for p in problems), default=None)
        lines.append(
            f"| {topic['topic']} | {len(problems)} | {_fmt(largest)} | "
            f"{_fmt(s8.get('limitations'))} | {_fmt(s8.get('share_grouped'))} | "
            f"{_fmt(s8.get('groups_size_2_plus'))} |"
        )
    return lines


def worst_case_logged(result: Mapping[str, Any], topic: Mapping[str, Any]) -> float | None:
    """The landscape worst case by section 8's definition (largest requests seen in B0 and in
    the planted builds), from the recorded request sizes. The scoring run recorded
    `landscape_worst_inr` from the topic's B0 requests only (section 17, 2026-11-17); this applies
    the same `metrics.landscape_worst_inr` to every request logged for the topic (B0 builds,
    re-run, S14 and planted builds), with the INR rate implied by the recorded figure. None when a
    value it needs is not in the result file."""
    recorded = topic.get("landscape_worst_inr")
    slug = (topic.get("prepared") or {}).get("slug")
    count = int(topic.get("requests") or 0)
    if recorded is None or not slug or count == 0:
        return None
    logged = [r for r in result.get("requests", []) if r.get("fixture_key") == slug]
    # B0 (workspace a) is the first build of the topic, so its requests are logged first.
    per_usd = metrics.landscape_worst_inr(logged[:count], 1.0)
    if not per_usd:
        return None
    return metrics.landscape_worst_inr(logged, float(recorded) / per_usd)


def _m9(
    result: Mapping[str, Any], spend: Sequence[Mapping[str, Any]], phase4_run: str
) -> tuple[str, str]:
    """Section 12's M9 rule read off the per-topic upper bounds (extraction + worst case),
    with the recorded worst case and with section 8's definition of it."""
    scoped = [t for t in result.get("topics", []) if t.get("group") == "in_scope"]
    if not scoped:
        return "no in-scope topic in the result file", "not determinable from the result file"
    readings: list[str] = []
    over: set[str] = set()
    missing: set[str] = set()
    for name, worst in (
        ("recorded worst case (B0 requests)", lambda t: t.get("landscape_worst_inr")),
        (
            "section 8 worst case (every request logged for the topic: B0, S14, planted)",
            lambda t: worst_case_logged(result, t),
        ),
    ):
        bounds = {
            t["topic"]: metrics.cost_bound(extraction_cost(spend, phase4_run, t["topic"]), worst(t))
            for t in scoped
        }
        missing |= {k for k, b in bounds.items() if b.get("bound_inr") is None}
        over |= {
            k
            for k, b in bounds.items()
            if b.get("bound_inr") is not None and not b["within_target"]
        }
        known = [b["bound_inr"] for b in bounds.values() if b.get("bound_inr") is not None]
        readings.append(
            f"with the {name}: bound on {len(known)} of {len(scoped)} in-scope topics, largest "
            f"{_fmt(max(known, default=None), 2)} INR"
        )
    reading = "upper bound = recorded extraction + landscape worst case; " + "; ".join(readings)
    if over:
        return reading + f"; over 15 INR: {', '.join(sorted(over))}", "missed"
    if missing:
        return (
            reading + f"; no bound for: {', '.join(sorted(missing))}",
            "not measured for those topics",
        )
    return (
        reading + "; every in-scope topic <= 15 INR under both",
        "met as an upper bound (without P2)",
    )


def _fallback_verdict(planted: Mapping[str, Any], types: Sequence[str]) -> str:
    """Section 12's fallback rule needs the application tests too, which the file lacks."""
    unexercised = [t for t in types if planted.get(t, {}).get("applicable", 0) == 0]
    wrong = [
        t
        for t in types
        if planted.get(t, {}).get("applicable", 0) > 0
        and planted[t]["as_expected"] != planted[t]["applicable"]
    ]
    if wrong:
        return f"missed: {', '.join(wrong)} not handled as expected"
    if unexercised:
        return (
            f"not verified: {', '.join(unexercised)} not exercised on these topics (or not in "
            "the result file); application test results are not in the result file"
        )
    return "not determinable from the result file (application tests)"


def _verdicts(
    result: Mapping[str, Any],
    paid: Mapping[str, Any] | None,
    spend: Sequence[Mapping[str, Any]],
    phase4_run: str,
) -> list[str]:
    summary = result.get("summary", {})
    structural = summary.get("structural", {})
    by_check = structural.get("by_check", {})
    n = len(_built(result))
    mean = structural.get("S3_mean_silhouette_in_scope", {})
    planted = summary.get("planted", {})
    without_p2 = paid is None

    def every(check: str, suffix: str = "") -> tuple[str, str]:
        reading, verdict = _every(by_check, check, n)
        return reading, verdict + (suffix if verdict == "met" else "")

    def planted_reading(types: Sequence[str]) -> str:
        parts = []
        for t in types:
            row = planted.get(t)
            if row is None:
                parts.append(f"{t} not in the result file")
            elif row["applicable"] == 0:
                parts.append(f"{t} not exercised on these topics")
            else:
                parts.append(f"{t} {row['as_expected']}/{row['applicable']} as expected")
        return "; ".join(parts)

    s11_passed, s11_compared = summary.get("S11_passed"), summary.get("S11_compared")
    s14_passed, s14_cases = summary.get("S14_passed"), summary.get("S14_cases")
    s13_reading, s13_verdict = _every(by_check, "S13", n)
    s15 = result.get("S15")
    fallbacks = ["P2", "P7", "P13", "P14", "P15"]
    rows: list[tuple[str, str, str]] = [
        (
            "4 to 8 themes per topic",
            f"S1 share in range {_interval(structural.get('S1_share_in_range_all_built', {}))}",
            str(structural.get("S1_verdict", "not in the result file")),
        ),
        ("Coherent themes (17.1)", "none", "not measured (P6-D1)"),
        (
            "Silhouette >= 0.20",
            f"S3 mean {_interval(mean, mean=True)}",
            str(mean.get("verdict", "not in the result file")),
        ),
        ("No singleton themes", *every("S2")),
        (
            "Label vocabulary violation rate <= 0.10",
            "M1" if not without_p2 else "M1 needs P2",
            "see Model replies below" if not without_p2 else "not measured (P2 not run)",
        ),
        (
            "Citation validity 1.00",
            *every("S4", ", on template overviews only" if without_p2 else ""),
        ),
        ("Factual consistency >= 0.90", "none", "not measured (P6-D1)"),
        (
            "Both fallbacks implemented and tested",
            f"planted {planted_reading(fallbacks)}; application test results not in the "
            "result file",
            _fallback_verdict(planted, fallbacks),
        ),
        ("Coverage statement accurate", *every("S10")),
        (
            "Assembler transactional",
            f"{s13_reading}; S14 {s14_passed} of {s14_cases} cases; application test "
            "results not in the result file",
            "missed"
            if s13_verdict == "missed" or (s14_cases and s14_passed != s14_cases)
            else "not determinable from the result file (application tests)",
        ),
        ("Re-run makes 0 calls, no new version", *_s12_verdict(result)),
        (
            "Deterministic output",
            f"S11 passed {s11_passed} of {s11_compared} compared, {n} built",
            "met"
            if s11_compared and s11_passed == s11_compared == n
            else "missed"
            if s11_compared and s11_passed != s11_compared
            else "not determinable from the result file",
        ),
        ("Open problems cited, never generated", *every("S8")),
        ("Timeline correct, no missing years", *every("S9")),
        (
            "Shown model text is plain",
            f"S18 by check {by_check.get('S18')}",
            str(structural.get("S18_verdict", "not in the result file"))
            + (
                ", on fallback labels and template overviews only"
                if without_p2 and structural.get("S18_verdict") == "met"
                else ""
            ),
        ),
        (
            "Usable flags match C3",
            f"S19 by check {by_check.get('S19')}",
            str(structural.get("S19_verdict", "not in the result file")),
        ),
        (
            "Abstention below 6 usable papers",
            f"S15 {len((s15 or {}).get('details', {}).get('cases', []))} cases",
            "not in the result file" if s15 is None else "met" if s15.get("passed") else "missed",
        ),
        ("Cost per new topic <= 15 INR (M9)", *_m9(result, spend, phase4_run)),
        ("Latency <= 5 min p50", "none end to end", "not measured in Phase 6"),
        ("Overview useful / saves a week", "none", "not measured (P6-D1)"),
    ]
    lines = [
        "## Section 12 targets (readings of the recorded results)",
        "",
        "Each verdict applies the section 12 rule to the check results already in the result "
        "file; nothing is recomputed. Where the rule needs something the file does not hold, "
        "that is said.",
        "",
        "| Target | Reading from the result file | Verdict |",
        "|---|---|---|",
    ]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    return lines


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
        'S12 is read from each topic\'s `s12` record (it is not in the summary). "M9 bound" uses '
        "the run's recorded `landscape_worst_inr`, computed from the topic's B0 requests only; "
        "the next column uses section 8's definition (largest requests seen in B0 and in the "
        "planted builds), from the recorded sizes of every request logged for the topic (B0, "
        "S14 and planted builds; S14 can only raise it) (section 17, 2026-11-17).",
        "",
        "| Topic | Group | Usable | Outcome | Themes | Silhouette | S12 | Failed checks "
        "| M9 bound (INR) | M9 bound, section 8 worst case (INR) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for topic in result.get("topics", []):
        checks = topic.get("checks", {})
        failed = [k for k, v in checks.items() if v["passed"] is False]
        s12 = topic.get("s12")
        if s12 is not None and s12.get("passed") is False:
            failed.append("S12")
        s1 = checks.get("S1", {}).get("details", {})
        s3 = checks.get("S3", {}).get("details", {})
        outcome = "landscape" if checks else (topic.get("error") or {}).get("type", "-")
        extraction = extraction_cost(spend, phase4_run, topic["topic"])
        bound = metrics.cost_bound(extraction, topic.get("landscape_worst_inr"))
        bound8 = metrics.cost_bound(extraction, worst_case_logged(result, topic))
        lines.append(
            f"| {topic['topic']} | {topic['group']} | {_fmt(topic.get('usable'))} | {outcome} | "
            f"{_fmt(s1.get('themes'))} | {_fmt(s3.get('evaluator'))} | "
            f"{_state(s12) if checks else '-'} | {', '.join(failed) or 'none'} | "
            f"{_fmt(bound.get('bound_inr'), 2)} | {_fmt(bound8.get('bound_inr'), 2)} |"
        )
    mean = structural.get("S3_mean_silhouette_in_scope", {})
    scoped = [
        t["checks"]["S3"]["details"].get("evaluator")
        for t in _built(result)
        if t.get("group") == "in_scope" and "S3" in t["checks"]
    ]
    at_target = sum(1 for v in scoped if v is not None and v >= float(mean.get("target", 0.2)))
    s13 = {
        t["topic"]: t["checks"]["S13"].get("details", {})
        for t in _built(result)
        if "S13" in t["checks"]
    }
    s15_cases = result.get("S15", {}).get("details", {}).get("cases", [])
    s11_failed = [k for k, v in result.get("S11", {}).items() if not v.get("passed")]
    slugs = {
        (t.get("prepared") or {}).get("slug"): t["topic"]
        for t in result.get("topics", [])
        if t.get("prepared")
    }
    s14_slugs = list(
        dict.fromkeys(str(c.get("case", "")).split(":")[0] for c in result.get("S14", []))
    )
    s14_topics = ", ".join(f"{slugs.get(x, x)} ({x})" for x in s14_slugs) or "none"
    only_fallback = ", on fallback labels and template overviews only"
    lines += [
        "",
        "## Structural checks",
        "",
        f"- by check (passed / failed / not applicable): {structural.get('by_check')}",
        s12_line(result),
        f"- S1 4 to 8 themes: {structural.get('S1_verdict')}; share in range "
        f"{_interval(structural.get('S1_share_in_range_all_built', {}))}",
        f"- S18 shown model text is plain: {structural.get('S18_verdict')}"
        + (only_fallback if paid is None and structural.get("S18_verdict") == "met" else ""),
        f"- S4 citation validity: by check {structural.get('by_check', {}).get('S4')}"
        + (", on template overviews only" if paid is None else ""),
        f"- S19 usable flags: {structural.get('S19_verdict')}",
        f"- S3 mean silhouette (in scope): {_interval(mean, mean=True)}; target 0.20: "
        f"{mean.get('verdict')} ({mean.get('note')}); in-scope topics at or above 0.20: "
        f"{at_target} of {len(scoped)} (per-topic silhouettes in the table above)",
        f"- S11 determinism: {summary.get('S11_passed')} of {summary.get('S11_compared')}"
        + (f"; failing: {', '.join(s11_failed)}" if s11_failed else ""),
        f"- S13 versions and scoped edges per topic (one current version each, from S13's "
        f"details): {s13}",
        f"- S14 transactionality on this split's topics {s14_topics}: "
        f"{summary.get('S14_passed')} of {summary.get('S14_cases')}"
        + (
            " (the protocol defines S14 on 3 development topics; those cases are in the "
            "development scoring result, not in this file; these held-out cases are additional, "
            "section 17, 2026-11-17)"
            if split == "heldout"
            else ""
        )
        + ": "
        + "; ".join(
            f"{c.get('case')} {'passed' if c.get('passed') else 'failed'}"
            for c in result.get("S14", [])
        ),
        f"- S16 `data/out` file equals the reload: by check "
        f"{structural.get('by_check', {}).get('S16', 'not in the result file')}",
        f"- S15 abstention: {'passed' if result.get('S15', {}).get('passed') else 'failed'} "
        f"{result.get('S15', {}).get('failures')}",
        f"- B0 latency (diagnostic): {summary.get('latency_b0')}",
        "",
        "### S15 cases",
        "",
        "| Topic | Group | Usable | Error | Typed | Requests added | Landscapes added |",
        "|---|---|---|---|---|---|---|",
        *(
            f"| {c.get('topic_id')} | {c.get('group')} | {_fmt(c.get('usable'))} | "
            f"{_fmt(c.get('error_type'))} | {c.get('typed')} | {c.get('requests_added')} | "
            f"{c.get('landscapes_added')} |"
            for c in s15_cases
        ),
        "",
        "## Planted errors (Diagnostic of the safety net)",
        "",
        "| Type | Cases | Applicable | As expected | Share | Expected caught | Note |",
        "|---|---|---|---|---|---|---|",
    ]
    notes = _planted_notes(result)
    for type_, row in summary.get("planted", {}).items():
        reasons = "; ".join(notes.get(type_, [])) or "no reason recorded"
        if row["applicable"] == 0:
            as_expected, share = "-", "-"
            note = f"**not exercised on these topics** ({reasons})"
        else:
            as_expected, share = str(row["as_expected"]), _fmt(row["share_as_expected"])
            skipped = row["cases"] - row["applicable"]
            note = f"{skipped} cases not applicable ({reasons})" if skipped else ""
        lines.append(
            f"| {type_} | {row['cases']} | {row['applicable']} | {as_expected} | {share} | "
            f"{'yes' if row['expected_caught'] else 'no'} | {note} |"
        )
    lines += [
        "",
        "Behaviour shown only by application unit tests is not counted here.",
        "",
        *_fallback_section(result),
        "",
        *_verdicts(result, paid, spend, phase4_run),
        "",
        "## Model replies (section 6.1)",
        "",
    ]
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
