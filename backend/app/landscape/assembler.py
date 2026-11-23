"""Compose the landscape document (plan section 12.7): pure composition, no persistence.

The pipeline stage (`app.pipeline.landscape`) runs the pieces and persists the result; this
module only puts the pieces together and checks that they agree. Inputs:

- the clustering result and the label sheet it was rendered into (`draft_themes` joins them
  with the label outcome: one `ThemeDraft` per cluster, by rank);
- the selected papers (`RankedPaper`: rank-checkpoint fields, the stored paper fields and
  the usable flag of contract C3), in rank order;
- the serialised `GraphDTO` whose paper nodes already carry `role` and `theme_id`, and the
  `Timeline` built from THAT graph object;
- the open problems, the overview outcome, the label outcome, the coverage facts and the
  request usage of the landscape job.

`coverage_object` builds `LandscapeDTO.coverage` with exactly the keys `app.landscape.dto`
documents (`statement`, `numbers`, `clustering`, `overview_source`, `undated_papers`,
`labels`, `overview`, `llm`), normalised to plain JSON values (string keys, lists, no
tuples), so the document is the same Python value before and after a JSON round trip
through the database.

Theme rules fixed here: `concept_ids` / `concept_labels` are the label sheet's top concepts
for the cluster, in sheet order, with the labels AS RENDERED in the sheet (sanitised; the
same strings as `coverage.labels.themes[].vocabulary.concepts`); `coherence` is the
cluster's mean silhouette; `paper_ids` are the members in rank order. `provenance` is taken
from the coverage facts, so it always agrees with `coverage.numbers`.

`assemble` raises `ValueError` when the pieces disagree (a paper outside the themes, a
graph node whose role or theme is not the paper's, a timeline that does not cover the
papers, a coverage object with other keys): such a mismatch is a caller bug, and no
document is built from it.

Dependency rule: pure; the standard library, `app.landscape.*` and `app.graph.dto` only.
No session, settings, clock, network or LLM.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.graph.dto import GraphDTO
from app.landscape.cluster import ClusteringResult
from app.landscape.coverage import CoverageFacts, build_coverage
from app.landscape.dto import (
    FallbackBasis,
    LabelSource,
    LandscapeDTO,
    LandscapePaperDTO,
    OpenProblemDTO,
    ProvenanceDTO,
    ThemeDTO,
)
from app.landscape.factsheet import LabelSheet
from app.landscape.labeller import LabelOutcome
from app.landscape.narrator import OverviewOutcome
from app.landscape.timeline import PAPER_PREFIX, Timeline

COVERAGE_KEYS = (
    "statement",
    "numbers",
    "clustering",
    "overview_source",
    "undated_papers",
    "labels",
    "overview",
    "llm",
)


@dataclass(frozen=True)
class ThemeDraft:
    """One theme before it has a database id."""

    rank: int
    title: str
    description: str
    distinguishes_from: str | None
    paper_ids: tuple[str, ...]  # members, rank order
    concept_ids: tuple[int, ...]  # the sheet's top concepts
    concept_labels: tuple[str, ...]  # as rendered in the sheet, parallel
    coherence: float
    centroid: tuple[float, ...]
    label_source: LabelSource
    fallback_basis: FallbackBasis | None


@dataclass(frozen=True)
class RankedPaper:
    paper_id: str
    title: str
    abs_url: str | None
    published_at: datetime | None  # aware UTC
    rank: int
    final_score: float
    breakdown: Mapping[str, Any] = field(default_factory=dict)
    role: str = "core"
    usable: bool = False

    @property
    def year(self) -> int | None:
        return self.published_at.year if self.published_at is not None else None


@dataclass(frozen=True)
class LLMUsage:
    """The landscape job's requests (`coverage.llm`, the events aside)."""

    requests: int
    cost_inr: float  # known spend
    unknown_cost_requests: int
    unknown_cost_worst_inr: float


