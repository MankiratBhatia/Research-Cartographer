"""Run evaluation topics through the real pipeline (protocol sections 5, 10 and 11).

For each topic: ingest (arXiv), then extract (which ranks, then extracts), then extract again to
check the second run sends zero requests. Everything happens in a separate evaluation database
under data/eval/, never the live one, and everything needed to re-analyse a run offline is
recorded:

    data/eval/runs/<run-id>/
        eval.db              the run's own database (fresh, migrated)
        record.json          the system record: commit, prompt, model, settings, seeds
        arxiv/<topic>/NNNN.json   every arXiv response (url, status, body)
        arxiv_cache/         the run's own arXiv cache, so nothing is served from elsewhere
        replies/<prompt>/<paper>.json   every model reply, in the fixture format (replayable)
        reservations.jsonl   every request's reserved worst-case cost, by ledger row id
        results.jsonl        one line per topic: outcome, timings, requests, cost

Spending is capped across every run of the protocol (`data/eval/spend.json`, protocol section
11): an extraction starts only if the remaining budget covers one job's worst case
(`MAX_COST_INR_PER_JOB`), and each job's own ledger cannot exceed that, so the total can never
pass the cap. Unknown-cost requests are charged at their recorded worst case.

Network and paid: a real run needs explicit approval for each protocol step.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import json
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import BACKEND_DIR, REPO_ROOT, Settings  # noqa: E402
from app.ingestion.arxiv_client import REQUEST_TIMEOUT_SECONDS, ArxivClient  # noqa: E402
from app.llm.client import LLMClient  # noqa: E402
from app.llm.ledger import RequestLedger, Reservation  # noqa: E402
from app.llm.prompts.registry import extraction_prompt  # noqa: E402
from app.llm.providers import Provider, make_provider  # noqa: E402
from app.llm.providers.fixtures import FixtureProvider  # noqa: E402
from app.llm.types import (  # noqa: E402
    AttemptInfo,
    AttemptOutcome,
    LLMRequest,
    ProviderError,
    ProviderReply,
)
from app.ml.embedder import Embedder  # noqa: E402
from app.pipeline.extract import ExtractReport, extract_topic  # noqa: E402
from app.pipeline.ingest import ingest_topic  # noqa: E402
from app.ranking.config import DEFAULT_RANKING_PATH, RankingConfig  # noqa: E402
from app.storage.db import make_engine, resolve_database_url  # noqa: E402
from app.storage.models import LLMCall  # noqa: E402

EVAL_ROOT = REPO_ROOT / "data" / "eval"
LIVE_DATABASE = REPO_ROOT / "data" / "app.db"
CAP_INR = 150.0
SECRET_SETTINGS = ("anthropic_api_key", "s2_api_key")


class EvalSafetyError(RuntimeError):
    """The run would touch something it must never touch (the live database)."""


class BudgetCapReached(RuntimeError):
    """The evaluation-wide budget cannot cover the next job's worst case."""


@dataclass(frozen=True)
class TopicSpec:
    id: str  # stable, file-safe identifier
    text: str  # what a user would type
    kind: (
        str  # seed, or an edge kind (ambiguous, acronym, broad, neighbour, out_of_scope, nonsense)
    )
    split: str  # pilot or test (dev topics are never run here)
    expected: str | None = None  # the expected behaviour, written before running
    category: str | None = None  # the seed paper's scope category (seed topics only)
    seed_paper_id: str | None = None  # the paper the topic was written from (seed topics only)


@dataclass(frozen=True)
class RunPaths:
    root: Path

    @property
    def database(self) -> Path:
        return self.root / "eval.db"

    @property
    def record(self) -> Path:
        return self.root / "record.json"

    @property
    def arxiv(self) -> Path:
        return self.root / "arxiv"

    @property
    def arxiv_cache(self) -> Path:
        return self.root / "arxiv_cache"

    @property
    def replies(self) -> Path:
        return self.root / "replies"

    @property
    def reservations(self) -> Path:
        return self.root / "reservations.jsonl"

    @property
    def results(self) -> Path:
        return self.root / "results.jsonl"


# ---------------------------------------------------------------------------- safety


def safe_database_url(database: Path, *, root: Path = EVAL_ROOT) -> str:
    """The SQLite URL for `database`, which must live under the evaluation root and must not
    be the live database (however it is spelt)."""
    resolved = database.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise EvalSafetyError(f"evaluation database {resolved} is outside {root}")
    if resolved == LIVE_DATABASE.resolve():
        raise EvalSafetyError("refusing to use the live database")
    return f"sqlite:///{resolved}"


