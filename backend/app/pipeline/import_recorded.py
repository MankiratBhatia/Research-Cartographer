"""Import already-extracted topics from a recorded development run (Development Mode).

`make import-recorded SOURCE=data/eval/runs/pilot-3` copies, for every topic of the source
database that has a completed extraction: the topic, its pooled papers with their authors and
stored embeddings, the insights its extract checkpoint names with their evidence spans, and two
completed jobs (the ingest job's `search` checkpoint; the extract job's `search`, `rank` and
`extract` checkpoints, with topic and insight ids remapped and an `import` record of where they
came from). The extract job keeps its recorded `started_at`, which is the ranking clock that
`make seed-offline` replays at. Nothing is extracted, nothing is sent to a model, and no
`llm_calls` row is copied: those requests were paid from the evaluation's own budget, and the
`import` record names the source instead. Concepts and graph edges are not copied either; the
graph is rebuilt here by the graph stage.

The held-out and Phase 6 refusals below are path-based: they guard against mistakes, and a
copy of held-out data saved under another name would not be recognised.

Safety: the source is opened read-only (an SQLite `mode=ro` URI) and read through table
reflection, so a source at an older schema revision works. Refused as sources: the target
database itself, any path under `data/eval/phase6/`, and any path with a `test-1` component
(held-out data). A topic slug or a paper id already in the target refuses the whole import
before anything is written, and everything is written in one transaction.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, MetaData, Table, create_engine, select
from sqlalchemy.orm import Session

from app.config import REPO_ROOT
from app.logging_conf import get_logger
from app.storage.models import Job
from app.storage.repositories import JobRepository

log = get_logger(__name__)

HELD_OUT_PARTS = frozenset({"test-1"})
PHASE6_ROOT = REPO_ROOT / "data" / "eval" / "phase6"
_TABLES = (
    "topics",
    "papers",
    "authors",
    "paper_authors",
    "paper_embeddings",
    "insights",
    "evidence_spans",
    "jobs",
)


class RecordedImportError(Exception):
    """The import was refused; nothing was written."""


@dataclass
class ImportedTopic:
    slug: str
    topic_id: int
    papers: int
    insights: int
    spans: int
    embeddings: int
    source_extract_job_id: str
    extract_job_id: uuid.UUID
    ranked_at: datetime | None


@dataclass
class ImportReport:
    source: Path
    source_sha256: str
    topics: list[ImportedTopic] = field(default_factory=list)
    authors_added: int = 0


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_source(source: Path, target: Path | None) -> Path:
    """The resolved source path, or `RecordedImportError` if it may not be imported."""
    resolved = source.resolve()
    if not resolved.is_file():
        raise RecordedImportError(f"no database file at {source}")
    if HELD_OUT_PARTS & set(resolved.parts):
        raise RecordedImportError("held-out evaluation data (test-1) is never imported")
    if resolved.is_relative_to(PHASE6_ROOT.resolve()):
        raise RecordedImportError(
            "Phase 6 evaluation snapshots (data/eval/phase6) are not imported"
        )
    if target is not None and target.exists() and resolved.samefile(target):
        raise RecordedImportError("the source is the target database")
    return resolved


def _aware(moment: Any) -> datetime | None:
    if not isinstance(moment, datetime):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _row(row: Any, table: Table, *, drop: Sequence[str] = ()) -> dict[str, Any]:
    """A source row as a dict over the target table's columns (unknown columns dropped)."""
    values = dict(row) if isinstance(row, Mapping) else dict(row._mapping)
    return {
        c.name: values[c.name] for c in table.columns if c.name in values and c.name not in drop
    }


def _insert(conn: Connection, table: Table, values: dict[str, Any]) -> int:
    """Insert one row and return its new integer primary key."""
    key = conn.execute(table.insert().values(values)).inserted_primary_key
    if key is None or key[0] is None:
        raise RecordedImportError(f"no primary key was returned for a new {table.name} row")
    return int(key[0])


def _uuid(value: Any) -> str:
    return uuid.UUID(str(value)).hex


@dataclass(frozen=True)
class _SourceTopic:
    row: Mapping[str, Any]
    ingest: Mapping[str, Any]
    extract: Mapping[str, Any]
    checkpoint: dict[str, Any]


