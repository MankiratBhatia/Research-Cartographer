"""Stage 5 of the pipeline: the landscape (plan section 12), and its reload from the database.

`build_landscape` is contract C1 of `docs/EVALUATION_PROTOCOL_PHASE_6.md`. Its input is the
topic's latest completed job, which must carry a `graph` checkpoint (run `make graph` after
`make extract`); the selected papers are the `rank` checkpoint's entries, their insights the
`extract` checkpoint's (contract C3: a paper is usable when its checkpoint insight still
exists and is `ok`; the source hash is not re-checked).

Typed errors, raised before any job, request, row or file exists (contract C2):

- `LandscapeNotReady`: the topic is not ingested, its latest completed job has no `graph`
  checkpoint (no graph build for its latest extraction), or the checkpoints lack what the
  stage needs (a rank entry without `role`, an extract checkpoint without `model` /
  `prompt_version`, a selected paper missing from `papers`);
- `InsufficientCoverage`: fewer usable papers than `Settings.landscape_min_usable_papers`
  (attributes `usable` and `minimum`).

Re-run rule (S12). The build's inputs are recorded in its job's `map` checkpoint as
`inputs`: the graph build it read (`graph_job_id`, the job that wrote the `graph`
checkpoint, which fixes the search, rank, extraction and graph it was built from), the
landscape model and the ledger identity the client records requests under (so a fixture
or stand-in build is never reused for a real one), effort, `max_tokens`, both prompts'
versions and sha256, the embedding model, the open-problem threshold and the graph display
caps. Unless `force=True`, when the topic's CURRENT landscape was built by a job whose
`map.inputs` equal the inputs computed now, nothing is built: no job, no request, no row;
the stored landscape is reloaded, its file rewritten and returned with `reused=True`. Any
change (a new graph build after a new extraction, another model, prompt or setting) builds
a new version.

The build runs one job (`map` stage). It copies the `search`, `rank`, `extract` and `graph`
checkpoints forward (each keeping, or getting, its `source_job_id`), so `make rank`, `make
extract`, `make graph` and the next landscape still find their inputs. Deterministic work
(embeddings, clustering, fact sheets, open problems) is done before any request; the two
LLM sections run through the labeller and the narrator with the job's `DatabaseLedger`
(one `llm_calls` row per request, under this job), the lease renewed around them. Transport
and budget failures become fallbacks inside those modules and are recorded as events; a
fatal provider error (or any other error) fails the job and is re-raised, and nothing of the
landscape is written.

Persistence (plan 12.7, S13), in ONE transaction with the job's completion: the previous
current landscape of the topic is marked `is_current = false`; the new `landscapes` row
(version = highest + 1, current), its `themes`, `landscape_papers`, and landscape-scoped
copies of the landscape's edges: exactly the global edges whose source is a USABLE selected
paper and whose `insight_id` is that paper's checkpoint insight (the one contract C3 makes it
usable by). Edges a selected paper carries from any other insight (another topic's
extraction, another model or prompt) are left out, so a non-usable paper contributes no
concept. The fact sheets, the graph, the timeline, the checkpoint's `scoped_edges` count and
the reload all see only this set. RELATED_TO is never stored; it is derived on
serialisation.
Before committing, the session is expired and the document is reloaded from the flushed
rows; if it differs from the composed one the transaction is rolled back and the job fails,
so a stored landscape always reloads to exactly what was built. The file
`<settings.data_dir>/out/<slug>.json` (`to_json` of the reloaded document) is written only
after the commit.

Where the document lives (no schema change):

- `landscapes`: `version`, `job_id`, `is_current`, `generated_at` (= `provenance.generated_at`),
  `overview_md`, `timeline` (the buckets as JSON), `open_problems` (as JSON), `coverage`
  (the documented keys only), `model` (the landscape model), `prompt_version`
  (`<label>+<overview>`), `embedding_model`;
- `themes`: rank, title, description, paper ids, concept ids, centroid (float32 bytes),
  coherence; `label_source`, `fallback_basis`, `distinguishes_from` and the rendered
  `concept_labels` come from `coverage.labels.themes[]`;
- `landscape_papers`: rank, final score, breakdown, role, theme; title, `abs_url` and
  publication date come from `papers`;
- the graph is re-serialised from the landscape-scoped edges, the `concepts` rows they reach
  and the `papers` rows, with the parameters recorded in the job's `map` checkpoint (`graph`:
  the graph job, its finish time as `as_of`, the display caps, the copied meta);
- the usable flags: `map.usable_paper_ids` of the job's checkpoint;
- `provenance`: `coverage.numbers` and `generated_at`.

Known limit: the reload reads shared rows that later stages may change. A re-ingest that
changes a paper's title or date, a graph build of another topic that recomputes a shared
concept's `kind` or global `mention_count`, or a re-extraction that replaces an insight
(the scoped edge's `insight_id` is `ON DELETE SET NULL`, so the serialiser then drops it)
make a later reload differ from the file written at build time. The stage reads concepts,
papers and edges BEFORE the two model calls and re-reads them in the reload self-check, so a
concurrent graph build or extraction of ANOTHER topic that changes a shared concept or
insight in that window fails the job after the calls were paid for. And a landscape whose
labels or overview fell back after a transport or budget failure is reused by the re-run
rule like any other, until its inputs change or `force=True` is passed.

In one job (Phase 7). `build_landscape_in_job` runs the same stage inside a job that is
already running and has gone through rank, extract and graph: its inputs are that job's OWN
checkpoints (`rank`, `extract`, `graph`), with the same C2 checks raised before any request or
landscape row (the job exists; the caller fails it). The graph's `as_of` is the finish time of
the job that wrote the `graph` checkpoint, or, when that job is this unfinished one, the
checkpoint's `built_at`. Requests go through a ledger scoped to `LANDSCAPE_PURPOSES`, and the
coverage `llm` figures count only those, so a job that also ran extraction reports only the
landscape's requests; the job's completion records its whole known cost. There is no re-run
check (the inputs key names this job's graph, so it never equals an earlier landscape's) but
`map.inputs` is recorded as for the CLI. `build_landscape` is the CLI's wrapper around the
same stage and keeps contract C1.

Layering: the only module that touches both storage and `app.landscape` / `app.llm`; the
model is called only inside the labeller and the narrator (plan 13.3).
"""

