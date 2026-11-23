"""Zero-spend landscape seeding (Development Mode): `make seed-offline TOPIC="rag"`.

Builds a real, stored landscape for a topic whose papers were ALREADY extracted, without
sending any request to a model provider:

1. **Extraction replay, only when needed.** A rank checkpoint written before paper roles
   existed is refused by the landscape stage. It is rebuilt by re-running `extract_topic`
   with the ranking clock set to the time the recorded ranking ran (recency depends on the
   clock) and with `CachedOnlyProvider`: every insight must be a cache hit, and a request for
   any paper without one fails the job as fatal instead of being sent. First the stored pool
   is ranked at that clock WITHOUT a job (`rank_topic` writes only the embedding cache); if
   the selection is not the recorded one as a set, seeding stops before any job exists
   (`SelectionChanged`), so a later run cannot build on a changed selection either. The
   replay's own selection is checked again afterwards.
2. **Graph**, when the topic's latest completed job carries no `graph` checkpoint.
3. **Landscape** with `OfflineProvider`, which refuses every request: the stage takes its
   deterministic fallbacks (plain-concept labels, the template overview) and records them in
   `coverage.llm`. Its requests are recorded under `offline/<model>` at a known cost of 0.
   With unchanged inputs a re-run reuses the stored landscape and sends nothing.

The real provider is never built here, whatever the settings say (`USE_LLM_FIXTURES` and the
API key are ignored). A landscape built here is current for its topic. In Generation Mode,
`POST /api/landscapes` returns it as cached until `force_refresh` (a whole paid job), while
`make landscape` rebuilds and pays even without `FORCE=1`, because the re-run key includes the
provider's ledger identity (`offline/<model>` here).
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import expand_topic
from app.llm.providers.offline import CachedOnlyProvider, OfflineProvider
from app.logging_conf import get_logger
from app.ml.embedder import Embedder
from app.pipeline.extract import client_factory, extract_topic
from app.pipeline.graph import build_topic_graph
from app.pipeline.landscape import LandscapeReport, build_landscape
from app.pipeline.rank import rank_topic
from app.storage.models import Job, LLMCall
from app.storage.repositories import JobRepository, TopicRepository

log = get_logger(__name__)


class SeedError(Exception):
    """The topic cannot be seeded at zero spend. No job, insight, graph or landscape was
    written (the embedding cache may have been)."""


class SelectionChanged(SeedError):
    """The replayed ranking selected other papers than the recorded one."""


@dataclass
class SeedReport:
    topic_slug: str
    replayed: bool  # the extraction was re-run from its cached insights
    clock: datetime | None  # the ranking clock of the replay
    graph_built: bool
    landscape: LandscapeReport
    requests_by_model: dict[str, int] = field(default_factory=dict)  # ledger rows added
    order_changed: bool = False  # same papers, another rank order


def _ledger_counts(session: Session) -> Counter[str]:
    rows = session.execute(select(LLMCall.model, func.count()).group_by(LLMCall.model))
    return Counter(dict(rows.all()))


def _selected(job: Job) -> list[dict[str, object]]:
    rank = job.checkpoint.get("rank")
    selected = rank.get("selected") if isinstance(rank, dict) else None
    return selected if isinstance(selected, list) else []


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _same_selection(slug: str, recorded: list[str], new: list[str]) -> None:
    if set(new) != set(recorded):
        raise SelectionChanged(
            f"topic '{slug}': ranking at the recorded clock selects other papers (added "
            f"{sorted(set(new) - set(recorded))}, dropped {sorted(set(recorded) - set(new))})"
        )


def recorded_rank_clock(session: Session, job: Job) -> datetime | None:
    """When `job`'s ranking ran: the start of the job that produced its rank checkpoint."""
    rank = job.checkpoint.get("rank")
    source_id = rank.get("source_job_id") if isinstance(rank, dict) else None
    source = session.get(Job, uuid.UUID(str(source_id))) if source_id else job
    return _aware(source.started_at) if source is not None else None


async def seed_offline_landscape(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    force: bool = False,
) -> SeedReport:
    """Replay (if needed), graph (if needed) and build the topic's landscape offline."""
    settings = (settings or get_settings()).model_copy(update={"use_llm_fixtures": False})
    slug = expand_topic(topic_text).slug
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise SeedError(f"topic '{slug}' has not been ingested")
    jobs = JobRepository(session)
    latest = jobs.latest_complete(topic.id)
    if latest is None or "extract" not in latest.checkpoint or not _selected(latest):
        raise SeedError(
            f"topic '{slug}' has no completed extraction; seeding cannot extract at zero "
            "spend (a real extraction calls the model)"
        )
    before = _ledger_counts(session)
    session.commit()  # end the read transaction before the stages open their own

    replayed, clock, order_changed = False, None, False
    if any("role" not in entry for entry in _selected(latest)):
        recorded = [str(e["paper_id"]) for e in _selected(latest)]
        clock = recorded_rank_clock(session, latest)
        if clock is None:
            raise SeedError(f"topic '{slug}': the recorded ranking has no start time")
        pool_ids = [str(p) for p in latest.checkpoint.get("search", {}).get("paper_ids") or []]
        dry = rank_topic(topic_text, session, embedder=embedder, now=clock, pool_ids=pool_ids)
        _same_selection(slug, recorded, [p.paper_id for p in dry.result.papers])
        provider = CachedOnlyProvider()
        await extract_topic(
            topic_text,
            session,
            settings=settings,
            make_client=client_factory(provider, settings),
            embedder=embedder,
            now=clock,
        )
        replayed = True
        latest = jobs.latest_complete(topic.id)
        new = [str(e["paper_id"]) for e in _selected(latest)] if latest else []
        _same_selection(slug, recorded, new)  # the same ranking as the dry run: cannot differ
        order_changed = new != recorded
        session.commit()

    graph_built = False
    if latest is None or "graph" not in latest.checkpoint:
        build_topic_graph(topic_text, session, settings=settings, embedder=embedder)
        graph_built = True

    report = await build_landscape(
        topic_text,
        session,
        settings=settings,
        make_client=client_factory(OfflineProvider(), settings),
        embedder=embedder,
        force=force,
    )
    added = _ledger_counts(session) - before
    session.commit()
    log.info(
        "landscape_seeded_offline",
        topic=slug,
        replayed=replayed,
        graph_built=graph_built,
        reused=report.reused,
        requests=dict(added),
    )
    return SeedReport(
        topic_slug=slug,
        replayed=replayed,
        clock=clock,
        graph_built=graph_built,
        landscape=report,
        requests_by_model=dict(added),
        order_changed=order_changed,
    )