def draft_themes(
    clustering: ClusteringResult, sheet: LabelSheet, labels: LabelOutcome
) -> tuple[ThemeDraft, ...]:
    """One draft per cluster, by rank: members from the clustering, top concepts from the
    sheet, title and description from the label outcome."""
    facts = {c.rank: c for c in sheet.clusters}
    shown = {t.rank: t for t in labels.themes}
    ranks = [c.rank for c in clustering.clusters]
    if sorted(facts) != ranks or sorted(shown) != ranks:
        raise ValueError("the clustering, the label sheet and the labels disagree on themes")
    drafts = []
    for cluster in clustering.clusters:
        sheet_facts, label = facts[cluster.rank], shown[cluster.rank]
        if set(sheet_facts.paper_ids) != set(cluster.paper_ids):
            raise ValueError(f"cluster {cluster.rank}: the sheet lists other members")
        drafts.append(
            ThemeDraft(
                rank=cluster.rank,
                title=label.title,
                description=label.description,
                distinguishes_from=label.distinguishes_from,
                paper_ids=tuple(cluster.paper_ids),
                concept_ids=tuple(sheet_facts.concept_ids),
                concept_labels=tuple(sheet_facts.concept_labels),
                coherence=cluster.silhouette,
                centroid=tuple(cluster.centroid),
                label_source=label.label_source,
                fallback_basis=label.fallback_basis,
            )
        )
    return tuple(drafts)


def coverage_object(
    *,
    facts: CoverageFacts,
    clustering: ClusteringResult,
    labels: LabelOutcome,
    overview: OverviewOutcome,
    undated_papers: int,
    llm: LLMUsage,
) -> dict[str, Any]:
    """`LandscapeDTO.coverage`, as plain JSON values (keys: the module docstring)."""
    coverage: dict[str, Any] = {
        **build_coverage(
            facts,
            label_sources=[theme.label_source for theme in labels.themes],
            overview_source=overview.overview_source,
        ),
        "clustering": clustering.to_dto().model_dump(mode="json"),
        "overview_source": overview.overview_source,
        "undated_papers": undated_papers,
        "labels": labels.coverage,
        "overview": overview.coverage,
        "llm": {
            "requests": llm.requests,
            "cost_inr": llm.cost_inr,
            "unknown_cost_requests": llm.unknown_cost_requests,
            "unknown_cost_worst_inr": llm.unknown_cost_worst_inr,
            "events": [*labels.events, *overview.events],
        },
    }
    normalised: dict[str, Any] = json.loads(json.dumps(coverage, allow_nan=False))
    return normalised


def provenance_of(facts: CoverageFacts) -> ProvenanceDTO:
    return ProvenanceDTO(
        extraction_model=facts.extraction_model,
        extraction_prompt_version=facts.extraction_prompt_version,
        landscape_model=facts.landscape_model,
        label_prompt_version=facts.label_prompt_version,
        overview_prompt_version=facts.overview_prompt_version,
        embedding_model=facts.embedding_model,
        generated_at=facts.generated_at,
    )


