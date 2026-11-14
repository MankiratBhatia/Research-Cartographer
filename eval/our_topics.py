"""Sections 8 and 8.1 on our topics: the `test-1` side of the shift indicators and the automatic
graph checks (docs/EVALUATION_PROTOCOL_PHASE_5.md). Diagnostic and automatic only: **no
precision estimate for our topics is derived from anything here** (P5-D14).

Two paths, both offline:

1. **Shift indicators (8.1) and "no embedding merge across kind in real graphs" (8)**, through
   contracts C4 and C1/C5: for every topic with a completed extraction, the builder's ordered
   mention list (`app.graph.builder.mentions`) is resolved in topic-batch mode at `t*`, with a
   fresh concept set per topic, exactly as the SciCo side is.
2. **Node count after pruning and edges without provenance (8)**, through the application's
   real path: the run's database is copied (read-only `sqlite3` backup; the original is never
   opened for writing, and `data/app.db` is refused) under `data/eval/phase5/`, then
   `app.pipeline.graph.build_topic_graph` runs for each topic in the frame's order with the
   threshold passed explicitly, and `app.pipeline.graph_view.load_topic_graph` serialises it.

The product keeps one concept set across topics, so in path 2 the order of topics matters
(later topics merge into concepts made by earlier ones, and a paper shared by two topics keeps
the edges of the later build). The order used is the frame's and is recorded. Each graph is
counted twice: right after its own build, and after every topic has been built.

The pipeline's own mention list is private; the evaluator rebuilds it from the same stored
insights in the same order and refuses to go on if its count differs from the pipeline's
(`GraphReport.mentions`, `insights_used`).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings, get_settings  # noqa: E402
from app.core.topic import expand_topic  # noqa: E402
from app.graph.builder import InsightView, mentions  # noqa: E402
from app.graph.dto import GraphDTO  # noqa: E402
from app.ml.embedder import Embedder  # noqa: E402
from app.pipeline.graph import build_topic_graph  # noqa: E402
from app.pipeline.graph_view import load_topic_graph  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.models import (  # noqa: E402
    GraphEdge,
    Insight,
    InsightStatus,
    Job,
    NodeType,
    Paper,
)
from app.storage.repositories import JobRepository, TopicRepository  # noqa: E402
from eval.merge_eval import (  # noqa: E402
    Batch,
    Resolver,
    embedding_merges_across_kind,
    resolve_topics,
    shift_indicators,
)
from eval.topic_runner import EVAL_ROOT, LIVE_DATABASE, migrate, safe_database_url  # noqa: E402

RUNS_DIR = EVAL_ROOT / "runs"
DEFAULT_RUN = "test-1"


class OurTopicsError(RuntimeError):
    """A rule of the protocol or of this module would be broken (live database, overwrite,
    a mention list that differs from the pipeline's)."""


# ------------------------------------------------------------------------- the run


@dataclass(frozen=True)
class TopicEntry:
    topic_id: str
    text: str
    kind: str
    split: str
    position: int  # in the frame's order


def frame_order(run_dir: Path) -> list[TopicEntry]:
    """The run's topics in the frame's order, as the runner recorded them."""
    record = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
    return [
        TopicEntry(t["id"], t["text"], t["kind"], t["split"], n)
        for n, t in enumerate(record["topics"])
    ]


def copy_database(original: Path, copy: Path, *, root: Path = EVAL_ROOT) -> None:
    """A copy of the run's database, made through a read-only connection, then migrated. The
    copy must live under the evaluation root (`root`) and is never the live database."""
    if original.resolve() == LIVE_DATABASE.resolve():
        raise OurTopicsError("refusing the live database")
    if copy.exists():
        raise OurTopicsError(f"{copy} exists: move it aside (it is never overwritten or deleted)")
    url = safe_database_url(copy, root=root)  # refuses a copy outside the root
    copy.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(f"file:{original.resolve()}?mode=ro", uri=True)
    target = sqlite3.connect(copy)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    migrate(url)


def extraction_job(session: Session, text: str) -> Job | None:
    topic = TopicRepository(session).get_by_slug(expand_topic(text).slug)
    if topic is None:
        return None
    job = JobRepository(session).latest_complete(topic.id)
    return job if job is not None and "extract" in job.checkpoint else None


def insight_views(session: Session, job: Job) -> list[InsightView]:
    """The `ok` insights of the job's extraction, in rank order then checkpoint order (the
    order `build_topic_graph` uses). `builds_on` quotes are left out: `mentions` ignores them."""
    extract, rank = job.checkpoint["extract"], job.checkpoint.get("rank", {})
    ids = [int(i) for i in extract.get("insight_ids", [])]
    rows = {r.id: r for r in session.scalars(select(Insight).where(Insight.id.in_(ids)))}
    position = {s["paper_id"]: n for n, s in enumerate(rank.get("selected", []))}
    ordered = sorted(
        (rows[i] for i in ids if i in rows),
        key=lambda r: (position.get(r.paper_id, len(position)), ids.index(r.id)),
    )
    titles = dict(
        session.execute(
            select(Paper.id, Paper.title).where(Paper.id.in_([r.paper_id for r in ordered]))
        ).all()
    )
    return [
        InsightView(
            insight_id=r.id,
            paper_id=r.paper_id,
            title=titles.get(r.paper_id, ""),
            status=r.status,
            paper_type=r.paper_type,
            method_name=r.method_name,
            techniques=tuple(r.techniques or ()),
            tasks=tuple(r.tasks or ()),
            datasets=tuple(r.datasets or ()),
            builds_on=tuple(r.builds_on or ()),
        )
        for r in ordered
        if r.status is InsightStatus.OK
    ]


# ----------------------------------------------------------------------- the counts


@dataclass(frozen=True)
class GraphCounts:
    concept_nodes: int
    paper_nodes: int
    stored_edges: int
    derived_edges: int
    dto_stored_edges_without_provenance: int  # 0 by construction: the DTO refuses them
    db_edges_without_provenance_for_topic: int  # global edges from the topic's papers
    concept_nodes_by_kind: dict[str, int]


def graph_counts(graph: GraphDTO, session: Session) -> GraphCounts:
    papers = [n.id.removeprefix("paper:") for n in graph.nodes if n.type == "paper"]
    kinds: dict[str, int] = {}
    for node in graph.nodes:
        if node.type == "concept":
            kinds[str(node.kind)] = kinds.get(str(node.kind), 0) + 1
    orphaned = session.scalar(
        select(func.count())
        .select_from(GraphEdge)
        .where(
            GraphEdge.landscape_id.is_(None),
            GraphEdge.src_type == NodeType.PAPER,
            GraphEdge.src_id.in_(papers),
            GraphEdge.insight_id.is_(None),
        )
    )
    return GraphCounts(
        concept_nodes=sum(n.type == "concept" for n in graph.nodes),
        paper_nodes=len(papers),
        stored_edges=sum(not e.derived for e in graph.edges),
        derived_edges=sum(e.derived for e in graph.edges),
        dto_stored_edges_without_provenance=sum(
            not e.derived and e.evidence_insight_id is None for e in graph.edges
        ),
        db_edges_without_provenance_for_topic=int(orphaned or 0),
        concept_nodes_by_kind=dict(sorted(kinds.items())),
    )


def global_edges_without_provenance(session: Session) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(GraphEdge)
            .where(GraphEdge.landscape_id.is_(None), GraphEdge.insight_id.is_(None))
        )
        or 0
    )