from __future__ import annotations

import asyncio
import math
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import expand_topic
from app.graph.dto import GraphDTO
from app.graph.serialise import ConceptInput, EdgeInput, PaperInput, as_utc, serialise_graph
from app.landscape.assembler import (
    LLMUsage,
    RankedPaper,
    assemble,
    coverage_object,
    draft_themes,
)
from app.landscape.cluster import cluster_papers
from app.landscape.coverage import CoverageFacts, ExtractionCounts
from app.landscape.dto import (
    ClusteringDTO,
    LandscapeDTO,
    LandscapePaperDTO,
    OpenProblemDTO,
    ProvenanceDTO,
    ThemeDTO,
    TimelineBucketDTO,
    to_json,
)
from app.landscape.factsheet import (
    SheetConcept,
    SheetPaper,
    ThemeText,
    build_label_sheet,
    build_overview_sheet,
)
from app.landscape.labeller import PURPOSE_LABEL, PURPOSE_LABEL_RETRY, Labeller
from app.landscape.narrator import PURPOSE_OVERVIEW, PURPOSE_OVERVIEW_RETRY, Narrator
from app.landscape.problems import LimitationSpan, ProblemPaper, find_open_problems
from app.landscape.timeline import TimelinePaper, build_timeline
from app.llm.ledger import BudgetPolicy, RequestLedger, Reservation
from app.llm.prompts.registry import Prompt, label_prompt, overview_prompt
from app.llm.types import AttemptInfo, AttemptOutcome
from app.ml.embedder import Embedder, get_embedder
from app.pipeline.extract import ClientFactory, default_client_factory
from app.pipeline.llm_ledger import DatabaseLedger
from app.pipeline.rank import embed_papers
from app.storage.models import (
    Insight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    Landscape,
    NodeType,
    PaperRole,
    Topic,
    utcnow,
)
from app.storage.repositories import (
    ConceptRepository,
    EdgeRecord,
    GraphEdgeRepository,
    JobRepository,
    LandscapePaperRecord,
    LandscapeRecord,
    LandscapeRepository,
    LLMCallRepository,
    PaperRepository,
    ThemeRecord,
    TopicRepository,
    vector_to_bytes,
)

log = structlog.get_logger(__name__)

CHECKPOINT = "map"
_CARRIED = ("search", "rank", "extract", "graph")

# The request purposes the landscape stage sends and budgets. One worker job also runs the
# extract stage, whose requests count against its own budget, not this one.
LANDSCAPE_PURPOSES = frozenset(
    {PURPOSE_LABEL, PURPOSE_LABEL_RETRY, PURPOSE_OVERVIEW, PURPOSE_OVERVIEW_RETRY}
)


class LandscapeError(Exception):
    """The topic's landscape cannot be built or loaded."""


class LandscapeNotReady(LandscapeError):
    """Prerequisites missing: no graph build for the topic's latest extraction (C2)."""


class InsufficientCoverage(LandscapeError):
    """Fewer usable papers than the minimum: no landscape is built (C2)."""

    def __init__(self, slug: str, usable: int, minimum: int) -> None:
        super().__init__(
            f"topic '{slug}' has {usable} usable papers (selected, with an ok insight); "
            f"a landscape needs at least {minimum}"
        )
        self.usable = usable
        self.minimum = minimum


@dataclass(frozen=True)
class LandscapeReport:
    topic_slug: str
    landscape_id: int
    version: int
    job_id: UUID | None  # the job that built the landscape (an earlier one when reused)
    dto: LandscapeDTO  # as reloaded from the database
    reused: bool
    out_path: Path
    requests: int  # sent by this run (0 when reused)
    cost_inr: float  # known spend of this run
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0


# ---------------------------------------------------------------------------- inputs
@dataclass(frozen=True)
class _Selected:
    paper_id: str
    rank: int
    score: float
    role: str
    breakdown: dict[str, Any]
    title: str
    abs_url: str | None
    published_at: datetime | None  # aware UTC
    citation_count: int | None
    insight_id: int | None
    status: str | None  # ok | unusable | failed; None = missing
    method_name: str | None
    method_summary: str | None
    limitations: tuple[str, ...]
    spans: tuple[LimitationSpan, ...]

    @property
    def usable(self) -> bool:
        return self.status == InsightStatus.OK.value

    @property
    def year(self) -> int | None:
        return self.published_at.year if self.published_at is not None else None


@dataclass(frozen=True)
class _Inputs:
    topic_id: int
    topic: str  # the topic's stored text (`topics.raw_query`)
    slug: str
    expanded_queries: tuple[str, ...]
    carried: dict[str, dict[str, Any]]
    selected: tuple[_Selected, ...]  # rank order
    graph_job_id: str
    graph: dict[str, Any]  # the map checkpoint's `graph` record (serialisation parameters)
    edges: tuple[EdgeRecord, ...]  # global edges of usable papers from their checkpoint insight
    concepts: dict[int, ConceptInput]

    @property
    def usable(self) -> list[_Selected]:
        return [p for p in self.selected if p.usable]


