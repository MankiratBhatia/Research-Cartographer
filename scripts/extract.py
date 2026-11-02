"""Extract grounded insights for a topic's top papers: `make extract TOPIC="rag"`.

Run from the repo root with the backend venv active, after `make ingest TOPIC=...`.
Needs USD_TO_INR, and ANTHROPIC_API_KEY unless USE_LLM_FIXTURES=true. Without fixtures
this calls the Anthropic API and spends money, within the per-job request and cost caps.
A second run for the same topic reuses the cached insights and sends no requests.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.llm.types import LLMError  # noqa: E402
from app.pipeline.extract import ExtractError, ExtractReport, extract_topic  # noqa: E402
from app.pipeline.rank import RankError  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.repositories import ActiveJobExists, JobAbandoned  # noqa: E402


def render(report: ExtractReport) -> str:
    lines = [
        f"topic '{report.topic_slug}'  job {report.job_id}",
        f"model {report.model}  prompt {report.prompt_version}",
        "",
        f"{'#':>3} {'source':<16} {'status':<9} {'contr':>5} {'spans':>5} {'drop':>4} "
        f"{'ver':<3}  {'method':<20} title",
    ]
    for row in report.rows:
        lines.append(
            f"{row.rank:>3} {row.source:<16} {row.status or '-':<9} {row.contributions:>5} "
            f"{row.spans:>5} {row.dropped:>4} {'yes' if row.verified else 'no':<3}  "
            f"{(row.method_name or '-')[:20]:<20} {row.title[:50]}"
        )
    lines += [
        "",
        f"{len(report.rows)} papers: {report.count('cached')} cached, {report.count('new')} new, "
        f"{report.count('transport_failed')} transport failures, "
        f"{report.count('skipped_budget')} skipped (budget)",
        f"requests sent: {report.requests}  cost: INR {report.cost_inr:.2f} "
        f"(USD {report.cost_usd:.4f})"
        + (
            f"  + {report.unknown_cost_requests} requests of unknown cost"
            if report.unknown_cost_requests
            else ""
        ),
    ]
    lines += [f"warning: {warning}" for warning in report.warnings]
    lines.append(f"{report.seconds:.1f}s")
    return "\n".join(lines)


async def main(topic: str, k: int | None) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            report = await extract_topic(topic, session, k=k)
        except (ExtractError, RankError, ActiveJobExists, JobAbandoned, LLMError) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract insights for a topic's top papers.")
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    parser.add_argument("--top-k", type=int, default=None, help="number of papers to extract")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.topic, args.top_k)))