@dataclass
class TopicOutcome:
    entry: TopicEntry
    status: str  # "graphed", or why the topic is listed and not scored
    mentions: int = 0
    insights: int = 0
    build: dict[str, Any] = field(default_factory=dict)  # the GraphReport, as recorded
    after_own_build: GraphCounts | None = None
    after_all_builds: GraphCounts | None = None


def run_graphs(
    session: Session,
    entries: Sequence[TopicEntry],
    *,
    threshold: float,
    embedder: Embedder,
    settings: Settings | None = None,
    alias_path: Path | None = None,
) -> tuple[list[TopicOutcome], list[list[tuple[str, str]]]]:
    """Path 2 (and the mention lists for path 1): build every eligible topic's graph in order
    on the database copy, count its serialised graph, then count every graph again at the end."""
    outcomes: list[TopicOutcome] = []
    item_lists: list[list[tuple[str, str]]] = []
    for entry in entries:
        job = extraction_job(session, entry.text)
        if job is None:
            outcomes.append(TopicOutcome(entry, "listed: no completed extraction"))
            continue
        views = insight_views(session, job)
        if not views:
            outcomes.append(
                TopicOutcome(entry, "listed: no ok insights (no papers, or all failed)")
            )
            continue
        found = mentions(views)
        report = build_topic_graph(
            entry.text,
            session,
            settings=settings,
            embedder=embedder,
            alias_path=alias_path,
            threshold=threshold,
        )
        if report.mentions != len(found) or report.insights_used != len(views):
            raise OurTopicsError(
                f"{entry.topic_id}: the evaluator's mention list ({len(found)} mentions, "
                f"{len(views)} insights) differs from the pipeline's ({report.mentions}, "
                f"{report.insights_used})"
            )
        outcome = TopicOutcome(entry, "graphed", len(found), len(views), asdict(report))
        outcome.after_own_build = graph_counts(
            load_topic_graph(entry.text, session, settings=settings), session
        )
        outcomes.append(outcome)
        item_lists.append([(m.label, m.kind.value) for m in found])
    for outcome in outcomes:
        if outcome.status == "graphed":
            outcome.after_all_builds = graph_counts(
                load_topic_graph(outcome.entry.text, session, settings=settings), session
            )
    return outcomes, item_lists


