"""Write the concept library into the database: `make curriculum-sync` (learning step A4.4).

Reads data/curriculum/concepts.yaml, validates it, and inserts or updates every entry by slug
with its prerequisite edges, in one transaction. An invalid file, or an edge that would close a
cycle with the stored edges, writes nothing. No model request, no network.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.pipeline.curriculum_sync import (  # noqa: E402
    CurriculumSyncError,
    SyncReport,
    sync_curriculum,
)
from app.storage.db import make_engine  # noqa: E402


def render(r: SyncReport) -> str:
    lines = [
        f"{r.path}  sha256 {r.sha256[:12]}  {r.concepts} concepts",
        f"inserted: {', '.join(r.inserted) or 'none'}",
        f"updated: {', '.join(r.updated) or 'none'}",
        f"unchanged: {len(r.unchanged)}",
        f"prerequisite edges: {r.edges_added} added, {r.edges_removed} removed",
        f"linked to map concepts: {len(r.linked)}",
    ]
    for slug, origin in sorted(r.kept.items()):
        lines.append(f"kept (origin {origin}): {slug}")
    for edge, origin in sorted(r.edges_kept.items()):
        lines.append(f"kept (origin {origin}): edge {edge}")
    if r.not_in_file:
        lines.append(f"stored but no longer in the file (kept): {', '.join(r.not_in_file)}")
    return "\n".join(lines)


def main() -> int:
    with Session(make_engine()) as session:
        try:
            report = sync_curriculum(session)
        except CurriculumSyncError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
