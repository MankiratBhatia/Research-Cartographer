"""Search arXiv for a topic and persist it: `make ingest TOPIC="rag"`.

Run from the repo root with the backend venv active. The database must be migrated
first (`make ingest` does that for you). Hits the real arXiv API politely unless the
on-disk response cache is warm. A second run for the same topic adds zero rows.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.ingestion.arxiv_client import ArxivError  # noqa: E402
from app.pipeline.ingest import ingest_topic  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.models import Author, Paper  # noqa: E402
from app.storage.repositories import ActiveJobExists  # noqa: E402


def _counts(session: Session) -> tuple[int, int]:
    papers = session.scalar(select(func.count()).select_from(Paper)) or 0
    authors = session.scalar(select(func.count()).select_from(Author)) or 0
    return papers, authors


async def main(topic: str, max_results: int | None) -> int:
    engine = make_engine()
    started = time.monotonic()
    with Session(engine) as session:
        papers_before, authors_before = _counts(session)
        try:
            report = await ingest_topic(topic, session, max_results=max_results)
        except ActiveJobExists as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        except ArxivError as exc:
            print(f"error: arXiv ingestion failed ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
        papers_after, authors_after = _counts(session)

    print(f"topic '{report.topic_slug}'  job {report.job_id}")
    print(
        f"fetched {report.unique_count} unique / {report.raw_count} raw papers "
        f"({report.requests_made} requests, {report.cache_hits} cache hits)"
    )
    print(
        f"papers:  +{papers_after - papers_before} new, {report.updated} refreshed "
        f"(table total {papers_after})"
    )
    print(f"authors: +{authors_after - authors_before} new (table total {authors_after})")
    for phrase, support in report.learned_expansions:
        print(f"learned expansion: {phrase!r} (defined in {support} papers)")
    for warning in report.warnings:
        print(f"warning: {warning}")
    print(f"{time.monotonic() - started:.1f}s")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Search arXiv for a topic and store the papers.")
    parser.add_argument("topic", help='topic text, e.g. "rag" or "retrieval augmented generation"')
    parser.add_argument("--max-results", type=int, default=None, help="cap on unique papers")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.topic, args.max_results)))
