"""Stage 4 of the pipeline: build the global knowledge graph from a topic's insights.

No LLM call and no network. The input is the `extract` checkpoint of the topic's latest
completed job (run `make extract` first). One job carries the stage: it copies the
`search`, `rank` and `extract` checkpoints forward (each keeps, or gets, the
`source_job_id` of the job that produced it), so `make rank` and `make extract` still
find their inputs through `latest_complete`, which is now this job.

Only `ok` insights become concepts and edges. Every paper of the checkpoint's insights
has its global edges replaced (deleted, then inserted), so a paper whose insight became
`unusable` or `failed` keeps no stale edge.

Provenance: `graph_edges.insight_id` is `ON DELETE SET NULL`, and re-extracting a paper
replaces its insight row, so between a re-extraction and the next graph build that paper's
old edges can have a NULL `insight_id` (whichever topic re-extracted it). Every build
therefore deletes every global edge with a NULL `insight_id`, whatever its source paper,
before inserting its own. What is guaranteed: after any successful graph build no global
edge has a NULL `insight_id`; between builds such edges can exist, and the serialiser
must filter them.

Concepts, aliases, edges, the recomputed `mention_count` / `kind` / `first_seen_paper_id`
of every touched concept, and the `graph` checkpoint are written in one transaction
together with the job's completion; a failure rolls all of it back and leaves a `failed`
job. A stored alias row whose norm becomes a new concept's `label_norm` is deleted in the
same transaction, so concept and alias rows never share a norm.

The graph is global and the registry is seeded from the database, so results depend on
the order in which topics are graphed, and a paper shared by two topics takes the edges
of whichever graph run was last.

The stage itself is `build_graph_in_job`, which works inside a job that is already running
and reads its inputs (`extract`, `rank`) from that job's own checkpoint, so a worker can run
it in its one job per landscape. It writes the `graph` checkpoint, with `built_at` (when the
graph was written; inside one job the landscape stage reads the graph before the job has
finished), and leaves it UNCOMMITTED: the caller commits it with what follows.
`build_topic_graph` is the CLI's wrapper: it owns its job (fail_stale, create, start, carry
the checkpoints forward, complete in the checkpoint's transaction) and its error handling.
Its checkpoint has no `built_at`: its graph job is finished when anything reads it, and its
`finished_at` is the graph's time, exactly as before the split.

Vectors are stored as float32 little-endian bytes in `concepts.embedding`. There is no
model marker column: a stored vector whose dimension differs from the embedder's is
treated as missing, recomputed and rewritten, but a different model with the same
dimension is NOT detected. The model used is recorded in the `graph` checkpoint.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import expand_topic
from app.graph.builder import GraphBuild, InsightView, build_graph
from app.graph.concepts import AliasRecord, AliasTable, SeedConcept, load_alias_table
from app.ml.embedder import Embedder, get_embedder
from app.storage.models import (
    Concept,
    Insight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    NodeType,
    Paper,
    Topic,
    utcnow,
)
from app.storage.repositories import (
    ConceptRepository,
    EdgeRecord,
    GraphEdgeRepository,
    JobRepository,
    NewConcept,
    TopicRepository,
    vector_from_bytes,
)

log = structlog.get_logger(__name__)

_CARRIED = ("search", "rank", "extract")


class GraphError(Exception):
    """The topic cannot be graphed (not ingested, or not extracted yet)."""


@dataclass(frozen=True)
class GraphReport:
    topic_slug: str
    job_id: UUID
    insights_used: int  # ok insights built
    insights_skipped: dict[str, int]  # by status (unusable, failed) or "missing"
    mentions: int
    dropped_labels: int
    stage_counts: dict[str, int]
    acronym_counts: dict[str, int]
    edges_by_relation: dict[str, int]
    edges_deleted: int
    edges_written: int
    concepts_new: int
    concepts_touched: int
    aliases_written: int
    vectors_rewritten: int
    edges_without_provenance_deleted: int
    aliases_deleted: int  # stored alias rows whose norm became a new concept
    unresolved_builds_on: int
    self_references: int
    seed_conflicts: int
    threshold: float
    embedding_model: str
    alias_file_sha256: str
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0


def _still_running(jobs: JobRepository, job_id: UUID) -> bool:
    job = jobs.get(job_id)
    return job is not None and job.status is JobStatus.RUNNING


def build_topic_graph(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    alias_path: Path | None = None,
    threshold: float | None = None,
) -> GraphReport:
    """Build the graph for `topic_text`'s latest extraction.

    Checked before any job exists: the topic, an `extract` checkpoint and the alias file.
    Raises `GraphError`, `AliasTableError`, `ActiveJobExists`; during the run an error
    fails the job and is re-raised, and `JobAbandoned` is re-raised leaving the reaped job
    as it is (nothing is written).
    """
    started = time.monotonic()
    settings = settings or get_settings()
    path = alias_path or settings.concept_aliases_path
    table = load_alias_table(path)
    alias_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    limit = settings.concept_merge_threshold if threshold is None else threshold

    expanded = expand_topic(topic_text)
    topics, jobs = TopicRepository(session), JobRepository(session)
    topic = topics.get_by_slug(expanded.slug)
    if topic is None:
        raise GraphError(f"topic '{expanded.slug}' has not been ingested; run `make ingest`")
    source = jobs.latest_complete(topic.id)
    if source is None or "extract" not in source.checkpoint:
        raise GraphError(
            f"topic '{expanded.slug}' has no completed extraction; run `make extract` first"
        )
    carried = _carry(source)
    embedder = embedder or get_embedder()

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
        report = _run(
            session,
            job_id,
            expanded.slug,
            carried["extract"],
            carried.get("rank", {}),
            table,
            alias_sha,
            embedder,
            limit,
            entry_checkpoint=carried,
            record_built_at=False,
        )
        job = jobs.ensure_running(job_id)
        jobs.complete(job)  # in the graph checkpoint's transaction
        session.commit()
        log.info("graph_done", topic=expanded.slug, job_id=str(job_id), **_written(report))
    except KeyboardInterrupt:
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
        log.warning("graph_failed", topic=expanded.slug, job_id=str(job_id), error=str(exc))
        raise
    return replace(report, seconds=time.monotonic() - started)


def build_graph_in_job(
    session: Session,
    job_id: UUID,
    *,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    alias_path: Path | None = None,
    threshold: float | None = None,
) -> GraphReport:
    """Run the graph stage inside an existing `running` job; do not complete the job.

    The insights are the job's own `extract` checkpoint, in its own `rank` order (`GraphError`
    if either is missing). Enters stage `graph` (or re-enters it on a resumed job), writes the
    concepts, aliases and edges, and records the `graph` checkpoint with `built_at`; all of
    that is flushed but NOT committed: the caller commits it with what follows. Raises
    `AliasTableError` for a bad alias file, and `JobAbandoned` / `LeaseLost` when the job is no
    longer this caller's; handling them (rollback, failing the job) is the caller's job.
    """
    started = time.monotonic()
    settings = settings or get_settings()
    path = alias_path or settings.concept_aliases_path
    table = load_alias_table(path)
    alias_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    limit = settings.concept_merge_threshold if threshold is None else threshold

    job = JobRepository(session).ensure_running(job_id)
    extract, rank = job.checkpoint.get("extract"), job.checkpoint.get("rank")
    if not isinstance(extract, dict) or not isinstance(rank, dict):
        raise GraphError(
            f"job {job_id} has no extract or rank checkpoint; the extract stage must run first"
        )
    topic = session.get(Topic, job.topic_id)
    if topic is None:
        raise GraphError(f"job {job_id} names a topic that does not exist")
    embedder = embedder or get_embedder()
    report = _run(
        session,
        job_id,
        topic.slug,
        extract,
        rank,
        table,
        alias_sha,
        embedder,
        limit,
        entry_checkpoint=None,
        record_built_at=True,
    )
    return replace(report, seconds=time.monotonic() - started)


def _written(report: GraphReport) -> dict[str, int]:
    """The write counts the `graph_done` log line has always carried."""
    return {
        "edges_deleted": report.edges_deleted,
        "edges_written": report.edges_written,
        "concepts_touched": report.concepts_touched,
        "aliases_written": report.aliases_written,
        "vectors_rewritten": report.vectors_rewritten,
        "edges_without_provenance_deleted": report.edges_without_provenance_deleted,
        "aliases_deleted": report.aliases_deleted,
    }


def _carry(source: Job) -> dict[str, dict[str, Any]]:
    """The checkpoints this job copies forward, each keeping or getting `source_job_id`."""
    carried: dict[str, dict[str, Any]] = {}
    for name in _CARRIED:
        if name in source.checkpoint:
            part = dict(source.checkpoint[name])
            part.setdefault("source_job_id", str(source.id))
            carried[name] = part
    return carried


def _ordered_insights(
    session: Session, extract: dict[str, Any], rank: dict[str, Any]
) -> list[Insight]:
    """The checkpoint's insights, in rank order (then checkpoint order)."""
    ids = [int(i) for i in extract.get("insight_ids", [])]
    rows = {r.id: r for r in session.scalars(select(Insight).where(Insight.id.in_(ids)))}
    position = {s["paper_id"]: n for n, s in enumerate(rank.get("selected", []))}
    found = [rows[i] for i in ids if i in rows]
    return sorted(found, key=lambda r: (position.get(r.paper_id, len(position)), ids.index(r.id)))


