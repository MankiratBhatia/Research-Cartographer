"""The foundations rule, `foundations_v1` (pure).

A topic's foundation papers are the works its map papers cite most: each cited work is
counted once per citing map paper, works cited by at least `min_citing` map papers are kept,
ranked by that count (highest first) with ties broken by OpenAlex id in numeric order, and at
most `max_count` are returned. Nothing else (citation totals, years, titles) enters the rule.

Dependency rule: may import only `app.sources.*`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from app.sources.openalex import openalex_order

RULE_VERSION = "foundations_v1"


@dataclass(frozen=True)
class FoundationCandidate:
    openalex_id: str
    cited_by_pool: int  # how many map papers cite it
    rank: int  # 1-based


def select_foundations(
    cited_by_paper: Mapping[str, Collection[str]], *, min_citing: int, max_count: int
) -> list[FoundationCandidate]:
    """`cited_by_paper` maps each map paper to the OpenAlex ids it cites."""
    if min_citing < 1 or max_count < 1:
        raise ValueError("min_citing and max_count must be at least 1")
    counts: Counter[str] = Counter()
    for cited in cited_by_paper.values():
        counts.update(set(cited))
    kept = sorted(
        (wid for wid, n in counts.items() if n >= min_citing),
        key=lambda wid: (-counts[wid], openalex_order(wid)),
    )[:max_count]
    return [FoundationCandidate(wid, counts[wid], rank) for rank, wid in enumerate(kept, 1)]