def _not_ready(slug: str, message: str) -> LandscapeNotReady:
    return LandscapeNotReady(f"topic '{slug}': {message}")


def _carry(source: Job) -> dict[str, dict[str, Any]]:
    carried: dict[str, dict[str, Any]] = {}
    for name in _CARRIED:
        if name in source.checkpoint:
            part = dict(source.checkpoint[name])
            part.setdefault("source_job_id", str(source.id))
            carried[name] = part
    return carried


def _read_inputs(session: Session, slug: str, settings: Settings) -> _Inputs:
    """The CLI's inputs: the topic's latest completed job. Raises the C2 errors; writes
    nothing."""
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise _not_ready(slug, "not ingested; run `make ingest`")
    source = JobRepository(session).latest_complete(topic.id)
    if source is None or "graph" not in source.checkpoint:
        raise _not_ready(
            slug, "no completed graph build for its latest extraction; run `make graph`"
        )
    return _inputs_from(session, topic, source, slug, settings)


def _read_job_inputs(session: Session, job: Job, settings: Settings) -> _Inputs:
    """A worker job's inputs: its own checkpoints. Raises the C2 errors; writes nothing."""
    topic = session.get(Topic, job.topic_id)
    if topic is None:
        raise LandscapeError(f"job {job.id} names a topic that does not exist")
    if "graph" not in job.checkpoint:
        raise _not_ready(
            topic.slug, f"job {job.id} has no graph checkpoint; the graph stage must run first"
        )
    return _inputs_from(session, topic, job, topic.slug, settings)


def _inputs_from(
    session: Session, topic: Topic, source: Job, slug: str, settings: Settings
) -> _Inputs:
    """Everything the build reads from `source`'s checkpoints (which carry `graph`), as plain
    values. Raises the C2 errors; writes nothing."""
    jobs = JobRepository(session)
    if "rank" not in source.checkpoint or "extract" not in source.checkpoint:
        raise _not_ready(slug, "the graph build carries no rank or extract checkpoint")
    carried = _carry(source)
    extract, entries = carried["extract"], carried["rank"].get("selected", [])
    if not extract.get("model") or not extract.get("prompt_version"):
        raise _not_ready(slug, "the extract checkpoint names no model or prompt version")
    if any("role" not in e for e in entries):
        raise _not_ready(slug, "the rank checkpoint predates roles; run `make extract` again")

    ids = [int(i) for i in extract.get("insight_ids", [])]
    rows = {r.id: r for r in session.scalars(select(Insight).where(Insight.id.in_(ids)))}
    by_paper: dict[str, Insight] = {}
    for insight_id in ids:  # checkpoint order: the first existing insight of a paper
        if (row := rows.get(insight_id)) is not None:
            by_paper.setdefault(row.paper_id, row)

    pids = [str(e["paper_id"]) for e in entries]
    papers = {p.id: p for p in PaperRepository(session).get_by_ids(pids)}
    if missing := [p for p in pids if p not in papers]:
        raise _not_ready(slug, f"selected papers missing from the database: {missing}")

    selected = []
    for position, entry in enumerate(entries, start=1):
        pid = str(entry["paper_id"])
        paper, insight = papers[pid], by_paper.get(pid)
        selected.append(
            _Selected(
                paper_id=pid,
                rank=int(entry.get("rank", position)),
                score=float(entry["score"]),
                role=str(entry["role"]),
                breakdown=dict(entry.get("breakdown", {})),
                title=paper.title,
                abs_url=paper.abs_url,
                published_at=as_utc(paper.published_at) if paper.published_at else None,
                citation_count=paper.citation_count,
                insight_id=insight.id if insight else None,
                status=insight.status.value if insight else None,
                method_name=insight.method_name if insight else None,
                method_summary=insight.method_summary if insight else None,
                limitations=tuple(insight.limitations or ()) if insight else (),
                spans=tuple(
                    LimitationSpan(s.id, s.field, s.quote)
                    for s in (insight.spans if insight else [])
                ),
            )
        )
    selected.sort(key=lambda p: (p.rank, p.paper_id))
    usable = sum(1 for p in selected if p.usable)
    if usable < settings.landscape_min_usable_papers:
        raise InsufficientCoverage(slug, usable, settings.landscape_min_usable_papers)

    # The landscape's edges: those a USABLE selected paper's checkpoint insight produced.
    # Edges a selected paper carries from any other insight (another topic's extraction,
    # another model or prompt) are not this landscape's, so a non-usable paper brings none.
    own_insight = {p.paper_id: p.insight_id for p in selected if p.usable}
    stored = GraphEdgeRepository(session).for_papers(list(own_insight))
    edges = tuple(
        EdgeRecord(e.src_type, e.src_id, e.dst_type, e.dst_id, e.relation, e.weight, e.insight_id)
        for e in stored
        if e.insight_id is not None and e.insight_id == own_insight.get(e.src_id)
    )
    concept_ids = {int(e.dst_id) for e in edges if e.dst_type is NodeType.CONCEPT}
    concepts = {
        c.id: ConceptInput(c.id, c.canonical_label, c.label_norm, c.kind.value, c.mention_count)
        for c in ConceptRepository(session).by_ids(concept_ids).values()
    }

    graph_cp = carried["graph"]
    graph_job_id = str(graph_cp["source_job_id"])
    graph_uuid = _uuid(graph_job_id)
    graph_job = jobs.get(graph_uuid) if graph_uuid is not None else None
    as_of: datetime | None = None
    if graph_job is not None and graph_job.finished_at is not None:
        as_of = as_utc(graph_job.finished_at)
    elif graph_job is not None and graph_job.id == source.id and graph_cp.get("built_at"):
        # Written earlier in this same, still running job: the graph's own time.
        as_of = as_utc(datetime.fromisoformat(str(graph_cp["built_at"])))
    graph = {
        "source_job_id": graph_job_id,
        "as_of": as_of.isoformat() if as_of else None,
        "max_concept_nodes": settings.max_concept_nodes,
        "max_related_edges": settings.max_related_edges,
        "meta": {
            "topic": slug,
            "graph_job_id": graph_job_id,
            "threshold": graph_cp.get("threshold"),
            "embedding_model": graph_cp.get("embedding_model"),
            "alias_file_sha256": graph_cp.get("alias_file_sha256"),
        },
    }
    return _Inputs(
        topic_id=topic.id,
        topic=topic.raw_query,
        slug=slug,
        expanded_queries=tuple(topic.expanded_queries or ()),
        carried=carried,
        selected=tuple(selected),
        graph_job_id=graph_job_id,
        graph=graph,
        edges=edges,
        concepts=concepts,
    )