def assemble(
    *,
    topic: str,
    slug: str,
    landscape_id: int,
    version: int,
    job_id: str | None,
    clustering: ClusteringResult,
    themes: Sequence[ThemeDraft],
    theme_ids: Mapping[int, int],
    papers: Sequence[RankedPaper],
    graph: GraphDTO,
    timeline: Timeline,
    open_problems: Sequence[OpenProblemDTO],
    overview: OverviewOutcome,
    coverage: Mapping[str, Any],
    facts: CoverageFacts,
) -> LandscapeDTO:
    """The landscape document. Raises `ValueError` when the pieces disagree."""
    ranks = [t.rank for t in themes]
    if ranks != list(range(1, len(themes) + 1)) or ranks != [c.rank for c in clustering.clusters]:
        raise ValueError("themes must be the clustering's, ranked 1..k")
    if sorted(theme_ids) != ranks:
        raise ValueError("every theme needs exactly one database id")
    ordered = sorted(papers, key=lambda p: (p.rank, p.paper_id))
    theme_of: dict[str, int] = {}
    for theme in themes:
        for paper_id in theme.paper_ids:
            if paper_id in theme_of:
                raise ValueError(f"paper {paper_id} is in two themes")
            theme_of[paper_id] = theme.rank
    if set(theme_of) != {p.paper_id for p in ordered} or len(ordered) != len(theme_of):
        raise ValueError("every selected paper must be in exactly one theme")
    _check_graph(graph, ordered, theme_of, theme_ids)
    _check_timeline(timeline, ordered)
    _check_problems(open_problems, ordered)
    _check_coverage(coverage, overview, timeline, ordered, facts)

    return LandscapeDTO(
        topic=topic,
        slug=slug,
        landscape_id=landscape_id,
        version=version,
        job_id=job_id,
        overview_md=overview.overview_md,
        overview_source=overview.overview_source,
        clustering=clustering.to_dto(),
        themes=[
            ThemeDTO(
                id=theme_ids[t.rank],
                rank=t.rank,
                title=t.title,
                description=t.description,
                distinguishes_from=t.distinguishes_from,
                paper_ids=list(t.paper_ids),
                concept_ids=list(t.concept_ids),
                concept_labels=list(t.concept_labels),
                coherence=t.coherence,
                label_source=t.label_source,
                fallback_basis=t.fallback_basis,
            )
            for t in themes
        ],
        papers=[
            LandscapePaperDTO(
                paper_id=p.paper_id,
                title=p.title,
                abs_url=p.abs_url,
                published_at=p.published_at,
                year=p.year,
                rank=p.rank,
                final_score=p.final_score,
                breakdown=dict(p.breakdown),
                role=p.role,
                theme_id=theme_ids[theme_of[p.paper_id]],
                theme_rank=theme_of[p.paper_id],
                usable=p.usable,
            )
            for p in ordered
        ],
        graph=graph,
        timeline=list(timeline.buckets),
        undated_papers=timeline.undated,
        open_problems=list(open_problems),
        coverage=dict(coverage),
        provenance=provenance_of(facts),
    )


def _check_graph(
    graph: GraphDTO,
    papers: Sequence[RankedPaper],
    theme_of: Mapping[str, int],
    theme_ids: Mapping[int, int],
) -> None:
    nodes = {n.id: n for n in graph.nodes if n.type == "paper"}
    for paper in papers:
        node = nodes.get(PAPER_PREFIX + paper.paper_id)
        if node is None:
            raise ValueError(f"paper {paper.paper_id} has no graph node")
        if node.role != paper.role or node.theme_id != theme_ids[theme_of[paper.paper_id]]:
            raise ValueError(f"graph node of paper {paper.paper_id} has another role or theme")
        if node.year != paper.year:
            raise ValueError(f"graph node of paper {paper.paper_id} has another year")
    if len(nodes) != len(papers):
        raise ValueError("the graph has paper nodes that are not landscape papers")
    for edge in graph.edges:
        if not edge.derived and edge.evidence_insight_id is None:
            raise ValueError(f"stored edge {edge.source} -> {edge.target} has no insight")


def _check_timeline(timeline: Timeline, papers: Sequence[RankedPaper]) -> None:
    dated = [p for p in papers if p.year is not None]
    if timeline.undated != len(papers) - len(dated):
        raise ValueError("the timeline's undated count is not the papers'")
    if sum(b.count for b in timeline.buckets) != len(dated):
        raise ValueError("the timeline's buckets do not hold every dated paper")


def _check_problems(problems: Sequence[OpenProblemDTO], papers: Sequence[RankedPaper]) -> None:
    usable = {p.paper_id for p in papers if p.usable}
    for problem in problems:
        for member in problem.members:
            if member.paper_id not in usable:
                raise ValueError(f"open problem {problem.rank} cites non-usable paper")


def _check_coverage(
    coverage: Mapping[str, Any],
    overview: OverviewOutcome,
    timeline: Timeline,
    papers: Sequence[RankedPaper],
    facts: CoverageFacts,
) -> None:
    if tuple(coverage) != COVERAGE_KEYS:
        raise ValueError(f"coverage keys must be {COVERAGE_KEYS}, got {tuple(coverage)}")
    if coverage["overview_source"] != overview.overview_source:
        raise ValueError("coverage.overview_source is not the overview's")
    if coverage["undated_papers"] != timeline.undated:
        raise ValueError("coverage.undated_papers is not the timeline's")
    if facts.papers_selected != len(papers):
        raise ValueError("coverage counts another number of selected papers")
    if facts.papers_usable != sum(1 for p in papers if p.usable):
        raise ValueError("coverage counts another number of usable papers")
