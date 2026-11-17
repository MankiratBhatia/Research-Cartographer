"""A synthetic Phase 6 world for the evaluation harness's tests: eight papers, their insights,
spans, embeddings, concepts and edges, a completed extraction job, and one stored landscape
with a hand-built `LandscapeDTO` that every structural check accepts. Built on a database made
by the real Alembic migration. No application landscape code is used (none exists to use, and
the evaluator never reads it)."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from eval import landscape_rules as rules
from eval.landscape_checks import BuildInputs, capture_inputs
from sqlalchemy.orm import Session

from app.graph.dto import GraphDTO, GraphEdgeDTO, GraphNodeDTO
from app.landscape.dto import (
    ClusteringDTO,
    ConceptRefDTO,
    LandscapeDTO,
    LandscapePaperDTO,
    OpenProblemDTO,
    ProblemMemberDTO,
    ProvenanceDTO,
    ThemeDTO,
    TimelineBucketDTO,
    to_json,
)
from app.storage.models import (
    Concept,
    ConceptKind,
    EvidenceSource,
    EvidenceSpan,
    GraphEdge,
    Insight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    LLMCall,
    LLMCallStatus,
    NodeType,
    Paper,
    PaperEmbedding,
    PaperRole,
    Relation,
    Theme,
    Topic,
)

SLUG = "toy-topic"
EMBED_MODEL = "fake-model"
DIM = 8
GENERATED = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
PIDS = [f"2401.{n:05d}" for n in range(1, 9)]
TITLES = [
    "Dense retrieval for question answering",
    "Dense retrieval at scale",
    "Question answering with retrieval",
    "Question answering benchmarks",
    "Image fusion networks",
    "Image fusion for hyperspectral data",
    "Diffusion model sampling",
    "Diffusion model distillation",
]
YEARS: list[int | None] = [2023, 2023, 2023, 2025, 2025, 2025, 2025, None]
THEME_OF = [1, 1, 2, 2, 3, 3, 4, 4]
CONCEPTS = ["dense retrieval", "question answering", "image fusion", "diffusion model"]
CONCEPT_OF = [0, 0, 1, 1, 2, 2, 3, None]  # p8 is unusable: no concept
LIMITATIONS: dict[int, list[str]] = {
    0: ["Retrieval is slow on long inputs"],
    1: ["Training needs a lot of memory"],
    2: ["Inference is slow at scale"],
    3: ["The evaluation set is small"],
}
ALLOWED = [PIDS[0], PIDS[1], PIDS[2], PIDS[4]]
# The overview fact sheet as sent (contract, 2026-11-17): delimiters included; its markers are
# exactly ALLOWED, in order of first appearance (PIDS[0] is printed twice), and its numbers are
# its own tokens (years, counts, ids) plus the selected-paper count and theme ranks and sizes.
SHEET = "\n".join(
    [
        "<<<BEGIN FACT SHEET>>>",
        "Topic: toy topic. Papers selected: 8.",
        f"Theme 1 (2 papers): [arXiv:{PIDS[0]}] Dense retrieval for question answering, 2023;"
        f" [arXiv:{PIDS[1]}] Dense retrieval at scale, 2023.",
        f"Theme 2: [arXiv:{PIDS[2]}] Question answering with retrieval, 2023.",
        f"Theme 3: [arXiv:{PIDS[4]}] Image fusion networks, 2025; cited 17 times.",
        f"Most cited: [arXiv:{PIDS[0]}].",
        "<<<END FACT SHEET>>>",
    ]
)
S1_TEXT = f"Dense retrieval is a main line of work [arXiv:{PIDS[0]}]."
S2_TEXT = f"Question answering builds on it [arXiv:{PIDS[2]}]."
STRIPPED_TEXT = "A sentence with no citation."


class FakeEncoder:
    """Texts about slowness share one direction, memory another; everything else is spread."""

    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray:
        rows = []
        for text in texts:
            if "slow" in text:
                rows.append(np.eye(DIM)[0])
            elif "memory" in text:
                rows.append(np.eye(DIM)[1])
            else:
                seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
                rows.append(np.random.default_rng(seed).standard_normal(DIM))
        return np.asarray(rows, dtype=np.float32)


def vector(n: int) -> np.ndarray:
    base = np.eye(DIM)[THEME_OF[n] + 1] * 5.0
    return (base + np.random.default_rng(n).standard_normal(DIM) * 0.1).astype("<f4")


@dataclass
class World:
    session: Session
    dto: LandscapeDTO
    inputs: BuildInputs
    landscape_id: int
    job_id: str
    span_ids: dict[tuple[int, int], int]  # (paper index, limitation index) -> span id
    insight_ids: list[int]
    concept_ids: list[int]
    out_file: Path


def abstract(n: int) -> str:
    extra = " ".join(LIMITATIONS.get(n, []))
    return f"Abstract of paper {n + 1}. {extra}".strip()


def seed(session: Session, out_dir: Path) -> World:
    topic = Topic(slug=SLUG, raw_query="toy topic", expanded_queries=["q1", "q2"])
    session.add(topic)
    session.flush()
    for n, pid in enumerate(PIDS):
        year = YEARS[n]
        session.add(
            Paper(
                id=pid,
                title=TITLES[n],
                abstract=abstract(n),
                categories=[],
                title_norm=TITLES[n].casefold(),
                published_at=datetime(year, 3, 1 + n, tzinfo=UTC) if year else None,
            )
        )
        session.add(
            PaperEmbedding(
                paper_id=pid, model=EMBED_MODEL, dim=DIM, vector=vector(n).tobytes(), text_hash="h"
            )
        )
    session.flush()
    concepts = []
    for label in CONCEPTS:
        c = Concept(canonical_label=label, label_norm=label, kind=ConceptKind.TECHNIQUE)
        session.add(c)
        concepts.append(c)
    session.flush()
    insights: list[Insight] = []
    spans: dict[tuple[int, int], int] = {}
    for n, pid in enumerate(PIDS):
        ok = n < 7
        row = Insight(
            paper_id=pid,
            prompt_version="extract_v3",
            model="m",
            source_hash="s",
            status=InsightStatus.OK if ok else InsightStatus.UNUSABLE,
            limitations=LIMITATIONS.get(n, []),
        )
        session.add(row)
        session.flush()
        insights.append(row)
        text = abstract(n)
        for i, limitation in enumerate(LIMITATIONS.get(n, [])):
            start = text.index(limitation)
            span = EvidenceSpan(
                insight_id=row.id,
                field=f"limitations[{i}]",
                quote=limitation,
                source=EvidenceSource.ABSTRACT,
                char_start=start,
                char_end=start + len(limitation),
                match_score=1.0,
            )
            session.add(span)
            session.flush()
            spans[(n, i)] = span.id
    for n, pid in enumerate(PIDS):
        if CONCEPT_OF[n] is not None:
            session.add(
                GraphEdge(
                    src_type=NodeType.PAPER,
                    src_id=pid,
                    dst_type=NodeType.CONCEPT,
                    dst_id=str(concepts[CONCEPT_OF[n]].id),
                    relation=Relation.USES,
                    insight_id=insights[n].id,
                )
            )
    # Global edges that are NOT landscape inputs (contract, 2026-11-16): the non-usable p8 and
    # the usable p1 each carry an edge from an `ok` insight outside the extract checkpoint (as
    # another topic's build or another model would leave). Neither is counted or scoped.
    for n, concept in ((7, 3), (0, 1)):
        foreign = Insight(
            paper_id=PIDS[n],
            prompt_version="extract_v2",
            model="other",
            source_hash="s",
            status=InsightStatus.OK,
        )
        session.add(foreign)
        session.flush()
        session.add(
            GraphEdge(
                src_type=NodeType.PAPER,
                src_id=PIDS[n],
                dst_type=NodeType.CONCEPT,
                dst_id=str(concepts[concept].id),
                relation=Relation.USES,
                insight_id=foreign.id,
            )
        )
    source = Job(
        topic_id=topic.id,
        status=JobStatus.COMPLETE,
        stage=JobStage.DONE,
        started_at=datetime(2026, 11, 1, 9, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 1, tzinfo=UTC),
        checkpoint={
            "search": {
                "queries_used": ["q1", "q2"],
                "unique_count": 10,
                "paper_ids": [*PIDS, "2401.00009", "2401.00010", "2401.00011", "2401.00012"],
            },
            "rank": {
                "selected": [
                    {"paper_id": pid, "score": 1.0 - n / 10, "rank": n + 1, "role": "core"}
                    for n, pid in enumerate(PIDS)
                ]
            },
            "extract": {
                "prompt_version": "extract_v3",
                "model": "m",
                "insight_ids": [i.id for i in insights],
            },
        },
    )
    session.add(source)
    session.commit()
    inputs = capture_inputs(session, SLUG)
    assert inputs is not None
    job = Job(
        topic_id=topic.id,
        status=JobStatus.COMPLETE,
        stage=JobStage.DONE,
        finished_at=datetime(2026, 11, 2, tzinfo=UTC),
    )
    session.add(job)
    session.flush()
    for purpose, version in (("label", "label_v1"), ("overview", "overview_v1")):
        session.add(
            LLMCall(
                job_id=job.id,
                purpose=purpose,
                model="claude-haiku-5-5",
                prompt_version=version,
                attempt=1,
                status=LLMCallStatus.OK,
                cost_usd=0.0001,
                cost_inr=0.01,
            )
        )
    landscape = Landscape(
        topic_id=topic.id,
        job_id=job.id,
        version=1,
        status=LandscapeStatus.COMPLETE,
        is_current=True,
        generated_at=GENERATED,
    )
    session.add(landscape)
    session.flush()
    theme_rows = []
    for rank in range(1, 5):
        members = [PIDS[n] for n in range(8) if THEME_OF[n] == rank]
        row = Theme(
            landscape_id=landscape.id,
            rank=rank,
            title="t",
            description="d",
            paper_ids=members,
            concept_ids=[concepts[rank - 1].id],
        )
        session.add(row)
        theme_rows.append(row)
    session.flush()
    for n, pid in enumerate(PIDS):
        session.add(
            LandscapePaper(
                landscape_id=landscape.id,
                paper_id=pid,
                theme_id=theme_rows[THEME_OF[n] - 1].id,
                rank=n + 1,
                final_score=1.0 - n / 10,
                score_breakdown={},
                role=PaperRole.CORE,
            )
        )
        if CONCEPT_OF[n] is not None:
            session.add(
                GraphEdge(
                    landscape_id=landscape.id,
                    src_type=NodeType.PAPER,
                    src_id=pid,
                    dst_type=NodeType.CONCEPT,
                    dst_id=str(concepts[CONCEPT_OF[n]].id),
                    relation=Relation.USES,
                    insight_id=insights[n].id,
                )
            )
    session.commit()
    dto = build_dto(
        landscape.id,
        str(job.id),
        [t.id for t in theme_rows],
        [i.id for i in insights],
        [c.id for c in concepts],
        spans,
    )
    landscape.coverage = dto.coverage
    session.commit()
    out_file = out_dir / "out" / f"{SLUG}.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(to_json(dto), encoding="utf-8")
    return World(
        session,
        dto,
        inputs,
        landscape.id,
        str(job.id),
        spans,
        [i.id for i in insights],
        [c.id for c in concepts],
        out_file,
    )


def build_dto(
    landscape_id: int,
    job_id: str,
    theme_ids: list[int],
    insight_ids: list[int],
    concept_ids: list[int],
    spans: dict[tuple[int, int], int],
) -> LandscapeDTO:
    vectors = np.stack([vector(n).astype(np.float64) for n in range(8)])
    samples = rules.silhouette_samples(vectors, THEME_OF)
    sil = float(samples.mean())
    lab = np.asarray(THEME_OF)
    themes = []
    labels_cov = []
    for rank in range(1, 5):
        members = [PIDS[n] for n in range(8) if THEME_OF[n] == rank]
        concept = CONCEPTS[rank - 1]
        fallback = rank == 4
        # A fallback label is exactly the contract's (2026-11-16): the plain concept labels
        # as rendered, so "diffusion model" for both title and description.
        title = concept if fallback else " ".join(w.capitalize() for w in concept.split())
        themes.append(
            ThemeDTO(
                id=theme_ids[rank - 1],
                rank=rank,
                title=title,
                description=concept if fallback else f"{title}.",
                paper_ids=members,
                concept_ids=[concept_ids[rank - 1]],
                concept_labels=[concept],
                coherence=float(samples[lab == rank].mean()),
                label_source="fallback" if fallback else "llm",
                fallback_basis="concepts" if fallback else None,
            )
        )
        member_titles = [TITLES[n] for n in range(8) if THEME_OF[n] == rank]
        labels_cov.append(
            {
                "rank": rank,
                "vocabulary": {"concepts": [concept], "titles": member_titles},
                "raw": None
                if fallback
                else {
                    "title": title,
                    "description": f"{title}.",
                    "distinguishes_from": None,
                    "title_violations": [],
                    "description_violations": [],
                    "distinguishes_from_violations": [],
                },
                "retry": None,
                "label_source": "fallback" if fallback else "llm",
                "fallback_basis": "concepts" if fallback else None,
                "distinguishes_from": None,
            }
        )
    papers = [
        LandscapePaperDTO(
            paper_id=pid,
            title=TITLES[n],
            abs_url=None,
            published_at=datetime(YEARS[n], 3, 1 + n, tzinfo=UTC) if YEARS[n] else None,  # type: ignore[arg-type]
            year=YEARS[n],
            rank=n + 1,
            final_score=1.0 - n / 10,
            breakdown={},
            role="core",
            theme_id=theme_ids[THEME_OF[n] - 1],
            theme_rank=THEME_OF[n],
            usable=n < 7,
        )
        for n, pid in enumerate(PIDS)
    ]
    nodes = [
        GraphNodeDTO(id=f"concept:{cid}", type="concept", label=CONCEPTS[k], size=1.0)
        for k, cid in enumerate(concept_ids)
    ] + [
        GraphNodeDTO(id=f"paper:{pid}", type="paper", label=TITLES[n], size=1.0)
        for n, pid in enumerate(PIDS)
    ]
    edges = [
        GraphEdgeDTO(
            source=f"paper:{PIDS[n]}",
            target=f"concept:{concept_ids[CONCEPT_OF[n]]}",  # type: ignore[index]
            relation="USES",
            weight=1.0,
            evidence_insight_id=insight_ids[n],
        )
        for n in range(8)
        if CONCEPT_OF[n] is not None
    ]

    def member(n: int, i: int) -> ProblemMemberDTO:
        return ProblemMemberDTO(
            paper_id=PIDS[n],
            insight_id=insight_ids[n],
            text=LIMITATIONS[n][i],
            quote=LIMITATIONS[n][i],
            evidence_span_id=spans[(n, i)],
        )

    groups = [[member(0, 0), member(2, 0)], [member(1, 0)], [member(3, 0)]]
    problems = [
        OpenProblemDTO(
            rank=k + 1,
            text=g[0].text,
            representative=g[0],
            frequency=len({m.paper_id for m in g}),
            members=g,
        )
        for k, g in enumerate(groups)
    ]
    clustering = ClusteringDTO(
        k=4,
        k_before_merge=4,
        silhouette=sil,
        candidate_silhouettes={3: sil - 0.1, 4: sil, 5: sil},
        candidate_themes={3: 3, 4: 4, 5: 4},
    )
    statement = (
        "Built from 10 papers found by 2 queries; 12 ranked, 8 selected, 7 usable "
        "(7 ok, 1 unusable, 0 failed, 0 missing), published 2023 to 2025. "
        "Generated 2026-11-15 with claude-haiku-5-5, embeddings fake-model, extraction m "
        "extract_v3."
    )
    coverage: dict[str, Any] = {
        "statement": statement,
        "numbers": {
            "queries": 2,
            "papers_found": 10,
            "papers_ranked": 12,
            "papers_selected": 8,
            "papers_usable": 7,
            "extraction": {"ok": 7, "unusable": 1, "failed": 0, "missing": 0},
            "year_min": 2023,
            "year_max": 2025,
            "generated_on": "2026-11-15",
            "extraction_model": "m",
            "extraction_prompt_version": "extract_v3",
            "embedding_model": EMBED_MODEL,
            "landscape_model": "claude-haiku-5-5",
            "label_prompt_version": "label_v1",
            "overview_prompt_version": "overview_v1",
        },
        "clustering": clustering.model_dump(mode="json"),
        "overview_source": "llm",
        "undated_papers": 1,
        "labels": {"stoplist": sorted(rules.STOPLIST), "retried": False, "themes": labels_cov},
        "overview": {
            "allowed_ids": ALLOWED,
            "sheet": SHEET,
            "replies": [
                {
                    "purpose": "overview",
                    "sentences": [
                        {"text": S1_TEXT, "markers": [PIDS[0]], "status": "kept"},
                        {"text": STRIPPED_TEXT, "markers": [], "status": "stripped_uncited"},
                        {"text": S2_TEXT, "markers": [PIDS[2]], "status": "kept"},
                    ],
                    "total": 3,
                    "stripped_invalid": 0,
                    "stripped_uncited": 1,
                    "stripped_unsafe": 0,
                }
            ],
            "template": False,
        },
        "llm": {
            "requests": 2,
            "cost_inr": 0.02,
            "unknown_cost_requests": 0,
            "unknown_cost_worst_inr": 0.0,
            "events": [],
        },
    }
    return LandscapeDTO(
        topic="toy topic",
        slug=SLUG,
        landscape_id=landscape_id,
        version=1,
        job_id=job_id,
        overview_md=f"{S1_TEXT} {S2_TEXT}",
        overview_source="llm",
        clustering=clustering,
        themes=themes,
        papers=papers,
        graph=GraphDTO(nodes=nodes, edges=edges),
        timeline=[
            TimelineBucketDTO(
                year=2023,
                count=3,
                top_paper_ids=PIDS[:3],
                new_concepts=[
                    ConceptRefDTO(id=concept_ids[0], label=CONCEPTS[0]),
                    ConceptRefDTO(id=concept_ids[1], label=CONCEPTS[1]),
                ],
            ),
            TimelineBucketDTO(year=2024, count=0, top_paper_ids=[], new_concepts=[]),
            TimelineBucketDTO(
                year=2025,
                count=4,
                top_paper_ids=PIDS[3:6],
                new_concepts=[
                    ConceptRefDTO(id=concept_ids[2], label=CONCEPTS[2]),
                    ConceptRefDTO(id=concept_ids[3], label=CONCEPTS[3]),
                ],
            ),
        ],
        undated_papers=1,
        open_problems=problems,
        coverage=coverage,
        provenance=ProvenanceDTO(
            extraction_model="m",
            extraction_prompt_version="extract_v3",
            landscape_model="claude-haiku-5-5",
            label_prompt_version="label_v1",
            overview_prompt_version="overview_v1",
            embedding_model=EMBED_MODEL,
            generated_at=GENERATED,
        ),
    )


def new_uuid() -> str:
    return str(uuid.uuid4())