def _source_topics(conn: Connection, src: dict[str, Table]) -> list[_SourceTopic]:
    topics, jobs = src["topics"], src["jobs"]
    out = []
    for topic in conn.execute(select(topics).order_by(topics.c.id)).mappings():
        # Newest first, in `JobRepository.latest_complete`'s order: the extraction imported is
        # the one the source's own stages would read.
        rows = conn.execute(
            select(jobs)
            .where(jobs.c.topic_id == topic["id"], jobs.c.status == "complete")
            .order_by(jobs.c.finished_at.desc(), jobs.c.started_at.desc())
        ).mappings()
        complete = [dict(r) for r in rows]
        extracts = [j for j in complete if {"rank", "extract"} <= set(j["checkpoint"] or {})]
        if not extracts:
            continue
        extract = extracts[0]
        checkpoint = dict(extract["checkpoint"])
        if not checkpoint.get("rank", {}).get("selected"):
            continue
        # The ingest job its search checkpoint names, else the newest search-only job.
        named = str(checkpoint.get("search", {}).get("source_job_id") or "")
        ingests = [j for j in complete if set(j["checkpoint"] or {}) == {"search"}]
        ingest = next((j for j in ingests if named and _uuid(j["id"]) == _uuid(named)), None)
        ingest = ingest or (ingests[0] if ingests else None)
        if ingest is None:
            continue
        out.append(_SourceTopic(dict(topic), ingest, extract, checkpoint))
    return out


def import_recorded_topics(
    source: Path, session: Session, *, slugs: Sequence[str] | None = None
) -> ImportReport:
    """Copy every extracted topic of `source` (or only `slugs`) into `session`'s database."""
    target_db = session.get_bind().engine.url.database
    resolved = check_source(source, Path(target_db) if target_db else None)
    report = ImportReport(source=resolved, source_sha256=file_sha256(resolved))
    engine = create_engine(f"sqlite:///file:{resolved}?mode=ro&uri=true")
    try:
        with engine.connect() as conn:
            src_meta = MetaData()
            src_meta.reflect(conn, only=_TABLES)
            src = {name: src_meta.tables[name] for name in _TABLES}
            chosen = [
                t for t in _source_topics(conn, src) if slugs is None or t.row["slug"] in slugs
            ]
            if slugs is not None and {t.row["slug"] for t in chosen} != set(slugs):
                missing = sorted(set(slugs) - {t.row["slug"] for t in chosen})
                raise RecordedImportError(f"no extracted topic named {missing} in the source")
            if not chosen:
                raise RecordedImportError("the source has no topic with a completed extraction")
            _copy(conn, src, chosen, session, report)
    except BaseException:
        session.rollback()
        raise
    finally:
        engine.dispose()
    session.commit()
    log.info(
        "recorded_topics_imported",
        source=str(resolved),
        topics=[t.slug for t in report.topics],
        authors_added=report.authors_added,
    )
    return report