def _view(row: Insight, title: str) -> InsightView:
    quotes: dict[int, list[str]] = {}
    for span in row.spans:
        name, _, rest = span.field.partition("[")
        if name == "builds_on" and rest.endswith("]") and rest[:-1].isdigit():
            quotes.setdefault(int(rest[:-1]), []).append(span.quote)
    builds_on = tuple(row.builds_on or ())
    return InsightView(
        insight_id=row.id,
        paper_id=row.paper_id,
        title=title,
        status=row.status,
        paper_type=row.paper_type,
        method_name=row.method_name,
        techniques=tuple(row.techniques or ()),
        tasks=tuple(row.tasks or ()),
        datasets=tuple(row.datasets or ()),
        builds_on=builds_on,
        builds_on_quotes=tuple(tuple(quotes.get(i, ())) for i in range(len(builds_on))),
    )


def _run(
    session: Session,
    job_id: UUID,
    slug: str,
    extract: dict[str, Any],
    rank: dict[str, Any],
    table: AliasTable,
    alias_sha: str,
    embedder: Embedder,
    threshold: float,
    *,
    entry_checkpoint: dict[str, dict[str, Any]] | None,
    record_built_at: bool,
) -> GraphReport:
    """The stage: enter `graph` (merging `entry_checkpoint`, the CLI's carried checkpoints),
    build, write, and record the `graph` checkpoint. Leaves that last transaction open."""
    jobs = JobRepository(session)
    concepts_repo, edges_repo = ConceptRepository(session), GraphEdgeRepository(session)

    job = jobs.ensure_running(job_id)
    jobs.enter_stage(job, JobStage.GRAPH, progress=0.0, checkpoint=entry_checkpoint)
    session.commit()

    rows = _ordered_insights(session, extract, rank)
    titles = {
        p.id: p.title
        for p in session.scalars(select(Paper).where(Paper.id.in_({r.paper_id for r in rows})))
    }
    usable = [r for r in rows if r.status is InsightStatus.OK]
    skipped: dict[str, int] = {}
    for r in rows:
        if r.status is not InsightStatus.OK:
            skipped[r.status.value] = skipped.get(r.status.value, 0) + 1
    if missing := len(extract.get("insight_ids", [])) - len(rows):
        skipped["missing"] = missing

    dim = embedder.dim
    stored = concepts_repo.all()
    seeds: list[SeedConcept] = []
    for c in stored:
        vector = vector_from_bytes(c.embedding)
        seeds.append(
            SeedConcept(
                c.label_norm, c.canonical_label, c.kind, vector if _fits(vector, dim) else None
            )
        )
    aliases = [
        AliasRecord(a.alias_norm, a.label_norm, a.source) for a in concepts_repo.all_aliases()
    ]

    job = jobs.ensure_running(job_id)
    jobs.renew_lease(job)
    session.commit()

    build = build_graph(
        [_view(r, titles[r.paper_id]) for r in usable],
        table=table,
        embedder=embedder,
        concepts=seeds,
        aliases=aliases,
        threshold=threshold,
    )
    for conflict in build.seed_conflicts:
        log.warning("concept_seed_conflict", norm=conflict.norm, reason=conflict.reason)

    # From here on, one transaction: results, recompute, checkpoint and completion.
    job = jobs.ensure_running(job_id)
    written = _write(session, concepts_repo, edges_repo, build, stored, {r.paper_id for r in rows})

    stage_counts = {str(k): v for k, v in build.stage_counts.items()}
    acronym_counts = {str(k): v for k, v in build.acronym_counts.items()}
    by_relation = {str(k): v for k, v in build.edges_by_relation.items()}
    graph_checkpoint: dict[str, Any] = {
        "insight_ids": [r.id for r in usable],
        # the topic's papers in rank order (the read-only loader's scope)
        "paper_ids": list(dict.fromkeys(r.paper_id for r in rows)),
        "papers": len({r.paper_id for r in rows}),
        "insights_skipped": skipped,
        "mentions": len(build.mentions),
        "dropped_labels": build.dropped_labels,
        "stage_counts": stage_counts,
        "acronym_counts": acronym_counts,
        "edges_by_relation": by_relation,
        "edges_deleted": written["edges_deleted"],
        "edges_written": written["edges_written"],
        "concepts_new": len(build.new_concepts),
        "concepts_touched": written["concepts_touched"],
        "aliases_written": written["aliases_written"],
        "vectors_rewritten": written["vectors_rewritten"],
        "edges_without_provenance_deleted": written["edges_without_provenance_deleted"],
        "aliases_deleted": written["aliases_deleted"],
        "unresolved_builds_on": len(build.unresolved_builds_on),
        "self_references": build.self_references,
        "seed_conflicts": len(build.seed_conflicts),
        "threshold": threshold,
        "embedding_model": embedder.model_name,
        "alias_file_sha256": alias_sha,
    }
    if record_built_at:
        graph_checkpoint["built_at"] = utcnow().isoformat()
    jobs.update_progress(job, 1.0, checkpoint={"graph": graph_checkpoint})
    # Not committed here: the caller commits the checkpoint with what follows.

    warnings = []
    if build.seed_conflicts:
        warnings.append(
            f"{len(build.seed_conflicts)} stored concepts or aliases conflict with the alias "
            "file; the file wins in resolution. Alias rows this build registers again are "
            "repointed and alias rows whose norm became a new concept are deleted; other "
            "conflicting rows are not repaired"
        )
    return GraphReport(
        topic_slug=slug,
        job_id=job_id,
        insights_used=len(usable),
        insights_skipped=skipped,
        mentions=len(build.mentions),
        dropped_labels=build.dropped_labels,
        stage_counts=stage_counts,
        acronym_counts=acronym_counts,
        edges_by_relation=by_relation,
        edges_deleted=written["edges_deleted"],
        edges_written=written["edges_written"],
        concepts_new=len(build.new_concepts),
        concepts_touched=written["concepts_touched"],
        aliases_written=written["aliases_written"],
        vectors_rewritten=written["vectors_rewritten"],
        edges_without_provenance_deleted=written["edges_without_provenance_deleted"],
        aliases_deleted=written["aliases_deleted"],
        unresolved_builds_on=len(build.unresolved_builds_on),
        self_references=build.self_references,
        seed_conflicts=len(build.seed_conflicts),
        threshold=threshold,
        embedding_model=embedder.model_name,
        alias_file_sha256=alias_sha,
        warnings=warnings,
    )