def migrate(url: str) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")


# ----------------------------------------------------------------------------- spend


class SpendLedger:
    """The protocol-wide spending record. Every job's spend is added as soon as it is known;
    nothing is ever removed, so the cap covers every run, including failed ones."""

    def __init__(self, path: Path, cap_inr: float = CAP_INR) -> None:
        self.path = path
        self.cap_inr = cap_inr

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        data: list[dict[str, Any]] = json.loads(self.path.read_text(encoding="utf-8"))
        return data

    def spent(self) -> float:
        return sum(float(e["known_inr"]) + float(e["unknown_worst_inr"]) for e in self.entries())

    def remaining(self) -> float:
        return self.cap_inr - self.spent()

    def require(self, amount_inr: float, label: str) -> None:
        if self.remaining() < amount_inr:
            raise BudgetCapReached(
                f"{label}: INR {self.remaining():.2f} of {self.cap_inr:.2f} left, "
                f"but one job may cost up to INR {amount_inr:.2f}"
            )

    def add(self, entry: dict[str, Any]) -> None:
        entries = [*self.entries(), entry]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)


# ------------------------------------------------------------------------- recording


class RecordingProvider:
    """Passes requests to the real provider and saves every answer and provider error, in
    the fixture format, so `FixtureProvider` can replay the run exactly."""

    name = "recording"

    def __init__(self, inner: Provider, replies: Path) -> None:
        self._inner = inner
        self._paths = FixtureProvider(replies)  # the same file layout the replay will read

    def ledger_model(self, model: str) -> str:
        return self._inner.ledger_model(model)

    async def send(self, request: LLMRequest) -> ProviderReply:
        try:
            reply = await self._inner.send(request)
        except ProviderError as error:
            self._save(
                request,
                {
                    "error": {
                        "status": error.status,
                        "retryable": error.retryable,
                        "http_status": error.http_status,
                        "retry_after": error.retry_after,
                        "message": str(error),
                    }
                },
            )
            raise
        self._save(
            request,
            {
                "text": reply.text,
                "stop_reason": reply.stop_reason,
                "usage": dataclasses.asdict(reply.usage),
            },
        )
        return reply

    def _save(self, request: LLMRequest, entry: dict[str, Any]) -> None:
        path = self._paths.path_for(request)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"responses": []}
        data["responses"].append(entry)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class RecordingLedger:
    """Passes reservations to the real ledger and records each one's worst-case cost, which
    the database does not store (needed to price requests whose cost stays unknown)."""

    def __init__(self, inner: RequestLedger, path: Path) -> None:
        self._inner = inner
        self._path = path

    def reserve(self, info: AttemptInfo, worst_case_usd: float) -> Reservation:
        reservation = self._inner.reserve(info, worst_case_usd)
        line = {
            "reservation_id": reservation.id,
            "worst_case_usd": worst_case_usd,
            "purpose": info.purpose,
            "model": info.model,
            "paper_id": info.paper_id,
            "attempt": info.attempt,
        }
        with self._path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(line) + "\n")
        return reservation

    def settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        self._inner.settle(reservation, outcome)


def recording_http_client(
    directory: Path, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """An httpx client like the arXiv client's own, that also saves every response."""
    directory.mkdir(parents=True, exist_ok=True)
    counter = itertools.count(len(list(directory.glob("*.json"))))

    async def save(response: httpx.Response) -> None:
        await response.aread()
        entry = {
            "url": str(response.request.url),
            "status": response.status_code,
            "body": response.text,
        }
        path = directory / f"{next(counter):04d}.json"
        path.write_text(json.dumps(entry) + "\n", encoding="utf-8")

    return httpx.AsyncClient(
        transport=transport,
        timeout=REQUEST_TIMEOUT_SECONDS,
        limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
        follow_redirects=True,
        event_hooks={"response": [save]},
    )


# ------------------------------------------------------------------- system record


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_state() -> dict[str, Any]:
    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False
        )
        return done.stdout.strip()

    changed = [line for line in git("status", "--porcelain").splitlines() if line[:2] != "??"]
    return {"commit": git("rev-parse", "HEAD"), "tracked_changes": changed}


def system_record(
    settings: Settings, *, ranking_path: Path = DEFAULT_RANKING_PATH
) -> dict[str, Any]:
    prompt = extraction_prompt()
    visible = settings.model_dump(mode="json", exclude=set(SECRET_SETTINGS))
    return {
        "git": git_state(),
        "prompt_version": prompt.version,
        "prompt_sha256": prompt.sha256,
        "extraction_model": settings.extraction_model,
        "extraction_effort": settings.extraction_effort,
        "extraction_max_tokens": settings.extraction_max_tokens,
        "ranking_config_sha256": _sha256(ranking_path),
        "embedding_model": settings.embedding_model,
        "settings": visible,
    }


