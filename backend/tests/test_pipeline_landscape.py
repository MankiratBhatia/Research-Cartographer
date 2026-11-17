"""`build_landscape` / `load_landscape` end to end on a real (temporary) database.

The world is built with the real stages' storage (insights, an extract job, `build_topic_graph`)
and a fake embedder; requests go to scripted providers through a real `LLMClient` and the real
`DatabaseLedger`. Nothing touches the network or a real model.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import structlog
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.landscape.assembler import COVERAGE_KEYS
from app.landscape.dto import LandscapeDTO, to_json
from app.llm.client import LLMClient
from app.llm.ledger import RequestLedger
from app.llm.types import (
    FatalProviderError,
    LLMRequest,
    ProviderError,
    ProviderReply,
    TokenUsage,
)
from app.ml.embedder import Embedder
from app.pipeline.extract import ClientFactory
from app.pipeline.graph import build_topic_graph
from app.pipeline.graph_view import load_topic_graph
from app.pipeline.landscape import (
    CHECKPOINT,
    InsufficientCoverage,
    LandscapeError,
    LandscapeNotReady,
    LandscapeReport,
    build_landscape,
    load_landscape,
)
from app.pipeline.rank import stored_pool
from app.storage.models import (
    Concept,
    ConceptKind,
    EvidenceSource,
    GraphEdge,
    Job,
    JobStatus,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    LLMCall,
    NodeType,
    Relation,
    Theme,
    utcnow,
)
from app.storage.repositories import (
    ABANDONED,
    GraphEdgeRepository,
    InsightContent,
    InsightKey,
    InsightRepository,
    JobAbandoned,
    JobRepository,
    LeaseExpired,
    PaperRepository,
    SpanRecord,
    TopicRepository,
    insight_source_hash,
)
from tests.factories import make_dto

DIM = 16
POOL = [f"2401.{n:05d}" for n in range(1, 13)]  # 12 found and ranked
SELECTED = POOL[:10]  # 10 selected; the 10th is unusable
GROUPS = ["alpha", "beta", "gamma"]
MODEL = "claude-haiku-5-5"


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


# ----------------------------------------------------------------------------- world
class KeywordBackend:
    """Papers cluster by their group word; limitations by their topic; the rest is spread."""

    dim = DIM

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        rows = []
        for text in texts:
            seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
            noise = np.random.default_rng(seed).standard_normal(DIM)
            lowered = text.lower()
            for axis, word in enumerate([*GROUPS, "slow", "memory"]):
                if word in lowered:
                    rows.append(np.eye(DIM)[axis] * 5.0 + noise * 0.3)
                    break
            else:
                rows.append(noise)
        return np.asarray(rows, dtype=np.float32)

    def count_truncated(self, texts: list[str]) -> int:
        return 0


def embedder() -> Embedder:
    return Embedder("fake-model", backend=KeywordBackend())


def settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "usd_to_inr": 80.0,
        "llm_concurrency": 1,
        "data_dir": tmp_path / "data",
        **overrides,
    }
    return Settings(_env_file=None, **values)


def group(n: int) -> str:
    return GROUPS[(n - 1) % 3]


LIMITATION = {"alpha": "Retrieval is slow on long inputs", "beta": "Training needs memory"}


def insight(n: int) -> InsightContent:
    g = group(n)
    techniques = {
        "alpha": ["dense retrieval", "bm25"],
        "beta": ["diffusion sampling", "noise schedule"],
        "gamma": ["graph pooling", "message passing"],
    }[g]
    limitation = LIMITATION.get(g, f"The evaluation covers one benchmark only, case {n}")
    return InsightContent(
        confidence=0.9,
        verified=True,
        problem=f"Problem {n}",
        method_name=f"Method{n}",
        method_summary=f"Summary of method {n}",
        techniques=techniques,
        tasks=["question answering"],
        limitations=[limitation],
        spans=[SpanRecord("limitations[0]", limitation, EvidenceSource.ABSTRACT, 0, 10, 1.0)],
    )


def seed(session: Session, *, usable: int = 9) -> Job:
    """12 pooled papers, 10 selected (ranks 1..10); the first `usable` have ok insights,
    the others unusable; an ingest job and an extract job. No graph yet."""
    years = {1: 2021, 2: 2022, 3: 2022, 4: 2023, 5: 2023, 6: 2023, 7: 2024, 8: 2024}
    dtos = []
    for n in range(1, 13):
        g = group(n)
        overrides: dict[str, Any] = {}
        if n in years:
            overrides["published_at"] = make_dto(n).published_at.replace(year=years[n])
        elif n in (9, 10):
            overrides["published_at"] = None
        dtos.append(
            make_dto(
                n,
                title=f"{g.capitalize()} study {n} of systems",
                abstract=f"An {g} abstract number {n}.",
                **overrides,
            )
        )
    papers = PaperRepository(session)
    papers.upsert_many(dtos)
    topics, jobs = TopicRepository(session), JobRepository(session)
    topic, _ = topics.get_or_create("rag", "RAG", ["q1", "q2"])
    ingest = jobs.create(topic.id)
    jobs.start(ingest)
    search = {"paper_ids": POOL, "queries_used": ["q1", "q2"], "unique_count": 12}
    jobs.update_progress(ingest, checkpoint={"search": search})
    jobs.complete(ingest)
    session.commit()

    repo = InsightRepository(session)
    ids = []
    for n, pid in enumerate(SELECTED, start=1):
        paper = papers.get_by_ids([pid])[0]
        key = InsightKey(pid, "extract_v3", "m")
        source = insight_source_hash(paper.title, paper.abstract)
        if n <= usable:
            row = repo.save_ok(key, source, insight(n), input_tokens=1, output_tokens=1)
        else:
            row = repo.save_unusable(
                key,
                source,
                InsightContent(confidence=0.1, verified=False),
                input_tokens=1,
                output_tokens=1,
            )
        session.flush()
        ids.append(row.id)
    extract = jobs.create(topic.id)
    jobs.start(extract)
    jobs.update_progress(
        extract,
        checkpoint={
            "search": {**search, "source_job_id": str(ingest.id)},
            "rank": {
                "selected": [
                    {
                        "paper_id": pid,
                        "score": 1.0 - n / 20,
                        "rank": n,
                        "role": "recent" if n % 4 == 0 else "core",
                        "breakdown": {"semantic": 0.5 + n / 100, "lexical": 0.25},
                    }
                    for n, pid in enumerate(SELECTED, start=1)
                ]
            },
            "extract": {"insight_ids": ids, "prompt_version": "extract_v3", "model": "m"},
        },
    )
    jobs.complete(extract)
    session.commit()
    return extract


def graph(session: Session, tmp_path: Path) -> None:
    build_topic_graph("rag", session, settings=settings(tmp_path), embedder=embedder())


def world(session: Session, tmp_path: Path, **kw: Any) -> None:
    seed(session, **kw)
    graph(session, tmp_path)


# ------------------------------------------------------------------------- providers
async def _no_sleep(seconds: float) -> None:
    return None


def factory(provider: Any) -> ClientFactory:
    def make(ledger: RequestLedger) -> LLMClient:
        return LLMClient(provider, ledger, concurrency=1, sleep=_no_sleep)

    return make


class Provider:
    """Records requests; `answer(request)` gives the reply or raises."""

    name = "scripted"

    def __init__(
        self, answer: Callable[[LLMRequest], ProviderReply], *, priced: bool = False
    ) -> None:
        self.answer = answer
        self.priced = priced
        self.requests: list[LLMRequest] = []

    def ledger_model(self, model: str) -> str:
        return model if self.priced else f"fixture/{model}"

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.requests.append(request)
        return self.answer(request)


USAGE = TokenUsage(input_tokens=100, output_tokens=50)


def refuse(request: LLMRequest) -> ProviderReply:
    return ProviderReply("", "refusal", USAGE)


def good(request: LLMRequest) -> ProviderReply:
    """Valid replies built from the fact sheet itself."""
    if request.purpose.startswith("label"):
        themes = []
        for block in re.split(r"\nCLUSTER ", request.user)[1:]:
            number = int(block.split(" ", 1)[0])
            concepts = re.search(r"top concepts: (.*)", block)
            listed = concepts.group(1) if concepts else "(none listed)"
            if listed != "(none listed)":
                title = re.sub(r"\(\d+\)$", "", listed.split(", ")[0])
            else:
                title = re.search(r'- "([^"]+)"', block).group(1).split()[0]  # type: ignore[union-attr]
            themes.append(
                {
                    "cluster": number,
                    "title": title,
                    "description": f"{title}.",
                    "distinguishes_from": None,
                    "distinguishes_from_cluster": None,
                }
            )
        return ProviderReply(json.dumps({"themes": themes}), "end_turn", USAGE)
    cited = re.search(r"\[arXiv:([^\]]+)\]", request.user).group(1)  # type: ignore[union-attr]
    text = f"This field studies several lines of work [arXiv:{cited}]."
    return ProviderReply(json.dumps({"overview_md": text}), "end_turn", USAGE)


def fatal_on(section: str) -> Callable[[LLMRequest], ProviderReply]:
    def answer(request: LLMRequest) -> ProviderReply:
        if request.purpose.startswith(section):
            raise ProviderError("client_error", "injected", retryable=False, http_status=400)
        return refuse(request)

    return answer


def overloaded(request: LLMRequest) -> ProviderReply:
    raise ProviderError("overloaded", "529", retryable=True, http_status=529)


def never(request: LLMRequest) -> ProviderReply:
    raise AssertionError("no request may be sent")


async def build(
    session: Session,
    tmp_path: Path,
    answer: Callable[[LLMRequest], ProviderReply] = refuse,
    *,
    priced: bool = False,
    config: Settings | None = None,
    force: bool = False,
) -> tuple[LandscapeReport, Provider]:
    provider = Provider(answer, priced=priced)
    report = await build_landscape(
        "rag",
        session,
        settings=config or settings(tmp_path),
        make_client=factory(provider),
        embedder=embedder(),
        force=force,
    )
    return report, provider


# --------------------------------------------------------------------------- helpers
def count(session: Session, model: type, *where: Any) -> int:
    session.expire_all()
    return int(session.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def state(session: Session) -> dict[str, Any]:
    session.expire_all()
    return {
        "landscapes": [
            (r.id, r.version, r.is_current)
            for r in session.scalars(select(Landscape).order_by(Landscape.id))
        ],
        "themes": count(session, Theme),
        "papers": count(session, LandscapePaper),
        "scoped": count(session, GraphEdge, GraphEdge.landscape_id.is_not(None)),
        "llm_calls": count(session, LLMCall),
    }


def provenance_edges(session: Session) -> int:
    return count(
        session,
        GraphEdge,
        GraphEdge.landscape_id.is_(None),
        GraphEdge.src_type == NodeType.PAPER,
        GraphEdge.src_id.in_(SELECTED),
        GraphEdge.insight_id.is_not(None),
    )


def jobs_of(session: Session) -> list[Job]:
    session.expire_all()
    return list(session.scalars(select(Job)))


def out_file(tmp_path: Path) -> Path:
    return tmp_path / "data" / "out" / "rag.json"


VOLATILE = "<volatile>"


def stable(dto: LandscapeDTO) -> dict[str, Any]:
    """The document with contract C5's volatile fields masked."""
    data: dict[str, Any] = json.loads(to_json(dto))
    for key in ("landscape_id", "version", "job_id"):
        data[key] = VOLATILE
    data["provenance"]["generated_at"] = VOLATILE
    for theme in data["themes"]:
        theme["id"] = VOLATILE
    for paper in data["papers"]:
        paper["theme_id"] = VOLATILE
    for node in data["graph"]["nodes"]:
        if node.get("theme_id") is not None:
            node["theme_id"] = VOLATILE
    coverage = data["coverage"]
    day = coverage["numbers"]["generated_on"]
    coverage["numbers"]["generated_on"] = VOLATILE
    coverage["statement"] = coverage["statement"].replace(day, VOLATILE)
    for key in ("cost_inr", "unknown_cost_worst_inr"):
        coverage["llm"][key] = VOLATILE
    return data


