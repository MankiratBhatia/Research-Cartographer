"""Input snapshots for Phase 6 (docs/EVALUATION_PROTOCOL_PHASE_6.md, sections 2.1 and 5).

A snapshot is a copy of a recorded database under `data/eval/phase6/<split>/<name>/`, made
through a read-only connection (`eval.our_topics.copy_database`, which refuses `data/app.db` and
any path outside the evaluation root) and then prepared offline for the landscape stage:

1. **Extraction replay.** Older rank checkpoints (Phase 4's runs) hold only `paper_id` and
   `score`; the landscape stage needs `rank`, `role` and `breakdown` too. Each topic, in the
   frame's order, is re-run through `extract_topic` with `ExtractionReplayProvider`: every
   recorded insight is a cache hit, so no request is made and no money is spent, and any
   request at all is refused as fatal (the job fails; nothing is invented).
2. **Clock and selection check.** `extract_topic` re-ranks, and recency depends on the clock,
   so the replay passes `now` = `jobs.started_at` of the source job (the latest completed job
   with `rank` and `extract` checkpoints, whose ranking that checkpoint holds; naive values are
   read as UTC). The ranking ran a few seconds after that time, so scores can still differ in
   the last digits: the replay is accepted for a topic only if its new selection is the
   recorded one, as a set; a changed order is recorded. A changed set means the topic cannot be
   prepared faithfully: it is listed as `selection_changed`, never repaired.
3. **Graphs**, built in the same order with one shared concept set (as Phase 5 did).

The manifest records the sha256 of the original file (read-only), of the copy as made, and of
the prepared copy, with every topic's outcome. A snapshot is never overwritten.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.ml.embedder import Embedder
from app.storage.db import make_engine
from app.storage.models import Job
from eval.landscape_checks import capture_inputs, db_state
from eval.landscape_providers import ExtractionReplayProvider, client_factory
from eval.our_topics import copy_database
from eval.topic_runner import EVAL_ROOT, LIVE_DATABASE, EvalSafetyError

PHASE6_ROOT = EVAL_ROOT / "phase6"
MANIFEST = "manifest.json"
ORIGINAL_COPY = "copy.db"  # the copy as made, never written to again
PREPARED = "prepared.db"  # the copy after replay and graphs: every scoring run copies this


@dataclass(frozen=True)
class SnapshotTopic:
    id: str  # the frame's topic id (or the slug for the app copy)
    text: str
    group: str  # in_scope | out_of_scope | too_few | no_papers | development


@dataclass
class PreparedTopic:
    id: str
    text: str
    slug: str | None
    outcome: str  # prepared | no_extraction | replay_failed | selection_changed | graph_failed
    detail: str = ""
    recorded_selection: int = 0
    replayed_selection: int = 0
    order_changed: bool = False
    replay_requests: int = 0  # must be 0
    usable: int | None = None
    clock: str | None = None  # the `now` passed to the replay (the source job's started_at)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def make_snapshot(
    original: Path,
    directory: Path,
    *,
    source: str,
    root: Path = EVAL_ROOT,
) -> dict[str, Any]:
    """Copy `original` into `directory` (which must not exist) and record its hashes."""
    if original.resolve() == LIVE_DATABASE.resolve():
        raise EvalSafetyError("refusing the live database: the main session supplies a copy")
    if directory.exists():
        raise EvalSafetyError(f"{directory} exists: a snapshot is never overwritten")
    if not original.is_file():
        raise EvalSafetyError(f"{original} does not exist")
    before = sha256(original)
    copy_database(original, directory / ORIGINAL_COPY, root=root)
    if sha256(original) != before:
        raise EvalSafetyError(f"{original} changed while it was copied")
    manifest = {
        "source": source,
        "original": str(original),
        "original_sha256": before,
        "copy_sha256": sha256(directory / ORIGINAL_COPY),
        "made_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    _write(directory / MANIFEST, manifest)
    return manifest


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def copy_file(source: Path, target: Path, *, root: Path = EVAL_ROOT) -> None:
    """A byte copy of an evaluation database, inside the evaluation root, never overwriting."""
    if not target.resolve().is_relative_to(root.resolve()):
        raise EvalSafetyError(f"{target} is outside {root}")
    if target.exists():
        raise EvalSafetyError(f"{target} exists: it is never overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())


async def prepare_snapshot(
    directory: Path,
    topics: Sequence[SnapshotTopic],
    *,
    settings: Settings,
    embedder: Embedder,
    root: Path = EVAL_ROOT,
) -> list[PreparedTopic]:
    """Replay every topic's extraction and build its graph, in order, on a copy of the
    snapshot (`prepared.db`); record each outcome in the manifest."""
    from app.core.topic import expand_topic
    from app.pipeline.extract import extract_topic
    from app.pipeline.graph import build_topic_graph

    manifest_path = directory / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if "prepared" in manifest:
        raise EvalSafetyError(f"{directory} is already prepared")
    prepared = directory / PREPARED
    copy_file(directory / ORIGINAL_COPY, prepared, root=root)
    url = f"sqlite:///{prepared.resolve()}"
    run_settings = settings.model_copy(
        update={
            "database_url": url,
            "data_dir": directory / "data",
            "use_llm_fixtures": False,
        }
    )
    engine = make_engine(url)
    outcomes: list[PreparedTopic] = []
    try:
        with Session(engine) as session:
            for topic in topics:
                slug = expand_topic(topic.text).slug
                outcomes.append(
                    await _prepare_one(
                        session,
                        topic,
                        slug,
                        run_settings,
                        embedder,
                        extract_topic,
                        build_topic_graph,
                    )
                )
    finally:
        engine.dispose()
    manifest["prepared"] = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "sha256": sha256(prepared),
        "order": [t.id for t in topics],
        "topics": [asdict(o) for o in outcomes],
    }
    _write(manifest_path, manifest)
    return outcomes


def recorded_clock(session: Session, job_id: str) -> datetime | None:
    """The source job's `started_at`, as an aware UTC time (SQLite returns naive values)."""
    job = session.get(Job, uuid.UUID(job_id))
    if job is None or job.started_at is None:
        return None
    started = job.started_at
    return started if started.tzinfo else started.replace(tzinfo=UTC)