# ------------------------------------------------------------------------- the run


@dataclass
class RunOptions:
    """Everything a test replaces. A real run uses the defaults."""

    provider: Provider | None = None  # default: make_provider(settings)
    arxiv_transport: httpx.AsyncBaseTransport | None = None  # default: the network
    arxiv_limiter: Any = None  # default: the shared polite limiter
    embedder: Embedder | None = None  # default: the configured model
    ranking_config: RankingConfig | None = None  # default: config/ranking.yaml
    llm_sleep: Callable[[float], Awaitable[None]] | None = None  # default: asyncio.sleep
    k: int | None = None  # default: the ranking config's top_k
    root: Path = EVAL_ROOT
    spend_path: Path | None = None  # default: <root>/spend.json
    cap_inr: float = CAP_INR
    extra_record: dict[str, Any] = field(default_factory=dict)  # seeds, freeze date, ...


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _job_spend(
    session: Session, job_id: Any, reservations: Path, usd_to_inr: float
) -> tuple[float, float, int]:
    """(known INR, unknown-cost requests priced at their recorded worst case, unknown count)."""
    calls = session.scalars(select(LLMCall).where(LLMCall.job_id == job_id)).all()
    worst: dict[int, float] = {}
    if reservations.exists():
        for line in reservations.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            worst[entry["reservation_id"]] = entry["worst_case_usd"]
    known = sum(c.cost_inr or 0.0 for c in calls if c.cost_inr is not None)
    unknown = [c for c in calls if c.cost_usd is None]
    unknown_worst = sum(worst.get(c.id, 0.0) for c in unknown) * usd_to_inr
    missing = [c.id for c in unknown if c.id not in worst]
    if missing:
        raise RuntimeError(f"no recorded worst case for unknown-cost requests {missing}")
    return known, unknown_worst, len(unknown)


def _summary(report: ExtractReport) -> dict[str, Any]:
    return {
        "job_id": str(report.job_id),
        "model": report.model,
        "prompt_version": report.prompt_version,
        "requests": report.requests,
        "unknown_cost_requests": report.unknown_cost_requests,
        "cost_usd": report.cost_usd,
        "cost_inr": report.cost_inr,
        "seconds": report.seconds,
        "rank_seconds": report.rank_seconds,
        "extract_seconds": report.extract_seconds,
        "warnings": report.warnings,
        "rows": [dataclasses.asdict(row) for row in report.rows],
    }


async def run_topics(
    specs: Sequence[TopicSpec],
    *,
    run_id: str,
    settings: Settings,
    options: RunOptions | None = None,
    resume: bool = False,
) -> list[dict[str, Any]]:
    """Run every topic; return one result per topic (also appended to results.jsonl).

    A topic that fails is recorded with its error and the run goes on (protocol section 5:
    nothing is excluded for its results). The run stops at `BudgetCapReached`.
    """
    opts = options or RunOptions()
    if settings.usd_to_inr is None:
        raise EvalSafetyError("USD_TO_INR must be set: spending is capped in INR")
    if not run_id or "/" in run_id or run_id.startswith("."):
        raise EvalSafetyError(f"unusable run id {run_id!r}")
    paths = RunPaths(opts.root / "runs" / run_id)
    if paths.root.exists() and not resume:
        raise EvalSafetyError(f"run {run_id} already exists; pass resume=True to continue it")
    paths.root.mkdir(parents=True, exist_ok=True)
    url = safe_database_url(paths.database, root=opts.root)
    run_settings = settings.model_copy(
        update={"database_url": url, "cache_dir": paths.arxiv_cache, "use_llm_fixtures": False}
    )
    if resolve_database_url(run_settings.database_url) == resolve_database_url(
        f"sqlite:///{LIVE_DATABASE}"
    ):
        raise EvalSafetyError("refusing to use the live database")
    migrate(url)
    if not paths.record.exists():
        record = {"run_id": run_id, "created_at": _now(), **system_record(run_settings)}
        record.update(opts.extra_record)
        record["topics"] = [dataclasses.asdict(s) for s in specs]
        paths.record.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    done: set[str] = set()
    if paths.results.exists():
        done = {json.loads(line)["topic"]["id"] for line in paths.results.read_text().splitlines()}
    spend = SpendLedger(opts.spend_path or opts.root / "spend.json", opts.cap_inr)
    provider = RecordingProvider(opts.provider or make_provider(run_settings), paths.replies)
    usd_to_inr = settings.usd_to_inr
    per_job_cap = run_settings.max_cost_inr_per_job

    def make_client(ledger: RequestLedger) -> LLMClient:
        recording = RecordingLedger(ledger, paths.reservations)
        if opts.llm_sleep is None:
            return LLMClient(provider, recording, concurrency=run_settings.llm_concurrency)
        return LLMClient(
            provider, recording, concurrency=run_settings.llm_concurrency, sleep=opts.llm_sleep
        )

    # Jobs already charged to the spend ledger by this run (non-empty when resuming).
    charged = {e["job_id"] for e in spend.entries() if e["run_id"] == run_id}
    engine = make_engine(url)
    results: list[dict[str, Any]] = []
    try:
        for spec in specs:
            if spec.id in done:
                continue
            result: dict[str, Any] = {"topic": dataclasses.asdict(spec), "started_at": _now()}
            try:
                await _run_one(
                    spec,
                    result,
                    engine,
                    paths,
                    run_settings,
                    opts,
                    spend,
                    provider,
                    make_client,
                    usd_to_inr,
                    per_job_cap,
                    run_id,
                    charged,
                )
            except BudgetCapReached as stop:
                result["stopped"] = {"reason": "budget", "message": str(stop)}
                _append(paths.results, result)
                results.append(result)
                break
            except Exception as error:  # noqa: BLE001 - recorded, and the run goes on
                result["error"] = {"type": type(error).__name__, "message": str(error)}
            result["finished_at"] = _now()
            _append(paths.results, result)
            results.append(result)
    finally:
        engine.dispose()
    return results