def _uuid(value: str) -> UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _inputs_key(
    inputs: _Inputs,
    settings: Settings,
    prompts: tuple[Prompt, Prompt],
    ledger_model: str,
    embedder: Embedder,
) -> dict[str, Any]:
    """What a landscape is a function of (the re-run rule in the module docstring)."""
    label, overview = prompts
    return {
        "graph_job_id": inputs.graph_job_id,
        "landscape_model": settings.landscape_model,
        "ledger_model": ledger_model,
        "landscape_effort": settings.landscape_effort,
        "landscape_max_tokens": settings.landscape_max_tokens,
        "label_prompt": [label.version, label.sha256],
        "overview_prompt": [overview.version, overview.sha256],
        "embedding_model": embedder.model_name,
        "open_problem_threshold": settings.open_problem_threshold,
        "max_concept_nodes": settings.max_concept_nodes,
        "max_related_edges": settings.max_related_edges,
    }


class _NoRequests:
    """A ledger that admits nothing: used only to ask a client for its ledger identity."""

    def reserve(self, info: AttemptInfo, worst_case_usd: float) -> Reservation:
        raise RuntimeError("this client is only asked for its ledger model")

    def settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        raise RuntimeError("this client is only asked for its ledger model")


class _MeteredLedger:
    """Delegates to the job's ledger and keeps the worst case of every request whose cost
    is not known (still in flight, or settled without usage): `unknown_cost_worst_inr`."""

    def __init__(self, inner: RequestLedger) -> None:
        self._inner = inner
        self._unknown: dict[int, float] = {}
        self.largest_worst_usd = 0.0  # the dearest request this attempt reserved

    def reserve(self, info: AttemptInfo, worst_case_usd: float) -> Reservation:
        reservation = self._inner.reserve(info, worst_case_usd)
        self._unknown[reservation.id] = worst_case_usd
        self.largest_worst_usd = max(self.largest_worst_usd, worst_case_usd)
        return reservation

    @property
    def unknown_count(self) -> int:
        """This attempt's requests whose cost is not known."""
        return len(self._unknown)

    def settle(self, reservation: Reservation, outcome: AttemptOutcome) -> None:
        self._inner.settle(reservation, outcome)
        if outcome.usage is not None:
            self._unknown.pop(reservation.id, None)

    @property
    def unknown_worst_usd(self) -> float:
        return math.fsum(self._unknown.values())


def _reusable(session: Session, topic_id: int, key: Mapping[str, Any]) -> Landscape | None:
    current = LandscapeRepository(session).current_for_topic(topic_id)
    if current is None or current.job_id is None:
        return None
    job = JobRepository(session).get(current.job_id)
    if job is None or job.checkpoint.get(CHECKPOINT, {}).get("inputs") != dict(key):
        return None
    return current


def _still_running(jobs: JobRepository, job_id: UUID) -> bool:
    job = jobs.get(job_id)
    return job is not None and job.status is JobStatus.RUNNING


def _write(path: Path, dto: LandscapeDTO) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(to_json(dto), encoding="utf-8")
    partial.replace(path)


