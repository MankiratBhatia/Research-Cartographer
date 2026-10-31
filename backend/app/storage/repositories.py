"""Repositories: the only place ORM queries live (no raw SQL outside migrations).

Contract shared by all repositories:

- They take a `Session` and `flush()` but never `commit()`; the caller owns the
  transaction, so one pipeline step can write papers, a topic and a job atomically.
- Input papers are described by the `PaperLike` protocol rather than by
  `app.ingestion.models.PaperDTO`. Storage sits below ingestion in the layering, so it
  must not import it; the DTO satisfies the protocol structurally.

Dependency rule: may import only `app.storage.*`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, TypeVar, cast
from uuid import UUID

import numpy as np
from sqlalchemy import ColumnElement, CursorResult, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.storage.models import (
    Author,
    Job,
    JobStage,
    JobStatus,
    Paper,
    PaperAuthor,
    PaperEmbedding,
    Topic,
    utcnow,
)

T = TypeVar("T")

_CHUNK = 500  # keep IN (...) lists far below SQLite's bound-parameter limit
_NON_ALNUM = re.compile(r"[\W_]+")


def _chunks(items: Sequence[T], size: int = _CHUNK) -> Iterable[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def normalise_key(text: str) -> str:
    """Casefolded, alphanumeric tokens joined by single spaces.

    The same algorithm as `app.ingestion.text_clean.title_key` (a test pins them equal);
    it is repeated here only because storage may not import ingestion.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(_NON_ALNUM.sub(" ", folded).split())


