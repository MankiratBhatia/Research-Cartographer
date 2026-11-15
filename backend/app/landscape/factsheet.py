"""Clusters -> the two fact sheets the model sees (plan sections 12.2 and 12.3).

A fact sheet is the ONLY input the model gets: no abstracts and nothing from outside the
topic. Each sheet is returned with the exact record the validators and the evaluation use:
per cluster the closed vocabulary (label sheet), and the citation allowlist (overview sheet),
both built from the rendered values, so what is checked is exactly what the model saw.

Inputs are plain data that the pipeline fills: the clustering result, every selected paper
(`SheetPaper`) and, per paper, the concepts reached by its stored, provenance-carrying
paper -> concept edges (`SheetConcept`). Only usable papers (an `ok` insight, contract C3)
contribute concepts, `method_name` and `method_summary`: those of a non-usable paper are
ignored, so it shows its title and year only.

Sanitisation of every untrusted field (titles, concept labels, insight strings, theme labels,
the topic), in this order: every whitespace character (newlines included) becomes a space;
other control and format characters (Unicode Cc, Cf) are removed; `"` becomes `'` (titles
are quoted); `[` and `]` become `(` and `)` (no field can contain a citation marker); a run
of two or more `<` or `>` becomes one (no field can contain a block delimiter, which uses
`<<<` and `>>>`); runs of spaces collapse to one; the ends are stripped; the field is cut at
its cap (code points, no ellipsis) and stripped again. A field that becomes empty renders as
`(untitled)` (titles) or is omitted (insight strings); a concept label that becomes empty is
dropped. Caps (code points): title 150, concept label 48, method name 60, method summary 120,
theme title 60, theme description 200, topic 120. They keep a worst-case sheet (40 papers at
the caps, 8 clusters, 10 concepts each) under 18,000 bytes for labels and 10,000 for the
overview; on `data/app.db` (2026-11-15) 3 of 1,743 titles exceed 150 and no stored concept
label, method name or summary exceeds its cap.

Ordering rules:

- clusters: by rank (the clustering's order); `CLUSTER n` is the theme rank;
- members: by paper rank; representatives are the first 3 of them, the rest follow;
- top concepts: at most 10, by distinct usable member papers mentioning the concept
  (descending), then `label_norm`, then concept id;
- key papers (overview): the 8 best-ranked usable papers, by rank;
- theme representatives (overview): themes by rank, each theme's representatives by rank,
  skipping papers already listed;
- cross-theme concepts: concepts mentioned by usable papers of at least 2 themes, by
  distinct usable papers mentioning them (descending), then `label_norm`, then id; at most
  10;
- year histogram: every year from the first to the last dated selected paper, empty years
  included, then the undated count if any;
- allowed citation ids: the ids of the papers listed in the overview sheet, in sheet order.

Determinism: no clock, set or dict order reaches the text; the same inputs give the same
bytes. Dependency rule: pure; standard library and `app.landscape.*` only.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from app.landscape.cluster import ClusteringResult
from app.landscape.text import ARXIV_ID

TITLE_CAP = 150
CONCEPT_LABEL_CAP = 48
METHOD_NAME_CAP = 60
METHOD_SUMMARY_CAP = 120
THEME_TITLE_CAP = 60
THEME_DESCRIPTION_CAP = 200
TOPIC_CAP = 120

TOP_CONCEPTS = 10
REPRESENTATIVES = 3
KEY_PAPERS = 8
CROSS_THEME_CONCEPTS = 10
MIN_THEMES_FOR_CROSS = 2

BEGIN = "<<<BEGIN FACT SHEET>>>"
END = "<<<END FACT SHEET>>>"
UNTITLED = "(untitled)"

_ANGLE_RUNS = re.compile(r"<{2,}|>{2,}")
_SPACES = re.compile(r" {2,}")
_REPLACE = str.maketrans({'"': "'", "[": "(", "]": ")"})


@dataclass(frozen=True)
class SheetPaper:
    paper_id: str  # unversioned arXiv id
    title: str
    year: int | None
    rank: int  # 1-based selection rank
    final_score: float
    usable: bool  # has an `ok` insight
    method_name: str | None = None  # as stored; ignored unless usable
    method_summary: str | None = None


@dataclass(frozen=True)
class SheetConcept:
    concept_id: int
    label: str  # canonical label
    label_norm: str
    kind: str


@dataclass(frozen=True)
class ThemeText:
    rank: int
    title: str
    description: str


@dataclass(frozen=True)
class ClusterFacts:
    rank: int
    paper_ids: tuple[str, ...]  # by paper rank
    concept_ids: tuple[int, ...]  # the top concepts, as listed
    concept_labels: tuple[str, ...]  # rendered (sanitised) labels, parallel to `concept_ids`
    concept_counts: tuple[int, ...]  # distinct usable member papers, parallel
    representative_ids: tuple[str, ...]
    vocabulary_titles: tuple[str, ...]  # rendered titles of every member, as listed

    def vocabulary(self) -> dict[str, list[str]]:
        """`coverage.labels.themes[].vocabulary`, exactly as supplied to the model."""
        return {"concepts": list(self.concept_labels), "titles": list(self.vocabulary_titles)}


@dataclass(frozen=True)
class LabelSheet:
    text: str
    clusters: tuple[ClusterFacts, ...]  # by rank


@dataclass(frozen=True)
class OverviewTheme:
    """One theme as the overview sheet shows it (for the narrator's template)."""

    rank: int
    title: str  # rendered
    paper_count: int
    representative_ids: tuple[str, ...]  # by rank; all in the allowed ids


@dataclass(frozen=True)
class OverviewSheet:
    text: str
    allowed_ids: tuple[str, ...]  # sheet order
    key_paper_ids: tuple[str, ...]
    cross_theme_concept_ids: tuple[int, ...]
    topic: str  # rendered
    papers_selected: int
    year_min: int | None  # over the dated selected papers
    year_max: int | None
    themes: tuple[OverviewTheme, ...]  # by rank


def sanitise(text: str | None, cap: int) -> str:
    """One line of inert data text, at most `cap` code points (rules in the docstring)."""
    if text is None:
        return ""
    chars = []
    for char in text:
        if char.isspace():
            chars.append(" ")
        elif unicodedata.category(char) not in ("Cc", "Cf"):
            chars.append(char)
    value = "".join(chars).translate(_REPLACE)
    value = _ANGLE_RUNS.sub(lambda match: match.group(0)[0], value)
    value = _SPACES.sub(" ", value).strip()
    return value[:cap].rstrip()


def build_label_sheet(
    clustering: ClusteringResult,
    papers: Mapping[str, SheetPaper],
    mentions: Mapping[str, Collection[SheetConcept]],
) -> LabelSheet:
    """The label call's fact sheet and, per cluster, its vocabulary record."""
    _check(clustering, papers, mentions)
    concept_sets = _usable_concepts(papers, mentions)
    lines = [BEGIN]
    facts = []
    for cluster in clustering.clusters:
        members = _by_rank(papers, cluster.paper_ids)
        top = _top_concepts(members, concept_sets, TOP_CONCEPTS)
        representatives = members[:REPRESENTATIVES]
        others = members[REPRESENTATIVES:]
        lines.append(f"CLUSTER {cluster.rank} ({_count(len(members))}{_years(members)})")
        rendered = [f"{label}({count})" for _, label, count in top]
        lines.append("  top concepts: " + (", ".join(rendered) if rendered else "(none listed)"))
        lines.append("  representative papers:")
        titles = []
        for paper in representatives:
            title = _title(paper)
            titles.append(title)
            lines.append(f'    - "{title}" ({_year(paper)})')
            lines.extend(f"      {line}" for line in _method_lines(paper))
        if others:
            lines.append("  other papers:")
            for paper in others:
                title = _title(paper)
                titles.append(title)
                lines.append(f'    - "{title}" ({_year(paper)})')
        facts.append(
            ClusterFacts(
                rank=cluster.rank,
                paper_ids=tuple(p.paper_id for p in members),
                concept_ids=tuple(c for c, _, _ in top),
                concept_labels=tuple(label for _, label, _ in top),
                concept_counts=tuple(count for _, _, count in top),
                representative_ids=tuple(p.paper_id for p in representatives),
                vocabulary_titles=tuple(titles),
            )
        )
    lines.append(END)
    return LabelSheet(text="\n".join(lines) + "\n", clusters=tuple(facts))


def build_overview_sheet(
    topic: str,
    label_sheet: LabelSheet,
    papers: Mapping[str, SheetPaper],
    mentions: Mapping[str, Collection[SheetConcept]],
    themes: Sequence[ThemeText],
) -> OverviewSheet:
    """The overview call's fact sheet and its citation allowlist."""
    ranks = [c.rank for c in label_sheet.clusters]
    by_rank = {t.rank: t for t in themes}
    if sorted(by_rank) != sorted(ranks) or len(by_rank) != len(themes):
        raise ValueError("themes must give exactly one label per cluster rank")
    theme_of = {p: c.rank for c in label_sheet.clusters for p in c.paper_ids}
    if set(theme_of) != set(papers):
        raise ValueError("the label sheet and the papers disagree")
    concept_sets = _usable_concepts(papers, mentions)

    shown_topic = sanitise(topic, TOPIC_CAP)
    lines = [BEGIN, f"TOPIC: {shown_topic}", "THEMES:"]
    overview_themes = []
    for cluster in label_sheet.clusters:
        theme = by_rank[cluster.rank]
        title = sanitise(theme.title, THEME_TITLE_CAP) or UNTITLED
        description = sanitise(theme.description, THEME_DESCRIPTION_CAP)
        lines.append(f"  {cluster.rank}. {title}" + (f": {description}" if description else ""))
        overview_themes.append(
            OverviewTheme(cluster.rank, title, len(cluster.paper_ids), cluster.representative_ids)
        )

    ordered = sorted(papers.values(), key=lambda p: (p.rank, p.paper_id))
    key = [p for p in ordered if p.usable][:KEY_PAPERS]
    listed: list[str] = []
    lines.append("KEY PAPERS:")
    for paper in key:
        listed.append(paper.paper_id)
        lines.append(_cited_line(paper, theme_of[paper.paper_id]))
        lines.extend(f"      {line}" for line in _method_lines(paper))
    lines.append("THEME REPRESENTATIVE PAPERS:")
    any_representative = False
    for cluster in label_sheet.clusters:
        for paper_id in cluster.representative_ids:
            if paper_id in listed:
                continue
            listed.append(paper_id)
            any_representative = True
            lines.append(_cited_line(papers[paper_id], cluster.rank))
    if not any_representative:
        lines.append("  (all listed above)")

    lines.append("PAPERS PER YEAR: " + _histogram(ordered))
    years = [p.year for p in ordered if p.year is not None]

    cross = _cross_theme(ordered, concept_sets, theme_of)
    rendered = [f"{label}({count})" for _, label, count in cross]
    lines.append("CROSS-THEME CONCEPTS: " + (", ".join(rendered) if rendered else "(none)"))
    lines.append(END)
    return OverviewSheet(
        text="\n".join(lines) + "\n",
        allowed_ids=tuple(listed),
        key_paper_ids=tuple(p.paper_id for p in key),
        cross_theme_concept_ids=tuple(c for c, _, _ in cross),
        topic=shown_topic,
        papers_selected=len(ordered),
        year_min=min(years) if years else None,
        year_max=max(years) if years else None,
        themes=tuple(overview_themes),
    )


def _check(
    clustering: ClusteringResult,
    papers: Mapping[str, SheetPaper],
    mentions: Mapping[str, Collection[SheetConcept]],
) -> None:
    clustered = [p for c in clustering.clusters for p in c.paper_ids]
    if len(set(clustered)) != len(clustered) or set(clustered) != set(papers):
        raise ValueError("every selected paper must be in exactly one cluster")
    for paper_id, paper in papers.items():
        if paper.paper_id != paper_id:
            raise ValueError(f"paper keyed {paper_id!r} has id {paper.paper_id!r}")
        if not ARXIV_ID.fullmatch(paper_id):
            raise ValueError(f"not an unversioned arXiv id: {paper_id!r}")
    if len({p.rank for p in papers.values()}) != len(papers):
        raise ValueError("paper ranks must be distinct")
    if not set(mentions) <= set(papers):
        raise ValueError("mentions for a paper that is not selected")
    seen: dict[int, SheetConcept] = {}
    for concepts in mentions.values():
        for concept in concepts:
            if seen.setdefault(concept.concept_id, concept) != concept:
                raise ValueError(f"concept {concept.concept_id} is given two ways")


def _usable_concepts(
    papers: Mapping[str, SheetPaper], mentions: Mapping[str, Collection[SheetConcept]]
) -> dict[str, dict[int, SheetConcept]]:
    """Per usable paper, its distinct concepts by id; non-usable papers contribute none."""
    found: dict[str, dict[int, SheetConcept]] = {}
    for paper_id, concepts in mentions.items():
        if papers[paper_id].usable:
            found[paper_id] = {c.concept_id: c for c in concepts}
    return found


def _by_rank(papers: Mapping[str, SheetPaper], paper_ids: Sequence[str]) -> list[SheetPaper]:
    return sorted((papers[p] for p in paper_ids), key=lambda p: (p.rank, p.paper_id))


def _ranked_concepts(
    counts: Mapping[int, int], concepts: Mapping[int, SheetConcept], limit: int
) -> list[tuple[int, str, int]]:
    """(id, rendered label, count): count desc, then label_norm, then id; empty labels out."""
    order = sorted(counts, key=lambda c: (-counts[c], concepts[c].label_norm, c))
    ranked = []
    for concept_id in order:
        label = sanitise(concepts[concept_id].label, CONCEPT_LABEL_CAP)
        if label:
            ranked.append((concept_id, label, counts[concept_id]))
        if len(ranked) == limit:
            break
    return ranked


def _top_concepts(
    members: Sequence[SheetPaper],
    concept_sets: Mapping[str, Mapping[int, SheetConcept]],
    limit: int,
) -> list[tuple[int, str, int]]:
    counts: dict[int, int] = {}
    concepts: dict[int, SheetConcept] = {}
    for paper in members:
        for concept_id, concept in concept_sets.get(paper.paper_id, {}).items():
            counts[concept_id] = counts.get(concept_id, 0) + 1
            concepts[concept_id] = concept
    return _ranked_concepts(counts, concepts, limit)


def _cross_theme(
    ordered: Sequence[SheetPaper],
    concept_sets: Mapping[str, Mapping[int, SheetConcept]],
    theme_of: Mapping[str, int],
) -> list[tuple[int, str, int]]:
    counts: dict[int, int] = {}
    themes: dict[int, set[int]] = {}
    concepts: dict[int, SheetConcept] = {}
    for paper in ordered:
        for concept_id, concept in concept_sets.get(paper.paper_id, {}).items():
            counts[concept_id] = counts.get(concept_id, 0) + 1
            themes.setdefault(concept_id, set()).add(theme_of[paper.paper_id])
            concepts[concept_id] = concept
    eligible = {c: n for c, n in counts.items() if len(themes[c]) >= MIN_THEMES_FOR_CROSS}
    return _ranked_concepts(eligible, concepts, CROSS_THEME_CONCEPTS)


def _title(paper: SheetPaper) -> str:
    return sanitise(paper.title, TITLE_CAP) or UNTITLED


def _year(paper: SheetPaper) -> str:
    return "undated" if paper.year is None else str(paper.year)


def _count(n: int) -> str:
    return f"{n} paper" if n == 1 else f"{n} papers"


def _years(members: Sequence[SheetPaper]) -> str:
    years = [p.year for p in members if p.year is not None]
    if not years:
        return ""
    low, high = min(years), max(years)
    return f", {low}" if low == high else f", {low}-{high}"


def _method_lines(paper: SheetPaper) -> list[str]:
    if not paper.usable:
        return []
    lines = []
    name = sanitise(paper.method_name, METHOD_NAME_CAP)
    summary = sanitise(paper.method_summary, METHOD_SUMMARY_CAP)
    if name:
        lines.append(f"method: {name}")
    if summary:
        lines.append(f"summary: {summary}")
    return lines


def _cited_line(paper: SheetPaper, theme_rank: int) -> str:
    return f'  - [arXiv:{paper.paper_id}] "{_title(paper)}" ({_year(paper)}) theme {theme_rank}'


def _histogram(ordered: Sequence[SheetPaper]) -> str:
    years = [p.year for p in ordered if p.year is not None]
    undated = len(ordered) - len(years)
    parts = []
    if years:
        for year in range(min(years), max(years) + 1):
            parts.append(f"{year}: {years.count(year)}")
    if undated:
        parts.append(f"undated: {undated}")
    return ", ".join(parts) if parts else "(none)"
