"""A topic's foundation papers, citation counts and references: `make foundations TOPIC="rag"`.

Run from the repo root with the backend venv active, after the topic has a current
landscape. **Uses the network** (free, no model request): OpenAlex (at most one request a
second) for the map papers' works and references, then arXiv (the shared limiter, one
request every 3 s) only for foundation candidates not yet stored. Citation counts go to
`paper_external`, never to `papers.citation_count`; existing paper rows are never fetched or
updated. A re-run within the OpenAlex TTL (7 days) sends nothing and changes nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.core.topic import TopicError  # noqa: E402
from app.pipeline.foundations import (  # noqa: E402
    RULE_VERSION,
    FoundationsError,
    FoundationsReport,
    build_foundations,
)
from app.storage.db import make_engine  # noqa: E402


def render(r: FoundationsReport) -> str:
    lines = [
        f"topic '{r.slug}'  foundations (rule {RULE_VERSION}; no model requests)",
        f"map papers: {r.map_papers}  looked up on OpenAlex now: {r.looked_up} "
        f"(found {r.openalex_found}, not on OpenAlex {r.openalex_missing}, "
        f"failed {len(r.lookups_failed)})",
        f"map papers stored with counts and references: {r.papers_written}",
        "",
        f"{'rank':>4}  {'cited by':>8}  {'year':>4}  {'arXiv':<12}  title",
    ]
    for f in r.foundations:
        arxiv = f.paper_id or (f"({f.arxiv_id})" if f.arxiv_id else "metadata only")
        lines.append(
            f"{f.rank:>4}  {f.cited_by_pool:>8}  {f.year or '':>4}  {arxiv:<12}  {f.title[:70]}"
        )
        if f.merged:
            lines.append(f"{'':>34}also counted: {', '.join(f.merged)}")
    lines += [
        "",
        f"foundations: {len(r.foundations)}  on arXiv and stored: {r.arxiv_foundations}  "
        f"metadata only: {r.metadata_only}",
        f"new papers stored: {len(r.papers_inserted)}"
        + (f" ({', '.join(r.papers_inserted)})" if r.papers_inserted else ""),
        "foundations: "
        + (
            "KEPT (a lookup, search or arXiv id fetch failed; the stored list was not replaced)"
            if r.foundations_kept
            else ("stored" if r.foundations_changed else "unchanged (nothing written)")
        ),
        "requests: "
        + ", ".join(
            f"{host} {n} (cache hits {r.cache_hits.get(host, 0)})" for host, n in r.requests.items()
        ),
    ]
    if r.refused_hosts:
        lines.append(f"STOPPED for this run: {', '.join(r.refused_hosts)}")
    if r.searches_failed or r.fetch_failed:
        lines.append(
            f"arXiv title searches failed or skipped: {r.searches_failed}  "
            f"id fetch: {'failed or skipped' if r.fetch_failed else 'ok'}"
        )
    if r.merged_after_search:
        lines.append(
            f"merged after arXiv resolution: {r.merged_after_search} "
            "(the list is shorter by as many)"
        )
    if r.duplicates:
        lines.append(f"skipped, stored by a concurrent run: {', '.join(r.duplicates)}")
    if r.failed:
        lines.append(f"FAILED writes (nothing stored, retried next run): {', '.join(r.failed)}")
    lines += [f"warning: {w}" for w in r.warnings]
    lines.append(f"{r.seconds:.1f}s")
    return "\n".join(lines)


async def main(topic: str) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            report = await build_foundations(topic, session)
        except (FoundationsError, TopicError) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Find a topic's foundation papers through OpenAlex citations (network)."
    )
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.topic)))