async def _run_one(
    spec: TopicSpec,
    result: dict[str, Any],
    engine: Any,
    paths: RunPaths,
    settings: Settings,
    opts: RunOptions,
    spend: SpendLedger,
    provider: RecordingProvider,
    make_client: Callable[[RequestLedger], LLMClient],
    usd_to_inr: float,
    per_job_cap: float,
    run_id: str,
    charged: set[str],
) -> None:
    with Session(engine) as session:
        http = recording_http_client(paths.arxiv / spec.id, opts.arxiv_transport)
        overrides: dict[str, object] = {"http_client": http}
        if opts.arxiv_limiter is not None:
            overrides["limiter"] = opts.arxiv_limiter
        arxiv = ArxivClient.from_settings(settings, **overrides)
        started = time.monotonic()
        try:
            ingest = await ingest_topic(spec.text, session, client=arxiv)
        finally:
            await http.aclose()
        result["ingest"] = {
            "job_id": str(ingest.job_id),
            "topic_slug": ingest.topic_slug,
            "unique_count": ingest.unique_count,
            "requests_made": ingest.requests_made,
            "cache_hits": ingest.cache_hits,
            "warnings": ingest.warnings,
            "seconds": time.monotonic() - started,
        }

        for stage in ("extract", "rerun"):
            spend.require(per_job_cap, f"{spec.id} {stage}")
            try:
                report = await extract_topic(
                    spec.text,
                    session,
                    settings=settings,
                    make_client=make_client,
                    embedder=opts.embedder,
                    ranking_config=opts.ranking_config,
                    k=opts.k,
                )
            finally:
                for job_id in _uncharged_jobs(session, charged):
                    known, unknown_worst, unknown = _job_spend(
                        session, job_id, paths.reservations, usd_to_inr
                    )
                    spend.add(
                        {
                            "run_id": run_id,
                            "topic_id": spec.id,
                            "stage": stage,
                            "job_id": str(job_id),
                            "known_inr": known,
                            "unknown_worst_inr": unknown_worst,
                            "unknown_requests": unknown,
                            "recorded_at": _now(),
                        }
                    )
                    charged.add(str(job_id))
            result[stage] = _summary(report)


def _uncharged_jobs(session: Session, charged: set[str]) -> list[Any]:
    """Jobs in the run's database with ledger rows not yet charged to the spend ledger. Every
    request of the run is charged exactly once, whichever stage or topic made it."""
    session.rollback()  # see what the pipeline committed, even after it failed
    rows = session.scalars(select(LLMCall.job_id).where(LLMCall.job_id.is_not(None)).distinct())
    return [job_id for job_id in rows.all() if str(job_id) not in charged]


def _append(path: Path, result: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(result, default=str) + "\n")


# --------------------------------------------------------- test size (section 4.4)

MAX_TEST_TOPICS = 22
RESIZE_MARGIN = 1.2


