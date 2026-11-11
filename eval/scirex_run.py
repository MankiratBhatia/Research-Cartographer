"""Run our extractor on the sampled SciREX documents (protocol step 9). Network and paid.

The real extractor (prompt, client, repair ladder, grounding) on each document's rebuilt title
and abstract, with no database: results are written to the run's folder. It shares the topic
runner's safeguards: the protocol-wide spend ledger and cap, and recordings of every model reply
(replayable) and every reserved worst case.

    data/eval/runs/<run-id>/
        record.json          system record and the sampled document ids (calibration, held-out)
        replies/...          every model reply, in the fixture format
        reservations.jsonl   every request's reserved worst-case cost
        results.jsonl        per document: status and the shown claims with their quotes
"""

from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.extraction.extractor import (  # noqa: E402
    Extracted,
    ExtractionResult,
    Extractor,
    PaperText,
)
from app.extraction.grounding import GroundedInsight  # noqa: E402
from app.extraction.runner import ExtractionRunner  # noqa: E402
from app.llm.client import LLMClient  # noqa: E402
from app.llm.ledger import BudgetPolicy, InMemoryLedger  # noqa: E402
from app.llm.prompts.registry import extraction_prompt  # noqa: E402
from app.llm.providers import Provider, make_provider  # noqa: E402
from eval.insight_metrics import ShownClaim  # noqa: E402
from eval.scirex import Document, ScoredDoc  # noqa: E402
from eval.topic_runner import (  # noqa: E402
    CAP_INR,
    EVAL_ROOT,
    EvalSafetyError,
    RecordingLedger,
    RecordingProvider,
    RunPaths,
    SpendLedger,
    _now,
    system_record,
)

SINGLE = ("problem", "method_name", "method_summary", "novelty_claim")
LISTS = ("contributions", "techniques", "tasks", "datasets", "limitations", "builds_on")
REQUESTS_PER_DOCUMENT = 4  # a ceiling: two logical calls each, with room for retries


def shown_from(insight: GroundedInsight) -> tuple[ShownClaim, ...]:
    """The claims a user would be shown: none unless the insight is usable."""
    if not insight.usable:
        return ()
    quotes: dict[str, list[str]] = {}
    for span in insight.spans:
        quotes.setdefault(span.field, []).append(span.quote)
    claims: list[ShownClaim] = []
    for name in SINGLE:
        value = getattr(insight, name)
        if value is not None:
            claims.append(ShownClaim(name, value, tuple(quotes.get(name, ()))))
    for name in LISTS:
        for i, text in enumerate(getattr(insight, name)):
            claims.append(ShownClaim(name, text, tuple(quotes.get(f"{name}[{i}]", ()))))
    for i, metric in enumerate(insight.metrics):
        claims.append(
            ShownClaim(
                "metrics", f"{metric.name}: {metric.value}", tuple(quotes.get(f"metrics[{i}]", ()))
            )
        )
    return tuple(claims)