def _fits(vector: Any, dim: int) -> bool:
    return vector is not None and vector.shape == (dim,)


def _write(
    session: Session,
    concepts_repo: ConceptRepository,
    edges_repo: GraphEdgeRepository,
    build: GraphBuild,
    stored: list[Concept],
    paper_ids: set[str],
) -> dict[str, int]:
    """Persist one build. Flushes only; the caller commits."""
    # Provenance sweep first: no global edge without an insight survives a build.
    unprovenanced, orphan_targets = edges_repo.delete_without_provenance()
    # A concept and an alias row must never share a norm (seeding would refuse it).
    aliases_deleted = concepts_repo.delete_aliases(c.key for c in build.new_concepts)
    new_rows = concepts_repo.add_many(
        NewConcept(c.key, c.display, c.kind, c.vector) for c in build.new_concepts
    )
    ids = {c.label_norm: c.id for c in stored}
    ids.update({key: row.id for key, row in new_rows.items()})

    by_norm = {c.label_norm: c for c in stored}
    rewritten = 0
    for key, vector in build.computed_vectors.items():
        if key in by_norm:  # a stored concept whose vector was missing or the wrong size
            concepts_repo.set_vector(by_norm[key], vector)
            rewritten += 1

    aliases = concepts_repo.upsert_aliases(
        (a.alias_norm, ids[a.key], a.source) for a in build.new_aliases
    )

    def endpoint(node: NodeType, value: str) -> str:
        return str(ids[value]) if node is NodeType.CONCEPT else value

    replacement = edges_repo.replace_for_papers(
        sorted(paper_ids),
        (
            EdgeRecord(
                e.src_type,
                e.src_id,
                e.dst_type,
                endpoint(e.dst_type, e.dst_id),
                e.relation,
                float(e.weight),
                e.insight_id,
            )
            for e in build.edges
        ),
    )
    touched = (
        set(replacement.touched_concept_ids)
        | set(orphan_targets)
        | {row.id for row in new_rows.values()}
    )
    concepts_repo.recompute(touched)
    session.flush()
    return {
        "edges_deleted": replacement.deleted,
        "edges_written": replacement.inserted,
        "concepts_touched": len(touched),
        "aliases_written": aliases,
        "vectors_rewritten": rewritten,
        "edges_without_provenance_deleted": unprovenanced,
        "aliases_deleted": aliases_deleted,
    }