def _utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC so they compare with aware ones."""
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


# ------------------------------------------------------------------------ papers
class AuthorLike(Protocol):
    @property
    def name(self) -> str: ...


class PaperLike(Protocol):
    """What `PaperRepository` needs from a paper. `PaperDTO` satisfies it."""

    @property
    def id(self) -> str: ...
    @property
    def version(self) -> int | None: ...
    @property
    def title(self) -> str: ...
    @property
    def abstract(self) -> str: ...
    @property
    def authors(self) -> Sequence[AuthorLike]: ...
    @property
    def primary_category(self) -> str | None: ...
    @property
    def categories(self) -> Sequence[str]: ...
    @property
    def published_at(self) -> datetime | None: ...
    @property
    def updated_at(self) -> datetime | None: ...
    @property
    def pdf_url(self) -> str | None: ...
    @property
    def abs_url(self) -> str | None: ...
    @property
    def doi(self) -> str | None: ...
    @property
    def comment(self) -> str | None: ...
    @property
    def journal_ref(self) -> str | None: ...


@dataclass(frozen=True)
class UpsertResult:
    inserted: int
    updated: int
    stale: int  # incoming record older than the stored one; left untouched

    @property
    def total(self) -> int:
        return self.inserted + self.updated + self.stale


# Optional fields are only overwritten by a non-null incoming value, so a sparser
# record can never erase data a richer one supplied (DOI, venue comment, ...).
_OPTIONAL_FIELDS = (
    "primary_category",
    "pdf_url",
    "abs_url",
    "doi",
    "comment",
    "journal_ref",
    "published_at",
)


def _recency(paper: PaperLike) -> tuple[datetime, int]:
    return (_utc(paper.updated_at) or datetime.min.replace(tzinfo=UTC), paper.version or 0)


class PaperRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def upsert_many(self, papers: Iterable[PaperLike]) -> UpsertResult:
        """Insert-or-update by arXiv id. Idempotent: replaying a batch adds no rows.

        An existing row is touched (`updated_at` moves, `created_at` never does) unless
        the incoming record is older than what is stored, in which case it is skipped.
        Authors are deduplicated on `name_norm` across the whole table.
        """
        batch: dict[str, PaperLike] = {}
        for paper in papers:
            current = batch.get(paper.id)
            if current is None or _recency(paper) >= _recency(current):
                batch[paper.id] = paper
        if not batch:
            return UpsertResult(0, 0, 0)

        existing = {p.id: p for p in self._load(list(batch))}
        authors = self._resolve_authors(batch.values())
        links = self._current_links(list(existing))

        inserted = updated = stale = 0
        for pid, paper in batch.items():
            row = existing.get(pid)
            if row is None:
                row = Paper(id=pid, title=paper.title, abstract=paper.abstract, title_norm="")
                self._apply(row, paper)
                self._s.add(row)
                inserted += 1
            elif self._is_stale(row, paper):
                stale += 1
                continue
            else:
                self._apply(row, paper)
                row.updated_at = utcnow()  # "last seen"
                updated += 1
            self._set_authors(row, paper, authors, links.get(pid))
        self._s.flush()
        return UpsertResult(inserted, updated, stale)

    def get_by_ids(self, ids: Sequence[str]) -> list[Paper]:
        """Papers in the order of `ids`; unknown ids are skipped."""
        found = {p.id: p for p in self._load(list(dict.fromkeys(ids)))}
        return [found[i] for i in ids if i in found]

    def search_by_title_norm(self, title: str, limit: int = 20) -> list[Paper]:
        """Exact match on the normalised title (case, punctuation and spacing ignored)."""
        key = normalise_key(title)
        if not key:
            return []
        stmt = select(Paper).where(Paper.title_norm == key).order_by(Paper.id).limit(limit)
        return list(self._s.scalars(stmt))

    def count(self) -> int:
        return self._s.scalar(select(func.count()).select_from(Paper)) or 0

    # ---------------------------------------------------------------- internals
    def _load(self, ids: list[str]) -> list[Paper]:
        rows: list[Paper] = []
        for chunk in _chunks(ids):
            rows.extend(self._s.scalars(select(Paper).where(Paper.id.in_(chunk))))
        return rows

    @staticmethod
    def _is_stale(row: Paper, incoming: PaperLike) -> bool:
        stored, new = _utc(row.updated_at_source), _utc(incoming.updated_at)
        return stored is not None and new is not None and new < stored

    @staticmethod
    def _apply(row: Paper, paper: PaperLike) -> None:
        row.title = paper.title
        row.abstract = paper.abstract
        row.title_norm = normalise_key(paper.title)
        row.categories = list(paper.categories)
        row.latest_version = paper.version
        row.updated_at_source = paper.updated_at
        for name in _OPTIONAL_FIELDS:
            value = getattr(paper, name)
            if value is not None:
                setattr(row, name, value)

    def _resolve_authors(self, papers: Iterable[PaperLike]) -> dict[str, Author]:
        """Map name_norm -> Author row, creating the ones that do not exist yet."""
        wanted: dict[str, str] = {}  # name_norm -> first-seen display name
        for paper in papers:
            for author in paper.authors:
                norm = normalise_key(author.name)
                if norm:
                    wanted.setdefault(norm, author.name.strip())
        found: dict[str, Author] = {}
        for chunk in _chunks(list(wanted)):
            for row in self._s.scalars(select(Author).where(Author.name_norm.in_(chunk))):
                found[row.name_norm] = row
        created = [
            Author(name=wanted[norm], name_norm=norm) for norm in wanted if norm not in found
        ]
        self._s.add_all(created)
        self._s.flush()  # assigns ids
        found.update({a.name_norm: a for a in created})
        return found

    def _current_links(self, paper_ids: list[str]) -> dict[str, list[tuple[int, int]]]:
        links: dict[str, list[tuple[int, int]]] = {}
        for chunk in _chunks(paper_ids):
            stmt = (
                select(PaperAuthor.paper_id, PaperAuthor.author_id, PaperAuthor.position)
                .where(PaperAuthor.paper_id.in_(chunk))
                .order_by(PaperAuthor.paper_id, PaperAuthor.position)
            )
            for pid, aid, pos in self._s.execute(stmt):
                links.setdefault(pid, []).append((aid, pos))
        return links

    def _set_authors(
        self,
        row: Paper,
        paper: PaperLike,
        authors: dict[str, Author],
        current: list[tuple[int, int]] | None,
    ) -> None:
        desired: list[tuple[int, int]] = []
        seen: set[int] = set()
        for author in paper.authors:
            resolved = authors.get(normalise_key(author.name))
            if resolved is None or resolved.id in seen:
                continue
            seen.add(resolved.id)
            desired.append((resolved.id, len(desired)))
        if current == desired:
            return
        if current:
            self._s.execute(delete(PaperAuthor).where(PaperAuthor.paper_id == row.id))
            self._s.expire(row, ["authors"])
        self._s.add_all(
            PaperAuthor(paper_id=row.id, author_id=aid, position=pos) for aid, pos in desired
        )


# --------------------------------------------------------------------- embeddings
@dataclass(frozen=True)
class EmbeddingRecord:
    paper_id: str
    text_hash: str  # hash of the exact text that was embedded
    vector: np.ndarray  # 1-D float32


class EmbeddingRepository:
    """Cache of paper embeddings, so unchanged text is never embedded twice.

    `paper_embeddings` has `paper_id` as its primary key, so a paper holds exactly one
    vector at a time: storing a vector from a different model replaces the old one
    (and `get_current` ignores rows written by another model).
    """

    def __init__(self, session: Session) -> None:
        self._s = session

    def get_current(self, model: str, text_hashes: Mapping[str, str]) -> dict[str, np.ndarray]:
        """Stored vectors that are still valid: same model and unchanged text.

        `text_hashes` maps paper id -> hash of the text about to be embedded; papers with
        no row, another model's row, or a stale hash are simply absent from the result.
        """
        found: dict[str, np.ndarray] = {}
        for chunk in _chunks(list(text_hashes)):
            stmt = select(PaperEmbedding).where(
                PaperEmbedding.paper_id.in_(chunk), PaperEmbedding.model == model
            )
            for row in self._s.scalars(stmt):
                if row.text_hash == text_hashes[row.paper_id]:
                    found[row.paper_id] = np.frombuffer(row.vector, dtype=np.float32).copy()
        return found

    def upsert_many(self, model: str, records: Iterable[EmbeddingRecord]) -> int:
        """Insert or replace the vector for each paper. Returns how many rows were written."""
        batch: dict[str, EmbeddingRecord] = {}
        for record in records:
            if record.vector.ndim != 1 or record.vector.size == 0:
                raise ValueError(f"embedding for {record.paper_id} must be a non-empty 1-D array")
            batch[record.paper_id] = record
        if not batch:
            return 0

        existing: dict[str, PaperEmbedding] = {}
        for chunk in _chunks(list(batch)):
            stmt = select(PaperEmbedding).where(PaperEmbedding.paper_id.in_(chunk))
            existing.update({row.paper_id: row for row in self._s.scalars(stmt)})

        for pid, record in batch.items():
            vector = np.ascontiguousarray(record.vector, dtype=np.float32)
            row = existing.get(pid)
            if row is None:
                row = PaperEmbedding(paper_id=pid)
                self._s.add(row)
            row.model = model
            row.dim = int(vector.shape[0])
            row.vector = vector.tobytes()
            row.text_hash = record.text_hash
            row.created_at = utcnow()
        self._s.flush()
        return len(batch)

    def count(self, model: str | None = None) -> int:
        stmt = select(func.count()).select_from(PaperEmbedding)
        if model is not None:
            stmt = stmt.where(PaperEmbedding.model == model)
        return self._s.scalar(stmt) or 0


# ------------------------------------------------------------------------- topics
class TopicRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get_by_slug(self, slug: str) -> Topic | None:
        return self._s.scalar(select(Topic).where(Topic.slug == slug))

    def get_or_create(
        self, slug: str, raw_query: str, expanded_queries: Sequence[str] = ()
    ) -> tuple[Topic, bool]:
        """Return `(topic, created)`. An existing topic keeps its original `raw_query`."""
        topic = self.get_by_slug(slug)
        if topic is not None:
            return topic, False
        topic = Topic(slug=slug, raw_query=raw_query, expanded_queries=list(expanded_queries))
        self._s.add(topic)
        self._s.flush()
        return topic, True

    def record_build(self, topic: Topic, expanded_queries: Sequence[str] | None = None) -> Topic:
        """Mark a completed build: bumps `build_count`, sets `last_built_at`."""
        topic.build_count += 1
        topic.last_built_at = utcnow()
        if expanded_queries is not None:
            topic.expanded_queries = list(expanded_queries)
        self._s.flush()
        return topic


# --------------------------------------------------------------------------- jobs
class InvalidJobTransition(ValueError):
    """The requested status/stage change is not allowed from the job's current state."""