def node_count_check(outcomes: Sequence[TopicOutcome], limit: int) -> dict[str, Any]:
    graphed = [o for o in outcomes if o.status == "graphed"]
    own = [o.after_own_build.concept_nodes for o in graphed if o.after_own_build]
    final = [o.after_all_builds.concept_nodes for o in graphed if o.after_all_builds]
    return {
        "limit": limit,
        "topics": len(graphed),
        "after_own_build": sorted(own),
        "after_all_builds": sorted(final),
        "over_limit_after_own_build": sum(n > limit for n in own),
        "over_limit_after_all_builds": sum(n > limit for n in final),
    }


def run_our_topics(
    *,
    threshold: float,
    run_dir: Path,
    copy_path: Path,
    resolve: Resolver,
    embedder: Embedder,
    settings: Settings | None = None,
    alias_path: Path | None = None,
    root: Path = EVAL_ROOT,
) -> dict[str, Any]:
    """Everything of sections 8 and 8.1 on our topics; the caller writes the result once."""
    settings = settings or get_settings()
    entries = frame_order(run_dir)
    copy_database(run_dir / "eval.db", copy_path, root=root)
    engine = make_engine(f"sqlite:///{copy_path.resolve()}")
    try:
        with Session(engine) as session:
            outcomes, item_lists = run_graphs(
                session,
                entries,
                threshold=threshold,
                embedder=embedder,
                settings=settings,
                alias_path=alias_path,
            )
            orphaned = global_edges_without_provenance(session)
    finally:
        engine.dispose()

    batches: list[Batch] = resolve_topics(resolve, item_lists, threshold)
    graphed = [o for o in outcomes if o.status == "graphed"]
    per_topic = [
        {
            "topic_id": o.entry.topic_id,
            "indicators": asdict(shift_indicators([b], t_star=threshold)),
        }
        for o, b in zip(graphed, batches, strict=True)
    ]
    shared = resolve_topics(resolve, [[i for items in item_lists for i in items]], threshold)
    return {
        "threshold": threshold,
        "topic_order": [asdict(e) for e in entries],
        "concept_set": "shared across topics in path 2 (as in the product), in topic_order; "
        "fresh per topic in path 1 (as on SciCo)",
        "topics": [
            {
                **asdict(o.entry),
                "status": o.status,
                "mentions": o.mentions,
                "insights": o.insights,
                "build": o.build,
                "after_own_build": asdict(o.after_own_build) if o.after_own_build else None,
                "after_all_builds": asdict(o.after_all_builds) if o.after_all_builds else None,
            }
            for o in outcomes
        ],
        "listed_not_scored": [
            {"topic_id": o.entry.topic_id, "text": o.entry.text, "reason": o.status}
            for o in outcomes
            if o.status != "graphed"
        ],
        "shift_indicators": {
            "pooled": asdict(shift_indicators(batches, t_star=threshold)),
            "per_topic": per_topic,
        },
        "checks": {
            "concept_nodes": node_count_check(outcomes, settings.max_concept_nodes),
            "edges_without_provenance": {
                "global_after_all_builds": orphaned,
                "topics_with_any_after_own_build": sum(
                    1
                    for o in graphed
                    if o.after_own_build
                    and (
                        o.after_own_build.db_edges_without_provenance_for_topic
                        or o.after_own_build.dto_stored_edges_without_provenance
                    )
                ),
            },
            "embedding_merges_across_kind": {
                "fresh_per_topic": [asdict(m) for m in embedding_merges_across_kind(batches)],
                "shared_one_call": [asdict(m) for m in embedding_merges_across_kind(shared)],
            },
        },
    }
