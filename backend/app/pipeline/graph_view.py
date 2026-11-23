"""Read-only: load a topic's graph from the database and serialise it (plan 11.4).

A topic's graph is the papers recorded in the `graph` checkpoint of the topic's latest
completed job, their global edges, and the concepts those edges reach. Nothing is
written and no job is created. RELATED_TO is derived here, never stored.

Checkpoints written before `paper_ids` was recorded fall back to the papers of the
checkpoint's `insight_ids` that still exist (rank order where known).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import expand_topic
from app.graph.dto import GraphDTO
from app.graph.serialise import ConceptInput, EdgeInput, PaperInput, as_utc, serialise_graph
from app.pipeline.graph import GraphError
from app.storage.models import Insight, Job, JobStatus, NodeType, Paper
from app.storage.repositories import (
    ConceptRepository,
    GraphEdgeRepository,
    JobRepository,
    TopicRepository,
)


class GraphNotBuilt(GraphError):
    """The topic has no completed graph job; run `make graph` first."""


def _paper_ids(session: Session, checkpoint: dict[str, Any]) -> list[str]:
    graph = checkpoint["graph"]
    if graph.get("paper_ids"):
        return list(graph["paper_ids"])
    ids = [int(i) for i in graph.get("insight_ids", [])]
    found = set(session.scalars(select(Insight.paper_id).where(Insight.id.in_(ids))))
    ranked = [s["paper_id"] for s in checkpoint.get("rank", {}).get("selected", [])]
    return [p for p in ranked if p in found] + sorted(found - set(ranked))


def _as_of(job: Job) -> datetime | None:
    """When the graph was built (UTC): the same database always gives the same JSON.

    A worker job (Phase 7) builds the graph and then the landscape, so its finish time is
    the landscape's; its `graph` checkpoint records `built_at`, which is also the time the
    landscape's own graph shows. A CLI graph job has no `built_at`: its finish time is when
    the graph was built.
    """
    built_at = job.checkpoint.get("graph", {}).get("built_at")
    if built_at:
        return as_utc(datetime.fromisoformat(str(built_at)))
    return as_utc(job.finished_at) if job.finished_at is not None else None


def _graph_job(session: Session, job: Job) -> Job:
    """The job that built the graph: `job` itself, or the one its copied `graph` checkpoint
    names (`source_job_id`) when a later stage carried the checkpoint forward."""
    source = job.checkpoint["graph"].get("source_job_id")
    if source is None:
        return job
    try:
        found = JobRepository(session).get(UUID(str(source)))
    except ValueError:
        found = None
    return found if found is not None else job


def _not_built_message(session: Session, slug: str, topic_id: int, latest: Job | None) -> str:
    graphed = [
        j
        for j in session.scalars(
            select(Job).where(Job.topic_id == topic_id, Job.status == JobStatus.COMPLETE)
        )
        if "graph" in j.checkpoint
    ]
    if graphed and latest is not None:
        return (
            f"topic '{slug}' was re-ingested or re-extracted after its last graph build, "
            "so that graph no longer matches the topic; run `make graph` to rebuild it"
        )
    return f"topic '{slug}' has no completed graph build; run `make graph`"


def load_topic_graph(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    as_of: datetime | None = None,
) -> GraphDTO:
    """The serialised graph of `topic_text`'s latest graph build. Writes nothing.

    `as_of` (paper sizing) defaults to the graph job's `finished_at`, never the clock; it
    is recorded in `meta.as_of`.
    """
    settings = settings or get_settings()
    slug = expand_topic(topic_text).slug
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise GraphNotBuilt(f"topic '{slug}' has not been ingested; run `make ingest`")
    job = JobRepository(session).latest_complete(topic.id)
    if job is None or "graph" not in job.checkpoint:
        raise GraphNotBuilt(_not_built_message(session, slug, topic.id, job))

    paper_ids = _paper_ids(session, job.checkpoint)
    rows = {p.id: p for p in session.scalars(select(Paper).where(Paper.id.in_(paper_ids)))}
    papers = [
        PaperInput(pid, rows[pid].title, rows[pid].published_at, rows[pid].citation_count)
        for pid in paper_ids
        if pid in rows
    ]
    stored = GraphEdgeRepository(session).for_papers([p.paper_id for p in papers])
    edges = [
        EdgeInput(
            e.src_type.value,
            e.src_id,
            e.dst_type.value,
            e.dst_id,
            e.relation.value,
            e.weight,
            e.insight_id,
        )
        for e in stored
    ]
    concept_ids = {int(e.dst_id) for e in stored if e.dst_type is NodeType.CONCEPT}
    concepts = {
        c.id: ConceptInput(c.id, c.canonical_label, c.label_norm, c.kind.value, c.mention_count)
        for c in ConceptRepository(session).by_ids(concept_ids).values()
    }
    graph = job.checkpoint["graph"]
    graph_job = _graph_job(session, job)
    return serialise_graph(
        papers,
        concepts,
        edges,
        max_concept_nodes=settings.max_concept_nodes,
        max_related_edges=settings.max_related_edges,
        as_of=as_of if as_of is not None else _as_of(graph_job),
        extra_meta={
            "topic": slug,
            "graph_job_id": str(graph_job.id),
            "threshold": graph.get("threshold"),
            "embedding_model": graph.get("embedding_model"),
            "alias_file_sha256": graph.get("alias_file_sha256"),
        },
    )
