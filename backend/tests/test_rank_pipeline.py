from __future__ import annotations

import numpy as np
import pytest
import structlog
from sqlalchemy.orm import Session

from app.core.topic import expand_topic
from app.ml.embedder import BGE_QUERY_PREFIX, Embedder
from app.pipeline.rank import RankError, embed_papers, query_variants, rank_topic
from app.ranking.config import RankingConfig
from app.storage.models import Paper
from app.storage.repositories import (
    EmbeddingRepository,
    JobRepository,
    PaperRepository,
    TopicRepository,
)
from tests.factories import make_dto, make_dtos
from tests.test_embedder import FakeBackend

MODEL = "BAAI/bge-small-en-v1.5"
CONFIG = RankingConfig(
    weights={"semantic": 0.45, "lexical": 0.20, "recency": 0.15, "influence": 0.20}
)
GRPO_QUERIES = [
    'abs:"GRPO"',
    'abs:"GRPO" AND (cat:cs.CL OR cat:cs.LG OR cat:cs.AI OR cat:cs.CV)',
    "all:grpo",
    'abs:"Group Relative Policy Optimization" AND (cat:cs.CL OR cat:cs.LG)',
]
SYNTAX = ("abs:", "all:", "cat:", " AND ", " OR ", "(", ")")


def seed_topic(session: Session, text: str, count: int, queries: list[str] | None = None):
    """A topic with `count` papers and a completed ingest job pointing at them."""
    papers = make_dtos(count)
    PaperRepository(session).upsert_many(papers)
    topics, jobs = TopicRepository(session), JobRepository(session)
    expanded = expand_topic(text)
    topic, _ = topics.get_or_create(expanded.slug, expanded.display, queries or [])
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.update_progress(job, checkpoint={"search": {"paper_ids": [p.id for p in papers]}})
    jobs.complete(job)
    session.commit()
    return topic


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    """`test_logging` leaves structlog writing to a closed stream; start from the defaults."""
    structlog.reset_defaults()


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def embedder(backend: FakeBackend) -> Embedder:
    return Embedder(MODEL, backend=backend)


# ============================================================== query_variants
def test_variants_are_natural_language_never_arxiv_syntax():
    variants = query_variants("GRPO", GRPO_QUERIES)
    assert variants == ["GRPO", "Group Relative Policy Optimization"]
    for variant in variants:
        assert not any(marker in variant for marker in SYNTAX)


def test_variants_include_aliases_and_the_acronym_without_duplicates():
    variants = query_variants("retrieval augmented generation", ['abs:"RAG"', "all:rag"])
    folded = [v.casefold() for v in variants]
    assert "retrieval augmented generation" in folded and "rag" in folded
    assert len(folded) == len(set(folded))
    assert not any(any(m in v for m in SYNTAX) for v in variants)


def test_variants_without_stored_queries_are_just_the_topic():
    assert query_variants("diffusion models") == ["diffusion models"]


# ================================================================ embed_papers
def test_embed_papers_caches_across_runs_and_reembeds_changed_text(
    db_session: Session, embedder: Embedder, backend: FakeBackend
):
    PaperRepository(db_session).upsert_many(make_dtos(3))
    papers = PaperRepository(db_session).get_by_ids(["2401.00001", "2401.00002", "2401.00003"])

    vectors, stats = embed_papers(db_session, embedder, papers)
    assert (stats.total, stats.reused, stats.encoded) == (3, 0, 3)
    assert set(vectors) == {p.id for p in papers}
    db_session.commit()

    fresh = Embedder(MODEL, backend=FakeBackend())  # empty in-memory cache: only the DB can help
    again, stats = embed_papers(db_session, fresh, papers)
    assert (stats.reused, stats.encoded) == (3, 0)
    assert fresh.backend.calls == []  # type: ignore[attr-defined]
    assert np.array_equal(vectors["2401.00002"], again["2401.00002"])

    papers[1].abstract = "A rewritten abstract."
    db_session.flush()
    _, stats = embed_papers(db_session, fresh, papers)
    assert (stats.reused, stats.encoded) == (2, 1)


def test_embed_papers_embeds_documents_without_the_query_prefix(
    db_session: Session, embedder: Embedder, backend: FakeBackend
):
    PaperRepository(db_session).upsert_many([make_dto(1)])
    embed_papers(db_session, embedder, PaperRepository(db_session).get_by_ids(["2401.00001"]))
    assert backend.encoded == ["Paper number 1. Abstract of paper 1."]


