"""Outside evidence for the evaluation: survey citations and citation counts (OpenAlex).

`scripts/survey_truth.py` fetches it into `eval/truth/<slug>.json`; this module reads it and
holds the survey-title rule. It is optional, secondary evidence:

* A **missing citation count is `None`**, never 0. It means "unknown", not "unimportant", and
  every use of the counts leaves unknown papers out.
* A paper a survey cites is evidence it matters, but most pooled papers are newer than any
  survey, so absence from survey reference lists says nothing.

Offline re-filter of a saved file (no network):

    python -m eval.truth refilter diffusion-models --phrase "diffusion model"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.pools import EVAL_DIR, EvalDataError  # noqa: E402

TRUTH_DIR = EVAL_DIR / "truth"
SURVEY_WORDS = re.compile(r"\b(survey|review|overview|taxonomy|roadmap|systematic)\b", re.I)


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text.casefold()).split())


def title_matches(title: str, phrases: Sequence[str]) -> bool:
    """Is this a survey whose title names the topic?

    The topic's full phrase (or an alias) must appear as one contiguous run of words, so
    "Turbulent diffusion-typing schemes: a review" does not match "diffusion model": the single
    word "diffusion" is not enough. Case, hyphens and punctuation are ignored; the phrase may
    end in a plural ("diffusion model" matches "Diffusion Models").
    """
    if not SURVEY_WORDS.search(title):
        return False
    text = _norm(title)
    return any(
        re.search(rf"(?<![0-9a-z]){re.escape(p)}s?(?![0-9a-z])", text)
        for p in (_norm(x) for x in phrases)
        if p
    )


@dataclass(frozen=True)
class Truth:
    slug: str
    counts: dict[str, int | None]  # paper id -> citation count; None = unknown
    cited_by_surveys: dict[str, int]  # paper id -> how many chosen surveys cite it
    surveys: list[dict[str, Any]]
    pool_size: int

    def known_counts(self) -> dict[str, int]:
        return {pid: c for pid, c in self.counts.items() if c is not None}

    def coverage(self) -> float:
        """Share of the pool with a known citation count."""
        return len(self.known_counts()) / self.pool_size if self.pool_size else 0.0


def load_truth(slug: str, directory: Path = TRUTH_DIR) -> Truth | None:
    """The saved evidence for a topic, or None if it was never fetched."""
    path = directory / f"{slug}.json"
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        counts = {str(pid): (None if c is None else int(c)) for pid, c in raw["citation_counts"].items()}
        by = {str(k): int(v) for k, v in raw.get("survey_cited_by", {}).items()}
        return Truth(slug, counts, by, list(raw.get("surveys", [])), int(raw["pool_size"]))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise EvalDataError(f"cannot read {path}: {exc}") from exc


def refilter(path: Path, phrases: Sequence[str]) -> tuple[int, int]:
    """Drop saved surveys whose title no longer passes `title_matches`, offline. Returns
    (kept, dropped) and rewrites the file's survey fields to match."""
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    kept = [s for s in raw.get("surveys", []) if title_matches(s["title"], phrases)]
    cited_by: dict[str, int] = {}
    for survey in kept:
        for pid in survey["in_pool"]:
            cited_by[pid] = cited_by.get(pid, 0) + 1
    dropped = len(raw.get("surveys", [])) - len(kept)
    raw.update(
        surveys=kept,
        survey_cited=sorted(cited_by),
        survey_cited_by=dict(sorted(cited_by.items())),
        title_filter=list(phrases),
    )
    path.write_text(json.dumps(raw, indent=1) + "\n", encoding="utf-8")
    return len(kept), dropped


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline tools for saved survey evidence.")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("refilter", help="re-apply the survey title rule to a saved file")
    one.add_argument("slug")
    one.add_argument("--phrase", action="append", required=True, help="topic name; repeatable")
    args = parser.parse_args(argv)
    path = TRUTH_DIR / f"{args.slug}.json"
    if not path.exists():
        print(f"error: {path} does not exist", file=sys.stderr)
        return 1
    kept, dropped = refilter(path, args.phrase)
    print(f"{args.slug}: kept {kept} surveys, dropped {dropped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
