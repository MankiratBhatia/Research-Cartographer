"""Zero-spend seeding (`app.pipeline.seed_offline`) and the offline providers.

Real stages on a temporary database with a fake embedder; nothing touches the network. The
guarantees under test: no ledger row ever names a real priced model unless a cache miss was
refused (and then nothing was sent), the landscape takes its fallbacks, a re-run sends
nothing, and a changed selection stops before the graph and the landscape.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from scripts.seed_offline import render_seed
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy, InMemoryLedger
from app.llm.pricing import OFFLINE_PREFIX, cost_usd, worst_case_usd
from app.llm.providers.offline import CachedOnlyProvider, OfflineProvider
from app.llm.types import FatalProviderError, LLMRequest, ProviderError, TokenUsage
from app.pipeline.extract import client_factory, extract_topic
from app.pipeline.seed_offline import (
    SeedError,
    SelectionChanged,
    recorded_rank_clock,
    seed_offline_landscape,
)
from app.storage.models import Job, Landscape, LLMCall
from app.storage.repositories import (
    InsightKey,
    InsightRepository,
    JobRepository,
    PaperRepository,
    TopicRepository,
    insight_source_hash,
)
from tests.test_pipeline_landscape import MODEL, POOL, embedder, insight, seed, settings, world

CLOCK = datetime(2026, 11, 14, 7, 44, 45, tzinfo=UTC)


def request(purpose: str = "label") -> LLMRequest:
    return LLMRequest(
        purpose=purpose,
        prompt_version="label_v1",
        model=MODEL,
        system="s",
        user="u",
        schema={},
        max_tokens=10,
        effort="low",
        fixture_key="rag",
    )


def calls_by_model(session: Session) -> dict[str, int]:
    session.expire_all()
    rows = session.execute(select(LLMCall.model, func.count()).group_by(LLMCall.model))
    return dict(rows.all())


def landscapes(session: Session) -> int:
    session.expire_all()
    return int(session.scalar(select(func.count()).select_from(Landscape)) or 0)


def cache_pool(session: Session) -> None:
    """An ok insight for every pooled paper, under the real model's cache key."""
    papers, repo = PaperRepository(session), InsightRepository(session)
    for n, pid in enumerate(POOL, start=1):
        paper = papers.get_by_ids([pid])[0]
        repo.save_ok(
            InsightKey(pid, "extract_v3", MODEL),
            insight_source_hash(paper.title, paper.abstract),
            insight(n),
            input_tokens=1,
            output_tokens=1,
        )
    session.commit()


async def old_world(session: Session, tmp_path: Path) -> Job:
    """A topic whose latest extraction has a rank checkpoint written before roles existed
    (as `data/app.db`'s `rag` has), ranked at CLOCK, with every insight cached."""
    seed(session)
    cache_pool(session)
    await extract_topic(
        "rag",
        session,
        settings=settings(tmp_path),
        make_client=client_factory(CachedOnlyProvider(), settings(tmp_path)),
        embedder=embedder(),
        now=CLOCK,
    )
    topic = TopicRepository(session).get_by_slug("rag")
    assert topic is not None
    job = JobRepository(session).latest_complete(topic.id)
    assert job is not None
    checkpoint = dict(job.checkpoint)
    checkpoint["rank"] = {
        "selected": [
            {"paper_id": e["paper_id"], "score": e["score"]} for e in checkpoint["rank"]["selected"]
        ]
    }
    job.checkpoint = checkpoint
    job.started_at = CLOCK
    session.commit()
    return job


# --------------------------------------------------------------------------- the providers
async def test_the_offline_provider_refuses_and_costs_a_known_zero() -> None:
    provider = OfflineProvider()
    reply = await provider.send(request())
    assert reply.stop_reason == "refusal" and reply.text == ""
    identity = provider.ledger_model(MODEL)
    assert identity == f"{OFFLINE_PREFIX}{MODEL}"
    assert cost_usd(identity, TokenUsage(10_000, 10_000)) == 0.0
    assert worst_case_usd(identity, 1_000_000, 8192) == 0.0
    assert worst_case_usd(MODEL, 1000, 8192) > 0.0  # the real model is still priced


async def test_the_cached_only_provider_never_answers() -> None:
    provider = CachedOnlyProvider()
    assert provider.ledger_model(MODEL) == MODEL  # the insight cache key
    with pytest.raises(ProviderError) as raised:
        await provider.send(request("extract"))
    assert raised.value.retryable is False
    assert provider.refused == ["rag"]


async def test_a_cached_only_request_is_fatal_through_the_client() -> None:
    ledger = InMemoryLedger(BudgetPolicy(max_requests=5, max_cost_inr=100.0, usd_to_inr=80.0))
    client = LLMClient(CachedOnlyProvider(), ledger, concurrency=1)
    with pytest.raises(FatalProviderError):
        await client.complete_json(request("extract"), lambda text: text)


# ---------------------------------------------------------------------------- seeding
async def test_an_old_checkpoint_is_replayed_then_seeded_with_no_real_request(
    db_session: Session, tmp_path: Path
) -> None:
    await old_world(db_session, tmp_path)
    before = calls_by_model(db_session)
    assert recorded_rank_clock(db_session, JobRepository(db_session).latest_complete(1)) == CLOCK  # type: ignore[arg-type]

    report = await seed_offline_landscape(
        "rag", db_session, settings=settings(tmp_path), embedder=embedder()
    )

    assert report.replayed and report.clock == CLOCK and report.graph_built
    assert not report.landscape.reused and report.landscape.version == 1
    assert report.landscape.cost_inr == 0.0
    added = {m: n - before.get(m, 0) for m, n in calls_by_model(db_session).items()}
    assert {m for m, n in added.items() if n} == {f"{OFFLINE_PREFIX}{MODEL}"}
    assert report.requests_by_model == {f"{OFFLINE_PREFIX}{MODEL}": added[f"offline/{MODEL}"]}
    dto = report.landscape.dto
    assert all(theme.label_source == "fallback" for theme in dto.themes)
    assert dto.overview_source == "template"
    statement = dto.coverage["statement"]
    assert "theme labels and overview are deterministic fallbacks" in statement
    assert "label_v1" not in statement and "overview_v1" not in statement
    assert dto.provenance.landscape_model == MODEL
    assert landscapes(db_session) == 1
    assert "ZERO-SPEND SEED" in render_seed(report)


