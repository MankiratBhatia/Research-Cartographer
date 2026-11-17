"""Build a topic's landscape: `make landscape TOPIC="rag"`.

Run from the repo root with the backend venv active, after `make graph TOPIC=...`.
Clusters the topic's selected papers into themes, labels the themes and writes the cited
overview (two LLM sections, at most 16 requests), builds the timeline, the open problems
and the coverage statement, stores the landscape and writes data/out/<slug>.json.

Needs USD_TO_INR, and ANTHROPIC_API_KEY unless USE_LLM_FIXTURES=true. Without fixtures
this calls the Anthropic API and spends money, within the per-job request and cost caps.
A second run with unchanged inputs reuses the stored landscape and sends no requests;
`--force` builds a new version anyway (and pays again). The embedding model loads from the
local Hugging Face cache (set HF_HUB_OFFLINE=1 to forbid a download).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.config import Settings  # noqa: E402
from app.core.topic import TopicError  # noqa: E402
from app.landscape.cluster import ClusteringError  # noqa: E402
from app.llm.pricing import UnknownModelPrice  # noqa: E402
from app.llm.types import LLMError  # noqa: E402
from app.ml.embedder import Embedder  # noqa: E402
from app.pipeline.extract import ClientFactory  # noqa: E402
from app.pipeline.landscape import (  # noqa: E402
    LandscapeError,
    LandscapeReport,
    build_landscape,
)
from app.storage.db import make_engine  # noqa: E402
from app.storage.repositories import ActiveJobExists, JobAbandoned  # noqa: E402

TITLE_WIDTH = 60
PROBLEM_WIDTH = 90


SOURCE_WIDTH = len("fb:top_paper_title")


def _cut(text: str, width: int) -> str:
    """`text` for one terminal line: non-printable characters become spaces (titles and
    open problems are paper text) and anything over `width` is cut. Display only: the
    stored document and the JSON file keep the full text."""
    shown = "".join(char if char.isprintable() else " " for char in text)
    return shown if len(shown) <= width else shown[: width - 1].rstrip() + "…"


def render(report: LandscapeReport) -> str:
    dto = report.dto
    clustering = dto.clustering
    built = "reused (no requests sent)" if report.reused else "built"
    lines = [
        f"topic '{report.topic_slug}'  landscape {report.landscape_id}  version {report.version}"
        f"  job {report.job_id}  {built}",
        f"model {dto.provenance.landscape_model}  prompts {dto.provenance.label_prompt_version}"
        f" / {dto.provenance.overview_prompt_version}",
        "",
        f"themes: {clustering.k} (cut at k={clustering.k_before_merge}, "
        f"silhouette {clustering.silhouette:.3f})",
        f"{'#':>3} {'papers':>6} {'coher':>6} {'label':<{SOURCE_WIDTH}} title",
    ]
    for theme in dto.themes:
        coherence = "-" if theme.coherence is None else f"{theme.coherence:.3f}"
        source = theme.label_source
        if theme.fallback_basis:
            source = f"fb:{theme.fallback_basis}"
        lines.append(
            f"{theme.rank:>3} {len(theme.paper_ids):>6} {coherence:>6} {source:<{SOURCE_WIDTH}} "
            f"{_cut(theme.title, TITLE_WIDTH)}"
        )
    usable = sum(1 for p in dto.papers if p.usable)
    years = f"{dto.timeline[0].year} to {dto.timeline[-1].year}" if dto.timeline else "no dates"
    lines += [
        "",
        f"papers: {len(dto.papers)} selected, {usable} usable",
        f"overview: {dto.overview_source}, {len(dto.overview_md)} characters",
        f"timeline: {years}" + (f", {dto.undated_papers} undated" if dto.undated_papers else ""),
        f"graph: {sum(1 for n in dto.graph.nodes if n.type == 'concept')} concepts, "
        f"{len(dto.graph.edges)} edges",
        f"open problems: {len(dto.open_problems)}",
    ]
    lines += [
        f"  {p.rank}. ({p.frequency} {'paper' if p.frequency == 1 else 'papers'}) "
        f"{_cut(p.text, PROBLEM_WIDTH)}"
        for p in dto.open_problems
    ]
    llm = dto.coverage["llm"]
    cost = f"requests sent: {report.requests}  cost: INR {report.cost_inr:.2f}"
    if not report.reused and llm["unknown_cost_requests"]:
        cost += (
            f"  + {llm['unknown_cost_requests']} requests of unknown cost "
            f"(at most INR {llm['unknown_cost_worst_inr']:.2f})"
        )
    lines += ["", dto.coverage["statement"], "", cost, f"wrote {report.out_path}"]
    lines += [f"warning: {warning}" for warning in report.warnings]
    lines.append(f"{report.seconds:.1f}s")
    return "\n".join(lines)


async def run(
    topic: str,
    session: Session,
    *,
    force: bool = False,
    settings: Settings | None = None,
    make_client: ClientFactory | None = None,
    embedder: Embedder | None = None,
) -> tuple[str, Path]:
    """Build (or reuse) the landscape; return the rendered report and the JSON path."""
    report = await build_landscape(
        topic, session, settings=settings, make_client=make_client, embedder=embedder, force=force
    )
    return render(report), report.out_path


async def main(topic: str, force: bool) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            text, _ = await run(topic, session, force=force)
        except (
            TopicError,
            LandscapeError,
            ClusteringError,
            ActiveJobExists,
            JobAbandoned,
            LLMError,
            UnknownModelPrice,
        ) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(text)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Build a topic's landscape (themes, overview, timeline, open problems) "
        "and write data/out/<slug>.json. Calls the LLM unless USE_LLM_FIXTURES=true."
    )
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    parser.add_argument(
        "--force",
        action="store_true",
        help="build a new version even when the inputs are unchanged (sends requests again)",
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.topic, args.force)))