# ------------------------------------------------------------------------ happy path
async def test_builds_persists_and_reloads_exactly(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    edges_before = provenance_edges(db_session)
    report, provider = await build(db_session, tmp_path, good)

    assert not report.reused and report.version == 1
    dto = report.dto
    row = db_session.get(Landscape, report.landscape_id)
    assert row is not None and row.is_current and row.status is LandscapeStatus.COMPLETE
    assert row.job_id == report.job_id and dto.job_id == str(report.job_id)
    assert row.model == MODEL and row.prompt_version == "label_v1+overview_v1"
    assert dto.topic == "RAG" and dto.slug == "rag"

    # reload, file and returned document agree byte for byte
    loaded = load_landscape("rag", db_session)
    assert loaded == dto
    assert out_file(tmp_path).read_text(encoding="utf-8") == to_json(loaded)
    assert LandscapeDTO.model_validate_json(out_file(tmp_path).read_text()) == loaded

    # rows
    assert count(db_session, Theme, Theme.landscape_id == row.id) == len(dto.themes)
    assert count(db_session, LandscapePaper, LandscapePaper.landscape_id == row.id) == 10
    scoped = GraphEdgeRepository(db_session).for_landscape(row.id)
    assert scoped and all(e.insight_id is not None for e in scoped)
    assert len(scoped) == edges_before == provenance_edges(db_session)
    assert all(e.relation.value != "RELATED_TO" for e in scoped)

    # the model's labels and overview were used
    assert {t.label_source for t in dto.themes} == {"llm"}
    assert dto.overview_source == "llm"
    assert [r.purpose for r in provider.requests] == ["label", "overview"]
    for request in provider.requests:
        assert request.paper_id is None and request.fixture_key == "rag"
        assert request.model == MODEL and request.effort == "low"
        assert request.max_tokens == 4096
    calls = db_session.scalars(select(LLMCall).order_by(LLMCall.id)).all()
    assert [c.purpose for c in calls] == ["label", "overview"]
    assert {c.job_id for c in calls} == {report.job_id}
    assert {c.paper_id for c in calls} == {None}
    assert [c.prompt_version for c in calls] == ["label_v1", "overview_v1"]

    # the job
    job = db_session.get(Job, report.job_id)
    assert job is not None and job.status is JobStatus.COMPLETE
    assert job.checkpoint[CHECKPOINT]["landscape_id"] == row.id
    assert job.checkpoint[CHECKPOINT]["scoped_edges"] == len(scoped)


async def test_the_document_is_consistent(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    report, _ = await build(db_session, tmp_path)
    dto = report.dto

    assert tuple(dto.coverage) == COVERAGE_KEYS
    numbers = dto.coverage["numbers"]
    assert numbers["queries"] == 2 and numbers["papers_found"] == 12
    assert numbers["papers_ranked"] == 12 and numbers["papers_selected"] == 10
    assert numbers["papers_usable"] == 9
    assert numbers["extraction"] == {"ok": 9, "unusable": 1, "failed": 0, "missing": 0}
    assert (numbers["year_min"], numbers["year_max"]) == (2021, 2024)
    assert numbers["embedding_model"] == "fake-model"
    assert numbers["extraction_model"] == "m" and numbers["landscape_model"] == MODEL
    assert numbers["generated_on"] == dto.provenance.generated_at.date().isoformat()
    assert dto.coverage["clustering"] == dto.clustering.model_dump(mode="json")
    assert dto.coverage["undated_papers"] == dto.undated_papers == 2

    # every selected paper, by rank, in exactly one theme; the theme ids are the rows'
    assert [p.paper_id for p in dto.papers] == SELECTED
    assert [p.rank for p in dto.papers] == list(range(1, 11))
    themed = sorted(pid for t in dto.themes for pid in t.paper_ids)
    assert themed == sorted(SELECTED)
    by_rank = {t.rank: t for t in dto.themes}
    for paper in dto.papers:
        assert paper.paper_id in by_rank[paper.theme_rank].paper_ids
        assert paper.theme_id == by_rank[paper.theme_rank].id
    assert [p.usable for p in dto.papers] == [True] * 9 + [False]
    assert dto.papers[3].role == "recent" and dto.papers[0].breakdown["lexical"] == 0.25

    # the three groups are found
    groups = sorted(sorted(t.paper_ids) for t in dto.themes)
    assert len(groups) == 3

    # graph paper nodes carry role and theme; timeline counts every paper
    nodes = {n.id: n for n in dto.graph.nodes}
    for paper in dto.papers:
        node = nodes[f"paper:{paper.paper_id}"]
        assert node.role == paper.role and node.theme_id == paper.theme_id
        assert node.year == paper.year
    assert sum(b.count for b in dto.timeline) + dto.undated_papers == 10
    assert [b.year for b in dto.timeline] == [2021, 2022, 2023, 2024]
    shown = {int(n.id.split(":")[1]) for n in dto.graph.nodes if n.type == "concept"}
    for bucket in dto.timeline:
        assert {c.id for c in bucket.new_concepts} <= shown

    # themes: concepts are the sheet's, labels as rendered; coherence is the silhouette
    for theme, entry in zip(dto.themes, dto.coverage["labels"]["themes"], strict=True):
        assert theme.concept_labels == entry["vocabulary"]["concepts"]
        assert len(theme.concept_ids) == len(theme.concept_labels) <= 10
        assert theme.coherence is not None
    assert all(t.label_source == "fallback" for t in dto.themes)  # every request refused
    assert dto.overview_source == "template"


def foreign_insight(session: Session, pid: str) -> int:
    """An `ok` insight of `pid` under another prompt version: what another topic's
    extraction (or another model) leaves behind. Not in this topic's checkpoint."""
    paper = PaperRepository(session).get_by_ids([pid])[0]
    row = InsightRepository(session).save_ok(
        InsightKey(pid, "extract_v2", "other-model"),
        insight_source_hash(paper.title, paper.abstract),
        InsightContent(confidence=0.9, verified=True, method_name="Foreign"),
        input_tokens=1,
        output_tokens=1,
    )
    session.flush()
    return row.id


def foreign_edges(
    session: Session, pid: str, insight_id: int, label: str, shared: str | None = None
) -> tuple[int, int | None]:
    """A concept only `pid` introduces, plus (optionally) an edge to the shared concept
    `shared`, both carrying `insight_id`. Returns (foreign concept id, shared concept id)."""
    concept = Concept(canonical_label=label, label_norm=label, kind=ConceptKind.METHOD)
    session.add(concept)
    session.flush()
    session.add(
        GraphEdge(
            src_type=NodeType.PAPER,
            src_id=pid,
            dst_type=NodeType.CONCEPT,
            dst_id=str(concept.id),
            relation=Relation.INTRODUCES,  # survives display pruning with one mention
            insight_id=insight_id,
        )
    )
    shared_id = None
    if shared is not None:
        row = session.scalar(select(Concept).where(Concept.label_norm == shared))
        assert row is not None
        shared_id = row.id
        session.add(
            GraphEdge(
                src_type=NodeType.PAPER,
                src_id=pid,
                dst_type=NodeType.CONCEPT,
                dst_id=str(row.id),
                relation=Relation.USES,
                insight_id=insight_id,
            )
        )
    session.commit()
    return concept.id, shared_id


def concept_ids_shown(dto: LandscapeDTO) -> tuple[set[int], set[int]]:
    nodes = {int(n.id.split(":")[1]) for n in dto.graph.nodes if n.type == "concept"}
    timeline = {c.id for b in dto.timeline for c in b.new_concepts}
    return nodes, timeline


def checkpoint_insight_edges(session: Session, extract: Job, usable: set[str]) -> int:
    ids = [int(i) for i in extract.checkpoint["extract"]["insight_ids"]]
    return count(
        session,
        GraphEdge,
        GraphEdge.landscape_id.is_(None),
        GraphEdge.src_id.in_(usable),
        GraphEdge.insight_id.in_(ids),
    )


async def test_non_usable_papers_are_shown_but_contribute_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    extract = seed(db_session)
    graph(db_session, tmp_path)
    unusable = SELECTED[-1]
    # Another topic extracted and graphed the same paper: its global edges carry an insight.
    paper = PaperRepository(db_session).get_by_ids([unusable])[0]
    paper.published_at = make_dto(1).published_at.replace(year=2025)  # dated: a bucket of its own
    other = foreign_insight(db_session, unusable)
    foreign, shared = foreign_edges(db_session, unusable, other, "foreign method", "bm25")
    usable = set(SELECTED[:-1])
    expected_edges = checkpoint_insight_edges(db_session, extract, usable)

    report, _ = await build(db_session, tmp_path)
    dto = report.dto
    assert unusable in {p.paper_id for p in dto.papers}
    assert any(unusable in t.paper_ids for t in dto.themes)
    assert [p.usable for p in dto.papers if p.paper_id == unusable] == [False]
    assert all(m.paper_id != unusable for p in dto.open_problems for m in p.members)
    scoped = GraphEdgeRepository(db_session).for_landscape(report.landscape_id)
    assert all(e.src_id != unusable for e in scoped)
    assert len(scoped) == expected_edges
    assert all(e.source != f"paper:{unusable}" for e in dto.graph.edges if not e.derived)
    nodes, timeline = concept_ids_shown(dto)
    assert foreign not in nodes and foreign not in timeline
    assert shared in nodes  # usable papers mention it too, so it stays
    assert [b.year for b in dto.timeline][-1] == 2025
    assert dto.timeline[-1].count == 1 and dto.timeline[-1].new_concepts == []
    for theme in dto.themes:
        assert foreign not in theme.concept_ids
    lp = db_session.scalars(select(LandscapePaper).where(LandscapePaper.paper_id == unusable)).one()
    assert lp.landscape_id == report.landscape_id
    assert load_landscape("rag", db_session) == dto


async def test_a_usable_papers_edges_from_another_insight_are_not_copied(
    db_session: Session, tmp_path: Path
) -> None:
    extract = seed(db_session)
    graph(db_session, tmp_path)
    first = SELECTED[0]
    other = foreign_insight(db_session, first)
    foreign, _ = foreign_edges(db_session, first, other, "stray method")
    expected_edges = checkpoint_insight_edges(db_session, extract, set(SELECTED[:-1]))

    report, _ = await build(db_session, tmp_path)
    scoped = GraphEdgeRepository(db_session).for_landscape(report.landscape_id)
    assert all(e.insight_id != other for e in scoped)
    assert all(e.dst_id != str(foreign) for e in scoped)
    assert len(scoped) == expected_edges
    own = {int(i) for i in extract.checkpoint["extract"]["insight_ids"]}
    assert {e.insight_id for e in scoped} <= own
    assert any(e.src_id == first for e in scoped)  # its own insight's edges are kept
    nodes, timeline = concept_ids_shown(report.dto)
    assert foreign not in nodes and foreign not in timeline
    assert report.dto.coverage["numbers"]["papers_usable"] == 9
    job = db_session.get(Job, report.job_id)
    assert job is not None and job.checkpoint[CHECKPOINT]["scoped_edges"] == expected_edges


async def test_open_problems_are_grouped_and_cited(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    report, _ = await build(db_session, tmp_path)
    problems = report.dto.open_problems
    assert len(problems) == 5
    top = problems[0]
    assert top.text == LIMITATION["alpha"] and top.frequency == 3  # papers 1, 4, 7
    assert top.members[0].paper_id == SELECTED[0]
    assert problems[1].text == LIMITATION["beta"] and problems[1].frequency == 3


# ------------------------------------------------------------------------- versions
async def test_a_forced_rebuild_retires_the_previous_version(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path)
    second, _ = await build(db_session, tmp_path, force=True)
    assert not second.reused and second.version == 2
    rows = state(db_session)["landscapes"]
    assert rows == [(first.landscape_id, 1, False), (second.landscape_id, 2, True)]
    assert load_landscape("rag", db_session) == second.dto
    assert load_landscape("rag", db_session, landscape_id=first.landscape_id) == first.dto
    for landscape_id in (first.landscape_id, second.landscape_id):
        assert len(GraphEdgeRepository(db_session).for_landscape(landscape_id)) == (
            provenance_edges(db_session)
        )


async def test_two_builds_differ_only_in_volatile_fields(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path, good)
    second, _ = await build(db_session, tmp_path, good, force=True)
    assert first.dto != second.dto
    assert stable(first.dto) == stable(second.dto)


async def test_a_rerun_with_unchanged_inputs_sends_and_adds_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path, good)
    before, jobs_before = state(db_session), len(jobs_of(db_session))
    out_file(tmp_path).unlink()

    again, provider = await build(db_session, tmp_path, never)
    assert again.reused and provider.requests == []
    assert again.landscape_id == first.landscape_id and again.job_id == first.job_id
    assert again.dto == first.dto and again.requests == 0
    assert state(db_session) == before and len(jobs_of(db_session)) == jobs_before
    assert out_file(tmp_path).read_text(encoding="utf-8") == to_json(first.dto)


async def test_changed_settings_or_provider_identity_rebuild(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    await build(db_session, tmp_path)
    changed, _ = await build(db_session, tmp_path, config=settings(tmp_path, max_concept_nodes=5))
    assert not changed.reused and changed.version == 2
    real, _ = await build(
        db_session, tmp_path, config=settings(tmp_path, max_concept_nodes=5), priced=True
    )
    assert not real.reused and real.version == 3


async def test_a_new_graph_build_makes_a_new_version(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path)
    graph(db_session, tmp_path)  # the graph stage now finds its inputs on the landscape job
    second, _ = await build(db_session, tmp_path)
    assert not second.reused and second.version == 2
    assert stable(second.dto)["themes"] == stable(first.dto)["themes"]
    assert [r[2] for r in state(db_session)["landscapes"]] == [False, True]


async def test_earlier_checkpoints_are_still_found(db_session: Session, tmp_path: Path) -> None:
    extract = seed(db_session)
    graph(db_session, tmp_path)
    graph_job = JobRepository(db_session).latest_complete(extract.topic_id)
    assert graph_job is not None
    before = load_topic_graph("rag", db_session).meta
    report, _ = await build(db_session, tmp_path)

    # The graph view still names the graph build, not the landscape job that carried it.
    after = load_topic_graph("rag", db_session).meta
    assert after["graph_job_id"] == before["graph_job_id"] == str(graph_job.id)
    assert after["as_of"] == before["as_of"]

    latest = JobRepository(db_session).latest_complete(extract.topic_id)
    assert latest is not None and latest.id == report.job_id
    for name in ("search", "rank", "extract", "graph"):
        assert name in latest.checkpoint
    assert latest.checkpoint["rank"]["selected"] == extract.checkpoint["rank"]["selected"]
    assert latest.checkpoint["graph"]["source_job_id"] == str(graph_job.id)
    assert latest.checkpoint["extract"]["source_job_id"] == str(extract.id)
    assert [p.id for p in stored_pool(db_session, "rag").papers] == POOL
    assert load_topic_graph("rag", db_session).nodes


# ------------------------------------------------------------------------ the errors
async def test_no_graph_build_is_not_ready_and_leaves_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    seed(db_session)  # extracted, never graphed
    before, jobs_before = state(db_session), len(jobs_of(db_session))
    with pytest.raises(LandscapeNotReady, match="make graph"):
        await build(db_session, tmp_path, never)
    assert state(db_session) == before and len(jobs_of(db_session)) == jobs_before
    assert not out_file(tmp_path).exists()


async def test_an_extraction_after_the_graph_is_not_ready(
    db_session: Session, tmp_path: Path
) -> None:
    extract = seed(db_session)
    graph(db_session, tmp_path)
    jobs = JobRepository(db_session)
    newer = jobs.create(extract.topic_id)
    jobs.start(newer)
    jobs.update_progress(newer, checkpoint=dict(extract.checkpoint))
    jobs.complete(newer)
    db_session.commit()
    with pytest.raises(LandscapeNotReady):
        await build(db_session, tmp_path, never)


async def test_an_unknown_topic_is_not_ready(db_session: Session, tmp_path: Path) -> None:
    with pytest.raises(LandscapeNotReady, match="not ingested"):
        await build(db_session, tmp_path, never)
    with pytest.raises(LandscapeNotReady):
        load_landscape("rag", db_session)


async def test_too_few_usable_papers_abstain_typed_and_leave_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path, usable=5)
    before, jobs_before = state(db_session), len(jobs_of(db_session))
    with pytest.raises(InsufficientCoverage) as raised:
        await build(db_session, tmp_path, never)
    assert isinstance(raised.value, LandscapeError)
    assert (raised.value.usable, raised.value.minimum) == (5, 6)
    assert state(db_session) == before and len(jobs_of(db_session)) == jobs_before
    assert not out_file(tmp_path).exists()


async def test_a_deleted_insight_makes_its_paper_non_usable(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path, usable=6)
    first = InsightRepository(db_session).get_reusable(
        InsightKey(SELECTED[0], "extract_v3", "m"),
        insight_source_hash(*_title_abstract(db_session, SELECTED[0])),
    )
    assert first is not None
    db_session.delete(first)
    db_session.commit()
    with pytest.raises(InsufficientCoverage) as raised:
        await build(db_session, tmp_path, never)
    assert raised.value.usable == 5


def _title_abstract(session: Session, pid: str) -> tuple[str, str]:
    paper = PaperRepository(session).get_by_ids([pid])[0]
    return paper.title, paper.abstract


@pytest.mark.parametrize("section", ["label", "overview"])
async def test_a_fatal_provider_error_fails_the_job_and_stores_nothing(
    db_session: Session, tmp_path: Path, section: str
) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path)
    before = state(db_session)
    written = out_file(tmp_path).read_text(encoding="utf-8")
    jobs_before = {j.id for j in jobs_of(db_session)}

    with pytest.raises(FatalProviderError):
        await build(db_session, tmp_path, fatal_on(section), force=True)

    after = state(db_session)
    assert after["landscapes"] == before["landscapes"]
    for key in ("themes", "papers", "scoped"):
        assert after[key] == before[key]
    new = [j for j in jobs_of(db_session) if j.id not in jobs_before]
    assert len(new) == 1 and new[0].status is JobStatus.FAILED
    assert new[0].error_type == "FatalProviderError"
    assert load_landscape("rag", db_session) == first.dto
    assert out_file(tmp_path).read_text(encoding="utf-8") == written


async def test_an_exception_while_persisting_leaves_no_partial_landscape(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path)
    before = state(db_session)

    def boom(self: GraphEdgeRepository, landscape_id: int, edges: Any) -> int:
        raise RuntimeError("disk full")

    monkeypatch.setattr(GraphEdgeRepository, "copy_to_landscape", boom)
    with pytest.raises(RuntimeError, match="disk full"):
        await build(db_session, tmp_path, force=True)

    after = state(db_session)
    assert {k: v for k, v in after.items() if k != "llm_calls"} == {
        k: v for k, v in before.items() if k != "llm_calls"
    }
    assert after["llm_calls"] > before["llm_calls"]  # the requests were sent and are recorded
    failed = [j for j in jobs_of(db_session) if j.status is JobStatus.FAILED]
    assert len(failed) == 1 and failed[0].error_type == "RuntimeError"
    assert load_landscape("rag", db_session) == first.dto


async def test_a_document_that_does_not_reload_is_never_kept(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.pipeline.landscape as stage

    world(db_session, tmp_path)
    real = stage.load_landscape_row

    def drifted(session: Session, row: Landscape | None) -> LandscapeDTO:
        return real(session, row).model_copy(update={"overview_md": "something else"})

    monkeypatch.setattr(stage, "load_landscape_row", drifted)
    with pytest.raises(LandscapeError, match="does not reload"):
        await build(db_session, tmp_path)
    assert state(db_session)["landscapes"] == []
    assert not out_file(tmp_path).exists()


# --------------------------------------------------------------------- LLM failures
async def test_refusals_are_retried_once_per_section_then_fall_back(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    report, provider = await build(db_session, tmp_path)
    assert [r.purpose for r in provider.requests] == [
        "label",
        "label_retry",
        "overview",
        "overview_retry",
    ]
    calls = db_session.scalars(select(LLMCall).where(LLMCall.job_id == report.job_id)).all()
    assert sorted(c.purpose for c in calls) == sorted(r.purpose for r in provider.requests)
    llm = report.dto.coverage["llm"]
    assert llm["requests"] == 4 and llm["unknown_cost_requests"] == 0
    assert llm["events"] == [
        {"section": "label", "kind": "unusable"},
        {"section": "label", "kind": "unusable"},
        {"section": "overview", "kind": "unusable"},
        {"section": "overview", "kind": "unusable"},
    ]
    assert report.dto.coverage["labels"]["retried"] is True


async def test_transport_failures_fall_back_and_are_recorded(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    report, provider = await build(db_session, tmp_path, overloaded, priced=True)
    dto = report.dto
    assert len(provider.requests) == 8  # 4 attempts per section, no retry call
    assert dto.coverage["llm"]["events"] == [
        {"section": "label", "kind": "transport"},
        {"section": "overview", "kind": "transport"},
    ]
    assert dto.coverage["llm"]["requests"] == 8
    assert dto.coverage["llm"]["unknown_cost_requests"] == 8
    assert dto.coverage["llm"]["unknown_cost_worst_inr"] > 0
    assert dto.coverage["llm"]["cost_inr"] == 0.0
    assert all(t.label_source == "fallback" for t in dto.themes)
    assert dto.overview_source == "template" and dto.coverage["overview"]["template"]
    assert report.warnings


async def test_budget_exhaustion_falls_back_and_is_recorded(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    config = settings(tmp_path, max_llm_requests_per_job=1)
    report, provider = await build(db_session, tmp_path, config=config)
    assert [r.purpose for r in provider.requests] == ["label"]
    assert report.dto.coverage["llm"]["events"] == [
        {"section": "label", "kind": "unusable"},
        {"section": "label", "kind": "budget"},
        {"section": "overview", "kind": "budget"},
    ]
    assert report.dto.coverage["llm"]["requests"] == 1
    assert report.dto.overview_source == "template"


def test_a_scoped_copy_without_provenance_is_refused(db_session: Session) -> None:
    from app.storage.models import Relation
    from app.storage.repositories import EdgeRecord, MissingProvenance

    edge = EdgeRecord(NodeType.PAPER, "2401.00001", NodeType.CONCEPT, "1", Relation.USES, 1.0, None)
    with pytest.raises(MissingProvenance):
        GraphEdgeRepository(db_session).copy_to_landscape(1, [edge])
    assert count(db_session, GraphEdge) == 0


# ------------------------------------------------------------- a job reaped mid-run
def reaper(engine: Engine, *, reap: bool) -> Callable[[], None]:
    """From a second session: reap the running job (`fail_stale` as a sweep would, after its
    lease lapsed), or only let its lease lapse."""

    def act() -> None:
        with Session(engine) as other:
            job = other.scalars(select(Job).where(Job.status == JobStatus.RUNNING)).one()
            job.lease_expires_at = utcnow() - timedelta(minutes=1)
            other.commit()
            if reap:
                assert JobRepository(other).fail_stale(topic_id=job.topic_id) == [job]
                other.commit()

    return act


@pytest.mark.parametrize(
    ("section", "answer", "reap", "error_type"),
    [
        # reaped while the first label request is out; the label retry's reservation refuses
        ("label", refuse, True, ABANDONED),
        # reaped during a good label reply; the check before the overview call refuses
        ("label", good, True, ABANDONED),
        # reaped during the first overview request; the overview retry's reservation refuses
        ("overview", refuse, True, ABANDONED),
        # lease lapsed but not reaped: the next reservation refuses, the stage fails the job
        ("label", refuse, False, "LeaseExpired"),
    ],
)
async def test_a_job_reaped_mid_run_keeps_its_outcome_and_stores_nothing(
    db_session: Session,
    db_engine: Engine,
    tmp_path: Path,
    section: str,
    answer: Callable[[LLMRequest], ProviderReply],
    reap: bool,
    error_type: str,
) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path)
    before = state(db_session)
    jobs_before = {j.id for j in jobs_of(db_session)}
    act = reaper(db_engine, reap=reap)
    done = False

    def hooked(request: LLMRequest) -> ProviderReply:
        nonlocal done
        if request.purpose == section and not done:
            done = True
            act()
        return answer(request)

    raised = LeaseExpired if not reap else JobAbandoned
    with pytest.raises(raised):
        await build(db_session, tmp_path, hooked, force=True)

    after = state(db_session)
    assert after["landscapes"] == before["landscapes"]
    for key in ("themes", "papers", "scoped"):
        assert after[key] == before[key]
    new = [j for j in jobs_of(db_session) if j.id not in jobs_before]
    assert len(new) == 1 and new[0].status is JobStatus.FAILED
    assert new[0].error_type == error_type
    assert load_landscape("rag", db_session) == first.dto


# ---------------------------------------------------------------- no build record
@pytest.mark.parametrize("how", ["no_map_checkpoint", "no_job"])
async def test_a_landscape_without_its_build_record_cannot_be_reloaded(
    db_session: Session, tmp_path: Path, how: str
) -> None:
    world(db_session, tmp_path)
    first, _ = await build(db_session, tmp_path)
    row = db_session.get(Landscape, first.landscape_id)
    assert row is not None
    if how == "no_job":
        row.job_id = None
    else:
        job = db_session.get(Job, first.job_id)
        assert job is not None
        job.checkpoint = {k: v for k, v in job.checkpoint.items() if k != CHECKPOINT}
    db_session.commit()

    with pytest.raises(LandscapeError, match="no build record"):
        load_landscape("rag", db_session)

    if how == "no_job":  # without `force` too: a landscape with no build record is not reused
        unforced, _ = await build(db_session, tmp_path)
        assert not unforced.reused and unforced.version == 2
    again, _ = await build(db_session, tmp_path, force=True)
    assert not again.reused
    assert load_landscape("rag", db_session) == again.dto
    assert state(db_session)["landscapes"][-1] == (again.landscape_id, again.version, True)