class ActiveJobExists(Exception):
    """A queued or running job already exists for the topic."""

    def __init__(self, job: Job) -> None:
        super().__init__(f"topic {job.topic_id} already has an active job ({job.id})")
        self.job = job


class JobAbandoned(Exception):
    """The job was reaped (or otherwise finished) while its worker was still running.

    Whatever the worker produced must be discarded: the topic may already have a newer job.
    """

    def __init__(self, job: Job, expected: JobStatus = JobStatus.RUNNING) -> None:
        super().__init__(
            f"job {job.id} is {job.status.value}, not {expected.value}; results discarded"
        )
        self.job = job


ACTIVE_STATUSES = (JobStatus.QUEUED, JobStatus.RUNNING)

# How long a job may go without renewing before it is presumed dead (plan section 14.3's
# 20 minutes). Starting and every progress update renew it; a stage with no natural
# progress point (one long network call) calls `renew_lease` itself.
JOB_LEASE = timedelta(minutes=20)
ABANDONED = "Abandoned"  # `error_type` recorded on jobs reaped by `fail_stale`

_ALLOWED: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED, JobStatus.FAILED}),
    JobStatus.RUNNING: frozenset({JobStatus.COMPLETE, JobStatus.FAILED, JobStatus.CANCELLED}),
    JobStatus.COMPLETE: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}
