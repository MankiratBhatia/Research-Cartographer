"""The landscape assembler (A53): pure composition of the Phase 6 pieces into `LandscapeDTO`.

No database, no model: the pieces are built with the real pure modules (clustering, fact
sheet, fallback labels, template overview, graph serialiser, timeline, coverage).
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest

from app.graph.dto import GraphDTO
from app.graph.serialise import ConceptInput, EdgeInput, PaperInput, serialise_graph
from app.landscape.assembler import (
    COVERAGE_KEYS,
    LLMUsage,
    RankedPaper,
    ThemeDraft,
    assemble,
    coverage_object,
    draft_themes,
    provenance_of,
)
from app.landscape.cluster import ClusteringResult, cluster_papers
from app.landscape.coverage import CoverageFacts, ExtractionCounts
from app.landscape.dto import LandscapeDTO, OpenProblemDTO, ProblemMemberDTO, to_json
from app.landscape.factsheet import (
    LabelSheet,
    SheetConcept,
    SheetPaper,
    ThemeText,
    build_label_sheet,
    build_overview_sheet,
)
from app.landscape.labeller import STOPLIST, LabelOutcome, fallback_label
from app.landscape.narrator import OverviewOutcome, template_overview
from app.landscape.timeline import Timeline, TimelinePaper, build_timeline

PIDS = [f"2401.{n:05d}" for n in range(1, 10)]
GENERATED = datetime(2026, 11, 16, 9, 30, tzinfo=UTC)
YEARS: list[int | None] = [2021, 2022, 2022, 2023, 2023, 2024, 2024, None, 2024]
CONCEPTS = {
    11: ConceptInput(11, "dense retrieval", "dense retrieval", "technique", 5),
    12: ConceptInput(12, "diffusion sampling", "diffusion sampling", "technique", 4),
    13: ConceptInput(13, "graph pooling", "graph pooling", "technique", 3),
}


def vectors() -> list[tuple[str, np.ndarray]]:
    rows = []
    for n, pid in enumerate(PIDS):
        base = np.eye(8)[n % 3] * 5.0 + np.random.default_rng(n).standard_normal(8) * 0.2
        rows.append((pid, base / np.linalg.norm(base)))
    return rows


def published(n: int) -> datetime | None:
    year = YEARS[n]
    return datetime(year, 3, 1 + n, tzinfo=UTC) if year else None


@pytest.fixture(scope="module")
def pieces() -> dict[str, Any]:
    clustering = cluster_papers(vectors())
    usable = [n != 7 for n in range(len(PIDS))]  # paper 8 is not usable
    sheet_papers = {
        pid: SheetPaper(pid, f"Study {n + 1}", YEARS[n], n + 1, 1.0 - n / 20, usable[n])
        for n, pid in enumerate(PIDS)
    }
    concept_of = {n: 11 + n % 3 for n in range(len(PIDS)) if usable[n]}
    mentions = {
        PIDS[n]: [SheetConcept(c, CONCEPTS[c].label, CONCEPTS[c].label_norm, "technique")]
        for n, c in concept_of.items()
    }
    sheet = build_label_sheet(clustering, sheet_papers, mentions)
    themes = tuple(fallback_label(c) for c in sheet.clusters)
    labels = LabelOutcome(
        themes=themes,
        coverage={
            "stoplist": list(STOPLIST),
            "retried": False,
            "themes": [
                {
                    "rank": t.rank,
                    "vocabulary": sheet.clusters[t.rank - 1].vocabulary(),
                    "raw": None,
                    "retry": None,
                    "label_source": t.label_source,
                    "fallback_basis": t.fallback_basis,
                    "distinguishes_from": None,
                    "distinguishes_from_rank": None,
                }
                for t in themes
            ],
        },
        events=({"section": "label", "kind": "transport"},),
        logical_calls=1,
        cost_usd=0.0,
    )
    overview_sheet = build_overview_sheet(
        "toy topic",
        sheet,
        sheet_papers,
        mentions,
        [ThemeText(t.rank, t.title, t.description) for t in themes],
    )
    template = template_overview(overview_sheet)
    overview = OverviewOutcome(
        overview_md=template,
        overview_source="template",
        coverage={
            "allowed_ids": list(overview_sheet.allowed_ids),
            "sheet": overview_sheet.text,
            "replies": [],
            "template": True,
        },
        events=({"section": "overview", "kind": "transport"},),
        logical_calls=1,
        cost_usd=0.0,
    )
    drafts = draft_themes(clustering, sheet, labels)
    theme_ids = {d.rank: 100 + d.rank for d in drafts}
    theme_of = {pid: c.rank for c in clustering.clusters for pid in c.paper_ids}
    roles = ["core", "core", "recent", "core", "survey", "core", "recent", "peripheral", "core"]
    papers = [
        RankedPaper(
            paper_id=pid,
            title=f"Study {n + 1}",
            abs_url=f"https://arxiv.org/abs/{pid}",
            published_at=published(n),
            rank=n + 1,
            final_score=1.0 - n / 20,
            breakdown={"semantic": 0.5, "lexical": 0.25},
            role=roles[n],
            usable=usable[n],
        )
        for n, pid in enumerate(PIDS)
    ]
    graph = serialise_graph(
        [
            PaperInput(
                pid, f"Study {n + 1}", published(n), None, roles[n], theme_ids[theme_of[pid]]
            )
            for n, pid in enumerate(PIDS)
        ],
        CONCEPTS,
        [
            EdgeInput("paper", PIDS[n], "concept", str(c), "USES", 1.0, 1000 + n)
            for n, c in concept_of.items()
        ],
        max_concept_nodes=120,
    )
    timeline = build_timeline(
        [TimelinePaper(pid, n + 1, YEARS[n]) for n, pid in enumerate(PIDS)], graph
    )
    facts = CoverageFacts(
        queries=2,
        papers_found=12,
        papers_ranked=12,
        papers_selected=9,
        papers_usable=8,
        extraction=ExtractionCounts(ok=8, unusable=1, failed=0, missing=0),
        year_min=2021,
        year_max=2024,
        generated_at=GENERATED,
        extraction_model="m",
        extraction_prompt_version="extract_v3",
        embedding_model="fake-model",
        landscape_model="claude-haiku-5-5",
        label_prompt_version="label_v1",
        overview_prompt_version="overview_v1",
    )
    llm = LLMUsage(requests=8, cost_inr=0.0, unknown_cost_requests=8, unknown_cost_worst_inr=1.5)
    member = ProblemMemberDTO(
        paper_id=PIDS[0], insight_id=1000, text="It is slow", quote="slow", evidence_span_id=7
    )
    problems = [OpenProblemDTO(rank=1, text="It is slow", representative=member, frequency=1,
                               members=[member])]  # fmt: skip
    coverage = coverage_object(
        facts=facts,
        clustering=clustering,
        labels=labels,
        overview=overview,
        undated_papers=timeline.undated,
        llm=llm,
    )
    return {
        "clustering": clustering,
        "sheet": sheet,
        "labels": labels,
        "overview": overview,
        "drafts": drafts,
        "theme_ids": theme_ids,
        "papers": papers,
        "graph": graph,
        "timeline": timeline,
        "facts": facts,
        "llm": llm,
        "problems": problems,
        "coverage": coverage,
    }


def compose(p: dict[str, Any], **changes: Any) -> LandscapeDTO:
    values: dict[str, Any] = {
        "topic": "toy topic",
        "slug": "toy-topic",
        "landscape_id": 7,
        "version": 3,
        "job_id": "job-1",
        "clustering": p["clustering"],
        "themes": p["drafts"],
        "theme_ids": p["theme_ids"],
        "papers": p["papers"],
        "graph": p["graph"],
        "timeline": p["timeline"],
        "open_problems": p["problems"],
        "overview": p["overview"],
        "coverage": p["coverage"],
        "facts": p["facts"],
        **changes,
    }
    return assemble(**values)


# ----------------------------------------------------------------------------- tests
def test_composes_a_consistent_document(pieces: dict[str, Any]) -> None:
    dto = compose(pieces)
    clustering: ClusteringResult = pieces["clustering"]
    sheet: LabelSheet = pieces["sheet"]
    assert (dto.landscape_id, dto.version, dto.job_id) == (7, 3, "job-1")
    assert dto.clustering == clustering.to_dto()
    assert [t.rank for t in dto.themes] == list(range(1, clustering.k + 1))
    for theme, cluster, facts in zip(dto.themes, clustering.clusters, sheet.clusters, strict=True):
        assert theme.id == 100 + theme.rank
        assert theme.paper_ids == list(cluster.paper_ids)
        assert theme.coherence == cluster.silhouette
        assert theme.concept_ids == list(facts.concept_ids)
        assert theme.concept_labels == list(facts.concept_labels)
        assert theme.label_source == "fallback" and theme.fallback_basis == "concepts"
    assert [p.paper_id for p in dto.papers] == PIDS
    for paper in dto.papers:
        theme = dto.themes[paper.theme_rank - 1]
        assert paper.paper_id in theme.paper_ids and paper.theme_id == theme.id
        assert paper.year == (paper.published_at.year if paper.published_at else None)
    assert dto.undated_papers == 1 and [b.year for b in dto.timeline] == [2021, 2022, 2023, 2024]
    assert dto.overview_md == pieces["overview"].overview_md
    assert dto.overview_source == "template"
    assert dto.provenance == provenance_of(pieces["facts"])
    assert dto.provenance.generated_at == GENERATED
    assert dto.graph is pieces["graph"]


def test_coverage_has_exactly_the_documented_keys_as_plain_json(pieces: dict[str, Any]) -> None:
    coverage = pieces["coverage"]
    assert tuple(coverage) == COVERAGE_KEYS
    assert json.loads(json.dumps(coverage)) == coverage
    assert coverage["clustering"] == pieces["clustering"].to_dto().model_dump(mode="json")
    assert all(isinstance(k, str) for k in coverage["clustering"]["candidate_silhouettes"])
    assert coverage["numbers"]["papers_usable"] == 8
    assert coverage["statement"].startswith("Searched arXiv with 2 queries")
    assert coverage["overview_source"] == "template" and coverage["undated_papers"] == 1
    assert coverage["labels"] == pieces["labels"].coverage
    assert coverage["overview"] == pieces["overview"].coverage
    assert coverage["llm"] == {
        "requests": 8,
        "cost_inr": 0.0,
        "unknown_cost_requests": 8,
        "unknown_cost_worst_inr": 1.5,
        "events": [
            {"section": "label", "kind": "transport"},
            {"section": "overview", "kind": "transport"},
        ],
    }


def test_the_document_survives_a_json_round_trip_unchanged(pieces: dict[str, Any]) -> None:
    dto = compose(pieces)
    text = to_json(dto)
    again = LandscapeDTO.model_validate_json(text)
    assert again == dto and to_json(again) == text


def test_composition_is_deterministic(pieces: dict[str, Any]) -> None:
    assert to_json(compose(pieces)) == to_json(compose(pieces))


def test_draft_themes_refuse_a_label_outcome_for_other_themes(pieces: dict[str, Any]) -> None:
    labels: LabelOutcome = pieces["labels"]
    fewer = replace(labels, themes=labels.themes[:-1])
    with pytest.raises(ValueError, match="disagree"):
        draft_themes(pieces["clustering"], pieces["sheet"], fewer)


def test_a_paper_outside_the_themes_is_refused(pieces: dict[str, Any]) -> None:
    extra = RankedPaper("2401.00099", "Stray", None, None, 99, 0.1, {}, "core", False)
    with pytest.raises(ValueError, match="exactly one theme"):
        compose(pieces, papers=[*pieces["papers"], extra])


def test_a_graph_node_with_another_theme_or_role_is_refused(pieces: dict[str, Any]) -> None:
    graph: GraphDTO = pieces["graph"]
    first = next(n for n in graph.nodes if n.type == "paper")
    for change in ({"theme_id": 999}, {"role": "seminal"}):
        nodes = [n.model_copy(update=change) if n.id == first.id else n for n in graph.nodes]
        with pytest.raises(ValueError, match="role or theme"):
            compose(pieces, graph=graph.model_copy(update={"nodes": nodes}))


def test_theme_ids_must_cover_every_theme(pieces: dict[str, Any]) -> None:
    ids = dict(pieces["theme_ids"])
    ids.pop(1)
    with pytest.raises(ValueError, match="database id"):
        compose(pieces, theme_ids=ids)


def test_a_timeline_that_misses_papers_is_refused(pieces: dict[str, Any]) -> None:
    timeline: Timeline = pieces["timeline"]
    with pytest.raises(ValueError, match="undated"):
        compose(pieces, timeline=replace(timeline, undated=0))
    with pytest.raises(ValueError, match="buckets"):
        compose(pieces, timeline=replace(timeline, buckets=timeline.buckets[1:]))


def test_an_open_problem_citing_a_non_usable_paper_is_refused(pieces: dict[str, Any]) -> None:
    member = ProblemMemberDTO(
        paper_id=PIDS[7], insight_id=1, text="x", quote="x", evidence_span_id=1
    )
    problem = OpenProblemDTO(rank=1, text="x", representative=member, frequency=1,
                             members=[member])  # fmt: skip
    with pytest.raises(ValueError, match="non-usable"):
        compose(pieces, open_problems=[problem])


def test_coverage_must_match_the_document(pieces: dict[str, Any]) -> None:
    coverage = dict(pieces["coverage"])
    with pytest.raises(ValueError, match="coverage keys"):
        compose(pieces, coverage={**coverage, "extra": 1})
    with pytest.raises(ValueError, match="undated"):
        compose(pieces, coverage={**coverage, "undated_papers": 5})
    with pytest.raises(ValueError, match="overview_source"):
        compose(pieces, coverage={**coverage, "overview_source": "llm"})
    with pytest.raises(ValueError, match="usable"):
        compose(pieces, facts=replace(pieces["facts"], papers_usable=9))


def test_themes_must_be_the_clusterings_ranked_from_one(pieces: dict[str, Any]) -> None:
    drafts: tuple[ThemeDraft, ...] = pieces["drafts"]
    with pytest.raises(ValueError, match="ranked 1..k"):
        compose(pieces, themes=drafts[::-1])
