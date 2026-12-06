"""Full text of a topic's papers: `make fulltext TOPIC="rag"` (or `make fulltext ARGS=--purge`).

Run from the repo root with the backend venv active, after the topic has a current
landscape (and, for its foundations, `make foundations`). **Uses the network** (free, no
model request): for at most 60 papers, the HTML at the stored version from
`export.arxiv.org` and the licence from `oaipmh.arxiv.org`, through one shared limiter (one
request every 3 s). Passages are embedded with the local model, offline. A paper already
stored at its version and parser version is skipped with no request.

`--purge` deletes every stored arXiv full text (with passages and vectors) and fetches
nothing; it is how migration 0007 can be downgraded. Licences in `paper_external` stay.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.core.topic import TopicError  # noqa: E402
from app.pipeline.fulltext import (  # noqa: E402
    FulltextError,
    FulltextReport,
    build_fulltext,
    purge_fulltext,
)
from app.storage.db import make_engine  # noqa: E402

STATUSES = (
    "stored",
    "skipped",
    "no_html",
    "refused",
    "unavailable",
    "invalid",
    "failed",
    "unparseable",
    "duplicate",
)


def render(r: FulltextReport) -> str:
    lines = [
        f"topic '{r.slug}'  full text (parser latexml_v1; no model requests)",
        f"papers: {r.papers} (map papers, then stored foundations)"
        + (f"; {r.capped} left out by the cap" if r.capped else ""),
        "  ".join(f"{s}: {r.count(s)}" for s in STATUSES)
        + (f"  no_version: {r.count('no_version')}" if r.count("no_version") else ""),
        f"HTML coverage: {r.html_coverage:.0%} of the papers hold a current full text",
        "requests: "
        + ", ".join(
            f"{host} {n} (cache hits {r.cache_hits.get(host, 0)})" for host, n in r.requests.items()
        ),
    ]
    if r.refused_hosts:
        lines.append(f"STOPPED for this run: {', '.join(r.refused_hosts)}")
    lines.append("licences (stored this run):")
    lines += [f"  {n:>3}  {licence}" for licence, n in r.licences.most_common()] or ["    -"]
    lines.append("papers:")
    for o in r.outcomes:
        extra = f"{o.passages} passages" if o.status == "stored" else o.detail
        lines.append(f"  {o.paper_id:<14} {o.status:<11} {extra}")
    if r.sections_skipped:
        lines.append(f"sections skipped (unparseable): {r.sections_skipped}")
    lines.append(f"{r.seconds:.1f}s")
    return "\n".join(lines)


async def main(topic: str | None, *, purge: bool) -> int:
    engine = make_engine()
    with Session(engine) as session:
        if purge:
            print(f"purged {purge_fulltext(session)} stored arXiv full text document(s)")
            return 0
        assert topic is not None
        try:
            report = await build_fulltext(topic, session)
        except (FulltextError, TopicError) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Fetch, parse and embed the full text of a topic's papers (network)."
    )
    parser.add_argument("topic", nargs="?", help='topic text, e.g. "rag"')
    parser.add_argument(
        "--purge", action="store_true", help="delete every stored arXiv full text and stop"
    )
    args = parser.parse_args()
    if not args.purge and not args.topic:
        parser.error('a topic is required (make fulltext TOPIC="rag") unless --purge is given')
    sys.exit(asyncio.run(main(args.topic, purge=args.purge)))
