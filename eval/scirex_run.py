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