# ------------------------------------------------------------------------------ build
async def build_landscape(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    make_client: ClientFactory | None = None,
    embedder: Embedder | None = None,
    force: bool = False,
) -> LandscapeReport:
    """Build (or, with unchanged inputs, reuse) the landscape of `topic_text` (contract C1).

    Raises `LandscapeNotReady` and `InsufficientCoverage` before anything is written,
    `ActiveJobExists` and `LLMConfigError` before any job exists; during the run an error
    fails the job and is re-raised (`JobAbandoned` leaves a reaped job as it is).
    """
    started = time.monotonic()
    settings = settings or get_settings()
    slug = expand_topic(topic_text).slug
    inputs = _read_inputs(session, slug, settings)
    prompts = (label_prompt(), overview_prompt())
    client_factory = make_client or default_client_factory(settings)
    embedder = embedder or get_embedder()
    ledger_model = client_factory(_NoRequests()).ledger_model(settings.landscape_model)
    key = _inputs_key(inputs, settings, prompts, ledger_model, embedder)
    out_path = settings.data_dir / "out" / f"{slug}.json"

    if not force and (current := _reusable(session, inputs.topic_id, key)) is not None:
        dto = load_landscape_row(session, current)
        session.commit()  # end the read transaction; nothing was written
        _write(out_path, dto)
        log.info("landscape_reused", topic=slug, landscape_id=dto.landscape_id)
        return LandscapeReport(
            topic_slug=slug,
            landscape_id=dto.landscape_id,
            version=dto.version,
            job_id=current.job_id,
            dto=dto,
            reused=True,
            out_path=out_path,
            requests=0,
            cost_inr=0.0,
            warnings=_warnings(dto),  # a reused fallback is still a fallback
            seconds=time.monotonic() - started,
        )

    policy = BudgetPolicy.from_settings(settings)  # a missing USD_TO_INR fails before a job
    ranked_papers = PaperRepository(session).get_by_ids([p.paper_id for p in inputs.selected])
    vectors, _ = embed_papers(session, embedder, ranked_papers)
    session.commit()  # the embedding cache only

    jobs = JobRepository(session)
    if abandoned := jobs.fail_stale(topic_id=inputs.topic_id):
        session.commit()
        log.warning("stale_jobs_reaped", topic=slug, job_ids=[str(j.id) for j in abandoned])
    job = jobs.create(inputs.topic_id)
    jobs.start(job)
    session.commit()
    job_id = job.id

    try:
        report = await _run(
            session, job_id, inputs, vectors, settings, policy, prompts, client_factory,
            embedder, key, out_path, entry_checkpoint=inputs.carried,
        )  # fmt: skip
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
        log.warning("landscape_failed", topic=slug, job_id=str(job_id), error=str(exc))
        raise
    _write(out_path, report.dto)  # after the commit, from the reloaded document
    return replace(report, seconds=time.monotonic() - started)


async def build_landscape_in_job(
    session: Session,
    job_id: UUID,
    *,
    settings: Settings | None = None,
    make_client: ClientFactory | None = None,
    embedder: Embedder | None = None,
) -> LandscapeReport:
    """Run the landscape stage inside an existing `running` job and complete the job.

    The inputs are the job's own `rank`, `extract` and `graph` checkpoints. Raises
    `LandscapeNotReady` / `InsufficientCoverage` before any request or landscape row, and
    `LLMConfigError` before any request. The landscape, its rows, the `map` checkpoint and the
    job's completion (`cost_inr`: the whole job's known cost) are committed in ONE transaction;
    the file is written after it. On any error, the session is rolled back (nothing of the
    landscape is kept) and the error is re-raised with the job left as it is: failing it is the
    caller's job. A worker that lost the job (`LeaseLost`) or whose job was reaped
    (`JobAbandoned`) stores nothing. Requests already recorded on the job under
    `LANDSCAPE_PURPOSES` (an earlier attempt of a resumed job) count against this stage's
    budget and appear in its coverage figures.
    """
    started = time.monotonic()
    settings = settings or get_settings()
    try:
        job = JobRepository(session).ensure_running(job_id)
        inputs = _read_job_inputs(session, job, settings)
        prompts = (label_prompt(), overview_prompt())
        client_factory = make_client or default_client_factory(settings)
        embedder = embedder or get_embedder()
        ledger_model = client_factory(_NoRequests()).ledger_model(settings.landscape_model)
        key = _inputs_key(inputs, settings, prompts, ledger_model, embedder)
        out_path = settings.data_dir / "out" / f"{inputs.slug}.json"
        policy = BudgetPolicy.from_settings(settings)
        ranked_papers = PaperRepository(session).get_by_ids([p.paper_id for p in inputs.selected])
        vectors, _ = embed_papers(session, embedder, ranked_papers)
        session.commit()  # the embedding cache only
        report = await _run(
            session, job_id, inputs, vectors, settings, policy, prompts, client_factory,
            embedder, key, out_path, entry_checkpoint=None,
        )  # fmt: skip
    except BaseException:
        session.rollback()  # never leave part of a landscape for the caller to commit
        raise
    _write(out_path, report.dto)  # after the commit, from the reloaded document
    return replace(report, seconds=time.monotonic() - started)


