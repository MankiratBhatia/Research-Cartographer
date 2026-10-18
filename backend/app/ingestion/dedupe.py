"""Paper deduplication: an ordered ladder of increasingly fuzzy strategies.

1. Exact arXiv id (already version-stripped).
2. Exact DOI, when both papers have one.
3. Exact normalised title (+ a shared author surname when both list authors).
4. Fuzzy title (`token_set_ratio >= 95`) AND at least one shared author surname.

Title-based matches are author-gated so that generic titles ("A Survey") shared by
unrelated papers do not collapse. The surviving record is the one with the later
`updated_at`; categories are merged and missing optional fields are back-filled.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from rapidfuzz import fuzz

from app.ingestion.models import PaperDTO
from app.ingestion.text_clean import title_key

FUZZY_THRESHOLD = 95
_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", re.IGNORECASE)
_MIN_DT = datetime.min


@dataclass(frozen=True)
class DedupeResult:
    papers: list[PaperDTO]
    removed: int


def _doi_key(doi: str | None) -> str | None:
    if not doi:
        return None
    key = _DOI_PREFIX.sub("", doi.strip()).casefold()
    return key or None


def _surname(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()
    tokens = re.findall(r"[a-z]+", folded)
    return tokens[-1] if tokens else ""


def _surnames(paper: PaperDTO) -> set[str]:
    return {s for s in (_surname(a.name) for a in paper.authors) if s}


def _sort_dt(dt: datetime | None) -> datetime:
    # Naive/aware datetimes cannot be compared; arXiv ones are aware, tests may not be.
    return dt.replace(tzinfo=None) if dt else _MIN_DT


class _UnionFind:
    def __init__(self, n: int) -> None:
        self._parent = list(range(n))

    def find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # Keep the earlier index as root so cluster order follows first appearance.
            self._parent[max(ra, rb)] = min(ra, rb)


def _merge(group: list[PaperDTO]) -> PaperDTO:
    """Pick the most recently updated record, then merge and back-fill from the rest."""
    winner = max(
        enumerate(group),
        key=lambda item: (_sort_dt(item[1].updated_at), item[1].version or 0, -item[0]),
    )[1]
    others = [p for p in group if p is not winner]
    if not others:
        return winner

    categories = list(winner.categories)
    for paper in others:
        categories.extend(c for c in paper.categories if c not in categories)

    updates: dict[str, object] = {"categories": categories}
    for field in ("doi", "comment", "journal_ref", "pdf_url", "abs_url", "primary_category"):
        if getattr(winner, field) is None:
            fallback = next((getattr(p, field) for p in others if getattr(p, field)), None)
            if fallback is not None:
                updates[field] = fallback
    return winner.model_copy(update=updates)


def dedupe_papers(papers: list[PaperDTO]) -> DedupeResult:
    """Collapse duplicates; output order follows each cluster's first appearance."""
    n = len(papers)
    uf = _UnionFind(n)

    first_by_id: dict[str, int] = {}
    first_by_doi: dict[str, int] = {}
    for i, paper in enumerate(papers):
        if paper.id in first_by_id:
            uf.union(first_by_id[paper.id], i)
        else:
            first_by_id[paper.id] = i
        doi = _doi_key(paper.doi)
        if doi:
            if doi in first_by_doi:
                uf.union(first_by_doi[doi], i)
            else:
                first_by_doi[doi] = i

    keys = [title_key(p.title) for p in papers]
    surnames = [_surnames(p) for p in papers]
    for i in range(n):
        for j in range(i + 1, n):
            if uf.find(i) == uf.find(j) or not keys[i] or not keys[j]:
                continue
            shared = bool(surnames[i] & surnames[j])
            if keys[i] == keys[j]:
                # Exact title: collapse unless author lists exist on both sides and disagree.
                if shared or not surnames[i] or not surnames[j]:
                    uf.union(i, j)
            elif shared and fuzz.token_set_ratio(keys[i], keys[j]) >= FUZZY_THRESHOLD:
                uf.union(i, j)

    groups: dict[int, list[PaperDTO]] = {}
    for i, paper in enumerate(papers):
        groups.setdefault(uf.find(i), []).append(paper)
    merged = [_merge(group) for _, group in sorted(groups.items())]
    return DedupeResult(papers=merged, removed=n - len(merged))
