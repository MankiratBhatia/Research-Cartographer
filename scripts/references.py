"""Allow-listed Wikipedia articles at pinned revisions: `make references [FORCE=1]`.

Run from the repo root with the backend venv active. **Refuses to run until
WIKIMEDIA_CONTACT is set** (Wikimedia's User-Agent policy; docs/SOURCES_POLICY.md S-2), and
the list `data/reference_sources.yaml` must have been reviewed by the owner (A3-4).
**Uses the network** (free, no model request): the MediaWiki Action API on en.wikipedia.org,
at most one request a second. Each article is pinned to the revision fetched first; a re-run
sends nothing. `--force` (FORCE=1) re-pins articles whose revision changed (logged).

`--purge` deletes every stored reference article (with passages and vectors) and fetches
nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.pipeline.references import (  # noqa: E402
    ReferencesError,
    ReferencesReport,
    build_references,
    purge_references,
)
from app.sources.wikipedia import WikimediaContactMissing  # noqa: E402
from app.storage.db import make_engine  # noqa: E402


def render(r: ReferencesReport) -> str:
    statuses = (
        "stored",
        "pinned",
        "unchanged",
        "repinned",
        "reparsed",
        "refused",
        "unavailable",
        "invalid",
        "unparseable",
        "duplicate",
        "failed",
    )
    lines = [
        f"reference articles: {r.articles}  (parser wiki_v1; no model requests)",
        "  ".join(f"{s}: {r.count(s)}" for s in statuses),
        f"requests: {r.requests} (cache hits {r.cache_hits})",
    ]
    if r.refused_hosts:
        lines.append(f"STOPPED for this run: {', '.join(r.refused_hosts)}")
    for o in r.outcomes:
        revision = f"rev {o.revision}" if o.revision else ""
        if o.previous_revision and o.previous_revision != o.revision:
            revision += f" (was {o.previous_revision})"
        passages = f"{o.passages} passages" if o.passages else o.detail
        lines.append(f"  {o.title[:48]:<48} {o.status:<10} {revision:<24} {passages}")
    lines.append(f"{r.seconds:.1f}s")
    return "\n".join(lines)


async def main(*, force: bool, purge: bool) -> int:
    engine = make_engine()
    with Session(engine) as session:
        if purge:
            print(f"purged {purge_references(session)} stored reference article(s)")
            return 0
        try:
            report = await build_references(session, force=force)
        except (WikimediaContactMissing, ReferencesError) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Fetch the allow-listed Wikipedia articles at pinned revisions (network)."
    )
    parser.add_argument("--force", action="store_true", help="re-pin articles that changed")
    parser.add_argument(
        "--purge", action="store_true", help="delete every stored reference article and stop"
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(main(force=args.force, purge=args.purge)))