# ================================================================== rank_topic
def test_rank_topic_end_to_end(db_session: Session, embedder: Embedder, backend: FakeBackend):
    seed_topic(db_session, "GRPO", 6, GRPO_QUERIES)

    report = rank_topic("GRPO", db_session, embedder=embedder, config=CONFIG, k=4)

    assert report.topic_slug == "grpo"
    assert report.query_variants == ["GRPO", "Group Relative Policy Optimization"]
    assert [p.rank for p in report.result.papers] == [1, 2, 3, 4]
    assert report.result.stats.pool_size == 6
    assert all(p.paper_id in report.papers for p in report.result.papers)
    assert report.result.stats.dropped_signals["influence"] == "no data"  # no citations stored
    assert (report.embed.encoded, report.embed.reused) == (6, 0)
    # Queries carry the prefix, documents never do, and no arXiv syntax reaches the model.
    prefixed = [t for t in backend.encoded if t.startswith(BGE_QUERY_PREFIX)]
    assert sorted(prefixed) == sorted(
        BGE_QUERY_PREFIX + v for v in ["GRPO", "Group Relative Policy Optimization"]
    )
    assert not any(any(m in t for m in SYNTAX) for t in backend.encoded)
    assert EmbeddingRepository(db_session).count(MODEL) == 6  # cache was committed


def test_a_second_rank_run_reuses_the_embedding_cache_and_gives_the_same_order(
    db_session: Session,
):
    seed_topic(db_session, "GRPO", 6, GRPO_QUERIES)
    first_backend = FakeBackend()
    first = rank_topic(
        "GRPO", db_session, embedder=Embedder(MODEL, backend=first_backend), config=CONFIG
    )

    second_backend = FakeBackend()
    second = rank_topic(
        "GRPO", db_session, embedder=Embedder(MODEL, backend=second_backend), config=CONFIG
    )

    assert (second.embed.encoded, second.embed.reused) == (0, 6)
    assert [t for t in second_backend.encoded if not t.startswith(BGE_QUERY_PREFIX)] == []
    assert [p.paper_id for p in first.result.papers] == [p.paper_id for p in second.result.papers]


def test_rank_topic_requires_an_ingested_topic(db_session: Session, embedder: Embedder):
    with pytest.raises(RankError, match="make ingest"):
        rank_topic("never ingested", db_session, embedder=embedder, config=CONFIG)


def test_rank_topic_requires_a_completed_ingest_with_papers(
    db_session: Session, embedder: Embedder
):
    topics, jobs = TopicRepository(db_session), JobRepository(db_session)
    topic, _ = topics.get_or_create("empty-topic", "empty topic")
    with pytest.raises(RankError, match="no completed ingest"):
        rank_topic("empty topic", db_session, embedder=embedder, config=CONFIG)

    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.update_progress(job, checkpoint={"search": {"paper_ids": ["9999.99999"]}})
    jobs.complete(job)
    db_session.commit()
    with pytest.raises(RankError, match="are in the database"):
        rank_topic("empty topic", db_session, embedder=embedder, config=CONFIG)


def test_rank_topic_reads_only_the_pooled_papers(db_session: Session, embedder: Embedder):
    PaperRepository(db_session).upsert_many([make_dto(50), make_dto(51)])  # not in any pool
    seed_topic(db_session, "dpo", 3)
    report = rank_topic("dpo", db_session, embedder=embedder, config=CONFIG)
    assert set(report.papers) == {"2401.00001", "2401.00002", "2401.00003"}
    assert db_session.get(Paper, "2401.00050") is not None


# ======================================================================= CLI output
def test_cli_renders_a_report_table(db_session: Session, embedder: Embedder):
    from scripts.rank import render

    seed_topic(db_session, "GRPO", 4, GRPO_QUERIES)
    text = render(rank_topic("GRPO", db_session, embedder=embedder, config=CONFIG))

    assert "topic 'grpo'  pool 4  shown 4" in text
    assert "dropped signal: influence (no data)" in text
    assert "weights used:" in text and "citation coverage: 0%" in text
    assert "2401.00001" in text and "Paper number 1" in text