def pilot_cost_max(spend: SpendLedger, pilot_run: str) -> float:
    """The highest cost of a single pilot topic, counting unknown costs at their worst case."""
    per_topic: dict[str, float] = {}
    for e in spend.entries():
        if e["run_id"] == pilot_run:
            per_topic[e["topic_id"]] = (
                per_topic.get(e["topic_id"], 0.0) + e["known_inr"] + e["unknown_worst_inr"]
            )
    if not per_topic:
        raise EvalSafetyError(f"no spending recorded for pilot run {pilot_run!r}")
    return max(per_topic.values())


def allowed_test_topics(remaining_inr: float, cost_max_inr: float) -> int:
    if cost_max_inr <= 0:
        return MAX_TEST_TOPICS
    return max(0, min(MAX_TEST_TOPICS, int(remaining_inr // (RESIZE_MARGIN * cost_max_inr))))


def _number(spec: TopicSpec) -> int:
    tail = spec.id.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def resize(test_topics: Sequence[TopicSpec], size: int) -> tuple[list[TopicSpec], list[str]]:
    """Keep `size` test topics: edge topics are kept; seed topics are removed evenly across
    categories, last-drawn first. Returns (kept, removed ids)."""
    edges = [t for t in test_topics if t.kind != "seed"]
    by_category: dict[str, list[TopicSpec]] = {}
    for t in test_topics:
        if t.kind == "seed":
            by_category.setdefault(t.category or "", []).append(t)
    for topics in by_category.values():
        topics.sort(key=_number)
    target = max(0, size - len(edges))
    removed: list[str] = []
    while sum(len(v) for v in by_category.values()) > target:
        category = max(sorted(by_category), key=lambda c: len(by_category[c]))
        removed.append(by_category[category].pop().id)
    kept_ids = {t.id for v in by_category.values() for t in v} | {t.id for t in edges}
    return [t for t in test_topics if t.id in kept_ids], removed


# ------------------------------------------------------------------------ command


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import asyncio

    from app.config import get_settings

    parser = argparse.ArgumentParser(description="Run frozen evaluation topics.")
    parser.add_argument("--frame", type=Path, required=True, help="a frozen frame file")
    parser.add_argument("--split", choices=["pilot", "test"], required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--pilot-run", help="the pilot run (required for the test split)")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--yes", action="store_true", help="actually run (arXiv and the API)")
    args = parser.parse_args(argv)

    data = json.loads(args.frame.read_text(encoding="utf-8"))
    topics = [TopicSpec(**t) for t in data["topics"] if t["split"] == args.split]
    spend = SpendLedger(EVAL_ROOT / "spend.json")
    record: dict[str, Any] = {
        "frame": str(args.frame),
        "frame_sha256": _sha256(args.frame),
        "split": args.split,
    }
    if args.split == "test":
        if not args.pilot_run:
            print("error: the test split needs --pilot-run (section 4.4)", file=sys.stderr)
            return 2
        try:
            cost_max = pilot_cost_max(spend, args.pilot_run)
        except EvalSafetyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        size = allowed_test_topics(spend.remaining(), cost_max)
        topics, removed = resize(topics, size)
        record["resize"] = {
            "pilot_run": args.pilot_run,
            "pilot_cost_max_inr": cost_max,
            "remaining_inr": spend.remaining(),
            "size": size,
            "removed": removed,
        }
        print(
            f"test size {size}: highest pilot topic INR {cost_max:.2f}, "
            f"INR {spend.remaining():.2f} left; removed {removed or 'none'}"
        )
    for t in topics:
        print(f"{t.kind:<13} {t.id:<20} {t.text}")
    print(f"budget: INR {spend.remaining():.2f} of {spend.cap_inr:.2f} left")
    if not args.yes:
        print("\nnothing run: re-run with --yes to run these topics", file=sys.stderr)
        return 2
    settings = get_settings()
    try:
        results = asyncio.run(
            run_topics(
                topics,
                run_id=args.run_id,
                settings=settings,
                options=RunOptions(extra_record=record),
                resume=args.resume,
            )
        )
    except EvalSafetyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for r in results:
        outcome = (
            "stopped (budget)"
            if "stopped" in r
            else f"error {r['error']['type']}"
            if "error" in r
            else f"{r['extract']['requests']} requests, INR {r['extract']['cost_inr']:.2f}, "
            f"re-run {r['rerun']['requests']} requests"
        )
        print(f"{r['topic']['id']:<20} {outcome}")
    print(f"\nreport: python -m eval.run_report {args.run_id} --split {args.split}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
