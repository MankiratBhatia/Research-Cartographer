"""Stage 3 of the pipeline: extract grounded insights for a topic's top-ranked papers.

One job carries the whole run: it ranks the stored pool (search -> rank), then extracts
(rank -> extract) and completes. Its checkpoint holds `search` (copied from the ingest job
that produced the pool, with that job's id), `rank` and `extract`. The copy matters: the
next `make rank` finds its pool through the topic's latest completed job, which is now
this one.

What is reused and what is retried (decision D4, clarification 2):

- a cached `ok`, `unusable` or `failed` insight whose paper text is unchanged is reused
  with no request;
- a stale insight (the title or abstract changed), a transport failure, a paper skipped
  because the budget ran out, and a paper interrupted by a stop are not cached, so the
  next run tries them again.

Each result is committed as soon as it arrives, before the job's progress is touched: an
insight is true and paid for even if the job is reaped a moment later (D-8). Every write
is committed at once, so no pending write ever waits across an await (D-7).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import expand_topic
from app.extraction.extractor import (
    ExtractionFailed,
    ExtractionResult,
    Extractor,
    PaperText,
)
from app.extraction.grounding import GroundedInsight
from app.extraction.runner import ExtractionRunner, RunSummary
from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy, RequestLedger
from app.llm.prompts.registry import Prompt, extraction_prompt
from app.llm.providers import make_provider
from app.ml.embedder import Embedder
from app.pipeline.llm_ledger import DatabaseLedger
from app.pipeline.rank import rank_topic
from app.ranking.config import RankingConfig
from app.ranking.models import ScoredPaper
from app.storage.models import EvidenceSource, Insight, JobStage, JobStatus, Paper, PaperType
from app.storage.repositories import (
    InsightContent,
    InsightKey,
    InsightRepository,
    JobRepository,
    LLMCallRepository,
    SpanRecord,
    TopicRepository,
    insight_source_hash,
)

log = structlog.get_logger(__name__)

ClientFactory = Callable[[RequestLedger], LLMClient]


class ExtractError(Exception):
    """The topic cannot be extracted (not ingested, or its pool is empty)."""


@dataclass(frozen=True)
class PaperRow:
    """One selected paper, in rank order, for the report."""

    paper_id: str
    rank: int
    title: str
    source: str  # cached | new | transport_failed | skipped_budget | unfinished
    status: str | None  # ok | unusable | failed, when an insight exists
    method_name: str | None = None
    contributions: int = 0
    spans: int = 0
    dropped: int = 0
    verified: bool = False


@dataclass(frozen=True)
class ExtractReport:
    topic_slug: str
    job_id: UUID
    model: str  # the ledger identity insights are cached under
    prompt_version: str
    rows: list[PaperRow]
    requests: int
    unknown_cost_requests: int
    cost_usd: float  # known spend only
    cost_inr: float
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0  # end to end, rank and extraction included
    rank_seconds: float = 0.0  # ranking, embedding included
    extract_seconds: float = 0.0  # the extraction run itself (requests and grounding)

    def count(self, source: str) -> int:
        return sum(1 for row in self.rows if row.source == source)


def content_of(insight: GroundedInsight) -> InsightContent:
    """What the database keeps of a grounded insight: only what survived grounding."""
    return InsightContent(
        confidence=insight.confidence,
        verified=insight.verified,
        problem=insight.problem,
        method_name=insight.method_name,
        method_summary=insight.method_summary,
        contributions=insight.contributions,
        techniques=insight.techniques,
        tasks=insight.tasks,
        datasets=insight.datasets,
        metrics=[{"name": m.name, "value": m.value, "dataset": m.dataset} for m in insight.metrics],
        limitations=insight.limitations,
        builds_on=insight.builds_on,
        paper_type=PaperType(insight.paper_type),
        novelty_claim=insight.novelty_claim,
        dropped_fields=insight.dropped_fields,
        spans=[
            SpanRecord(
                field=s.field,
                quote=s.quote,
                source=EvidenceSource(s.source),
                char_start=s.char_start,
                char_end=s.char_end,
                match_score=s.match_score,
            )
            for s in insight.spans
        ],
    )


def save_result(
    insights: InsightRepository, key: InsightKey, source_hash: str, result: ExtractionResult
) -> Insight:
    """Cache one result: `ok`, `unusable` (too much dropped) or `failed`. Does not commit."""
    usage = result.usage
    tokens = {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}
    if isinstance(result, ExtractionFailed):
        return insights.save_failed(key, source_hash, **tokens)
    content = content_of(result.insight)
    if result.insight.usable:
        return insights.save_ok(key, source_hash, content, **tokens)
    return insights.save_unusable(key, source_hash, content, **tokens)


def _still_running(jobs: JobRepository, job_id: UUID) -> bool:
    """Whether the job is still `running` (callers roll back first, so this is fresh)."""
    job = jobs.get(job_id)
    return job is not None and job.status is JobStatus.RUNNING


def default_client_factory(settings: Settings) -> ClientFactory:
    """Build the provider now, so a missing key fails before any job exists."""
    provider = make_provider(settings)

    def make(ledger: RequestLedger) -> LLMClient:
        return LLMClient(provider, ledger, concurrency=settings.llm_concurrency)

    return make


async def extract_topic(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    make_client: ClientFactory | None = None,
    embedder: Embedder | None = None,
    ranking_config: RankingConfig | None = None,
    k: int | None = None,
    now: datetime | None = None,
) -> ExtractReport:
    """Rank `topic_text`'s stored pool and extract insights for the selected papers.

    `now` is the ranking clock (recency is measured from it); the default is the current
    time. Replaying a recorded run passes the recorded time so the same papers are selected.

    Everything that can be checked before any work (settings, prompt, provider, an
    ingested pool) is checked before a job is created. Raises `ExtractError`,
    `ActiveJobExists`, `LLMConfigError`; during the run, a fatal error fails the job and
    is re-raised, and `JobAbandoned` is re-raised leaving the reaped job as it is.
    """
    started = time.monotonic()
    settings = settings or get_settings()
    policy = BudgetPolicy.from_settings(settings)
    prompt = extraction_prompt()
    client_factory = make_client or default_client_factory(settings)

    expanded = expand_topic(topic_text)
    topics, jobs = TopicRepository(session), JobRepository(session)
    topic = topics.get_by_slug(expanded.slug)
    if topic is None:
        raise ExtractError(f"topic '{expanded.slug}' has not been ingested; run `make ingest`")
    source = jobs.latest_complete(topic.id)
    search: dict[str, Any] = dict(source.checkpoint.get("search", {})) if source else {}
    if source is None or not search.get("paper_ids"):
        raise ExtractError(f"topic '{expanded.slug}' has no completed ingest with papers")
    search["source_job_id"] = str(source.id)

    if abandoned := jobs.fail_stale(topic_id=topic.id):
        session.commit()
        log.warning(
            "stale_jobs_reaped", topic=expanded.slug, job_ids=[str(j.id) for j in abandoned]
        )
    job = jobs.create(topic.id)
    jobs.start(job)
    session.commit()
    job_id = job.id

    try:
        report = await _run(
            session,
            job_id,
            expanded.slug,
            topic_text,
            search,
            settings,
            policy,
            prompt,
            client_factory,
            embedder,
            ranking_config,
            k,
            now,
        )
    except asyncio.CancelledError:
        session.rollback()
        if _still_running(jobs, job_id):
            jobs.cancel(jobs.ensure_running(job_id))
            session.commit()
        raise
    except Exception as exc:
        session.rollback()
        # A reaped job is already `failed`; recording another failure would hide `exc`.
        if _still_running(jobs, job_id):
            jobs.fail(jobs.ensure_running(job_id), type(exc).__name__, str(exc))
            session.commit()
        log.warning("extract_failed", topic=expanded.slug, job_id=str(job_id), error=str(exc))
        raise
    return replace(report, seconds=time.monotonic() - started)


async def _run(
    session: Session,
    job_id: UUID,
    slug: str,
    topic_text: str,
    search: dict[str, Any],
    settings: Settings,
    policy: BudgetPolicy,
    prompt: Prompt,
    make_client: ClientFactory,
    embedder: Embedder | None,
    ranking_config: RankingConfig | None,
    k: int | None,
    now: datetime | None,
) -> ExtractReport:
    jobs, insights = JobRepository(session), InsightRepository(session)

    rank_started = time.monotonic()
    ranked = rank_topic(topic_text, session, embedder=embedder, config=ranking_config, k=k, now=now)
    rank_seconds = time.monotonic() - rank_started
    selected = ranked.result.papers
    job = jobs.ensure_running(job_id)
    jobs.advance_stage(
        job,
        JobStage.RANK,
        checkpoint={
            "search": search,
            "rank": {
                # `rank`, `role` and `breakdown` are what the landscape stage stores in
                # `landscape_papers`; re-ranking there could select different papers, since
                # recency depends on the clock.
                "selected": [
                    {
                        "paper_id": p.paper_id,
                        "score": p.final_score,
                        "rank": p.rank,
                        "role": p.role.value,
                        "breakdown": p.breakdown.as_dict(),
                    }
                    for p in selected
                ]
            },
        },
    )
    session.commit()

    job = jobs.ensure_running(job_id)
    ledger = DatabaseLedger(session, job, policy)
    client = make_client(ledger)
    extractor = Extractor(
        client,
        prompt,
        model=settings.extraction_model,
        effort=settings.extraction_effort,
        max_tokens=settings.extraction_max_tokens,
    )
    model = extractor.ledger_model

    texts: dict[str, PaperText] = {}
    hashes: dict[str, str] = {}
    cached: list[str] = []
    to_extract: list[PaperText] = []
    for scored in selected:
        paper = ranked.papers[scored.paper_id]
        text = PaperText(paper.id, paper.title, paper.abstract)
        texts[paper.id] = text
        hashes[paper.id] = insight_source_hash(paper.title, paper.abstract)
        key = InsightKey(paper.id, prompt.version, model)
        if insights.get_reusable(key, hashes[paper.id]) is not None:
            cached.append(paper.id)
        else:
            to_extract.append(text)

    jobs.advance_stage(
        job,
        JobStage.EXTRACT,
        progress=_fraction(len(cached), len(selected)),
        detail={"papers_total": len(selected), "papers_cached": len(cached)},
    )
    session.commit()

    new: list[str] = []
    outcomes: dict[str, str] = {}

    def on_result(result: ExtractionResult) -> None:
        key = InsightKey(result.paper_id, prompt.version, model)
        try:
            row = save_result(insights, key, hashes[result.paper_id], result)
            outcomes[result.paper_id] = row.status.value
            session.commit()  # the insight is kept even if the job turns out to be reaped
        except BaseException:
            session.rollback()
            raise
        new.append(result.paper_id)
        try:
            current = jobs.ensure_running(job_id)
            jobs.update_progress(
                current,
                _fraction(len(cached) + len(new), len(selected)),
                detail={"papers_done": len(cached) + len(new)},
            )
            session.commit()
        except BaseException:
            session.rollback()
            raise

    extract_started = time.monotonic()
    summary = await ExtractionRunner(extractor, concurrency=settings.llm_concurrency).run(
        to_extract, on_result
    )
    extract_seconds = time.monotonic() - extract_started
    if summary.error is not None:
        raise summary.error

    usage = LLMCallRepository(session).usage_for_job(job_id)
    warnings = _warnings(summary, usage.unknown_cost)
    job = jobs.ensure_running(job_id)
    jobs.update_progress(
        job,
        checkpoint={
            "extract": {
                "prompt_version": prompt.version,
                "model": model,
                "insight_ids": [
                    row.id
                    for pid in (*cached, *new)
                    if (row := _cached_row(insights, pid, prompt.version, model, hashes))
                ],
                "cached": cached,
                "failed": [pid for pid in new if outcomes[pid] == "failed"],
                "unusable": [pid for pid in new if outcomes[pid] == "unusable"],
                "transport_failed": summary.transport_failed,
                "skipped_budget": summary.skipped_budget,
                "warnings": warnings,
            }
        },
    )
    jobs.complete(job, cost_inr=usage.cost_inr)
    session.commit()

    rows = _rows(selected, ranked.papers, insights, prompt.version, model, hashes, cached, summary)
    log.info(
        "extract_done",
        topic=slug,
        job_id=str(job_id),
        cached=len(cached),
        extracted=len(new),
        transport_failed=len(summary.transport_failed),
        skipped_budget=len(summary.skipped_budget),
        requests=usage.requests,
        cost_inr=round(usage.cost_inr, 4),
    )
    return ExtractReport(
        topic_slug=slug,
        job_id=job_id,
        model=model,
        prompt_version=prompt.version,
        rows=rows,
        requests=usage.requests,
        unknown_cost_requests=usage.unknown_cost,
        cost_usd=usage.cost_usd,
        cost_inr=usage.cost_inr,
        warnings=warnings,
        rank_seconds=rank_seconds,
        extract_seconds=extract_seconds,
    )


def _fraction(done: int, total: int) -> float:
    return 1.0 if total == 0 else done / total


def _cached_row(
    insights: InsightRepository,
    paper_id: str,
    prompt_version: str,
    model: str,
    hashes: dict[str, str],
) -> Insight | None:
    return insights.get_reusable(InsightKey(paper_id, prompt_version, model), hashes[paper_id])


def _warnings(summary: RunSummary, unknown_cost: int) -> list[str]:
    warnings: list[str] = []
    if summary.skipped_budget:
        warnings.append(
            f"request or cost budget exhausted: {len(summary.skipped_budget)} papers were "
            "not extracted (they will be tried again on the next run)"
        )
    if summary.transport_failed:
        warnings.append(
            f"{len(summary.transport_failed)} papers failed in transport (rate limits, "
            "timeouts or server errors); they will be tried again on the next run"
        )
    if unknown_cost:
        warnings.append(
            f"{unknown_cost} requests got no usage report, so their cost is unknown and "
            "not included in the total"
        )
    return warnings


def _rows(
    selected: Sequence[ScoredPaper],
    papers: dict[str, Paper],
    insights: InsightRepository,
    prompt_version: str,
    model: str,
    hashes: dict[str, str],
    cached: list[str],
    summary: RunSummary,
) -> list[PaperRow]:
    not_done = dict.fromkeys(summary.transport_failed, "transport_failed")
    not_done.update(dict.fromkeys(summary.skipped_budget, "skipped_budget"))
    rows: list[PaperRow] = []
    for scored in selected:
        pid = scored.paper_id
        title = papers[pid].title
        if pid in not_done:
            rows.append(PaperRow(pid, scored.rank, title, not_done[pid], None))
            continue
        row = _cached_row(insights, pid, prompt_version, model, hashes)
        assert row is not None  # every other paper was saved or found in the cache
        rows.append(
            PaperRow(
                paper_id=pid,
                rank=scored.rank,
                title=title,
                source="cached" if pid in cached else "new",
                status=row.status.value,
                method_name=row.method_name,
                contributions=len(row.contributions or []),
                spans=len(row.spans),
                dropped=len(row.dropped_fields or []),
                verified=row.verified,
            )
        )
    return rows
