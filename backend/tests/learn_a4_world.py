"""A small synthetic world for the A4.3 pure-core tests: papers, passages, a fake embedder and
the files under `tests/data/learn_a4/` (a library of five concepts, two library lessons and a
topic with three lessons). Nothing here touches the network, a model or a database."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from app.learn.blocks import DraftLesson
from app.learn.retrieve import Candidate, HybridRetrieval, PaperRanker, Retriever
from app.learn.verify import PaperFacts, PaperMetadata, PassageFacts, VerifyScope
from app.ml.bm25 import tokenize

DATA = Path(__file__).resolve().parent / "data" / "learn_a4"
DIM = 64

P1 = "2401.00001"  # a map paper
P2 = "2401.00002"  # a map paper
P3 = "2312.10997"  # an allow-listed reference source (a survey), not a course paper
P4 = "2401.00004"  # cited by a library lesson only

ABSTRACT_1 = (
    "We present Passage Ranker, a dense retriever for open questions. "
    "Passage Ranker outperforms a sparse baseline by 9 points. "
    "It is trained with in-batch negatives."
)
ABSTRACT_2 = "Chunk size changes what a retriever can find. Small chunks lose context."
ABSTRACT_4 = "Vectors can be compared by the angle between them. The cosine measures that angle."

PAPERS: dict[str, PaperFacts] = {
    P1: PaperFacts(
        paper_id=P1,
        title="Passage Ranker for Open Question Answering",
        abstract=ABSTRACT_1,
        authors=("Vera Karpova", "Omar Ndiaye"),
        methods=("Passage Ranker", "RAG"),
        datasets=("OpenQA Bench",),
    ),
    P2: PaperFacts(
        paper_id=P2,
        title="Chunking Strategies for Retrieval",
        abstract=ABSTRACT_2,
        authors=("Ana Silva",),
        methods=("late chunking",),
        datasets=("ChunkSet",),
    ),
    P3: PaperFacts(
        paper_id=P3,
        title="A Survey of Retrieval Augmented Generation",
        abstract="We survey retrieval augmented generation.",
        authors=("Yun Gao",),
    ),
    P4: PaperFacts(
        paper_id=P4,
        title="Angles Between Vectors",
        abstract=ABSTRACT_4,
        authors=("Lena Fischer",),
        methods=("AngleNet",),
    ),
}

PASSAGE_TEXTS: dict[int, tuple[str, int, str]] = {
    101: (
        P1,
        10,
        "Dense retrieval maps questions and passages to vectors. Our retriever outperforms a "
        "strong sparse system by 9 points in top-20 accuracy. It is trained with in-batch "
        "negatives.",
    ),
    102: (P1, 10, "Training used 58,880 question and passage pairs. The batch size was 128."),
    201: (
        P2,
        20,
        "Fixed-size chunking splits a document into pieces of equal length. Late chunking "
        "embeds the whole document before splitting it. Chunks of 200 words worked best on "
        "ChunkSet.",
    ),
    301: (
        P3,
        30,
        "Cosine similarity measures the angle between two vectors. BM25 gives rare words more "
        "weight than common words, so a rare query word counts for more.",
    ),
    401: (P4, 40, "The cosine of two vectors is their dot product divided by both lengths."),
}

PASSAGES: dict[int, PassageFacts] = {
    pid: PassageFacts(passage_id=pid, paper_id=paper, source_id=source, text=text)
    for pid, (paper, source, text) in PASSAGE_TEXTS.items()
}

ALLOW_LISTED_SOURCES = frozenset({30})
TOPIC_NAMES = ("rag", "retrieval augmented generation", "retrieval-augmented generation")
MAP_PAPERS = frozenset({P1, P2})

METADATA = {
    P1: PaperMetadata(
        paper_id=P1,
        published_on=date(2024, 1, 2),
        arxiv_fetched_on=date(2026, 12, 6),
        cited_by_count=42,
        cited_by_fetched_on=date(2026, 12, 6),
        openalex_id="W123",
        licence_url="http://creativecommons.org/licenses/by/4.0/",
        licence_fetched_on=date(2026, 12, 6),
    )
}


class FakeEncoder:
    """Deterministic unit vectors from hashed BM25 tokens; never a model."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray:
        self.calls.append(tuple(texts))
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in tokenize(text):
                h = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
                out[row, h % DIM] += 1.0
            norm = float(np.linalg.norm(out[row]))
            if norm:
                out[row] /= norm
        return out


def course_candidates() -> list[Candidate]:
    cands = [
        Candidate(paper_id=p.paper_id, text=p.text, passage_id=p.passage_id, source_id=p.source_id)
        for p in PASSAGES.values()
        if p.source_id not in ALLOW_LISTED_SOURCES
    ]
    first_end = ABSTRACT_1.index(". ") + 1
    cands.append(Candidate(paper_id=P1, text=ABSTRACT_1, start=0, end=first_end))
    cands.append(Candidate(paper_id=P1, text=ABSTRACT_1, start=first_end + 1))
    return cands


def reference_candidates() -> list[Candidate]:
    return [
        Candidate(paper_id=p.paper_id, text=p.text, passage_id=p.passage_id, source_id=p.source_id)
        for p in PASSAGES.values()
        if p.source_id in ALLOW_LISTED_SOURCES
    ]


def retriever(cands: Sequence[Candidate], encoder: FakeEncoder | None = None) -> Retriever:
    enc = encoder or FakeEncoder()
    vectors = enc.encode([c.window for c in cands]) if cands else np.zeros((0, DIM))
    return Retriever(cands, vectors, enc)


