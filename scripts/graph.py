"""Build and export a topic's knowledge graph: `make graph TOPIC="rag"`.

Run from the repo root with the backend venv active, after `make extract TOPIC=...`.
Makes NO LLM call. It reads the stored insights, resolves concepts
(string rules, the alias table, embedding merge with the local embedding model) and
writes concepts and edges to the database. It then prints node and edge counts, the top
concepts and what was pruned, and writes the graph JSON to data/out/<slug>.graph.json.
The embedding model loads from the local Hugging Face cache; like `make rank`, a cold
cache downloads it once (set HF_HUB_OFFLINE=1 to forbid that).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.config import Settings, get_settings  # noqa: E402
from app.graph.concepts import AliasTableError  # noqa: E402
from app.graph.dto import GraphDTO, to_json  # noqa: E402
from app.ml.embedder import Embedder  # noqa: E402
from app.pipeline.graph import GraphError, GraphReport, build_topic_graph  # noqa: E402
from app.pipeline.graph_view import load_topic_graph  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.repositories import ActiveJobExists, JobAbandoned  # noqa: E402

TOP_CONCEPTS = 20


def render(report: GraphReport, graph: GraphDTO, out_path: Path) -> str:
    meta = graph.meta
    papers = [n for n in graph.nodes if n.type == "paper"]
    concepts = [n for n in graph.nodes if n.type == "concept"]
    top = sorted(concepts, key=lambda n: (-(n.mention_count or 0), n.label))[:TOP_CONCEPTS]
    lines = [
        f"topic '{report.topic_slug}'  job {report.job_id}  (no LLM calls)",
        f"insights used {report.insights_used}  skipped {report.insights_skipped or {}}",
        f"mentions {report.mentions}  dropped labels {report.dropped_labels}  "
        f"stages {report.stage_counts}",
        f"stored: {report.edges_written} edges written ({report.edges_deleted} replaced, "
        f"{report.edges_without_provenance_deleted} without provenance removed), "
        f"{report.concepts_new} new concepts, {report.aliases_written} aliases",
        f"threshold {report.threshold}  embedding model {report.embedding_model}",
        "",
        f"nodes: {len(papers)} papers, {len(concepts)} concepts",
        "edges: " + ", ".join(f"{r} {n}" for r, n in meta["edges_by_relation"].items()),
        f"concepts reached {meta['concepts_reached']}, pruned {meta['concepts_pruned']} "
        f"(local mentions < 2, not introduced), capped {meta['concepts_capped']} "
        f"(max {meta['max_concept_nodes']})",
        f"dropped edges: {meta['dropped_null_provenance_edges']} without provenance, "
        f"{meta['dropped_paper_edges_outside_topic']} to papers outside the topic, "
        f"{meta['dropped_dangling_concept_edges']} to missing concepts",
        f"related_to ({meta['related_rule']}): {meta['related_edges']}",
        "",
        f"{'mentions':>8} {'kind':<12} concept",
    ]
    lines += [f"{n.mention_count or 0:>8} {n.kind or '-':<12} {n.label}" for n in top]
    lines += ["", f"wrote {out_path}"]
    lines += [f"warning: {w}" for w in report.warnings]
    lines.append(f"{report.seconds:.1f}s")
    return "\n".join(lines)


def run(
    topic: str,
    session: Session,
    *,
    out_dir: Path | None = None,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
) -> tuple[str, Path]:
    """Build, load, write the JSON and return the rendered report and the JSON path."""
    settings = settings or get_settings()
    report = build_topic_graph(topic, session, settings=settings, embedder=embedder)
    graph = load_topic_graph(topic, session, settings=settings)
    directory = out_dir or settings.data_dir / "out"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{report.topic_slug}.graph.json"
    path.write_text(to_json(graph), encoding="utf-8")
    return render(report, graph, path), path


def main(topic: str) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            text, _ = run(topic, session)
        except (GraphError, AliasTableError, ActiveJobExists, JobAbandoned) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(text)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Build a topic's knowledge graph from its stored insights and write "
        "data/out/<slug>.graph.json. Makes no LLM call."
    )
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    sys.exit(main(parser.parse_args().topic))
