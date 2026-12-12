"""The deep extraction stage: one job extracts deep insights for a topic's course papers (A4.5).

Plan section 3.3; contract CC7 (requests) and CC8 (`app.extraction.deep.deep_extract`).

**Papers.** The topic's course papers that have stored full text: the map papers of its current
complete landscape and its stored foundation papers, each with its newest `arxiv_html` source.
The passages are sent in stored order (`passages.idx`) with their stored text, never a sanitised
copy (the prompt copy is made inside `deep_extract`). Typed `DeepExtractNotReady` errors come
before any job, request or row: the topic is not stored, has no current complete landscape, or
none of its course papers has stored full text. An unpriced deep-extraction model (its ledger
identity) raises `UnknownModelPrice` at the same point, before any job.

**Cache** (`deep_insights`, `DeepInsightRepository`): keyed by paper, prompt version and model
(the client's ledger identity, so a fixture or stand-in result never enters the real model's
key), reusable while its input key is unchanged: the sha256 of the quote rules' version
(`spans.SPAN_RULES_VERSION`), the source's sha256 and the ids of the passages the byte budget
selects (`input_key`). A changed full text, a change to the quote rules, or a changed
`deep_extraction_max_input_bytes` that sends other passages, makes the row stale and the paper
is extracted again (the new row replaces it). The Phase 4 rules (decision D4):

- an `ok`, `unusable` or `failed` result is stored and reused with no request;
- a transport failure (`TransportExhausted`), a paper skipped because the budget ran out
  (`BudgetExhausted`: every later paper is skipped too) and a paper interrupted by a stop are
  not stored, so the next run tries them again;
- a paper whose first passage alone exceeds the byte budget is not sent and not stored.

# contract: CC8 and plan 3.3 key the cache by "the full-text sha256"; the passages sent also
# depend on the byte budget, and `deep_insights` has no column for it (no schema change in A4.5),
# so `deep_insights.source_sha256` holds `input_key` (the source's sha256 folded with the
# selected passage ids), not the bare source sha256. Readers treat it as an opaque fingerprint.

**Job.** The stage runs one job (`fail_stale` for the topic first, then create and start, so a
second active job for the topic gets `ActiveJobExists` before anything else), at stage
`deep_extract`; every request is an `llm_calls` row under it with `paper_id` and purpose
`deep_extract` or `deep_extract_repair`, reserved through `DatabaseLedger` scoped to those
purposes and admitted by the stage budget (`MAX_LLM_REQUESTS_PER_JOB`,
`MAX_COST_INR_PER_JOB`). Before each paper's request the job is reloaded (`ensure_running`) and
its lease renewed with its progress. Each result is committed as soon as it arrives, before the
job's progress (paid work is kept even if the job is reaped a moment later). A fatal provider
error, or any other error, fails the job (only if it is still `running`, so a reaped job keeps
its outcome) and is re-raised; cancellation cancels it the same way.

There is no command for this stage in A4 (Development Mode: no live provider is wired); the
evaluator's harness and A7/A8 call it with an injected `client_factory`.

Layering: `app/pipeline/` is where storage meets `app.extraction`; the model is called only
inside `app.extraction.deep`.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.topic import expand_topic
from app.extraction.deep import (
    DEEP_PURPOSES,
    PassageInput,
    deep_extract,
    select_passages,
)
from app.learn.spans import SPAN_RULES_VERSION
from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy
from app.llm.pricing import worst_case_usd
from app.llm.prompts.registry import Prompt, deep_extract_prompt
from app.llm.providers import Provider
from app.llm.types import BudgetExhausted, TransportExhausted
from app.pipeline.llm_ledger import DatabaseLedger
from app.storage.models import (
    InsightStatus,
    JobStage,
    JobStatus,
    LandscapeStatus,
    LLMCall,
    Passage,
    Source,
    SourceKind,
)
from app.storage.repositories import (
    JOB_KIND_DEEP_EXTRACT,
    JOB_KIND_KEY,
    DeepInsightRepository,
    JobRepository,
    LandscapeRepository,
    LLMCallRepository,
    TopicFoundationRepository,
    TopicRepository,
)

log = structlog.get_logger(__name__)


class DeepExtractNotReady(Exception):
    """Nothing to extract yet; raised before any job, request or row."""


@dataclass(frozen=True)
class DeepPaperRow:
    paper_id: str
    source: str  # cached | new | transport_failed | skipped_budget | too_large
    status: str | None  # ok | unusable | failed, when a row exists
    passages_sent: int = 0
    passages_total: int = 0


@dataclass(frozen=True)
class DeepExtractReport:
    topic_slug: str
    job_id: UUID
    model: str  # the ledger identity the deep insights are cached under
    prompt_version: str
    rows: list[DeepPaperRow]
    requests: dict[str, int] = field(default_factory=dict)  # by purpose
    cost_inr: float = 0.0
    seconds: float = 0.0

    def count(self, source: str) -> int:
        return sum(1 for r in self.rows if r.source == source)


@dataclass(frozen=True)
class _FullText:
    paper_id: str
    sha256: str
    passages: list[PassageInput]


def _course_papers(session: Session, slug: str) -> tuple[int, list[_FullText]]:
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise DeepExtractNotReady(f"topic {slug!r} is not stored")
    landscapes = LandscapeRepository(session)
    landscape = landscapes.current_for_topic(topic.id)
    if landscape is None or landscape.status is not LandscapeStatus.COMPLETE:
        raise DeepExtractNotReady(f"topic {slug!r} has no current complete landscape")
    ids = {lp.paper_id for lp in landscapes.papers(landscape.id)}
    ids |= {
        f.paper_id
        for f in TopicFoundationRepository(session).for_topic(topic.id)
        if f.paper_id is not None
    }
    texts: list[_FullText] = []
    for pid in sorted(ids):
        source = session.scalar(
            select(Source)
            .where(Source.kind == SourceKind.ARXIV_HTML, Source.paper_id == pid)
            .order_by(Source.id.desc())
            .limit(1)
        )
        if source is None:
            continue
        passages = session.scalars(
            select(Passage).where(Passage.source_id == source.id).order_by(Passage.idx)
        ).all()
        if passages:
            texts.append(
                _FullText(
                    paper_id=pid,
                    sha256=source.sha256,
                    passages=[
                        PassageInput(id=str(p.id), section=p.section_path or "", text=p.text)
                        for p in passages
                    ],
                )
            )
    if not texts:
        raise DeepExtractNotReady(f"topic {slug!r}: no course paper has stored full text")
    return topic.id, texts


def input_key(source_sha256: str, sent: Sequence[PassageInput]) -> str:
    """The cache's input key (module docstring): the quote rules' version (contract 16, C17 (h):
    a result grounded under older rules is extracted again), the source's sha256 and the
    selected passages."""
    data = SPAN_RULES_VERSION + "\n" + source_sha256 + "\n" + "\n".join(p.id for p in sent)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _requests_by_purpose(session: Session, job_id: UUID) -> dict[str, int]:
    rows = session.scalars(select(LLMCall.purpose).where(LLMCall.job_id == job_id)).all()
    out: dict[str, int] = {}
    for purpose in rows:
        out[purpose] = out.get(purpose, 0) + 1
    return dict(sorted(out.items()))


def _still_running(jobs: JobRepository, job_id: UUID) -> bool:
    job = jobs.get(job_id)
    return job is not None and job.status is JobStatus.RUNNING


async def deep_extract_topic(
    topic_text: str,
    session: Session,
    *,
    settings: Settings,
    client_factory: Callable[[Settings], Provider],
    paper_ids: Sequence[str] | None = None,
) -> DeepExtractReport:
    """Deep-extract the topic's course papers (module docstring). `paper_ids` narrows the
    papers (the order stays by paper id). Raises `DeepExtractNotReady`, `ActiveJobExists`,
    `LLMConfigError` and `UnknownModelPrice` (an unpriced model) before any job; during the run
    an error fails the job and is re-raised."""
    started = time.monotonic()
    slug = expand_topic(topic_text).slug
    topic_id, texts = _course_papers(session, slug)
    if paper_ids is not None:
        wanted = set(paper_ids)
        texts = [t for t in texts if t.paper_id in wanted]
        if not texts:
            raise DeepExtractNotReady(f"topic {slug!r}: none of the papers asked for has text")
    policy = BudgetPolicy.from_settings(settings)  # a missing USD_TO_INR fails before a job
    provider = client_factory(settings)  # a missing key fails before a job
    # An unpriced model raises `UnknownModelPrice` here, before any job (as `stages.py`).
    worst_case_usd(provider.ledger_model(settings.deep_extraction_model), 1, 1)
    prompt = deep_extract_prompt()
    session.rollback()  # end the read transaction

    jobs = JobRepository(session)
    if abandoned := jobs.fail_stale(topic_id=topic_id):
        session.commit()
        log.warning("stale_jobs_reaped", topic=slug, job_ids=[str(j.id) for j in abandoned])
    # The kind marker is in the job's first commit (`app.api.job_kinds`), before its stage.
    job = jobs.create(topic_id, checkpoint={JOB_KIND_KEY: JOB_KIND_DEEP_EXTRACT})
    jobs.start(job)
    session.commit()
    job_id = job.id

    try:
        rows, model = await _run(session, job_id, texts, settings, policy, provider, prompt)
        job = jobs.ensure_running(job_id)
        jobs.complete(job, cost_inr=LLMCallRepository(session).usage_for_job(job_id).cost_inr)
        session.commit()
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
        log.warning("deep_extract_failed", topic=slug, job_id=str(job_id), error=str(exc))
        raise
    usage = LLMCallRepository(session).usage_for_job(job_id)
    report = DeepExtractReport(
        topic_slug=slug,
        job_id=job_id,
        model=model,
        prompt_version=prompt.version,
        rows=rows,
        requests=_requests_by_purpose(session, job_id),
        cost_inr=usage.cost_inr,
        seconds=time.monotonic() - started,
    )
    log.info(
        "deep_extract_done",
        topic=slug,
        job_id=str(job_id),
        cached=report.count("cached"),
        new=report.count("new"),
        requests=sum(report.requests.values()),
    )
    return report


async def _run(
    session: Session,
    job_id: UUID,
    texts: Sequence[_FullText],
    settings: Settings,
    policy: BudgetPolicy,
    provider: Provider,
    prompt: Prompt,
) -> tuple[list[DeepPaperRow], str]:
    jobs = JobRepository(session)
    repo = DeepInsightRepository(session)
    job = jobs.ensure_running(job_id)
    jobs.enter_stage(job, JobStage.DEEP_EXTRACT, progress=0.0, detail={"papers": len(texts)})
    session.commit()
    ledger = DatabaseLedger(session, job, policy, purposes=DEEP_PURPOSES)
    client = LLMClient(provider, ledger, concurrency=settings.llm_concurrency)
    model = client.ledger_model(settings.deep_extraction_model)
    version = prompt.version

    rows: list[DeepPaperRow] = []
    budget_gone = False
    for done, text in enumerate(texts):
        total = len(text.passages)
        chosen = select_passages(text.passages, settings.deep_extraction_max_input_bytes)
        sent = len(chosen)
        if sent == 0:
            rows.append(DeepPaperRow(text.paper_id, "too_large", None, 0, total))
            continue
        key = input_key(text.sha256, chosen)
        cached = repo.get_reusable(text.paper_id, version, model, key)
        if cached is not None:
            rows.append(DeepPaperRow(text.paper_id, "cached", cached.status.value))
            continue
        if budget_gone:
            rows.append(DeepPaperRow(text.paper_id, "skipped_budget", None, 0, total))
            continue
        current = jobs.ensure_running(job_id)
        jobs.update_progress(current, max(done / len(texts), current.progress))  # the lease
        session.commit()
        try:
            result = await deep_extract(
                text.passages,
                client=client,
                settings=settings,
                paper_id=text.paper_id,
                prompt=prompt,
            )
        except TransportExhausted:
            rows.append(DeepPaperRow(text.paper_id, "transport_failed", None, 0, total))
            continue
        except BudgetExhausted:
            budget_gone = True
            rows.append(DeepPaperRow(text.paper_id, "skipped_budget", None, 0, total))
            continue
        try:
            repo.save(
                text.paper_id,
                version,
                result.model,
                key,
                status=InsightStatus(result.status),
                document=result.document,
            )
            session.commit()  # kept even if the job is reaped a moment later
        except BaseException:
            session.rollback()
            raise
        rows.append(DeepPaperRow(text.paper_id, "new", result.status, sent, total))
    return rows, model
