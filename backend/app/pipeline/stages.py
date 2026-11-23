"""The five pipeline stages in one shape, for the orchestrator (Phase 7, plan step B1/B2).

Each adapter is a thin wrapper over an in-job stage function (`search_in_job`,
`rank_in_job`, `extract_in_job`, `build_graph_in_job`, `build_landscape_in_job`): it gathers
the function's arguments from the run's dependencies and the job's own checkpoint and calls
it. No domain logic lives here. Every stage runs inside a `running` job, reads its inputs
from that job's checkpoint and records its own checkpoint under `checkpoint_key`; what it
leaves uncommitted, the orchestrator commits. The map stage completes the job itself.

`PipelineDeps` holds what the stages need, injectable for tests. Nothing in it touches the
network when it is built: the arXiv client, the embedder and the LLM client are created on
first use. `PipelineDeps.prepare()` checks, before any stage runs and with no I/O beyond
reading the prompt files, the configuration that would otherwise fail halfway through a
paid job: the provider and its API key, `USD_TO_INR`, a price for both models, the prompts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from app.config import Settings
from app.graph.concepts import load_alias_table
from app.ingestion.arxiv_client import ArxivClient
from app.llm.ledger import BudgetPolicy, Reservation
from app.llm.pricing import worst_case_usd
from app.llm.prompts.registry import Prompt, extraction_prompt, label_prompt, overview_prompt
from app.llm.types import AttemptInfo, AttemptOutcome
from app.ml.embedder import Embedder, get_embedder
from app.pipeline.errors import NoPapersFound
from app.pipeline.extract import (
    ClientFactory,
    default_client_factory,
    extract_in_job,
    rank_in_job,
)
from app.pipeline.graph import build_graph_in_job
from app.pipeline.ingest import search_in_job
from app.pipeline.landscape import CHECKPOINT as MAP_CHECKPOINT
from app.pipeline.landscape import build_landscape_in_job
from app.ranking.config import RankingConfig, load_ranking_config
from app.storage.models import JobStage
from app.storage.repositories import JobRepository


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class PipelineDeps:
    """What a pipeline run needs. Every default is built lazily, on first use.

    - `make_client`: the LLM client factory; None builds the configured provider in
      `prepare()` (no request is sent).
    - `arxiv_client`: builds the arXiv client for one search; None uses the settings.
    - `embedder`: returns the embedder; called once per run, when a stage first needs it.
    - `ranking_config`: returns the ranking weights; read when the rank stage runs.
    - `clock`: the ranking clock (recency is measured from it).
    - `top_k`, `max_results`, `alias_path`: overrides; None keeps each stage's default.
    """

    settings: Settings
    make_client: ClientFactory | None = None
    arxiv_client: Callable[[], ArxivClient] | None = None
    embedder: Callable[[], Embedder] = get_embedder
    ranking_config: Callable[[], RankingConfig] = load_ranking_config
    clock: Callable[[], datetime] = _now
    top_k: int | None = None
    max_results: int | None = None
    alias_path: Path | None = None

    def prepare(self) -> PreparedDeps:
        """Validate the configuration and build what every LLM stage shares.

        Raises `LLMConfigError` (no API key, no `USD_TO_INR`, a deferred provider),
        `UnknownModelPrice` (a model with no recorded price) and `AliasTableError` (an invalid
        concept alias table, which the graph stage would otherwise hit only after paid
        extraction) before any stage runs. Sends
        nothing: the probe client below gets a ledger that refuses every reservation.
        """
        settings = self.settings
        policy = BudgetPolicy.from_settings(settings)
        prompt = extraction_prompt()
        label_prompt()  # each prompt is pinned by sha256: a changed file fails here
        overview_prompt()
        load_alias_table(self.alias_path or settings.concept_aliases_path)
        make_client = self.make_client or default_client_factory(settings)
        probe = make_client(_RefuseAll())
        for model in (settings.extraction_model, settings.landscape_model):
            worst_case_usd(probe.ledger_model(model), 1, 1)  # UnknownModelPrice if unpriced
        return PreparedDeps(deps=self, policy=policy, prompt=prompt, make_client=make_client)


class _RefuseAll:
    """A ledger for the configuration probe: it admits no request."""

    def reserve(self, info: AttemptInfo, worst_case_usd: float) -> Reservation:
        raise AssertionError("the configuration probe must not send a request")

    def settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        raise AssertionError("the configuration probe must not send a request")


@dataclass
class PreparedDeps:
    """Validated dependencies for one run. The embedder is built on first use and kept."""

    deps: PipelineDeps
    policy: BudgetPolicy
    prompt: Prompt
    make_client: ClientFactory
    _embedder: Embedder | None = field(default=None, repr=False)

    @property
    def settings(self) -> Settings:
        return self.deps.settings

    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = self.deps.embedder()
        return self._embedder


@dataclass(frozen=True)
class StageContext:
    """One stage's view of the run: the worker's session, the job and the topic text."""

    session: Session
    job_id: UUID
    topic_text: str
    deps: PreparedDeps


@dataclass(frozen=True)
class StageResult:
    """What a stage reports to the orchestrator (for its log line only)."""

    facts: dict[str, Any] = field(default_factory=dict)


class Stage(Protocol):
    """A pipeline stage. `run` records `checkpoint_key` on the job (the map stage also
    completes it) and raises on failure; the orchestrator commits and handles errors."""

    @property
    def name(self) -> JobStage: ...

    @property
    def checkpoint_key(self) -> str: ...

    async def run(self, ctx: StageContext) -> StageResult: ...


class SearchStage:
    name = JobStage.SEARCH
    checkpoint_key = "search"

    async def run(self, ctx: StageContext) -> StageResult:
        deps = ctx.deps.deps
        factory = deps.arxiv_client or (lambda: ArxivClient.from_settings(deps.settings))
        client = factory()
        try:
            report = await search_in_job(
                ctx.session, ctx.job_id, ctx.topic_text, client=client, max_results=deps.max_results
            )
        finally:
            await client.aclose()
        if report.unique_count == 0:
            raise NoPapersFound(f"the search for topic '{report.topic_slug}' found no paper")
        return StageResult({"papers": report.unique_count, "inserted": report.inserted})


class RankStage:
    name = JobStage.RANK
    checkpoint_key = "rank"

    async def run(self, ctx: StageContext) -> StageResult:
        deps = ctx.deps.deps
        job = JobRepository(ctx.session).ensure_running(ctx.job_id)
        search = job.checkpoint.get("search")
        ranked = rank_in_job(
            ctx.session,
            ctx.job_id,
            ctx.topic_text,
            search=dict(search) if isinstance(search, dict) else {},
            embedder=ctx.deps.embedder(),
            ranking_config=deps.ranking_config(),
            k=deps.top_k,
            now=deps.clock(),
        )
        return StageResult({"pool": len(ranked.papers), "selected": len(ranked.result.papers)})


class ExtractStage:
    name = JobStage.EXTRACT
    checkpoint_key = "extract"

    async def run(self, ctx: StageContext) -> StageResult:
        report = await extract_in_job(
            ctx.session,
            ctx.job_id,
            settings=ctx.deps.settings,
            policy=ctx.deps.policy,
            prompt=ctx.deps.prompt,
            make_client=ctx.deps.make_client,
        )
        return StageResult(
            {
                "cached": report.count("cached"),
                "extracted": report.count("new"),
                "transport_failed": report.count("transport_failed"),
                "skipped_budget": report.count("skipped_budget"),
                "requests": report.requests,
            }
        )


class GraphStage:
    name = JobStage.GRAPH
    checkpoint_key = "graph"

    async def run(self, ctx: StageContext) -> StageResult:
        report = build_graph_in_job(
            ctx.session,
            ctx.job_id,
            settings=ctx.deps.settings,
            embedder=ctx.deps.embedder(),
            alias_path=ctx.deps.deps.alias_path,
        )
        return StageResult({"insights": report.insights_used, "edges": report.edges_written})


class MapStage:
    name = JobStage.MAP
    checkpoint_key = MAP_CHECKPOINT

    async def run(self, ctx: StageContext) -> StageResult:
        report = await build_landscape_in_job(
            ctx.session,
            ctx.job_id,
            settings=ctx.deps.settings,
            make_client=ctx.deps.make_client,
            embedder=ctx.deps.embedder(),
        )
        return StageResult({"landscape_id": report.landscape_id, "requests": report.requests})


def default_stages() -> tuple[Stage, ...]:
    """The fixed pipeline, in order (plan section 3.2)."""
    return (SearchStage(), RankStage(), ExtractStage(), GraphStage(), MapStage())
