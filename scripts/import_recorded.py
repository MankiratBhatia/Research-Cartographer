"""Import extracted topics from a recorded development run: `make import-recorded SOURCE=...`.

Run from the repo root with the backend venv active, for example with
`SOURCE=data/eval/runs/pilot-3`. Copies each topic's papers, insights, evidence spans and
checkpoints into the application database (read-only on the source; no model request, no
network). Held-out data (`test-1`) and Phase 6 snapshots are refused. Then build each topic's
landscape at zero spend with `make seed-offline TOPIC=<slug>`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.pipeline.import_recorded import (  # noqa: E402
    ImportReport,
    RecordedImportError,
    import_recorded_topics,
)
from app.storage.db import make_engine  # noqa: E402


def render(report: ImportReport) -> str:
    lines = [
        f"imported from {report.source} (sha256 {report.source_sha256[:12]}...)",
        f"{'topic':<34} {'papers':>6} {'insights':>8} {'spans':>6} {'vectors':>7}  ranked at",
    ]
    for t in report.topics:
        ranked = t.ranked_at.isoformat() if t.ranked_at else "?"
        lines.append(
            f"{t.slug:<34} {t.papers:>6} {t.insights:>8} {t.spans:>6} {t.embeddings:>7}  {ranked}"
        )
    lines += [
        f"authors added: {report.authors_added}",
        "no model request was made; next: make seed-offline TOPIC=<slug> for each topic",
    ]
    return "\n".join(lines)


def main(source: Path, slugs: list[str] | None) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            report = import_recorded_topics(source, session, slugs=slugs)
        except RecordedImportError as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="a recorded run's database file or folder")
    parser.add_argument("--topic", action="append", help="import only this slug (repeatable)")
    args = parser.parse_args()
    source = args.source / "eval.db" if args.source.is_dir() else args.source
    sys.exit(main(source, args.topic))
