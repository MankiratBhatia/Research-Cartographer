"""The foundations rule, `foundations_v2` (pure).

A topic's foundation papers are the works its map papers cite most. A work is counted once per
citing map paper; works cited by at least `min_citing` map papers are kept, ranked by that
count (highest first) with ties broken by OpenAlex id in numeric order, and at most
`max_count` are returned. Nothing else (citation totals, years, titles) changes the counts.

`foundations_v2` (2026-12-06) counts one paper once even when OpenAlex holds two works for it,
usually the arXiv preprint and the published version. `foundations_v1` counted them
separately, so one paper took two places with its count split (found in the A3 live runs).
Two merges, both deterministic:

1. **Before ranking** (`same_work`): works with the same arXiv id are one paper. A work with
   no arXiv id joins an arXiv paper when its title key equals the title key of a work of that
   paper, the years are at most `MAX_YEAR_GAP` apart (or one is unknown), and exactly one
   arXiv paper matches. Otherwise it stays on its own: works without an arXiv id are never
   merged with each other. A merged group's count is the number of map papers citing any of
   its works.
2. **After arXiv resolution** (`merge_resolved`): candidates that the stage resolved to the
   same arXiv id (by title search or a stored row), with years at most `MAX_YEAR_GAP` apart
   (or one unknown), are merged the same way, works without an arXiv id included. This can
   leave fewer than `max_count` foundations; the places are not refilled. The stage
   remembers the merge through the stored row of the representative: on later runs a
   candidate whose title key and year match one stored foundation takes its arXiv id, with no
   new search (a copy whose title differs from the representative's is searched again, with
   the same result). Copies resolved alike but with years too far apart stay separate lines.

The representative of a group, whose OpenAlex id, title and year are stored, is its lowest
OpenAlex id among the works carrying the arXiv id (merge 1), or the higher-ranked candidate
(merge 2). Title keys are computed by the caller (`app.ingestion.text_clean.title_key`).

Dependency rule: may import only `app.sources.*`.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from app.sources.openalex import openalex_order

RULE_VERSION = "foundations_v2"
MAX_YEAR_GAP = 2


@dataclass(frozen=True)
class WorkKey:
    """What the rule may use to tell that two OpenAlex works are one paper."""

    arxiv_id: str | None
    title_key: str  # "" when the title is unknown
    year: int | None


@dataclass(frozen=True)
class FoundationCandidate:
    openalex_id: str  # the representative work
    cited_by_pool: int  # how many map papers cite any of its works
    rank: int  # 1-based
    members: tuple[str, ...]  # every OpenAlex work counted for it, representative first
    citing: frozenset[str]  # the map papers citing it


def same_work(keys: Mapping[str, WorkKey]) -> dict[str, str]:
    """Map each OpenAlex id to its group's representative (merge 1)."""
    by_arxiv: dict[str, list[str]] = {}
    for wid, key in keys.items():
        if key.arxiv_id:
            by_arxiv.setdefault(key.arxiv_id, []).append(wid)
    representative = {a: min(ws, key=openalex_order) for a, ws in by_arxiv.items()}
    titled: dict[str, dict[str, list[int | None]]] = {}  # title key -> arXiv id -> years
    for arxiv_id, works in by_arxiv.items():
        for wid in works:
            if keys[wid].title_key:
                titled.setdefault(keys[wid].title_key, {}).setdefault(arxiv_id, []).append(
                    keys[wid].year
                )
    out: dict[str, str] = {}
    for wid, key in keys.items():
        if key.arxiv_id:
            out[wid] = representative[key.arxiv_id]
            continue
        matches = [
            arxiv_id
            for arxiv_id, years in titled.get(key.title_key, {}).items()
            if any(years_close(key.year, y) for y in years)
        ]
        out[wid] = representative[matches[0]] if len(matches) == 1 else wid
    return out


def select_foundations(
    cited_by_paper: Mapping[str, Collection[str]],
    *,
    min_citing: int,
    max_count: int,
    groups: Mapping[str, str] | None = None,
) -> list[FoundationCandidate]:
    """`cited_by_paper` maps each map paper to the OpenAlex ids it cites; `groups` (from
    `same_work`) maps an OpenAlex id to its representative, absent ids standing alone."""
    if min_citing < 1 or max_count < 1:
        raise ValueError("min_citing and max_count must be at least 1")
    groups = groups or {}
    citing: dict[str, set[str]] = {}
    members: dict[str, set[str]] = {}
    for paper, cited in cited_by_paper.items():
        for wid in set(cited):
            rep = groups.get(wid, wid)
            citing.setdefault(rep, set()).add(paper)
            members.setdefault(rep, {rep}).add(wid)
    kept = [rep for rep, papers in citing.items() if len(papers) >= min_citing]
    return _ranked(((rep, members[rep], citing[rep]) for rep in kept), max_count)


def merge_resolved(
    candidates: Sequence[FoundationCandidate],
    arxiv_of: Mapping[str, str | None],
    years: Mapping[str, int | None] | None = None,
) -> list[FoundationCandidate]:
    """Merge candidates resolved to the same arXiv id with close years (merge 2) and rank
    them again. `years` maps a candidate's OpenAlex id to its year (absent: unknown)."""
    years = years or {}
    first: dict[str, int] = {}
    merged: list[tuple[str, set[str], set[str]]] = []
    for cand in sorted(candidates, key=lambda c: c.rank):
        arxiv_id = arxiv_of.get(cand.openalex_id)
        if arxiv_id and arxiv_id in first:
            rep, works, papers = merged[first[arxiv_id]]
            if years_close(years.get(cand.openalex_id), years.get(rep)):
                works.update(cand.members)
                papers.update(cand.citing)
                continue
        elif arxiv_id:
            first[arxiv_id] = len(merged)
        merged.append((cand.openalex_id, set(cand.members), set(cand.citing)))
    return _ranked(merged, len(merged))


def _ranked(
    groups: Iterable[tuple[str, set[str], set[str]]], max_count: int
) -> list[FoundationCandidate]:
    ordered = sorted(groups, key=lambda g: (-len(g[2]), openalex_order(g[0])))[:max_count]
    return [
        FoundationCandidate(
            openalex_id=rep,
            cited_by_pool=len(papers),
            rank=rank,
            members=(rep, *sorted(works - {rep}, key=openalex_order)),
            citing=frozenset(papers),
        )
        for rank, (rep, works, papers) in enumerate(ordered, 1)
    ]


def years_close(a: int | None, b: int | None) -> bool:
    """True when either year is unknown or they are at most `MAX_YEAR_GAP` apart."""
    return a is None or b is None or abs(a - b) <= MAX_YEAR_GAP