async def _run(
    session: Session,
    job_id: UUID,
    inputs: _Inputs,
    vectors: Mapping[str, np.ndarray],
    settings: Settings,
    policy: BudgetPolicy,
    prompts: tuple[Prompt, Prompt],
    make_client: ClientFactory,
    embedder: Embedder,
    key: dict[str, Any],
    out_path: Path,
    *,
    entry_checkpoint: dict[str, dict[str, Any]] | None,
) -> LandscapeReport:
    """The stage: enter `map` (merging `entry_checkpoint`, the CLI's carried checkpoints),
    compute, call the model, persist and complete the job in one transaction."""
    jobs = JobRepository(session)
    job = jobs.ensure_running(job_id)
    jobs.enter_stage(job, JobStage.MAP, progress=0.0, checkpoint=entry_checkpoint)
    session.commit()

    # Deterministic work first: nothing is paid for before it has succeeded.
    clustering = cluster_papers([(p.paper_id, vectors[p.paper_id]) for p in inputs.selected])
    sheet_papers = {
        p.paper_id: SheetPaper(
            p.paper_id, p.title, p.year, p.rank, p.score, p.usable, p.method_name, p.method_summary
        )
        for p in inputs.selected
    }
    mentions = _mentions(inputs)
    label_sheet = build_label_sheet(clustering, sheet_papers, mentions)
    problems = find_open_problems(
        [
            ProblemPaper(p.paper_id, p.rank, p.usable, p.insight_id, p.limitations, p.spans)
            for p in inputs.selected
        ],
        embedder,
        threshold=settings.open_problem_threshold,
    )
    if problems.unquoted:
        log.warning("open_problem_limitations_unquoted", topic=inputs.slug,
                    count=len(problems.unquoted))  # fmt: skip

    job = jobs.ensure_running(job_id)
    jobs.update_progress(job, max(0.2, job.progress))  # renews the lease before a request
    session.commit()

    ledger = _MeteredLedger(DatabaseLedger(session, job, policy, purposes=LANDSCAPE_PURPOSES))
    client = make_client(ledger)
    model, effort, max_tokens = (
        settings.landscape_model,
        settings.landscape_effort,
        settings.landscape_max_tokens,
    )
    label_p, overview_p = prompts
    labeller = Labeller(client, label_p, model=model, effort=effort, max_tokens=max_tokens)
    labels = await labeller.label(label_sheet, fixture_key=inputs.slug)

    job = jobs.ensure_running(job_id)
    jobs.update_progress(job, max(0.5, job.progress))
    session.commit()

    overview_sheet = build_overview_sheet(
        inputs.topic,
        label_sheet,
        sheet_papers,
        mentions,
        [ThemeText(t.rank, t.title, t.description) for t in labels.themes],
    )
    narrator = Narrator(client, overview_p, model=model, effort=effort, max_tokens=max_tokens)
    overview = await narrator.narrate(overview_sheet, fixture_key=inputs.slug)

    job = jobs.ensure_running(job_id)
    jobs.update_progress(job, max(0.8, job.progress))
    session.commit()

    calls = LLMCallRepository(session)
    usage = calls.usage_for_job(job_id, purposes=LANDSCAPE_PURPOSES)  # this stage's requests
    job_cost_inr = calls.usage_for_job(job_id).cost_inr  # the whole job's known cost
    # A resumed map stage may find unknown-cost requests of an earlier attempt (a process
    # that died with requests in flight). Their own worst case was not stored, so each
    # counts at this attempt's dearest request, the rule the request ledger uses, or, if
    # this attempt reserved none, at the stage's whole cost cap: the budget admitted it
    # under that cap. A fresh stage (every CLI build) has none, so this adds nothing.
    earlier_unknown = max(0, usage.unknown_cost - ledger.unknown_count)
    worst_inr = policy.to_inr(ledger.unknown_worst_usd + earlier_unknown * ledger.largest_worst_usd)
    if earlier_unknown and ledger.largest_worst_usd == 0.0:
        worst_inr += earlier_unknown * policy.max_cost_inr
    llm = LLMUsage(
        requests=usage.requests,
        cost_inr=usage.cost_inr,
        unknown_cost_requests=usage.unknown_cost,
        unknown_cost_worst_inr=worst_inr,
    )

    # From here on, one transaction: the landscape, its rows, the checkpoint, completion.
    job = jobs.ensure_running(job_id)
    repo = LandscapeRepository(session)
    repo.retire_current(inputs.topic_id)
    generated_at = utcnow()
    row = repo.create(
        LandscapeRecord(
            topic_id=inputs.topic_id,
            job_id=job_id,
            version=repo.next_version(inputs.topic_id),
            generated_at=generated_at,
            model=model,
            prompt_version=f"{label_p.version}+{overview_p.version}",
            embedding_model=embedder.model_name,
        )
    )
    drafts = draft_themes(clustering, label_sheet, labels)
    theme_rows = repo.add_themes(
        row,
        (
            ThemeRecord(
                rank=d.rank,
                title=d.title,
                description=d.description,
                paper_ids=list(d.paper_ids),
                concept_ids=list(d.concept_ids),
                centroid=vector_to_bytes(np.asarray(d.centroid, dtype=np.float64)),
                coherence=d.coherence,
            )
            for d in drafts
        ),
    )
    theme_ids = {rank: t.id for rank, t in theme_rows.items()}
    theme_of = {pid: c.rank for c in clustering.clusters for pid in c.paper_ids}
    graph = _serialise(
        [
            PaperInput(
                p.paper_id,
                p.title,
                p.published_at,
                p.citation_count,
                p.role,
                theme_ids[theme_of[p.paper_id]],
            )
            for p in inputs.selected
        ],
        [_edge_input(e) for e in inputs.edges],
        inputs.concepts,
        inputs.graph,
    )
    timeline = build_timeline(
        [TimelinePaper(p.paper_id, p.rank, p.year) for p in inputs.selected], graph
    )
    facts = _coverage_facts(inputs, settings, prompts, embedder, generated_at)
    coverage = coverage_object(
        facts=facts,
        clustering=clustering,
        labels=labels,
        overview=overview,
        undated_papers=timeline.undated,
        llm=llm,
    )
    dto = assemble(
        topic=inputs.topic,
        slug=inputs.slug,
        landscape_id=row.id,
        version=row.version,
        job_id=str(job_id),
        clustering=clustering,
        themes=drafts,
        theme_ids=theme_ids,
        papers=[
            RankedPaper(
                paper_id=p.paper_id,
                title=p.title,
                abs_url=p.abs_url,
                published_at=p.published_at,
                rank=p.rank,
                final_score=p.score,
                breakdown=p.breakdown,
                role=p.role,
                usable=p.usable,
            )
            for p in inputs.selected
        ],
        graph=graph,
        timeline=timeline,
        open_problems=problems.problems,
        overview=overview,
        coverage=coverage,
        facts=facts,
    )
    repo.set_document(
        row,
        overview_md=dto.overview_md,
        coverage=dto.coverage,
        timeline=[b.model_dump(mode="json") for b in dto.timeline],
        open_problems=[p.model_dump(mode="json") for p in dto.open_problems],
    )
    repo.add_papers(
        row,
        theme_rows,
        (
            LandscapePaperRecord(
                paper_id=p.paper_id,
                theme_rank=p.theme_rank,
                rank=p.rank,
                final_score=p.final_score,
                score_breakdown=p.breakdown,
                role=PaperRole(p.role),
            )
            for p in dto.papers
        ),
    )
    scoped = GraphEdgeRepository(session).copy_to_landscape(row.id, inputs.edges)
    landscape_id = row.id
    jobs.update_progress(
        job,
        max(0.9, job.progress),
        checkpoint={
            CHECKPOINT: {
                "inputs": key,
                "landscape_id": landscape_id,
                "version": dto.version,
                "usable_paper_ids": [p.paper_id for p in inputs.usable],
                "graph": inputs.graph,
                "scoped_edges": scoped,
                "requests": llm.requests,
                "events": coverage["llm"]["events"],
            }
        },
    )

    # The stored rows must reload to exactly the document built, or nothing is kept.
    session.expire_all()
    reloaded = load_landscape_row(session, repo.get(landscape_id))
    if reloaded != dto:
        raise LandscapeError(f"landscape {landscape_id} does not reload to the document built")

    job = jobs.ensure_running(job_id)
    jobs.complete(job, cost_inr=job_cost_inr)
    session.commit()

    warnings = _warnings(dto)
    log.info(
        "landscape_done",
        topic=inputs.slug,
        job_id=str(job_id),
        landscape_id=landscape_id,
        version=dto.version,
        themes=len(dto.themes),
        scoped_edges=scoped,
        requests=llm.requests,
        cost_inr=round(llm.cost_inr, 4),
    )
    return LandscapeReport(
        topic_slug=inputs.slug,
        landscape_id=landscape_id,
        version=reloaded.version,
        job_id=job_id,
        dto=reloaded,
        reused=False,
        out_path=out_path,
        requests=llm.requests,
        cost_inr=llm.cost_inr,
        warnings=warnings,
    )


