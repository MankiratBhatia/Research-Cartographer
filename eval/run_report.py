"""Build the metrics report of an evaluation run: `python -m eval.run_report <run-id>`.

Offline: reads only what the runner recorded (record.json, results.jsonl, the model replies,
the run's database and the spend ledger) and writes report.json and report.md into the run's
folder. Every number in it is a **diagnostic** (protocol section 1.1).

Per-paper claim counts are rebuilt by grounding the recorded model reply the extractor accepted,
which is deterministic, and are checked against what the run's database shows; any mismatch
stops the report rather than producing a wrong number.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.extraction.extractor import parse_output  # noqa: E402
from app.extraction.grounding import ground  # noqa: E402
from app.extraction.schemas import ExtractionOutput  # noqa: E402
from app.llm.providers.fixtures import FixtureProvider  # noqa: E402
from app.llm.types import LLMRequest  # noqa: E402
from app.pipeline.rank import query_variants  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.models import Insight, Job, Paper, Topic  # noqa: E402
from eval.insight_metrics import (  # noqa: E402
    OUT_OF_SCOPE_KINDS,
    Estimate,
    PaperRecord,
    ShownClaim,
    TopicRecord,
    cold_cost_estimate,
    cost_range,
    drop_rates_by_field,
    judge,
    known_item,
    metric_rows,
    produced_map,
    quantile,
)
from eval.topic_runner import EVAL_ROOT, RunPaths, SpendLedger, safe_database_url  # noqa: E402

SINGLE_FIELDS = ("problem", "method_name", "method_summary", "novelty_claim")
LIST_FIELDS = (
    "contributions",
    "techniques",
    "tasks",
    "datasets",
    "metrics",
    "limitations",
    "builds_on",
)
UNUSABLE_STOPS = ("refusal", "max_tokens")
REHEARSAL_VERDICT = "not applicable (rehearsal: a local stand-in replaced the model)"
REHEARSAL_NOTE = (
    "REHEARSAL: a local stand-in replaced Claude, so these numbers test the plumbing only and "
    "say nothing about extraction. "
)


class AnalysisError(RuntimeError):
    """The recordings and the database disagree; no report is written."""


# ---------------------------------------------------------------- regrounding


def _replies(replies_dir: Path, prompt_version: str, paper_id: str) -> list[dict[str, Any]]:
    probe = LLMRequest(
        purpose="extract",
        prompt_version=prompt_version,
        model="-",
        system="",
        user="",
        schema={},
        max_tokens=1,
        effort="low",
        paper_id=paper_id,
    )
    path = FixtureProvider(replies_dir).path_for(probe)
    if not path.exists():
        return []
    data: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["responses"]
    return data


def accepted_output(replies: Sequence[dict[str, Any]]) -> tuple[ExtractionOutput | None, bool]:
    """The reply the extractor accepted (the first answer that parsed and was not cut off or
    refused), and whether an earlier answer was rejected (a repair call was needed)."""
    rejected = False
    for entry in replies:
        if "text" not in entry:
            continue  # a provider error: a transport attempt, not an answer
        if entry.get("stop_reason") not in UNUSABLE_STOPS:
            try:
                return parse_output(entry["text"]), rejected
            except ValueError:
                pass
        rejected = True
    return None, rejected


def claim_counts(output: ExtractionOutput) -> dict[str, int]:
    counts = {f: 1 for f in SINGLE_FIELDS if getattr(output, f) is not None}
    counts.update({f: len(getattr(output, f)) for f in LIST_FIELDS if getattr(output, f)})
    return counts


def dropped_counts(dropped_fields: Sequence[str]) -> dict[str, int]:
    # "metrics[i].dataset" is a nulled detail, not a dropped claim (grounding.py).
    return dict(Counter(f.split("[")[0] for f in dropped_fields if not f.endswith(".dataset")))


def shown_claims(insight: Insight) -> tuple[ShownClaim, ...]:
    quotes: dict[str, list[str]] = {}
    for span in insight.spans:
        quotes.setdefault(span.field, []).append(span.quote)
    claims: list[ShownClaim] = []
    for f in SINGLE_FIELDS:
        value = getattr(insight, f)
        if value is not None:
            claims.append(ShownClaim(f, value, tuple(quotes.get(f, ()))))
    for f in LIST_FIELDS:
        for i, item in enumerate(getattr(insight, f) or []):
            text = f"{item['name']}: {item['value']}" if f == "metrics" else item
            claims.append(ShownClaim(f, text, tuple(quotes.get(f"{f}[{i}]", ()))))
    return tuple(claims)


# --------------------------------------------------------------------- loading


# Per-paper sources for which the first run cached no insight (pipeline/extract.py): these
# papers are retried by any later run, so the database may hold a later outcome for them.
FIRST_RUN_INCOMPLETE = ("transport_failed", "skipped_budget", "unfinished")


def _paper_record(
    session: Session,
    row: dict[str, Any],
    *,
    replies_dir: Path,
    prompt_version: str,
    model: str,
) -> PaperRecord:
    paper = session.get(Paper, row["paper_id"])
    if paper is None:
        raise AnalysisError(f"paper {row['paper_id']} is in the results but not the database")
    insight = session.scalar(
        select(Insight).where(
            Insight.paper_id == paper.id,
            Insight.prompt_version == prompt_version,
            Insight.model == model,
        )
    )
    status = insight.status.value if insight is not None else None
    completed_later = False
    if status != row["status"]:
        if row["source"] in FIRST_RUN_INCOMPLETE and row["status"] is None:
            # The first run cached nothing for this paper, so the re-run (or a later topic)
            # retried it and the database holds that later insight. The first run's outcome
            # is what is scored; the later requests show up as re-run requests.
            completed_later = True
            status = None
        else:
            raise AnalysisError(f"{paper.id}: results say {row['status']}, database says {status}")
    shown = shown_claims(insight) if insight is not None and status == "ok" else ()
    unquoted = [c.field for c in shown if not c.quotes]
    if unquoted:
        raise AnalysisError(f"{paper.id}: shown claims with no evidence span: {unquoted}")

    returned = kept = 0
    by_field: dict[str, int] = {}
    dropped: dict[str, int] = {}
    repaired = False
    # A paper completed later has replies from both runs in one recording, which cannot be
    # told apart, so none of them is read for it.
    if row["source"] in ("new", "transport_failed") and not completed_later:
        output, repaired = accepted_output(_replies(replies_dir, prompt_version, paper.id))
        if output is not None and row["source"] == "new":
            grounded = ground(output, title=paper.title, abstract=paper.abstract)
            returned = grounded.claims_returned
            kept = returned - grounded.claims_dropped
            by_field, dropped = claim_counts(output), dropped_counts(grounded.dropped_fields)
            if status == "ok" and kept != len(shown):
                raise AnalysisError(
                    f"{paper.id}: regrounding keeps {kept} claims, the database shows {len(shown)}"
                )
        elif row["source"] == "new" and status != "failed":
            raise AnalysisError(f"{paper.id}: no accepted reply recorded for a {status} insight")
    return PaperRecord(
        paper_id=paper.id,
        title=paper.title,
        abstract=paper.abstract,
        source=row["source"],
        status=status,
        returned=returned,
        kept=kept,
        returned_by_field=by_field,
        dropped_by_field=dropped,
        repaired=repaired,
        shown=shown,
    )


def load_run(
    run_id: str, *, root: Path = EVAL_ROOT
) -> tuple[dict[str, Any], list[TopicRecord], list[dict[str, Any]]]:
    """(the run's record, one TopicRecord per run topic, the topics that were not run)."""
    paths = RunPaths(root / "runs" / run_id)
    if not paths.record.exists() or not paths.results.exists():
        raise AnalysisError(f"run {run_id} has no record or results under {paths.root}")
    record: dict[str, Any] = json.loads(paths.record.read_text(encoding="utf-8"))
    results = {
        r["topic"]["id"]: r
        for r in (json.loads(line) for line in paths.results.read_text().splitlines())
    }
    spend = [e for e in SpendLedger(root / "spend.json").entries() if e["run_id"] == run_id]
    prompt_version = record["prompt_version"]

    topics: list[TopicRecord] = []
    not_run: list[dict[str, Any]] = []
    engine = make_engine(safe_database_url(paths.database, root=root))
    try:
        with Session(engine) as session:
            for spec in record["topics"]:
                result = results.get(spec["id"])
                if result is None or "stopped" in result:
                    reason = "not reached" if result is None else result["stopped"]["reason"]
                    not_run.append({"topic_id": spec["id"], "kind": spec["kind"], "reason": reason})
                    continue
                topics.append(_topic_record(session, spec, result, spend, paths, prompt_version))
    finally:
        engine.dispose()
    return record, topics, not_run


def _topic_record(
    session: Session,
    spec: dict[str, Any],
    result: dict[str, Any],
    spend: list[dict[str, Any]],
    paths: RunPaths,
    prompt_version: str,
) -> TopicRecord:
    ingest = result.get("ingest", {})
    extract = result.get("extract")
    pool: tuple[str, ...] = ()
    variants: tuple[str, ...] = ()
    if ingest:
        job = session.get(Job, _uuid(ingest["job_id"]))
        pool = tuple(job.checkpoint.get("search", {}).get("paper_ids", [])) if job else ()
        topic = session.scalar(select(Topic).where(Topic.slug == ingest["topic_slug"]))
        variants = tuple(query_variants(spec["text"], topic.expanded_queries if topic else ()))
    papers: tuple[PaperRecord, ...] = ()
    if extract is not None:
        papers = tuple(
            _paper_record(
                session,
                row,
                replies_dir=paths.replies,
                prompt_version=prompt_version,
                model=extract["model"],
            )
            for row in extract["rows"]
        )
    charged = [e for e in spend if e["topic_id"] == spec["id"] and e["stage"] == "extract"]
    return TopicRecord(
        topic_id=spec["id"],
        kind=spec["kind"],
        category=spec.get("category"),
        expected=spec.get("expected"),
        error=result["error"]["type"] if "error" in result else None,
        papers=papers,
        pool_ids=pool,
        seed_paper_id=spec.get("seed_paper_id"),
        query_variants=variants,
        cost_known_inr=sum(e["known_inr"] for e in charged),
        cost_unknown_worst_inr=sum(e["unknown_worst_inr"] for e in charged),
        requests=extract["requests"] if extract else 0,
        rerun_requests=result["rerun"]["requests"] if "rerun" in result else None,
        ingest_seconds=ingest.get("seconds"),
        rank_seconds=extract["rank_seconds"] if extract else None,
        extract_seconds=extract["extract_seconds"] if extract else None,
        total_seconds=(ingest.get("seconds", 0.0) + extract["seconds"]) if extract else None,
    )


def _uuid(value: str) -> Any:
    from uuid import UUID

    return UUID(value)


# ---------------------------------------------------------------------- report


def _estimate(e: Estimate) -> dict[str, Any]:
    return asdict(e)


def build_report(
    record: dict[str, Any],
    topics: Sequence[TopicRecord],
    not_run: Sequence[dict[str, Any]],
    *,
    split: str | None = None,
) -> dict[str, Any]:
    specs = {s["id"]: s for s in record["topics"]}
    chosen = [t for t in topics if split is None or specs[t.topic_id]["split"] == split]
    in_scope = [t for t in chosen if t.kind not in OUT_OF_SCOPE_KINDS]
    out_of_scope = [t for t in chosen if t.kind in OUT_OF_SCOPE_KINDS]
    completed = [t for t in chosen if t.completed]
    rehearsal = bool(record.get("rehearsal"))

    def timing(name: str) -> dict[str, float | None]:
        values = [v for t in completed if (v := getattr(t, name)) is not None]
        return {"p50": quantile(values, 0.5), "p95": quantile(values, 0.95), "n": len(values)}

    return {
        "run_id": record["run_id"],
        "split": split or "all",
        "evidence_level": "diagnostic",
        "note": (REHEARSAL_NOTE if rehearsal else "")
        + (
            "Every number here is an automatic diagnostic. None measures whether a claim is "
            "correct; nothing in this report is verified precision on these topics."
        ),
        "system": {
            k: record[k]
            for k in (
                "git",
                "prompt_version",
                "prompt_sha256",
                "extraction_model",
                "extraction_effort",
                "ranking_config_sha256",
            )
        },
        "topics": {
            "run": len(chosen),
            "completed": len(completed),
            "failed": [{"topic_id": t.topic_id, "error": t.error} for t in chosen if t.error],
            "not_run": list(not_run),
        },
        "rehearsal": rehearsal,
        "judgements": [
            {**asdict(j), "verdict": REHEARSAL_VERDICT} if rehearsal else asdict(j)
            for j in judge(in_scope)
        ],
        "metrics": [
            {
                "name": row.name,
                "overall": _estimate(row.overall),
                "worst_kind": row.worst_kind,
                "by_kind": {k: _estimate(e) for k, e in row.by_kind.items()},
                "by_category": {k: _estimate(e) for k, e in row.by_category.items()},
            }
            for row in metric_rows(in_scope)
        ],
        "drop_rate_by_field": {k: _estimate(e) for k, e in drop_rates_by_field(in_scope).items()},
        "cost_inr": [
            {
                "topic_id": t.topic_id,
                "known": cost_range(t)[0],
                "upper": cost_range(t)[1],
                "cold_estimate": cold_cost_estimate(t),
            }
            for t in completed
        ],
        "timings_seconds": {
            name: timing(name)
            for name in ("ingest_seconds", "rank_seconds", "extract_seconds", "total_seconds")
        },
        "known_item": [
            {"topic_id": t.topic_id, "in_pool": hit[0], "rank": hit[1]}
            for t in chosen
            if (hit := known_item(t)) is not None
        ],
        "out_of_scope": {
            "topics": len(out_of_scope),
            "confident_maps": [t.topic_id for t in out_of_scope if produced_map(t)],
        },
        "pool_sizes": {t.topic_id: len(t.pool_ids) for t in chosen},
    }


def _fmt(e: dict[str, Any]) -> str:
    if e["value"] is None:
        return "n/a"
    if e["low"] is None:
        return f"{e['value']:.3f}"
    return f"{e['value']:.3f} ({e['low']:.3f}-{e['high']:.3f})"


def render_markdown(report: dict[str, Any]) -> str:
    system = report["system"]
    lines = [
        (
            f"# REHEARSAL, not evaluation data: run `{report['run_id']}`"
            if report.get("rehearsal")
            else f"# Extraction evaluation: run `{report['run_id']}` ({report['split']})"
        ),
        "",
        f"> {report['note']}",
        "",
        f"Commit `{system['git']['commit']}`, prompt `{system['prompt_version']}`, "
        f"model `{system['extraction_model']}` (effort {system['extraction_effort']}).",
        "",
        f"Topics: {report['topics']['run']} run, {report['topics']['completed']} completed, "
        f"{len(report['topics']['failed'])} failed, {len(report['topics']['not_run'])} not run.",
        "",
        "## Phase 4 targets (automatic part)",
        "",
        "| Target | Verdict | Detail |",
        "|---|---|---|",
        *[f"| {j['target']} | {j['verdict']} | {j['detail']} |" for j in report["judgements"]],
        "",
        "## Metrics (in-scope topics; 95% topic-level bootstrap intervals)",
        "",
        "| Metric | Overall | Worst kind |",
        "|---|---|---|",
    ]
    for m in report["metrics"]:
        worst = m["worst_kind"]
        worst_text = f"{worst}: {_fmt(m['by_kind'][worst])}" if worst else "n/a"
        lines.append(f"| {m['name']} | {_fmt(m['overall'])} | {worst_text} |")
    lines += ["", "## Drop rate by field", "", "| Field | Drop rate |", "|---|---|"]
    lines += [f"| {k} | {_fmt(v)} |" for k, v in report["drop_rate_by_field"].items()]
    lines += ["", "## Cost per topic (INR)", "", "| Topic | Known | Upper | Cold estimate |"]
    lines += ["|---|---|---|---|"]
    for c in report["cost_inr"]:
        cold = "n/a" if c["cold_estimate"] is None else f"{c['cold_estimate']:.2f}"
        lines.append(f"| {c['topic_id']} | {c['known']:.2f} | {c['upper']:.2f} | {cold} |")
    lines += ["", "## Timings (seconds)", "", "| Stage | p50 | p95 | n |", "|---|---|---|---|"]
    for name, t in report["timings_seconds"].items():
        p50 = "n/a" if t["p50"] is None else f"{t['p50']:.1f}"
        p95 = "n/a" if t["p95"] is None else f"{t['p95']:.1f}"
        lines.append(f"| {name} | {p50} | {p95} | {t['n']} |")
    oos = report["out_of_scope"]
    lines += [
        "",
        "## Out-of-scope behaviour",
        "",
        f"{len(oos['confident_maps'])} of {oos['topics']} out-of-scope or nonsense topics produced "
        "a confident map (the system has no abstention yet; protocol section 15).",
    ]
    if report["topics"]["failed"]:
        lines += ["", "## Failed topics", ""]
        lines += [f"- `{f['topic_id']}`: {f['error']}" for f in report["topics"]["failed"]]
    return "\n".join(lines) + "\n"


def write_report(
    run_id: str, *, root: Path = EVAL_ROOT, split: str | None = None
) -> dict[str, Any]:
    record, topics, not_run = load_run(run_id, root=root)
    report = build_report(record, topics, not_run, split=split)
    paths = RunPaths(root / "runs" / run_id)
    suffix = f"-{split}" if split else ""
    (paths.root / f"report{suffix}.json").write_text(
        json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8"
    )
    (paths.root / f"report{suffix}.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report the metrics of an evaluation run.")
    parser.add_argument("run_id")
    parser.add_argument("--split", choices=["pilot", "test"], default=None)
    args = parser.parse_args(argv)
    try:
        write_report(args.run_id, split=args.split)
    except AnalysisError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