def _copy(
    conn: Connection,
    src: dict[str, Table],
    chosen: list[_SourceTopic],
    session: Session,
    report: ImportReport,
) -> None:
    out = session.connection()
    dst_meta = MetaData()
    dst_meta.reflect(out, only=_TABLES)
    dst = {name: dst_meta.tables[name] for name in _TABLES}

    slugs = [t.row["slug"] for t in chosen]
    taken = out.execute(select(dst["topics"].c.slug).where(dst["topics"].c.slug.in_(slugs)))
    if clash := sorted(r[0] for r in taken):
        raise RecordedImportError(f"topics already in the target: {clash}")
    pools = {t.row["slug"]: [str(p) for p in t.checkpoint["search"]["paper_ids"]] for t in chosen}
    all_papers = sorted({p for pool in pools.values() for p in pool})
    existing = out.execute(select(dst["papers"].c.id).where(dst["papers"].c.id.in_(all_papers)))
    if clash := sorted(r[0] for r in existing):
        raise RecordedImportError(
            f"{len(clash)} papers are already in the target (for example {clash[:3]}); "
            "merging shared papers is not supported"
        )

    # Papers, embeddings, authors (authors are shared: matched by `name_norm`).
    for row in conn.execute(select(src["papers"]).where(src["papers"].c.id.in_(all_papers))):
        out.execute(dst["papers"].insert().values(_row(row, dst["papers"])))
    embeddings: dict[str, int] = {}
    for row in conn.execute(
        select(src["paper_embeddings"]).where(src["paper_embeddings"].c.paper_id.in_(all_papers))
    ):
        out.execute(dst["paper_embeddings"].insert().values(_row(row, dst["paper_embeddings"])))
        embeddings[row.paper_id] = embeddings.get(row.paper_id, 0) + 1
    links = list(
        conn.execute(
            select(src["paper_authors"]).where(src["paper_authors"].c.paper_id.in_(all_papers))
        )
    )
    authors = {
        a.id: a
        for a in conn.execute(
            select(src["authors"]).where(
                src["authors"].c.id.in_({link.author_id for link in links})
            )
        )
    }
    author_ids: dict[int, int] = {}
    for old_id, author in authors.items():
        found = out.execute(
            select(dst["authors"].c.id).where(dst["authors"].c.name_norm == author.name_norm)
        ).scalar()
        if found is None:
            found = _insert(out, dst["authors"], _row(author, dst["authors"], drop=("id",)))
            report.authors_added += 1
        author_ids[old_id] = int(found)
    for link in links:
        values = _row(link, dst["paper_authors"])
        values["author_id"] = author_ids[link.author_id]
        out.execute(dst["paper_authors"].insert().values(values))

    jobs = JobRepository(session)
    imported_at = datetime.now(UTC).isoformat(timespec="seconds")
    for topic in chosen:
        slug = topic.row["slug"]
        values = _row(topic.row, dst["topics"], drop=("id",))
        new_topic_id = _insert(out, dst["topics"], values)

        # Insights the extract checkpoint names, and their evidence spans.
        old_ids = [int(i) for i in topic.checkpoint["extract"].get("insight_ids", [])]
        insight_ids: dict[int, int] = {}
        spans = 0
        for row in conn.execute(select(src["insights"]).where(src["insights"].c.id.in_(old_ids))):
            new_id = _insert(out, dst["insights"], _row(row, dst["insights"], drop=("id",)))
            insight_ids[row.id] = int(new_id)
        if set(insight_ids) != set(old_ids):
            raise RecordedImportError(f"topic '{slug}': its checkpoint names missing insights")
        for row in conn.execute(
            select(src["evidence_spans"]).where(src["evidence_spans"].c.insight_id.in_(old_ids))
        ):
            values = _row(row, dst["evidence_spans"], drop=("id",))
            values["insight_id"] = insight_ids[row.insight_id]
            out.execute(dst["evidence_spans"].insert().values(values))
            spans += 1

        record = {
            "source": _display(report.source),
            "source_sha256": report.source_sha256,
            "imported_at": imported_at,
        }
        search = {**topic.checkpoint["search"], "topic_id": new_topic_id}
        ingest = _completed_job(
            session,
            jobs,
            new_topic_id,
            {"search": search, "import": {**record, "source_job_id": _uuid(topic.ingest["id"])}},
            topic.ingest,
        )
        checkpoint = {
            **topic.checkpoint,
            "search": {**search, "source_job_id": str(ingest.id)},
            "extract": {
                **topic.checkpoint["extract"],
                "insight_ids": [insight_ids[i] for i in old_ids],
            },
            "import": {**record, "source_job_id": _uuid(topic.extract["id"])},
        }
        checkpoint["rank"] = {
            k: v for k, v in topic.checkpoint["rank"].items() if k != "source_job_id"
        }
        extract = _completed_job(session, jobs, new_topic_id, checkpoint, topic.extract)
        pool = pools[slug]
        report.topics.append(
            ImportedTopic(
                slug=slug,
                topic_id=new_topic_id,
                papers=len(pool),
                insights=len(insight_ids),
                spans=spans,
                embeddings=sum(embeddings.get(p, 0) for p in pool),
                source_extract_job_id=_uuid(topic.extract["id"]),
                extract_job_id=extract.id,
                ranked_at=_aware(topic.extract["started_at"]),
            )
        )


def _completed_job(
    session: Session,
    jobs: JobRepository,
    topic_id: int,
    checkpoint: dict[str, Any],
    recorded: Mapping[str, Any],
) -> Job:
    """A complete job carrying `checkpoint`, with the recorded run's start and finish times
    (the start is the ranking clock of a replay)."""
    job = jobs.create(topic_id)
    jobs.start(job)
    jobs.update_progress(job, checkpoint=checkpoint)
    jobs.complete(job)
    return jobs.record_imported_times(
        job,
        started_at=_aware(recorded.get("started_at")),
        finished_at=_aware(recorded.get("finished_at")),
    )


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return str(path)
