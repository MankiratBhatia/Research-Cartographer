"""Seed a topic's landscape at zero spend: `make seed-offline TOPIC="rag"`.

Run from the repo root with the backend venv active. The topic must already have a completed
extraction (seeding never extracts anything new). No request reaches a model provider: an
old rank checkpoint is rebuilt from cached insights only (a cache miss fails rather than
sends), and the landscape is built with a provider that refuses every request, so its labels
and overview are the deterministic fallbacks, as the coverage statement says. Needs
USD_TO_INR (the stage budgets are in INR); the API key is never used. `--force` builds a new
version even when the inputs are unchanged (still at zero spend).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.core.topic import TopicError  # noqa: E402
from app.landscape.cluster import ClusteringError  # noqa: E402
from app.llm.pricing import UnknownModelPrice  # noqa: E402
from app.llm.types import LLMError  # noqa: E402
from app.pipeline.extract import ExtractError  # noqa: E402
from app.pipeline.graph import GraphError  # noqa: E402
from app.pipeline.landscape import LandscapeError  # noqa: E402
from app.pipeline.seed_offline import SeedError, SeedReport, seed_offline_landscape  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.repositories import ActiveJobExists, JobAbandoned  # noqa: E402
from scripts.landscape import render  # noqa: E402


def render_seed(report: SeedReport) -> str:
    steps = []
    if report.replayed:
        clock = report.clock.isoformat() if report.clock else "?"
        order = ", rank order changed" if report.order_changed else ""
        steps.append(f"extraction replayed from cached insights (ranking clock {clock}{order})")
    if report.graph_built:
        steps.append("graph rebuilt")
    requests = ", ".join(f"{m}: {n}" for m, n in sorted(report.requests_by_model.items()))
    lines = [
        "ZERO-SPEND SEED (no request reached a model provider)",
        *(f"- {s}" for s in steps),
        f"- ledger rows added: {requests or 'none'}",
        "",
        render(report.landscape),
    ]
    return "\n".join(lines)


async def main(topic: str, force: bool) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            report = await seed_offline_landscape(topic, session, force=force)
        except (
            SeedError,
            TopicError,
            ExtractError,
            GraphError,
            LandscapeError,
            ClusteringError,
            ActiveJobExists,
            JobAbandoned,
            LLMError,
            UnknownModelPrice,
        ) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(render_seed(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Build a stored landscape for an already-extracted topic without any "
        "model request (fallback labels and template overview)."
    )
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    parser.add_argument("--force", action="store_true", help="build a new version anyway")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.topic, args.force)))
