"""Stage 2 of the pipeline: rank a topic's stored candidate pool.

Like `ingest`, this is a wiring layer: it reads papers from storage, embeds them with the
ML layer (reusing the `paper_embeddings` cache), and hands plain data to the ranker. The
ranker and embedder never see the database.

The candidate pool is the paper list that the topic's latest completed ingest job saved in
its checkpoint, unless the caller passes the ids itself (a job ranking what its own search
stage found, so a later ingest of the same topic cannot change its pool). Query variants are
the topic's natural-language phrasings only: the stored arXiv query strings
(`abs:"..." AND (cat:...)`) are search syntax, not meaning, and are never embedded.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import structlog
from sqlalchemy.orm import Session

from app.core.topic import expand_topic
from app.ml.embedder import Embedder, get_embedder, paper_text, text_hash
from app.ranking.config import RankingConfig, load_ranking_config
from app.ranking.models import Candidate, RankResult
from app.ranking.ranker import Ranker
from app.storage.models import Paper, Topic
from app.storage.repositories import (
    EmbeddingRecord,
    EmbeddingRepository,
    JobRepository,
    PaperRepository,
    TopicRepository,
)

log = structlog.get_logger(__name__)

# Phrases inside stored arXiv queries, e.g. abs:"Group Relative Policy Optimization".
# Only the quoted text is natural language; the surrounding syntax is discarded.
_QUOTED_ABS_PHRASE = re.compile(r'abs:"([^"]+)"')


class RankError(Exception):
    """The topic cannot be ranked (not ingested yet, or its pool is empty)."""


@dataclass(frozen=True)
class EmbedStats:
    total: int
    reused: int  # served from the paper_embeddings cache
    encoded: int  # newly embedded this run


@dataclass(frozen=True)
class RankReport:
    topic_slug: str
    query_variants: list[str]
    result: RankResult
    papers: dict[str, Paper]
    embed: EmbedStats
    embed_seconds: float
    rank_seconds: float


def query_variants(topic_text: str, stored_queries: Sequence[str] = ()) -> list[str]:
    """Natural-language phrasings of a topic: the topic, its aliases, and learned long forms.

    Learned expansions (acronym definitions mined from abstracts at ingest time) survive
    only as quoted phrases inside the stored arXiv queries, so those phrases are recovered
    here; the query syntax around them is dropped.
    """
    expanded = expand_topic(topic_text)
    raw = [*expanded.phrases]
    if expanded.acronym:
        raw.append(expanded.acronym)
    for query in stored_queries:
        raw.extend(_QUOTED_ABS_PHRASE.findall(query))

    seen: set[str] = set()
    variants: list[str] = []
    for phrase in raw:
        cleaned = " ".join(phrase.split())
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            variants.append(cleaned)
    return variants


def embed_papers(
    session: Session, embedder: Embedder, papers: Sequence[Paper]
) -> tuple[dict[str, np.ndarray], EmbedStats]:
    """Vectors for `papers`, embedding only what the cache cannot supply. Does not commit."""
    texts = {p.id: paper_text(p.title, p.abstract) for p in papers}
    hashes = {pid: text_hash(text) for pid, text in texts.items()}
    repo = EmbeddingRepository(session)
    vectors = repo.get_current(embedder.model_name, hashes)
    reused = len(vectors)

    missing = [pid for pid in texts if pid not in vectors]
    if missing:
        fresh = embedder.encode([texts[pid] for pid in missing])
        vectors.update(dict(zip(missing, fresh, strict=True)))
        repo.upsert_many(
            embedder.model_name,
            (EmbeddingRecord(pid, hashes[pid], vectors[pid]) for pid in missing),
        )
    return vectors, EmbedStats(total=len(texts), reused=reused, encoded=len(missing))


@dataclass(frozen=True)
class StoredPool:
    """A topic's candidate pool as stored by its latest completed ingest. No model involved."""

    topic: Topic
    arxiv_order: list[str]  # ids in the order the search returned them
    papers: list[Paper]  # sorted by id, so downstream work is deterministic


def stored_pool(
    session: Session, topic_text: str, *, pool_ids: Sequence[str] | None = None
) -> StoredPool:
    """The topic's pool: `pool_ids` when given (a job ranking the papers its own search
    stage found), else the papers of the topic's latest completed job's `search` checkpoint.
    """
    expanded = expand_topic(topic_text)
    topic = TopicRepository(session).get_by_slug(expanded.slug)
    if topic is None:
        raise RankError(f"topic '{expanded.slug}' has not been ingested; run `make ingest` first")
    ids: list[str]
    if pool_ids is not None:
        ids = list(pool_ids)
        if not ids:
            raise RankError(f"topic '{expanded.slug}': the job's search found no papers")
    else:
        job = JobRepository(session).latest_complete(topic.id)
        ids = job.checkpoint.get("search", {}).get("paper_ids", []) if job else []
        if not ids:
            raise RankError(f"topic '{expanded.slug}' has no completed ingest with papers")

    papers = sorted(PaperRepository(session).get_by_ids(ids), key=lambda p: p.id)
    if not papers:
        raise RankError(f"none of the {len(ids)} pooled papers are in the database")
    return StoredPool(topic, ids, papers)


def rank_topic(
    topic_text: str,
    session: Session,
    *,
    embedder: Embedder | None = None,
    config: RankingConfig | None = None,
    k: int | None = None,
    now: datetime | None = None,
    pool_ids: Sequence[str] | None = None,
) -> RankReport:
    """Rank the stored candidate pool for `topic_text`. Commits the embedding cache only.

    `pool_ids` ranks exactly those papers (see `stored_pool`); by default the pool is the
    one the topic's latest completed job recorded.
    """
    pool = stored_pool(session, topic_text, pool_ids=pool_ids)
    topic, papers = pool.topic, pool.papers
    embedder = embedder or get_embedder()
    started = time.monotonic()
    vectors, stats = embed_papers(session, embedder, papers)
    variants = query_variants(topic_text, topic.expanded_queries)
    query_vectors = embedder.encode(variants, is_query=True)
    session.commit()  # the embedding cache; nothing else was written
    embedded_at = time.monotonic()

    candidates = [
        Candidate(
            id=p.id,
            title=p.title,
            abstract=p.abstract,
            published_at=p.published_at,
            citation_count=p.citation_count,
            vector=vectors[p.id],
        )
        for p in papers
    ]
    result = Ranker(config or load_ranking_config()).rank(
        variants, query_vectors, candidates, now=now, k=k
    )
    done = time.monotonic()
    log.info(
        "rank_done",
        topic=topic.slug,
        pool=len(papers),
        selected=len(result.papers),
        dropped=list(result.stats.dropped_signals),
        encoded=stats.encoded,
    )
    return RankReport(
        topic_slug=topic.slug,
        query_variants=variants,
        result=result,
        papers={p.id: p for p in papers},
        embed=stats,
        embed_seconds=embedded_at - started,
        rank_seconds=done - embedded_at,
    )
