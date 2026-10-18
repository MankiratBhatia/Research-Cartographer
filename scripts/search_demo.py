"""Manual demo: `python -m scripts.search_demo "retrieval augmented generation"`.

Run from the repo root with backend/ on PYTHONPATH (or from backend/ with the venv).
Hits the real arXiv API (politely) unless the on-disk cache is warm.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.ingestion.arxiv_client import search_papers  # noqa: E402


async def main(topic: str) -> None:
    started = time.monotonic()
    result = await search_papers(topic)
    for paper in result.papers:
        year = paper.published_at.year if paper.published_at else "----"
        print(f"{year}  {paper.id:<16} {paper.title}")
    print(
        f"\n{result.unique_count} unique / {result.raw_count} raw papers, "
        f"{result.requests_made} requests, {result.cache_hits} cache hits, "
        f"{time.monotonic() - started:.1f}s"
    )
    for phrase, support in result.learned_expansions:
        print(f"learned expansion: {phrase!r} (defined in {support} papers)")
    for warning in result.warnings:
        print(f"warning: {warning}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('usage: python -m scripts.search_demo "<topic>"')
    asyncio.run(main(sys.argv[1]))