def _mentions(inputs: _Inputs) -> dict[str, list[SheetConcept]]:
    """Per usable paper, the concepts its landscape edges (from its checkpoint insight)
    reach, in edge order, each once. Non-usable papers have no landscape edges."""
    found: dict[str, dict[int, SheetConcept]] = {}
    for edge in inputs.edges:
        if edge.dst_type is not NodeType.CONCEPT:
            continue
        concept = inputs.concepts.get(int(edge.dst_id))
        if concept is None:
            continue
        found.setdefault(edge.src_id, {}).setdefault(
            concept.concept_id,
            SheetConcept(concept.concept_id, concept.label, concept.label_norm, concept.kind),
        )
    return {pid: list(by_id.values()) for pid, by_id in found.items()}


def _coverage_facts(
    inputs: _Inputs,
    settings: Settings,
    prompts: tuple[Prompt, Prompt],
    embedder: Embedder,
    generated_at: datetime,
) -> CoverageFacts:
    """The coverage numbers (protocol section 17, first row)."""
    search, extract = inputs.carried.get("search", {}), inputs.carried["extract"]
    queries = search.get("queries_used")
    pool = search.get("paper_ids", [])
    counts = {"ok": 0, "unusable": 0, "failed": 0, "missing": 0}
    for paper in inputs.selected:
        counts[paper.status or "missing"] += 1
    years = [p.year for p in inputs.selected if p.year is not None]
    label, overview = prompts
    return CoverageFacts(
        queries=len(queries) if isinstance(queries, list) else len(inputs.expanded_queries),
        papers_found=int(search.get("unique_count", len(pool))),
        papers_ranked=len(pool),
        papers_selected=len(inputs.selected),
        papers_usable=counts["ok"],
        extraction=ExtractionCounts(**counts),
        year_min=min(years) if years else None,
        year_max=max(years) if years else None,
        generated_at=generated_at,
        extraction_model=str(extract["model"]),
        extraction_prompt_version=str(extract["prompt_version"]),
        embedding_model=embedder.model_name,
        landscape_model=settings.landscape_model,
        label_prompt_version=label.version,
        overview_prompt_version=overview.version,
    )


def _warnings(dto: LandscapeDTO) -> list[str]:
    warnings = []
    fallback = sum(1 for t in dto.themes if t.label_source == "fallback")
    if fallback:
        warnings.append(f"{fallback} of {len(dto.themes)} theme labels are deterministic fallbacks")
    if dto.overview_source == "template":
        warnings.append("the overview is the deterministic template")
    for event in dto.coverage["llm"]["events"]:
        warnings.append(f"{event['section']} call: {event['kind']}")
    return warnings


# ------------------------------------------------------------------------- the graph
def _edge_input(e: EdgeRecord) -> EdgeInput:
    return EdgeInput(
        e.src_type.value,
        e.src_id,
        e.dst_type.value,
        e.dst_id,
        e.relation.value,
        e.weight,
        e.insight_id,
    )


def _serialise(
    papers: Sequence[PaperInput],
    edges: Sequence[EdgeInput],
    concepts: Mapping[int, ConceptInput],
    record: Mapping[str, Any],
) -> GraphDTO:
    """The landscape's graph: the same function of the same inputs at build and reload."""
    ordered = sorted(edges, key=lambda e: (e.src_type, e.src_id, e.dst_type, e.dst_id, e.relation))
    as_of = record.get("as_of")
    return serialise_graph(
        papers,
        concepts,
        ordered,
        max_concept_nodes=int(record["max_concept_nodes"]),
        max_related_edges=record.get("max_related_edges"),
        as_of=datetime.fromisoformat(as_of) if as_of else None,
        extra_meta=dict(record.get("meta", {})),
    )