def retrieval(encoder: FakeEncoder | None = None) -> HybridRetrieval:
    enc = encoder or FakeEncoder()
    return HybridRetrieval(
        retriever(course_candidates(), enc), retriever(reference_candidates(), enc)
    )


def paper_ranker(encoder: FakeEncoder | None = None) -> PaperRanker:
    """Ranks the papers by title and abstract (what the A4.4 stage will wire)."""
    enc = encoder or FakeEncoder()
    texts = {pid: f"{p.title}. {p.abstract or ''}" for pid, p in PAPERS.items()}
    ids = sorted(texts)
    vectors = enc.encode([texts[i] for i in ids])
    return PaperRanker(texts, dict(zip(ids, vectors, strict=True)), enc)


def topic_scope(short_names: frozenset[str] = frozenset()) -> VerifyScope:
    return VerifyScope(
        scope="topic",
        papers=PAPERS,
        passages=PASSAGES,
        course_paper_ids=MAP_PAPERS,
        exempt_names=TOPIC_NAMES,
        short_names=short_names,
        metadata=METADATA,
    )


def library_scope() -> VerifyScope:
    return VerifyScope(scope="library", papers=PAPERS, passages=PASSAGES, metadata=METADATA)


def span_of(passage_id: int, quote: str) -> tuple[int, int]:
    text = PASSAGES[passage_id].text
    start = text.index(quote)
    return start, start + len(quote)


def research(
    quote: str,
    claims: list[str],
    *,
    passage_id: int = 101,
    paper_id: str | None = None,
    block_id: str = "r1",
    layer: str = "core",
    short_name: str | None = None,
    offsets: tuple[int, int] | None = None,
) -> dict[str, Any]:
    start, end = offsets or span_of(passage_id, quote)
    return {
        "id": block_id,
        "layer": layer,
        "label": "research",
        "kind": "research",
        "paper_id": paper_id or (PASSAGES[passage_id].paper_id if passage_id in PASSAGES else P1),
        "passage_id": passage_id,
        "char_start": start,
        "char_end": end,
        "quote": quote,
        "short_name": short_name,
        "sentences": claims,
    }


def prose(sentences: list[str], *, block_id: str = "t1", layer: str = "core") -> dict[str, Any]:
    return {
        "id": block_id,
        "layer": layer,
        "label": "teaching",
        "kind": "prose",
        "sentences": sentences,
    }


def draft(
    *blocks: dict[str, Any], key: str = "rag/test", prerequisites: list[str] | None = None
) -> DraftLesson:
    return DraftLesson.model_validate(
        {
            "key": key,
            "title": "A test lesson",
            "writer": "development session",
            "concept_ids": [],
            "prerequisites": prerequisites or [],
            "blocks": list(blocks),
        }
    )


# ------------------------------------------------------------------ the synthetic course
LIBRARY_KEYS = ("library/vectors", "library/bm25")
TOPIC_KEYS = ("rag/intro", "rag/chunking", "rag/metrics")


def lesson_path(key: str) -> Path:
    scope, name = key.split("/", 1)
    return DATA / "lessons" / scope / f"{name}.yaml"


def build_course(
    *,
    checks: dict[str, Any] | None = None,
    checker: str | None = None,
    encoder: FakeEncoder | None = None,
) -> tuple[Any, dict[str, Any], list[Any]]:
    """What the A4.4 stage will do, on the test files: (course, lesson documents, log)."""
    from app.learn.assemble import assemble_course, assemble_lesson
    from app.learn.curriculum import load_library
    from app.learn.lessonfile import check_prerequisites, load_lesson
    from app.learn.outline import cover_spine, load_outline
    from app.learn.verify import (
        apply_checks,
        apply_course_cap,
        apply_lesson_cap,
        declared_short_names,
        verify_lesson,
    )

    library = load_library(DATA / "concepts.yaml")
    outline, _ = load_outline(DATA / "outline.yaml", topic="rag")
    keys = outline.keys()
    drafts = {k: load_lesson(lesson_path(k), expected_key=k).lesson for k in keys}
    for d in drafts.values():
        check_prerequisites(d, lesson_keys=keys, library_slugs=library.slugs())
    hybrid = retrieval(encoder)
    ranker = paper_ranker(encoder)
    checks = checks or {}
    verified = {}
    for key in LIBRARY_KEYS:
        v = verify_lesson(drafts[key], library_scope(), hybrid)
        apply_checks(
            v, checks.get(key), allow_listed_sources=ALLOW_LISTED_SOURCES, passages=PASSAGES
        )
        apply_lesson_cap(v)
        verified[key] = v
    short = declared_short_names(drafts.values())
    for key in TOPIC_KEYS:
        v = verify_lesson(drafts[key], topic_scope(short), hybrid, ranker=ranker)
        apply_checks(
            v, checks.get(key), allow_listed_sources=ALLOW_LISTED_SOURCES, passages=PASSAGES
        )
        apply_lesson_cap(v)
        verified[key] = v
    library_counts: dict[str, int] = {}
    for key in LIBRARY_KEYS:
        for paper, n in verified[key].quote_counts().items():
            library_counts[paper] = library_counts.get(paper, 0) + n
    apply_course_cap([verified[k] for k in TOPIC_KEYS], library_counts)
    docs = {
        k: assemble_lesson(verified[k], version=1, shared=k.startswith("library/")) for k in keys
    }
    course = assemble_course("rag", cover_spine(outline), docs, checker=checker)
    log = [e for k in keys for e in verified[k].log]
    return course, docs, log