async def test_a_second_seed_reuses_the_landscape_and_sends_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    await old_world(db_session, tmp_path)
    first = await seed_offline_landscape(
        "rag", db_session, settings=settings(tmp_path), embedder=embedder()
    )
    calls = calls_by_model(db_session)
    again = await seed_offline_landscape(
        "rag", db_session, settings=settings(tmp_path), embedder=embedder()
    )
    assert not again.replayed and not again.graph_built
    assert again.landscape.reused and again.landscape.landscape_id == first.landscape.landscape_id
    assert again.requests_by_model == {} and calls_by_model(db_session) == calls


async def test_a_changed_selection_stops_before_the_graph_and_the_landscape(
    db_session: Session, tmp_path: Path
) -> None:
    job = await old_world(db_session, tmp_path)
    checkpoint = dict(job.checkpoint)
    checkpoint["rank"] = {"selected": checkpoint["rank"]["selected"][:-1]}  # one paper fewer
    job.checkpoint = checkpoint
    db_session.commit()
    jobs_before = db_session.scalar(select(func.count()).select_from(Job))
    for _ in range(2):  # a second run must not build on a changed selection either
        with pytest.raises(SelectionChanged):
            await seed_offline_landscape(
                "rag", db_session, settings=settings(tmp_path), embedder=embedder()
            )
        db_session.expire_all()
        assert db_session.scalar(select(func.count()).select_from(Job)) == jobs_before
        latest = JobRepository(db_session).latest_complete(job.topic_id)
        assert latest is not None and latest.id == job.id
    assert landscapes(db_session) == 0
    assert calls_by_model(db_session) == {}


async def test_a_cache_miss_fails_without_sending_or_building(
    db_session: Session, tmp_path: Path
) -> None:
    job = await old_world(db_session, tmp_path)
    before = calls_by_model(db_session)
    # A changed abstract makes that paper's cached insight stale, so it would need a request.
    paper = PaperRepository(db_session).get_by_ids([POOL[0]])[0]
    paper.abstract = paper.abstract + " Revised."
    db_session.commit()
    with pytest.raises(FatalProviderError):
        await seed_offline_landscape(
            "rag", db_session, settings=settings(tmp_path), embedder=embedder()
        )
    db_session.rollback()
    assert landscapes(db_session) == 0
    added = {m: n - before.get(m, 0) for m, n in calls_by_model(db_session).items()}
    # The refused request leaves its reserved ledger slot (nothing was sent), at no cost.
    assert {m for m, n in added.items() if n} == {MODEL}
    db_session.expire_all()
    refused = db_session.scalars(select(LLMCall).where(LLMCall.model == MODEL)).all()
    assert refused and all(not c.cost_usd and c.status != "ok" for c in refused)
    assert JobRepository(db_session).latest_complete(job.topic_id).id == job.id  # type: ignore[union-attr]


async def test_a_current_checkpoint_needs_no_replay(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)  # roles present, graph built
    report = await seed_offline_landscape(
        "rag", db_session, settings=settings(tmp_path), embedder=embedder()
    )
    assert not report.replayed and not report.graph_built
    assert set(report.requests_by_model) == {f"{OFFLINE_PREFIX}{MODEL}"}


async def test_a_topic_without_an_extraction_is_refused(
    db_session: Session, tmp_path: Path
) -> None:
    with pytest.raises(SeedError, match="not been ingested"):
        await seed_offline_landscape("rag", db_session, settings=settings(tmp_path))
    topics, jobs = TopicRepository(db_session), JobRepository(db_session)
    topic, _ = topics.get_or_create("rag", "RAG", ["q"])
    ingest = jobs.create(topic.id)
    jobs.start(ingest)
    jobs.update_progress(ingest, checkpoint={"search": {"paper_ids": ["2401.00001"]}})
    jobs.complete(ingest)
    db_session.commit()
    with pytest.raises(SeedError, match="no completed extraction"):
        await seed_offline_landscape("rag", db_session, settings=settings(tmp_path))
    assert calls_by_model(db_session) == {}


async def test_fixture_mode_and_an_api_key_are_ignored(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    config = settings(
        tmp_path,
        use_llm_fixtures=True,
        anthropic_api_key="sk-ant-not-used",
        llm_fixtures_dir=tmp_path,
    )
    report = await seed_offline_landscape("rag", db_session, settings=config, embedder=embedder())
    assert set(report.requests_by_model) == {f"{OFFLINE_PREFIX}{MODEL}"}


# ---------------------------------------------------- free prefixes (security review, CP5)
def test_the_free_prefixes_are_pinned_equal() -> None:
    from app.config import FREE_MODEL_PREFIXES
    from app.llm import pricing

    assert pricing._FREE_PREFIXES == FREE_MODEL_PREFIXES


@pytest.mark.parametrize("field", ["extraction_model", "landscape_model", "narrative_model"])
@pytest.mark.parametrize("prefix", ["fixture/", "offline/"])
def test_a_configured_model_may_not_carry_a_free_prefix(
    tmp_path: Path, field: str, prefix: str
) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="may not start with"):
        settings(tmp_path, **{field: f"{prefix}{MODEL}"})