_STAGE_ORDER = list(JobStage)  # search < rank < extract < graph < map < done


def _check_progress(value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"progress must be within [0, 1], got {value}")


class JobRepository:
    """Job lifecycle. Status moves queued -> running -> complete/failed/cancelled; the
    terminal states have no exits, and stages only move forward."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, job_id: UUID) -> Job | None:
        return self._s.get(Job, job_id)

    def find_active_for_topic(self, topic_id: int) -> Job | None:
        stmt = select(Job).where(Job.topic_id == topic_id, Job.status.in_(ACTIVE_STATUSES))
        return self._s.scalar(stmt)

    def latest_complete(self, topic_id: int) -> Job | None:
        """The most recently finished successful job for a topic, if any."""
        stmt = (
            select(Job)
            .where(Job.topic_id == topic_id, Job.status == JobStatus.COMPLETE)
            .order_by(Job.finished_at.desc(), Job.started_at.desc())
            .limit(1)
        )
        return self._s.scalar(stmt)

    def fail_stale(self, *, topic_id: int | None = None, now: datetime | None = None) -> list[Job]:
        """Fail running jobs whose lease has expired; return the jobs reaped.

        A process that dies mid-run (kill -9, power loss) never records an outcome, and
        its `running` row would block the topic through the unique active-job index
        forever. Reaped jobs get `error_type="Abandoned"`, which frees the topic.

        A healthy job keeps pushing its lease forward, so only one that stopped making
        progress is reaped, however long it has been running. `queued` jobs are not
        reaped: they have no lease (none persist today; `ingest_topic` creates and starts
        in one commit). `topic_id` limits the sweep to one topic.
        """
        now = now or utcnow()
        expired_lease = (Job.status == JobStatus.RUNNING, Job.lease_expires_at < now)
        stmt = select(Job).where(*expired_lease)
        if topic_id is not None:
            stmt = stmt.where(Job.topic_id == topic_id)
        reaped: list[Job] = []
        for job in self._s.scalars(stmt).all():
            # Re-check in the same statement that takes the write lock: the worker may have
            # renewed (or finished) since the select, and then it is not ours to reap.
            if not self._claim(job, *expired_lease):
                continue
            reaped.append(job)
            expired = _utc(job.lease_expires_at)
            assert expired is not None  # the query only matches non-NULL leases
            minutes = (now - expired).total_seconds() / 60
            self.fail(
                job,
                ABANDONED,
                f"lease expired {minutes:.1f} min ago without renewal; presumed dead "
                "(the process was likely killed before recording an outcome)",
            )
        return reaped

    def ensure_running(self, job_id: UUID) -> Job:
        """Reload the job from the database and return it, or raise `JobAbandoned`.

        A worker calls this before it stores results, so a job reaped underneath it
        discards its work instead of failing later on an illegal transition.
        """
        job = self.get(job_id)
        if job is None:
            raise LookupError(f"job {job_id} does not exist")
        self._s.refresh(job)
        if job.status is not JobStatus.RUNNING:
            raise JobAbandoned(job)
        return job

    def renew_lease(self, job: Job) -> Job:
        """Push the lease of a running job forward, for stages with no progress to report."""
        if job.status is not JobStatus.RUNNING:
            raise InvalidJobTransition(f"cannot renew a {job.status.value} job")
        self._guard(job)
        job.lease_expires_at = utcnow() + JOB_LEASE
        self._s.flush()
        return job

    def create(self, topic_id: int) -> Job:
        """Queue a job. Raises `ActiveJobExists` if the topic already has one in flight.

        The check is a fast path; the partial unique index is the actual guarantee and
        also catches the race where two callers pass the check at once.
        """
        if (active := self.find_active_for_topic(topic_id)) is not None:
            raise ActiveJobExists(active)
        job = Job(topic_id=topic_id)
        try:
            with self._s.begin_nested():  # a failed insert must not poison the caller's work
                self._s.add(job)
        except IntegrityError:
            active = self.find_active_for_topic(topic_id)
            if active is None:
                raise
            raise ActiveJobExists(active) from None
        return job

    def start(self, job: Job) -> Job:
        self._transition(job, JobStatus.RUNNING)
        job.started_at = utcnow()
        job.lease_expires_at = job.started_at + JOB_LEASE
        self._s.flush()
        return job

    def advance_stage(
        self,
        job: Job,
        stage: JobStage,
        *,
        progress: float | None = None,
        detail: dict[str, Any] | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> Job:
        """Move a running job to a strictly later stage (`done` is reached via `complete`).

        `detail` and `checkpoint` are merged into the stored JSON, so a stage can add its
        outputs without clobbering earlier ones.
        """
        if job.status is not JobStatus.RUNNING:
            raise InvalidJobTransition(f"cannot advance a {job.status.value} job")
        if stage is JobStage.DONE:
            raise InvalidJobTransition("use complete() to finish a job")
        if _STAGE_ORDER.index(stage) <= _STAGE_ORDER.index(job.stage):
            raise InvalidJobTransition(f"stage cannot move from {job.stage.value} to {stage.value}")
        self._update(job, progress, detail, checkpoint, stage=stage)
        return job

    def update_progress(
        self,
        job: Job,
        progress: float | None = None,
        *,
        detail: dict[str, Any] | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> Job:
        """Report progress within the current stage of a running job."""
        if job.status is not JobStatus.RUNNING:
            raise InvalidJobTransition(f"cannot update a {job.status.value} job")
        self._update(job, progress, detail, checkpoint)
        return job

    def complete(self, job: Job, *, cost_inr: float | None = None) -> Job:
        self._transition(job, JobStatus.COMPLETE)
        job.stage, job.progress, job.finished_at = JobStage.DONE, 1.0, utcnow()
        if cost_inr is not None:
            job.cost_inr = cost_inr
        self._s.flush()
        return job

    def fail(self, job: Job, error_type: str, error_message: str) -> Job:
        self._transition(job, JobStatus.FAILED)
        job.error_type, job.error_message, job.finished_at = error_type, error_message, utcnow()
        self._s.flush()
        return job

    def cancel(self, job: Job) -> Job:
        self._transition(job, JobStatus.CANCELLED)
        job.finished_at = utcnow()
        self._s.flush()
        return job

    # ---------------------------------------------------------------- internals
    def _claim(self, job: Job, *conditions: ColumnElement[bool]) -> bool:
        """Whether the job's row still matches `conditions`, checked atomically.

        A no-op UPDATE filtered on the conditions: it matches no row if another session
        changed the job since this copy was loaded, and once it matches, this transaction
        holds the write lock, so the row cannot change underneath us until we commit or
        roll back. On a miss the in-memory copy is refreshed from the database.
        """
        stmt = (
            update(Job)
            .where(Job.id == job.id, *conditions)
            .values(status=Job.status)
            .execution_options(synchronize_session=False)
        )
        result = cast(CursorResult[Any], self._s.execute(stmt))
        if result.rowcount == 1:
            return True
        self._s.refresh(job)
        return False

    def _guard(self, job: Job) -> None:
        """Raise `JobAbandoned` unless the row still has the status this copy believes.

        Every write to a job goes through here first, so a worker whose job was reaped (or
        finished) by another session can no longer overwrite that outcome: checking with
        `ensure_running` and writing later would leave a gap in which the reap commits.
        """
        expected = job.status
        if not self._claim(job, Job.status == expected):
            raise JobAbandoned(job, expected)

    def _transition(self, job: Job, new: JobStatus) -> None:
        if new not in _ALLOWED[job.status]:
            raise InvalidJobTransition(f"illegal job transition {job.status.value} -> {new.value}")
        self._guard(job)
        job.status = new

    def _update(
        self,
        job: Job,
        progress: float | None,
        detail: dict[str, Any] | None,
        checkpoint: dict[str, Any] | None,
        *,
        stage: JobStage | None = None,
    ) -> None:
        if progress is not None:
            _check_progress(progress)
            if progress < job.progress:
                raise ValueError(f"progress cannot decrease ({job.progress} -> {progress})")
        self._guard(job)
        if stage is not None:
            job.stage = stage
        if progress is not None:
            job.progress = progress
        # Reassign (never mutate in place) so SQLAlchemy sees the JSON change.
        if detail:
            job.stage_detail = {**job.stage_detail, **detail}
        if checkpoint:
            job.checkpoint = {**job.checkpoint, **checkpoint}
        job.lease_expires_at = utcnow() + JOB_LEASE  # reporting progress is a heartbeat
        self._s.flush()