async def extract_documents(
    calibration: Sequence[Document],
    heldout: Sequence[Document],
    *,
    run_id: str,
    settings: Settings,
    provider: Provider | None = None,
    root: Path = EVAL_ROOT,
    spend_path: Path | None = None,
    cap_inr: float = CAP_INR,
    llm_sleep: Callable[[float], Awaitable[None]] | None = None,
    extra_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract every document once; return a summary. The batch may spend at most what is left
    under the protocol-wide cap, enforced by its own ledger before each request."""
    if settings.usd_to_inr is None:
        raise EvalSafetyError("USD_TO_INR must be set: spending is capped in INR")
    if not run_id or "/" in run_id or run_id.startswith("."):
        raise EvalSafetyError(f"unusable run id {run_id!r}")
    paths = RunPaths(root / "runs" / run_id)
    if paths.root.exists():
        raise EvalSafetyError(f"run {run_id} already exists")
    paths.root.mkdir(parents=True)
    documents = [*calibration, *heldout]
    record = {
        "run_id": run_id,
        "created_at": _now(),
        **system_record(settings),
        "source": "scirex",
        "calibration_ids": [d.doc_id for d in calibration],
        "heldout_ids": [d.doc_id for d in heldout],
        **(extra_record or {}),
    }
    paths.record.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    spend = SpendLedger(spend_path or root / "spend.json", cap_inr)
    remaining = spend.remaining()
    if remaining <= 0:
        raise EvalSafetyError(f"no budget left under the INR {cap_inr:.2f} cap")
    policy = BudgetPolicy(
        max_requests=REQUESTS_PER_DOCUMENT * max(1, len(documents)),
        max_cost_inr=remaining,
        usd_to_inr=settings.usd_to_inr,
    )
    ledger = InMemoryLedger(policy)
    recording = RecordingProvider(provider or make_provider(settings), paths.replies)
    client_ledger = RecordingLedger(ledger, paths.reservations)
    client = (
        LLMClient(recording, client_ledger, concurrency=settings.llm_concurrency)
        if llm_sleep is None
        else LLMClient(
            recording, client_ledger, concurrency=settings.llm_concurrency, sleep=llm_sleep
        )
    )
    extractor = Extractor(
        client,
        extraction_prompt(),
        model=settings.extraction_model,
        effort=settings.extraction_effort,
        max_tokens=settings.extraction_max_tokens,
    )

    def on_result(result: ExtractionResult) -> None:
        if isinstance(result, Extracted):
            status = "ok" if result.insight.usable else "unusable"
            shown = shown_from(result.insight)
        else:
            status, shown = "failed", ()
        line = {
            "doc_id": result.paper_id,
            "status": status,
            "shown": [dataclasses.asdict(c) for c in shown],
        }
        with paths.results.open("a", encoding="utf-8") as out:
            out.write(json.dumps(line) + "\n")

    texts = [PaperText(d.doc_id, d.title, d.abstract) for d in documents]
    try:
        summary = await ExtractionRunner(extractor, concurrency=settings.llm_concurrency).run(
            texts, on_result
        )
    finally:
        known = sum(
            e.outcome.cost_usd
            for e in ledger.entries
            if e.outcome and e.outcome.cost_usd is not None
        )
        unknown = [e for e in ledger.entries if e.outcome is None or e.outcome.cost_usd is None]
        spend.add(
            {
                "run_id": run_id,
                "topic_id": "scirex",
                "stage": "scirex",
                "job_id": run_id,
                "known_inr": policy.to_inr(known),
                "unknown_worst_inr": policy.to_inr(
                    sum(e.reservation.worst_case_usd for e in unknown)
                ),
                "unknown_requests": len(unknown),
                "recorded_at": _now(),
            }
        )
    outcome = {
        "documents": len(documents),
        "delivered": summary.delivered,
        "transport_failed": summary.transport_failed,
        "skipped_budget": summary.skipped_budget,
        "unfinished": summary.unfinished,
        "error": None if summary.error is None else type(summary.error).__name__,
        "requests": len(ledger.entries),
    }
    (paths.root / "summary.json").write_text(json.dumps(outcome, indent=2) + "\n", encoding="utf-8")
    return outcome


def load_scored(
    run_id: str, documents: Sequence[Document], *, root: Path = EVAL_ROOT
) -> list[ScoredDoc]:
    """Pair each sampled document with its shown claims. A document with no result (skipped or
    failed in transport) has nothing shown; it stays in the sample, so recall counts it."""
    paths = RunPaths(root / "runs" / run_id)
    results = {}
    if paths.results.exists():
        for line in paths.results.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            results[entry["doc_id"]] = tuple(
                ShownClaim(c["field"], c["text"], tuple(c["quotes"])) for c in entry["shown"]
            )
    return [ScoredDoc(d, results.get(d.doc_id, ())) for d in documents]


# ------------------------------------------------------------------------ command

RELEASE_DIR = EVAL_ROOT.parent / "eval_external" / "scirex"


def load_release(release_dir: Path) -> tuple[list[Any], int, int]:
    """(documents with a located abstract, documents read, documents dropped)."""
    from eval.scirex import load_jsonl, to_document

    files = sorted(release_dir.rglob("*.jsonl"))
    if not files:
        raise EvalSafetyError(f"no .jsonl files under {release_dir}; download SciREX first")
    raw = [doc for path in files for doc in load_jsonl(path)]
    documents = [d for d in (to_document(r) for r in raw) if d is not None]
    return documents, len(raw), len(raw) - len(documents)


def inspect(release_dir: Path, examples: int = 3) -> str:
    """The format check of protocol step 7, offline: how many abstracts the rule locates, and
    a few rebuilt titles and abstract openings to compare with the papers by eye."""
    documents, read, dropped = load_release(release_dir)
    with_gold = [d for d in documents if d.gold]
    lengths = sorted(len(d.abstract.split()) for d in documents)
    lines = [
        f"documents read {read}; abstract located {len(documents)}; dropped {dropped} "
        f"({dropped / read:.0%})"
        if read
        else "no documents",
        f"with at least one salient entity in the abstract: {len(with_gold)}",
    ]
    if lengths:
        lines.append(
            f"abstract words: min {lengths[0]}, median {lengths[len(lengths) // 2]}, "
            f"max {lengths[-1]}"
        )
    for d in with_gold[:examples]:
        names = ", ".join(f"{e.name} ({e.type})" for e in d.gold[:6])
        lines += ["", f"[{d.doc_id}] {d.title}", f"  {d.abstract[:240]}...", f"  gold: {names}"]
    return "\n".join(lines)


def _calibrate(
    run_id: str, calibration: Sequence[Document], heldout: Sequence[Document], topic_run: str
) -> str:
    """Section 9 on a scored SciREX run and a finished topic run; text for the terminal."""
    from eval.insight_metrics import cue_parts
    from eval.run_report import load_run
    from eval.scirex import correct_datasets_precision

    _, topics, _ = load_run(topic_run)
    parts = cue_parts(topics)
    c = correct_datasets_precision(
        load_scored(run_id, calibration), load_scored(run_id, heldout), parts
    )

    def num(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.3f}"

    def rng(pair: tuple[float, float] | None) -> str:
        return "n/a" if pair is None else f"{pair[0]:.3f}-{pair[1]:.3f}"

    lines = [
        f"calibration items: {c.positives} positive, {c.negatives} negative",
        f"sensitivity {num(c.se)} ({rng(c.se_interval)}), "
        f"specificity {num(c.sp)} ({rng(c.sp_interval)}), "
        f"Youden lower bound {num(c.youden_lower)}",
        f"held-out: sensitivity {num(c.heldout_se)}, specificity {num(c.heldout_sp)}",
        f"our topics ({topic_run}, {len(parts)} with dataset items): cue rate {num(c.cue_rate)}",
    ]
    if c.reported:
        lines.append(
            f"REPORTED (provisional): datasets precision {num(c.estimate)} ({rng(c.interval)})"
        )
    else:
        lines.append("NOT REPORTED; only the flag rate stands, as a diagnostic:")
        lines.extend(f"  - {reason}" for reason in c.reasons)
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import asyncio

    from app.config import get_settings
    from eval.scirex import score_all, select_documents

    parser = argparse.ArgumentParser(description="SciREX evaluation (protocol section 8).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inspect", help="check the release format (offline)")
    extract = sub.add_parser("extract", help="run the extractor on the sample (API, paid)")
    score = sub.add_parser("score", help="score a finished extraction (offline)")
    calibrate = sub.add_parser(
        "calibrate", help="section 9: role-rule correction for datasets on our topics (offline)"
    )
    for command in (extract, score, calibrate):
        command.add_argument("--run-id", required=True)
        command.add_argument("--seed", type=int, required=True)
    calibrate.add_argument("--topic-run", required=True, help="the test run, e.g. test-1")
    extract.add_argument("--yes", action="store_true", help="actually run (the API)")
    parser.add_argument("--release-dir", type=Path, default=RELEASE_DIR)
    args = parser.parse_args(argv)

    try:
        if args.command == "inspect":
            print(inspect(args.release_dir))
            return 0
        documents, _, _ = load_release(args.release_dir)
        calibration, heldout = select_documents(documents, seed=args.seed)
        if args.command == "calibrate":
            print(_calibrate(args.run_id, calibration, heldout, args.topic_run))
            return 0
        if args.command == "score":
            scored = load_scored(args.run_id, [*calibration, *heldout])
            for s in score_all(scored):
                p, r = s.precision, s.recall
                p_text = "n/a" if p.value is None else f"{p.value:.3f} ({p.low:.3f}-{p.high:.3f})"
                r_text = "n/a" if r.value is None else f"{r.value:.3f} ({r.low:.3f}-{r.high:.3f})"
                print(
                    f"{s.field:<12} {s.level:<8} precision {p_text}  recall {r_text}  "
                    f"wrong type {s.wrong_type}, unmatched {s.unmatched}"
                )
            print("\nlevel: verified (other papers): SciREX, 2020 or earlier, abstract only")
            return 0
        spend = SpendLedger(EVAL_ROOT / "spend.json")
        print(
            f"{len(calibration)} calibration + {len(heldout)} held-out documents; "
            f"budget INR {spend.remaining():.2f} of {spend.cap_inr:.2f} left"
        )
        if not args.yes:
            print("\nnothing run: re-run with --yes to extract", file=sys.stderr)
            return 2
        summary = asyncio.run(
            extract_documents(
                calibration,
                heldout,
                run_id=args.run_id,
                settings=get_settings(),
                extra_record={"seed": args.seed},
            )
        )
    except EvalSafetyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
