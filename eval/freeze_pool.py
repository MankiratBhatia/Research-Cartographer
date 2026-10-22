"""Prepare evaluation data for a topic that has already been ingested.

    python -m eval.freeze_pool "grpo"                  # snapshot the pool (needs the model)
    python -m eval.freeze_pool "grpo" --label-sheet    # write eval/gold/<slug>.yaml to grade
    python -m eval.freeze_pool "ppo" --out-dir eval/pool_neighbours   # keep it out of eval/pools

Freezing embeds the papers, which downloads the embedding model on first use (network).
The label sheet needs only the database. Neither command touches arXiv.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.orm import Session  # noqa: E402

from app.ml.embedder import get_embedder  # noqa: E402
from app.pipeline.rank import RankError, stored_pool  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from eval.pools import (  # noqa: E402
    GOLD_DIR,
    POOLS_DIR,
    EvalDataError,
    freeze_pool,
    save_pool,
    write_label_sheet,
)


def main(topic: str, label_sheet: bool, out_dir: Path = POOLS_DIR) -> int:
    with Session(make_engine()) as session:
        try:
            if label_sheet:
                slug = stored_pool(session, topic).topic.slug
                count = write_label_sheet(session, topic, GOLD_DIR / f"{slug}.yaml")
                print(f"wrote {GOLD_DIR / (slug + '.yaml')} with {count} papers to grade")
            else:
                pool = freeze_pool(session, topic, get_embedder())
                print(f"froze {len(pool.papers)} papers -> {save_pool(pool, out_dir)}")
        except (RankError, EvalDataError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("topic")
    parser.add_argument("--label-sheet", action="store_true", help="write the gold template")
    parser.add_argument(
        "--out-dir", type=Path, default=POOLS_DIR, help="where to save the frozen pool"
    )
    args = parser.parse_args()
    sys.exit(main(args.topic, args.label_sheet, args.out_dir))
