"""Rank a topic's stored papers: `make rank TOPIC="rag"`.

Run from the repo root with the backend venv active, after `make ingest TOPIC=...`.
The first run downloads the embedding model from the Hugging Face hub (network) and
embeds the papers; later runs reuse the cached embeddings.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.pipeline.rank import RankError, RankReport, rank_topic  # noqa: E402
from app.storage.db import make_engine  # noqa: E402


def _fmt(value: float | None) -> str:
    return "  -  " if value is None else f"{value:5.2f}"


def render(report: RankReport) -> str:
    stats = report.result.stats
    lines = [
        f"topic '{report.topic_slug}'  pool {stats.pool_size}  shown {stats.selected}",
        f"query variants: {report.query_variants}",
        f"citation coverage: {stats.citation_coverage:.0%}",
        "weights used: " + ", ".join(f"{k} {v:.2f}" for k, v in stats.effective_weights.items()),
    ]
    for signal, reason in stats.dropped_signals.items():
        lines.append(f"dropped signal: {signal} ({reason})")
    lines += [
        f"embeddings: {report.embed.encoded} new, {report.embed.reused} reused",
        "",
        f"{'#':>3} {'role':<10} {'final':>5} {'sem':>5} {'lex':>5} {'rec':>5} {'inf':>5} "
        f"{'mmr-':>5}  {'id':<11} title",
    ]
    for p in report.result.papers:
        b = p.breakdown
        title = report.papers[p.paper_id].title
        lines.append(
            f"{p.rank:>3} {p.role.value:<10} {_fmt(p.final_score)} {_fmt(b.semantic)} "
            f"{_fmt(b.lexical)} {_fmt(b.recency)} {_fmt(b.influence)} {_fmt(b.mmr_penalty)}  "
            f"{p.paper_id:<11} {title[:60]}"
        )
    lines.append("")
    lines.append(f"embed {report.embed_seconds:.1f}s  rank {report.rank_seconds:.2f}s")
    return "\n".join(lines)


def main(topic: str, k: int | None) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            report = rank_topic(topic, session, k=k)
        except RankError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Rank a topic's stored candidate papers.")
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    parser.add_argument("--top-k", type=int, default=None, help="number of papers to show")
    args = parser.parse_args()
    sys.exit(main(args.topic, args.top_k))