# ----------------------------------------------------------------------------- reload
def load_landscape(
    topic_text: str, session: Session, *, landscape_id: int | None = None
) -> LandscapeDTO:
    """The topic's current landscape (or version `landscape_id` of it), reloaded from the
    database. Writes nothing. Raises `LandscapeNotReady` when there is none."""
    slug = expand_topic(topic_text).slug
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise _not_ready(slug, "not ingested; run `make ingest`")
    repo = LandscapeRepository(session)
    row = repo.get(landscape_id) if landscape_id is not None else repo.current_for_topic(topic.id)
    if row is None or row.topic_id != topic.id:
        raise _not_ready(slug, "no landscape has been built; run `make landscape`")
    return load_landscape_row(session, row)


def load_landscape_row(session: Session, row: Landscape | None) -> LandscapeDTO:
    """Rebuild the document of one stored landscape (where each field lives: the module
    docstring)."""
    if row is None:
        raise LandscapeError("no such landscape")
    topic = session.get(Topic, row.topic_id)
    job = session.get(Job, row.job_id) if row.job_id is not None else None
    record = job.checkpoint.get(CHECKPOINT) if job is not None else None
    if topic is None or not record:
        raise LandscapeError(f"landscape {row.id} has no build record in its job's checkpoint")
    repo = LandscapeRepository(session)
    themes, members = repo.themes(row.id), repo.papers(row.id)
    coverage: dict[str, Any] = row.coverage
    labels = {int(t["rank"]): t for t in coverage["labels"]["themes"]}
    rank_of_theme = {t.id: t.rank for t in themes}
    usable = set(record["usable_paper_ids"])
    papers = {p.id: p for p in PaperRepository(session).get_by_ids([m.paper_id for m in members])}

    scoped = GraphEdgeRepository(session).for_landscape(row.id)
    concept_ids = {int(e.dst_id) for e in scoped if e.dst_type is NodeType.CONCEPT}
    concepts = {
        c.id: ConceptInput(c.id, c.canonical_label, c.label_norm, c.kind.value, c.mention_count)
        for c in ConceptRepository(session).by_ids(concept_ids).values()
    }

    def published(paper_id: str) -> datetime | None:
        value = papers[paper_id].published_at
        return as_utc(value) if value is not None else None

    graph = _serialise(
        [
            PaperInput(
                m.paper_id,
                papers[m.paper_id].title,
                published(m.paper_id),
                papers[m.paper_id].citation_count,
                m.role.value,
                m.theme_id,
            )
            for m in members
        ],
        [
            EdgeInput(
                e.src_type.value,
                e.src_id,
                e.dst_type.value,
                e.dst_id,
                e.relation.value,
                e.weight,
                e.insight_id,
            )
            for e in scoped
        ],
        concepts,
        record["graph"],
    )
    numbers = coverage["numbers"]
    return LandscapeDTO(
        topic=topic.raw_query,
        slug=topic.slug,
        landscape_id=row.id,
        version=row.version,
        job_id=str(row.job_id) if row.job_id is not None else None,
        overview_md=row.overview_md or "",
        overview_source=coverage["overview_source"],
        clustering=ClusteringDTO.model_validate(coverage["clustering"]),
        themes=[
            ThemeDTO(
                id=t.id,
                rank=t.rank,
                title=t.title,
                description=t.description,
                distinguishes_from=labels[t.rank]["distinguishes_from"],
                paper_ids=list(t.paper_ids),
                concept_ids=list(t.concept_ids),
                concept_labels=list(labels[t.rank]["vocabulary"]["concepts"]),
                coherence=t.coherence,
                label_source=labels[t.rank]["label_source"],
                fallback_basis=labels[t.rank]["fallback_basis"],
            )
            for t in themes
        ],
        papers=[
            LandscapePaperDTO(
                paper_id=m.paper_id,
                title=papers[m.paper_id].title,
                abs_url=papers[m.paper_id].abs_url,
                published_at=published(m.paper_id),
                year=(at.year if (at := published(m.paper_id)) is not None else None),
                rank=m.rank,
                final_score=m.final_score,
                breakdown=dict(m.score_breakdown),
                role=m.role.value,
                theme_id=_theme_id(m.theme_id, row.id, m.paper_id),
                theme_rank=rank_of_theme[_theme_id(m.theme_id, row.id, m.paper_id)],
                usable=m.paper_id in usable,
            )
            for m in members
        ],
        graph=graph,
        timeline=[TimelineBucketDTO.model_validate(b) for b in row.timeline],
        undated_papers=int(coverage["undated_papers"]),
        open_problems=[OpenProblemDTO.model_validate(p) for p in row.open_problems],
        coverage=coverage,
        provenance=ProvenanceDTO(
            extraction_model=numbers["extraction_model"],
            extraction_prompt_version=numbers["extraction_prompt_version"],
            landscape_model=numbers["landscape_model"],
            label_prompt_version=numbers["label_prompt_version"],
            overview_prompt_version=numbers["overview_prompt_version"],
            embedding_model=numbers["embedding_model"],
            generated_at=as_utc(row.generated_at),
        ),
    )


def _theme_id(theme_id: int | None, landscape_id: int, paper_id: str) -> int:
    if theme_id is None:
        raise LandscapeError(f"landscape {landscape_id}: paper {paper_id} has lost its theme")
    return theme_id
