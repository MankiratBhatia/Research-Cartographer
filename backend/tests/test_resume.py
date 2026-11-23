"""Phase 7 step S4: the orchestrator driving the REAL stages, end to end, and resuming.

The arXiv client answers from a generated Atom feed (an `httpx.MockTransport`), the embedder
is a keyword fake, and one scripted provider answers both extraction (the SparseRAG reply,
which grounds in every generated abstract) and the landscape's label and overview requests.
Sessions bound to a lease owner stand in for worker processes. Nothing reaches the network.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import httpx
import pytest
import structlog
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.ingestion.arxiv_client import ArxivClient
from app.llm.types import LLMRequest, ProviderReply
from app.pipeline.errors import MESSAGES, PipelineErrorCode
from app.pipeline.orchestrator import JobRequest, OutcomeKind, PipelineOrchestrator
from app.pipeline.stages import PipelineDeps
from app.storage.models import Insight, Job, JobStage, JobStatus, Landscape, LLMCall, Paper
from app.storage.repositories import JobRepository, TopicRepository, bind_lease_owner, utcnow
from tests.test_arxiv_client import EMPTY_XML, FakeClock, make_client
from tests.test_extractor import GOOD, PAPER
from tests.test_llm_client import reply
from tests.test_pipeline_landscape import embedder, factory
from tests.test_pipeline_landscape import good as landscape_reply
from tests.test_rank_pipeline import CONFIG

A, B = "worker-a", "worker-b"
NOW = datetime(2026, 11, 17, tzinfo=UTC)
WORDS = [
    "Alpha", "Bravo", "Charlie", "Delta", "Echo",
    "Foxtrot", "Golf", "Hotel", "India", "Juliet",
]  # fmt: skip
TOP_K = 8


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


@pytest.fixture
def worker_a(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, A)
        yield session


@pytest.fixture
def worker_b(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as session:
        bind_lease_owner(session, B)
        yield session


# ------------------------------------------------------------------------- the world
def feed(count: int = len(WORDS)) -> str:
    """An arXiv Atom feed of `count` papers that all carry the SparseRAG abstract (so the
    scripted extraction reply grounds in each), with distinct titles and dates."""
    entries = []
    for n, word in enumerate(WORDS[:count], start=1):
        pid = f"2401.{n:05d}"
        when = f"{2018 + n % 7}-0{1 + n % 9}-15T00:00:00Z"
        entries.append(
            f"""  <entry>
    <id>http://arxiv.org/abs/{pid}v1</id>
    <title>{escape(word)} {escape(PAPER.title)}</title>
    <updated>{when}</updated>
    <link href="https://arxiv.org/abs/{pid}v1" rel="alternate" type="text/html"/>
    <summary>{escape(PAPER.abstract)}</summary>
    <category term="cs.CL" scheme="http://arxiv.org/schemas/atom"/>
    <published>{when}</published>
    <arxiv:primary_category term="cs.CL"/>
    <author><name>Author {word}</name></author>
  </entry>"""
        )
    return (
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        '<feed xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" '
        'xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns="http://www.w3.org/2005/Atom">\n'
        "  <id>https://arxiv.org/api/test</id>\n"
        "  <title>arXiv Query</title>\n"
        "  <updated>2026-11-17T00:00:00Z</updated>\n"
        f"  <opensearch:totalResults>{count}</opensearch:totalResults>\n"
        + "\n".join(entries)
        + "\n</feed>\n"
    )


def arxiv(body: str | None = None, status: int = 200) -> Callable[[], ArxivClient]:
    text = feed() if body is None else body
    transport = httpx.MockTransport(lambda request: httpx.Response(status, text=text))
    return lambda: make_client(transport, FakeClock())


class Scripted:
    """Answers extraction with the SparseRAG reply and the landscape from its fact sheet.

    With `hang_after=n`, the (n+1)th extraction request never returns: the worker is stuck
    there until its task is cancelled (a worker process killed mid-extraction).
    """

    name = "scripted"

    def __init__(self, *, hang_after: int | None = None) -> None:
        self.requests: list[LLMRequest] = []
        self.hang_after = hang_after
        self.hanging = asyncio.Event()

    def ledger_model(self, model: str) -> str:
        return f"fixture/{model}"

    def extractions(self) -> list[str]:
        return [r.paper_id or "" for r in self.requests if r.purpose.startswith("extract")]

    async def send(self, request: LLMRequest) -> ProviderReply:
        if request.purpose.startswith("extract"):
            if self.hang_after is not None and len(self.extractions()) >= self.hang_after:
                self.hanging.set()
                await asyncio.Event().wait()
            self.requests.append(request)
            return reply(GOOD)
        self.requests.append(request)
        return landscape_reply(request)


def settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "usd_to_inr": 80.0,
        "llm_concurrency": 1,
        "data_dir": tmp_path / "data",
        **overrides,
    }
    return Settings(_env_file=None, **values)


def deps(
    tmp_path: Path, provider: Scripted, client: Callable[[], ArxivClient] | None = None
) -> PipelineDeps:
    return PipelineDeps(
        settings=settings(tmp_path),
        make_client=factory(provider),
        arxiv_client=client or arxiv(),
        embedder=embedder,
        ranking_config=lambda: CONFIG,
        clock=lambda: NOW,
        top_k=TOP_K,
        max_results=50,
    )


def queue_and_claim(engine: Engine, worker: Session, owner: str, topic: str = "RAG") -> uuid.UUID:
    with Session(engine) as api:
        row, _ = TopicRepository(api).get_or_create("rag", topic, [])
        job = JobRepository(api).create(row.id)
        job.checkpoint = JobRequest(topic).to_checkpoint()  # as S6 will store it
        api.commit()
    claimed = JobRepository(worker).claim_next(owner)
    assert claimed is not None
    worker.commit()
    return claimed.id


def stored(engine: Engine, job_id: uuid.UUID) -> Job:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        assert job is not None
        session.expunge(job)
        return job


def count(engine: Engine, model: type) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


def calls_by_paper(engine: Engine, job_id: uuid.UUID) -> Counter[str]:
    with Session(engine) as session:
        rows = session.scalars(select(LLMCall.paper_id).where(LLMCall.job_id == job_id))
        return Counter(pid for pid in rows if pid is not None)


# ---------------------------------------------------------------------------- tests
async def test_a_claimed_job_runs_every_stage_and_completes_with_a_landscape(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = queue_and_claim(db_engine, worker_a, A)
    provider = Scripted()
    outcome = await PipelineOrchestrator(deps(tmp_path, provider)).run(worker_a, job_id)

    assert outcome.kind is OutcomeKind.COMPLETED and outcome.landscape_id is not None
    job = stored(db_engine, job_id)
    assert (job.status, job.stage, job.progress) == (JobStatus.COMPLETE, JobStage.DONE, 1.0)
    assert {"request", "search", "rank", "extract", "graph", "map"} <= set(job.checkpoint)
    assert job.checkpoint["map"]["landscape_id"] == outcome.landscape_id
    selected = [s["paper_id"] for s in job.checkpoint["rank"]["selected"]]
    assert len(selected) == TOP_K
    assert sorted(provider.extractions()) == sorted(selected)
    assert [r.purpose for r in provider.requests if not r.purpose.startswith("extract")] == [
        "label",
        "overview",
    ]
    with Session(db_engine) as check:
        landscape = check.get(Landscape, outcome.landscape_id)
        assert landscape is not None and landscape.is_current and landscape.job_id == job_id
    assert (tmp_path / "data" / "out" / "rag.json").exists()


async def test_a_worker_killed_mid_extraction_is_resumed_by_another_without_paying_twice(
    db_engine: Engine, worker_a: Session, worker_b: Session, tmp_path: Path
) -> None:
    """The plan's resume test: the job resumes at `extract` and sends no request for a paper
    whose insight was already saved."""
    job_id = queue_and_claim(db_engine, worker_a, A)
    first = Scripted(hang_after=3)
    task = asyncio.create_task(PipelineOrchestrator(deps(tmp_path, first)).run(worker_a, job_id))
    await first.hanging.wait()
    task.cancel()  # the worker process dies with a request in flight
    with pytest.raises(asyncio.CancelledError):
        await task

    with Session(db_engine) as check:
        saved = set(check.scalars(select(Insight.paper_id)))
    assert len(saved) == 3 and saved == set(first.extractions())
    interrupted = stored(db_engine, job_id)
    assert (interrupted.status, interrupted.stage) == (JobStatus.RUNNING, JobStage.EXTRACT)
    assert "extract" not in interrupted.checkpoint and interrupted.error_type is None
    before = calls_by_paper(db_engine, job_id)

    # Worker A's lease lapses; worker B takes the job over and resumes it.
    with Session(db_engine) as admin:
        row = admin.get(Job, job_id)
        assert row is not None
        row.lease_expires_at = utcnow() - timedelta(minutes=5)
        admin.commit()
    assert JobRepository(worker_b).reclaim_expired(B, max_attempts=3) is not None
    worker_b.commit()
    second = Scripted()
    failing_search = arxiv(status=500)  # the search must not run again
    outcome = await PipelineOrchestrator(deps(tmp_path, second, failing_search)).run(
        worker_b, job_id
    )

    assert outcome.kind is OutcomeKind.COMPLETED
    job = stored(db_engine, job_id)
    selected = {s["paper_id"] for s in job.checkpoint["rank"]["selected"]}
    assert job.checkpoint["rank"] == interrupted.checkpoint["rank"]  # never re-ranked
    assert sorted(second.extractions()) == sorted(selected - saved)
    after = calls_by_paper(db_engine, job_id)
    assert all(after[pid] == before[pid] for pid in saved)  # no new request for a saved paper
    assert sorted(job.checkpoint["extract"]["cached"]) == sorted(saved)
    assert len(job.checkpoint["extract"]["insight_ids"]) == TOP_K
    assert (job.status, job.lease_owner, job.attempts) == (JobStatus.COMPLETE, B, 2)


async def test_a_search_that_finds_nothing_fails_no_papers_found_before_ranking(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = queue_and_claim(db_engine, worker_a, A)
    provider = Scripted()
    orchestrator = PipelineOrchestrator(deps(tmp_path, provider, arxiv(EMPTY_XML)))
    outcome = await orchestrator.run(worker_a, job_id)

    assert (outcome.kind, outcome.code, outcome.stage) == (
        OutcomeKind.FAILED,
        PipelineErrorCode.NO_PAPERS_FOUND,
        JobStage.SEARCH,
    )
    job = stored(db_engine, job_id)
    assert (job.status, job.error_type) == (JobStatus.FAILED, "NO_PAPERS_FOUND")
    assert job.error_message == MESSAGES[PipelineErrorCode.NO_PAPERS_FOUND]
    assert set(job.checkpoint) == {"request"}
    assert provider.requests == [] and count(db_engine, Paper) == 0


async def test_an_arxiv_failure_is_an_upstream_error_with_no_detail_stored(
    db_engine: Engine, worker_a: Session, tmp_path: Path
) -> None:
    job_id = queue_and_claim(db_engine, worker_a, A)
    client = arxiv("Bad Request: see https://arxiv.org/help/api", status=400)
    outcome = await PipelineOrchestrator(deps(tmp_path, Scripted(), client)).run(worker_a, job_id)

    assert (outcome.kind, outcome.code) == (
        OutcomeKind.FAILED,
        PipelineErrorCode.UPSTREAM_ARXIV_ERROR,
    )
    job = stored(db_engine, job_id)
    assert job.error_message == MESSAGES[PipelineErrorCode.UPSTREAM_ARXIV_ERROR]
    assert set(job.checkpoint) == {"request"} and count(db_engine, Paper) == 0