async def _prepare_one(
    session: Session,
    topic: SnapshotTopic,
    slug: str,
    settings: Settings,
    embedder: Embedder,
    extract_topic: Any,
    build_topic_graph: Any,
) -> PreparedTopic:
    before = capture_inputs(session, slug)
    if before is None:
        return PreparedTopic(topic.id, topic.text, slug, "no_extraction", "no completed extraction")
    out = PreparedTopic(topic.id, topic.text, slug, "prepared")
    out.recorded_selection = len(before.selected)
    calls = db_state(session, before.topic_id).llm_calls
    now = recorded_clock(session, before.source_job_id)
    out.clock = now.isoformat() if now else None
    provider = ExtractionReplayProvider()
    try:
        await extract_topic(
            topic.text,
            session,
            settings=settings,
            make_client=client_factory(provider),
            embedder=embedder,
            now=now,
        )
    except Exception as exc:  # noqa: BLE001 - recorded with the topic, never repaired
        session.rollback()
        out.outcome = "replay_failed"
        out.detail = f"{type(exc).__name__}: {exc}; refused {provider.refused}"
        out.replay_requests = db_state(session, before.topic_id).llm_calls - calls
        return out
    after = capture_inputs(session, slug)
    out.replay_requests = db_state(session, before.topic_id).llm_calls - calls
    if after is None:
        out.outcome, out.detail = "replay_failed", "no extraction after the replay"
        return out
    out.replayed_selection = len(after.selected)
    old = [p.paper_id for p in before.selected]
    new = [p.paper_id for p in after.selected]
    out.order_changed = old != new
    out.usable = len(after.usable)
    if set(old) != set(new):
        out.outcome = "selection_changed"
        out.detail = f"added {sorted(set(new) - set(old))}, dropped {sorted(set(old) - set(new))}"
        return out
    try:
        build_topic_graph(topic.text, session, settings=settings, embedder=embedder)
    except Exception as exc:  # noqa: BLE001 - recorded with the topic
        session.rollback()
        out.outcome, out.detail = "graph_failed", f"{type(exc).__name__}: {exc}"
    return out


def prepared_topics(directory: Path) -> list[PreparedTopic]:
    manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    if "prepared" not in manifest:
        raise EvalSafetyError(f"{directory} has not been prepared")
    return [PreparedTopic(**t) for t in manifest["prepared"]["topics"]]
