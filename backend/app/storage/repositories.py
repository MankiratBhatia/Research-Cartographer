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

import hashlib
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, TypeVar, cast
from uuid import UUID

import numpy as np
from sqlalchemy import ColumnElement, CursorResult, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.storage.models import (
    COURSE_FORMAT_A4,
    COURSE_FORMAT_B0,
    AliasSource,
    Author,
    ClaimLabel,
    ClaimSupport,
    Concept,
    ConceptAlias,
    ConceptKind,
    ConceptPrerequisite,
    Course,
    CurriculumConcept,
    CurriculumKind,
    CurriculumOrigin,
    DeepInsight,
    EvidenceSentence,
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
    Lesson,
    LessonClaim,
    LessonReview,
    LessonScope,
    LLMCall,
    LLMCallStatus,
    NodeType,
    Paper,
    PaperAuthor,
    PaperEmbedding,
    PaperExternal,
    PaperReference,
    PaperRole,
    PaperType,
    Passage,
    PassageEmbedding,
    PassageKind,
    Relation,
    ReviewVerdict,
    SentenceRole,
    Source,
    SourceKind,
    SupportMethod,
    SupportVerdict,
    Theme,
    Topic,
    TopicFoundation,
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
class InsertResult:
    inserted: tuple[str, ...]
    skipped: tuple[str, ...]  # already stored (before the check or by a concurrent run)
    failed: tuple[str, ...] = ()  # the insert failed and no row with the id exists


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

    def existing_ids(self, ids: Collection[str]) -> set[str]:
        """Which of `ids` are stored (reads ids only, never loads a row)."""
        found: set[str] = set()
        for chunk in _chunks(sorted(set(ids))):
            found.update(self._s.scalars(select(Paper.id).where(Paper.id.in_(chunk))))
        return found

    def insert_missing(self, papers: Iterable[PaperLike]) -> InsertResult:
        """Insert the papers that are not stored yet; a stored row is never touched.

        Unlike `upsert_many`, an existing paper is skipped even when the incoming record is
        newer: a changed abstract would make cached insights stale and change rankings
        (learning step A3). Each paper is inserted, with its authors, inside its own SAVEPOINT,
        and the paper row is flushed first: a row another process committed after the
        existence check makes that insert fail, the savepoint rolls back and the paper is
        skipped. `upsert_many`'s update branch is never used. A failed insert counts as skipped
        only when a row with the id exists after the rollback, else as failed.

        SQLite caveat: with the pysqlite driver's default transaction handling, a SAVEPOINT
        opened while no write is pending starts the transaction itself, so its release commits
        the paper. Callers commit after each paper anyway (one transaction per document)."""
        batch = {p.id: p for p in papers}
        stored = self.existing_ids(list(batch))
        inserted: list[str] = []
        skipped: list[str] = []
        failed: list[str] = []
        for pid, paper in batch.items():
            if pid in stored:
                skipped.append(pid)
                continue
            try:
                with self._s.begin_nested():
                    row = Paper(id=pid, title=paper.title, abstract=paper.abstract, title_norm="")
                    self._apply(row, paper)
                    self._s.add(row)
                    self._s.flush()  # a concurrent row with this id fails here, before authors
                    authors = self._resolve_authors([paper])
                    self._set_authors(row, paper, authors, None)
                    self._s.flush()
            except IntegrityError:
                (skipped if self.existing_ids([pid]) else failed).append(pid)
                continue
            inserted.append(pid)
        return InsertResult(tuple(inserted), tuple(skipped), tuple(failed))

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


class LeaseExpired(JobAbandoned):
    """The job is still `running`, but its lease has lapsed: a recovery sweep may reap it at
    any moment, so its worker must not start new work."""

    def __init__(self, job: Job) -> None:
        Exception.__init__(
            self, f"job {job.id} lease expired at {job.lease_expires_at}; no new work started"
        )
        self.job = job


class LeaseLost(JobAbandoned):
    """The job is still `running`, but another worker now holds its lease (it took the job
    over after this worker's lease lapsed). This worker must stop and write nothing."""

    def __init__(self, job: Job, owner: str) -> None:
        Exception.__init__(
            self, f"job {job.id} is now held by worker {job.lease_owner}, not {owner}"
        )
        self.job = job


# The key under which a worker records its identity in `Session.info`. A session bound to an
# owner makes every write of its `JobRepository` instances conditional on that owner still
# holding the job (fencing), however deep in the pipeline the repository is created.
LEASE_OWNER_KEY = "job_lease_owner"


def bind_lease_owner(session: Session, owner: str) -> None:
    """Make `session` act for worker `owner`: its job writes are fenced on that owner.

    `owner` must be unique to one worker PROCESS (for example host, pid and a random uuid),
    never a stable name such as "worker-1": fencing compares strings only, so a stalled old
    process and its restarted successor sharing a name would both pass every fence.
    """
    if not owner:
        raise ValueError("a lease owner must be a non-empty string")
    session.info[LEASE_OWNER_KEY] = owner


ACTIVE_STATUSES = (JobStatus.QUEUED, JobStatus.RUNNING)

# How long a job may go without renewing before it is presumed dead (plan section 14.3's
# 20 minutes). Starting and every progress update renew it; a stage with no natural
# progress point (one long network call) calls `renew_lease` itself.
JOB_LEASE = timedelta(minutes=20)
ABANDONED = "Abandoned"  # `error_type` recorded on jobs reaped by `fail_stale`
# Checkpoint key naming a job's kind when it is not the landscape pipeline's: the course and
# deep-extraction stages create their jobs with it (`JOB_KIND_COURSE`, `JOB_KIND_DEEP_EXTRACT`),
# so the row says what it is from its first commit (learning step A4.6).
JOB_KIND_KEY = "job_kind"
JOB_KIND_COURSE = "course"
JOB_KIND_DEEP_EXTRACT = "deep_extract"

_ALLOWED: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED, JobStatus.FAILED}),
    JobStatus.RUNNING: frozenset({JobStatus.COMPLETE, JobStatus.FAILED, JobStatus.CANCELLED}),
    JobStatus.COMPLETE: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}
_STAGE_ORDER = list(
    JobStage
)  # search < rank < extract < graph < map < deep_extract < course < done
_CLAIM_CANDIDATES = 8  # queue rows tried per claim; losing every race just returns None


def _resumable(now: datetime, max_attempts: int) -> tuple[ColumnElement[bool], ...]:
    """A running worker job whose lease expired and that may still be resumed."""
    return (
        Job.status == JobStatus.RUNNING,
        Job.lease_expires_at < now,
        Job.lease_owner.is_not(None),
        Job.attempts < max_attempts,
    )


def _check_progress(value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"progress must be within [0, 1], got {value}")


class JobRepository:
    """Job lifecycle. Status moves queued -> running -> complete/failed/cancelled; the
    terminal states have no exits, and stages only move forward.

    Fencing (Phase 7). A worker binds its session to its identity (`bind_lease_owner`) and
    takes jobs with `claim_next` or `reclaim_expired`, which record it as `lease_owner`. From
    then on every write this repository makes to a running job also requires the row's
    `lease_owner` to be the session's owner, so a worker that stalled past its lease and lost
    the job to another worker gets `LeaseLost` instead of overwriting the new owner's work.
    A session with no owner (the CLI, the API) writes as before: the API can therefore
    cancel any job, and the CLI never sets an owner. Queued jobs have no owner.
    """

    def __init__(self, session: Session) -> None:
        self._s = session
        owner = session.info.get(LEASE_OWNER_KEY)
        self._owner: str | None = owner if isinstance(owner, str) else None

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

    def fail_stale(
        self,
        *,
        topic_id: int | None = None,
        now: datetime | None = None,
        include_worker_jobs: bool = False,
    ) -> list[Job]:
        """Fail running jobs whose lease has expired; return the jobs reaped.

        By default only jobs started outside a worker (`lease_owner` NULL, the CLI's) are
        reaped: an expired worker job belongs to worker recovery, which resumes it
        (`reclaim_expired`) or fails it (`fail_unresumable`), and a job a worker released on
        shutdown has an expired lease on purpose. A CLI stage for a topic whose worker job is
        waiting to be resumed therefore gets `ActiveJobExists` instead of failing that job.
        `include_worker_jobs=True` reaps both kinds: a worker run with `RESUME_JOBS=false`.

        A process that dies mid-run (kill -9, power loss) never records an outcome, and
        its `running` row would block the topic through the unique active-job index
        forever. Reaped jobs get `error_type="Abandoned"`, which frees the topic.

        A healthy job keeps pushing its lease forward, so only one that stopped making
        progress is reaped, however long it has been running. `queued` jobs are not
        reaped: they have no lease (none persist today; `ingest_topic` creates and starts
        in one commit). `topic_id` limits the sweep to one topic.
        """
        now = now or utcnow()
        expired_lease: tuple[ColumnElement[bool], ...] = (
            Job.status == JobStatus.RUNNING,
            Job.lease_expires_at < now,
        )
        if not include_worker_jobs:
            expired_lease = (*expired_lease, Job.lease_owner.is_(None))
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
            # The claim above holds the row; the reaper is never the lease owner, so the
            # failure is not fenced.
            self._fail(
                job,
                ABANDONED,
                f"lease expired {minutes:.1f} min ago without renewal; presumed dead "
                "(the process was likely killed before recording an outcome)",
                fenced=False,
            )
        return reaped

    # ------------------------------------------------------------ worker queue (Phase 7)
    def claim_next(self, owner: str, *, now: datetime | None = None) -> Job | None:
        """Take the oldest queued job for `owner` and start it, or return None.

        One conditional UPDATE per candidate (still `queued`), so of several workers racing
        for the same job exactly one gets it. The job becomes `running` with a fresh lease,
        `lease_owner = owner`, and one more attempt. Bind the session to `owner` first
        (`bind_lease_owner`), so this worker's later writes are fenced. Does not commit.
        """
        self._require_owner(owner)
        now = now or utcnow()
        candidates = self._s.scalars(
            select(Job.id)
            .where(Job.status == JobStatus.QUEUED)
            .order_by(Job.created_at, Job.id)
            .limit(_CLAIM_CANDIDATES)
        ).all()
        for job_id in candidates:
            claimed = self._take(
                job_id,
                owner,
                now,
                (Job.status == JobStatus.QUEUED,),
                status=JobStatus.RUNNING,
                started_at=now,
            )
            if claimed is not None:
                return claimed
        return None

    def reclaim_expired(
        self, owner: str, *, max_attempts: int, now: datetime | None = None
    ) -> Job | None:
        """Take over the oldest running worker job whose lease expired, or return None.

        Only jobs a worker ran (`lease_owner` set) and that have had fewer than
        `max_attempts` claims are resumable; `fail_unresumable` deals with the rest. The
        takeover is one conditional UPDATE on the expired lease and the previous owner, so a
        job whose worker renewed in the meantime is left alone, and of two workers reclaiming
        the same job only one succeeds. Does not commit.
        """
        self._require_owner(owner)
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        now = now or utcnow()
        candidates = self._s.execute(
            select(Job.id, Job.lease_owner)
            .where(*_resumable(now, max_attempts))
            .order_by(Job.created_at, Job.id)
            .limit(_CLAIM_CANDIDATES)
        ).all()
        for job_id, previous in candidates:
            conditions = (*_resumable(now, max_attempts), Job.lease_owner == previous)
            claimed = self._take(job_id, owner, now, conditions)
            if claimed is not None:
                return claimed
        return None

    def fail_unresumable(self, *, max_attempts: int, now: datetime | None = None) -> list[Job]:
        """Fail running jobs with an expired lease that no worker may resume; return them.

        Those are jobs run by the CLI (no `lease_owner`: a worker cannot continue them) and
        worker jobs that already had `max_attempts` claims (a job that keeps killing its
        worker must not loop forever). Each is reaped like `fail_stale` does it: re-checked
        in the statement that takes the write lock, so a job renewed meanwhile is spared.
        """
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        now = now or utcnow()
        unresumable = (
            Job.status == JobStatus.RUNNING,
            Job.lease_expires_at < now,
            (Job.lease_owner.is_(None)) | (Job.attempts >= max_attempts),
        )
        reaped: list[Job] = []
        for job in self._s.scalars(select(Job).where(*unresumable)).all():
            if not self._claim(job, *unresumable):
                continue
            reaped.append(job)
            reason = (
                "it was started outside the worker"
                if job.lease_owner is None
                else f"it was already claimed {job.attempts} times (limit {max_attempts})"
            )
            self._fail(
                job,
                ABANDONED,
                f"lease expired without renewal and the job cannot be resumed: {reason}",
                fenced=False,
            )
        return reaped

    def release(self, job: Job, *, now: datetime | None = None, count_attempt: bool = False) -> Job:
        """Give a running job back without an outcome (graceful worker shutdown).

        The lease is ended now, so any worker may reclaim the job at once and resume it from
        its checkpoint, and the claim this worker made is not counted against the job's
        attempts. `count_attempt=True` keeps the claim counted: a worker giving a job back
        after a transient error, so that retrying it stays bounded by `max_attempts`.
        Fenced: only the current owner can release. Does not commit.

        The releasing worker must stop writing to the job: its session still passes the
        fence (it remains `lease_owner` until another worker reclaims), and a progress
        update would renew the lease and quietly undo the release.
        """
        if job.status is not JobStatus.RUNNING:
            raise InvalidJobTransition(f"cannot release a {job.status.value} job")
        if job.lease_owner is None or job.lease_owner != self._owner:
            raise InvalidJobTransition("only the worker holding the lease can release the job")
        self._guard(job)
        job.lease_expires_at = now or utcnow()
        if not count_attempt:
            job.attempts = max(0, job.attempts - 1)
        self._s.flush()
        return job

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
        if self._owner is not None and job.lease_owner != self._owner:
            raise LeaseLost(job, self._owner)
        return job

    def renew_lease(self, job: Job) -> Job:
        """Push the lease of a running job forward, for stages with no progress to report."""
        if job.status is not JobStatus.RUNNING:
            raise InvalidJobTransition(f"cannot renew a {job.status.value} job")
        self._guard(job)
        job.lease_expires_at = utcnow() + JOB_LEASE
        self._s.flush()
        return job

    def hold(self, job: Job, *, now: datetime | None = None) -> Job:
        """Lock the job's row and extend its lease, or raise if it may no longer do work.

        One conditional UPDATE: it matches only while the job is `running` and its lease is
        unexpired, and once it matches this transaction holds the row's write lock until it
        commits or rolls back. A caller that reads and writes related rows (the request
        ledger counting a job's requests) before committing is therefore serialised with
        every other writer of this job, and a worker whose lease lapsed cannot start new
        work even before a sweep reaps it.

        Raises `LeaseLost` if another worker now holds the job (fenced sessions only),
        `LeaseExpired` if the job is running with a lapsed lease, and `JobAbandoned` if it is
        no longer running. Does not commit.
        """
        now = now or utcnow()
        renewed = now + JOB_LEASE
        stmt = (
            update(Job)
            .where(
                Job.id == job.id,
                Job.status == JobStatus.RUNNING,
                Job.lease_expires_at > now,
                *self._fence(),
            )
            .values(lease_expires_at=renewed)
            .execution_options(synchronize_session=False)
        )
        result = cast(CursorResult[Any], self._s.execute(stmt))
        if result.rowcount != 1:
            self._s.refresh(job)
            if job.status is not JobStatus.RUNNING:
                raise JobAbandoned(job)
            if self._owner is not None and job.lease_owner != self._owner:
                raise LeaseLost(job, self._owner)
            raise LeaseExpired(job)
        # The row already holds this value; record it as loaded, not as a pending change.
        set_committed_value(job, "lease_expires_at", renewed)
        return job

    def create(self, topic_id: int, *, checkpoint: dict[str, Any] | None = None) -> Job:
        """Queue a job. Raises `ActiveJobExists` if the topic already has one in flight.

        `checkpoint` is the job's initial checkpoint (the API stores the user's request in
        it). The check is a fast path; the partial unique index is the actual guarantee and
        also catches the race where two callers pass the check at once.
        """
        if (active := self.find_active_for_topic(topic_id)) is not None:
            raise ActiveJobExists(active)
        job = Job(topic_id=topic_id, checkpoint=dict(checkpoint or {}))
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
        """Start a queued job outside a worker (the CLI). A worker takes jobs with
        `claim_next`, which records it as the lease owner: a job started here has none, so
        a session bound to an owner could never write to it again, and is refused."""
        if self._owner is not None:
            raise InvalidJobTransition(
                "a session bound to a lease owner takes jobs with claim_next, not start"
            )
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
        outputs without clobbering earlier ones. Progress is per stage: entering a new stage
        sets it to `progress`, or to 0 when none is given; within a stage it never decreases.
        """
        if job.status is not JobStatus.RUNNING:
            raise InvalidJobTransition(f"cannot advance a {job.status.value} job")
        if stage is JobStage.DONE:
            raise InvalidJobTransition("use complete() to finish a job")
        if _STAGE_ORDER.index(stage) <= _STAGE_ORDER.index(job.stage):
            raise InvalidJobTransition(f"stage cannot move from {job.stage.value} to {stage.value}")
        self._update(job, progress, detail, checkpoint, stage=stage)
        return job

    def enter_stage(
        self,
        job: Job,
        stage: JobStage,
        *,
        progress: float | None = None,
        detail: dict[str, Any] | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> Job:
        """Start `stage`, or continue it if the job is already there (a resumed job).

        Like `advance_stage` when `stage` is later than the job's; when the job is already at
        `stage`, the stage is re-entered without moving: `detail` and `checkpoint` are merged
        and `progress` is kept from going backwards (a resumed stage that counts less done
        than before keeps the higher figure). An earlier stage is refused.
        """
        if job.status is not JobStatus.RUNNING:
            raise InvalidJobTransition(f"cannot enter a stage of a {job.status.value} job")
        if stage is JobStage.DONE:
            raise InvalidJobTransition("use complete() to finish a job")
        if _STAGE_ORDER.index(stage) > _STAGE_ORDER.index(job.stage):
            return self.advance_stage(
                job, stage, progress=progress, detail=detail, checkpoint=checkpoint
            )
        if stage is not job.stage:
            raise InvalidJobTransition(f"stage cannot move from {job.stage.value} to {stage.value}")
        if progress is not None:
            _check_progress(progress)
            progress = max(progress, job.progress)
        self._update(job, progress, detail, checkpoint)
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
        return self._fail(job, error_type, error_message)

    def record_imported_times(
        self, job: Job, *, started_at: datetime | None, finished_at: datetime | None
    ) -> Job:
        """Give a just-completed job the times of the recorded run it was imported from
        (`app.pipeline.import_recorded`): its `started_at` is the ranking clock a replay uses.
        Only a complete job is accepted, through the usual guard; its lease is cleared, since a
        finished job holds none. A missing time keeps the one `complete` wrote."""
        if job.status is not JobStatus.COMPLETE:
            raise InvalidJobTransition(f"job {job.id} is {job.status.value}, not complete")
        self._guard(job)
        if started_at is not None:
            job.created_at = job.started_at = started_at
        if finished_at is not None:
            job.finished_at = finished_at
        job.lease_expires_at = None
        self._s.flush()
        return job

    def cancel(self, job: Job) -> Job:
        self._transition(job, JobStatus.CANCELLED)
        job.finished_at = utcnow()
        self._s.flush()
        return job

    # ---------------------------------------------------------------- internals
    def _fail(self, job: Job, error_type: str, error_message: str, *, fenced: bool = True) -> Job:
        self._transition(job, JobStatus.FAILED, fenced=fenced)
        job.error_type, job.error_message, job.finished_at = error_type, error_message, utcnow()
        self._s.flush()
        return job

    def _fence(self) -> tuple[ColumnElement[bool], ...]:
        """The extra condition a fenced write needs: the session's owner holds the job."""
        return () if self._owner is None else (Job.lease_owner == self._owner,)

    def _require_owner(self, owner: str) -> None:
        if not owner:
            raise ValueError("a lease owner must be a non-empty string")
        if self._owner != owner:
            raise ValueError(
                f"bind the session to owner {owner!r} first (bind_lease_owner); "
                f"it is bound to {self._owner!r}"
            )

    def _take(
        self,
        job_id: UUID,
        owner: str,
        now: datetime,
        conditions: tuple[ColumnElement[bool], ...],
        **values: Any,
    ) -> Job | None:
        """Give `owner` the job if the row still matches `conditions`; one statement."""
        stmt = (
            update(Job)
            .where(Job.id == job_id, *conditions)
            .values(
                lease_owner=owner,
                lease_expires_at=now + JOB_LEASE,
                attempts=Job.attempts + 1,
                **values,
            )
            .execution_options(synchronize_session=False)
        )
        result = cast(CursorResult[Any], self._s.execute(stmt))
        if result.rowcount != 1:
            return None
        job = self._s.get(Job, job_id)
        assert job is not None  # the UPDATE just matched it
        self._s.refresh(job)
        return job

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

    def _guard(self, job: Job, *, fenced: bool = True) -> None:
        """Raise `JobAbandoned` unless the row still has the status this copy believes.

        Every write to a job goes through here first, so a worker whose job was reaped (or
        finished) by another session can no longer overwrite that outcome: checking with
        `ensure_running` and writing later would leave a gap in which the reap commits.

        In a session bound to an owner, a write to a running job also requires that owner
        to hold the lease (`LeaseLost` otherwise). Queued jobs have no owner, and `fenced`
        is False only for a reap, whose own conditional claim already holds the row.
        """
        expected = job.status
        fence = self._fence() if fenced and expected is JobStatus.RUNNING else ()
        if not self._claim(job, Job.status == expected, *fence):
            if fence and job.status is expected:
                assert self._owner is not None  # a fence exists only with an owner
                raise LeaseLost(job, self._owner)
            raise JobAbandoned(job, expected)

    def _transition(self, job: Job, new: JobStatus, *, fenced: bool = True) -> None:
        if new not in _ALLOWED[job.status]:
            raise InvalidJobTransition(f"illegal job transition {job.status.value} -> {new.value}")
        self._guard(job, fenced=fenced)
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
            # Progress is per stage: it may fall only when a new stage begins.
            if stage is None and progress < job.progress:
                raise ValueError(f"progress cannot decrease ({job.progress} -> {progress})")
        self._guard(job)
        if stage is not None:
            job.stage = stage
            if progress is None:
                progress = 0.0
        if progress is not None:
            job.progress = progress
        # Reassign (never mutate in place) so SQLAlchemy sees the JSON change.
        if detail:
            job.stage_detail = {**job.stage_detail, **detail}
        if checkpoint:
            job.checkpoint = {**job.checkpoint, **checkpoint}
        job.lease_expires_at = utcnow() + JOB_LEASE  # reporting progress is a heartbeat
        self._s.flush()


# ----------------------------------------------------------------------- insights
_SOURCE_HASH_VERSION = "v1"


def insight_source_hash(title: str, abstract: str) -> str:
    """Hash of the exact text that evidence offsets point into: the raw title and abstract.

    A cached insight whose hash differs from its paper's current text is stale, because its
    spans may no longer line up. The version prefix lets the recipe change without
    colliding with hashes made by an older one.
    """
    payload = "\0".join((_SOURCE_HASH_VERSION, title, abstract))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class InsightKey:
    """The cache key: one insight per paper, prompt version and model."""

    paper_id: str
    prompt_version: str
    model: str


@dataclass(frozen=True)
class SpanRecord:
    field: str  # e.g. contributions[0]
    quote: str
    source: EvidenceSource
    char_start: int
    char_end: int
    match_score: float


@dataclass(frozen=True)
class InsightContent:
    """What survived verification. A dropped field is None or empty, never a placeholder."""

    confidence: float
    verified: bool  # true only when nothing was dropped
    problem: str | None = None
    method_name: str | None = None
    method_summary: str | None = None
    contributions: Sequence[str] = ()
    techniques: Sequence[str] = ()
    tasks: Sequence[str] = ()
    datasets: Sequence[str] = ()
    metrics: Sequence[Mapping[str, Any]] | None = None
    limitations: Sequence[str] = ()
    builds_on: Sequence[str] = ()
    paper_type: PaperType | None = None
    novelty_claim: str | None = None
    dropped_fields: Sequence[str] = ()
    spans: Sequence[SpanRecord] = ()

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be within [0, 1], got {self.confidence}")
        if self.verified and self.dropped_fields:
            raise ValueError("an insight with dropped fields cannot be verified")


class InsightRepository:
    """The extraction cache. Failed and unusable papers are cached too, so a re-run does not
    pay for them again; a row is reusable only while its paper's text is unchanged.

    Saving replaces any existing row for the key (a stale one, or one another job wrote
    meanwhile) together with its evidence spans, in one savepoint.
    """

    def __init__(self, session: Session) -> None:
        self._s = session

    def for_paper(self, paper_id: str) -> list[Insight]:
        """Every insight stored for a paper (one per prompt version and model), newest
        first."""
        stmt = (
            select(Insight)
            .where(Insight.paper_id == paper_id)
            .order_by(Insight.created_at.desc(), Insight.id.desc())
        )
        return list(self._s.scalars(stmt))

    def get_reusable(self, key: InsightKey, source_hash: str) -> Insight | None:
        """The cached insight for `key`, unless it is missing or stale (text changed)."""
        row = self._s.scalar(select(Insight).where(*_insight_key(key)))
        if row is None or row.source_hash != source_hash:
            return None
        return row

    def save_ok(
        self,
        key: InsightKey,
        source_hash: str,
        content: InsightContent,
        *,
        input_tokens: int,
        output_tokens: int,
    ) -> Insight:
        return self._replace(
            key, source_hash, InsightStatus.OK, content, input_tokens, output_tokens
        )

    def save_unusable(
        self,
        key: InsightKey,
        source_hash: str,
        content: InsightContent,
        *,
        input_tokens: int,
        output_tokens: int,
    ) -> Insight:
        """Extracted, but too much was dropped to use; what survived is kept for inspection."""
        return self._replace(
            key, source_hash, InsightStatus.UNUSABLE, content, input_tokens, output_tokens
        )

    def save_failed(
        self, key: InsightKey, source_hash: str, *, input_tokens: int, output_tokens: int
    ) -> Insight:
        """No usable output after the repair ladder. The row carries no content at all."""
        return self._replace(
            key, source_hash, InsightStatus.FAILED, None, input_tokens, output_tokens
        )

    def _replace(
        self,
        key: InsightKey,
        source_hash: str,
        status: InsightStatus,
        content: InsightContent | None,
        input_tokens: int,
        output_tokens: int,
    ) -> Insight:
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("token counts cannot be negative")
        row = Insight(
            paper_id=key.paper_id,
            prompt_version=key.prompt_version,
            model=key.model,
            source_hash=source_hash,
            status=status,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        if content is not None:
            _fill(row, content)
        # Deleting first takes the write lock before anything is inserted, so a concurrent
        # writer of the same key waits and then replaces this row instead of colliding.
        # The database cascades the delete to the old evidence spans.
        with self._s.begin_nested():
            self._s.execute(
                delete(Insight)
                .where(*_insight_key(key))
                .execution_options(synchronize_session="fetch")
            )
            self._s.add(row)
        return row


def _insight_key(key: InsightKey) -> tuple[ColumnElement[bool], ...]:
    return (
        Insight.paper_id == key.paper_id,
        Insight.prompt_version == key.prompt_version,
        Insight.model == key.model,
    )


def _fill(row: Insight, content: InsightContent) -> None:
    row.problem = content.problem
    row.method_name = content.method_name
    row.method_summary = content.method_summary
    row.contributions = list(content.contributions)
    row.techniques = list(content.techniques)
    row.tasks = list(content.tasks)
    row.datasets = list(content.datasets)
    if content.metrics is not None:  # left unset otherwise: SQL NULL, not a JSON `null`
        row.metrics = [dict(m) for m in content.metrics]
    row.limitations = list(content.limitations)
    row.builds_on = list(content.builds_on)
    row.paper_type = content.paper_type
    row.novelty_claim = content.novelty_claim
    row.confidence = content.confidence
    row.verified = content.verified
    row.dropped_fields = list(content.dropped_fields)
    row.spans = [
        EvidenceSpan(
            field=span.field,
            quote=span.quote,
            source=span.source,
            char_start=span.char_start,
            char_end=span.char_end,
            match_score=span.match_score,
        )
        for span in content.spans
    ]


# ---------------------------------------------------------------------- llm calls
class InvalidLLMCallTransition(ValueError):
    """A request record can be settled once, from `in_flight`, with a consistent outcome."""


# Outcomes where the provider sent a response, and therefore reported usage.
ANSWERED = frozenset(
    {
        LLMCallStatus.OK,
        LLMCallStatus.INVALID_OUTPUT,
        LLMCallStatus.TRUNCATED,
        LLMCallStatus.REFUSED,
    }
)


@dataclass(frozen=True)
class ReportedUsage:
    """Usage from a provider response, with its cost already priced."""

    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_inr: float

    def __post_init__(self) -> None:
        if min(self.input_tokens, self.output_tokens, self.cost_usd, self.cost_inr) < 0:
            raise ValueError("usage and cost cannot be negative")


@dataclass(frozen=True)
class JobRequestUsage:
    requests: int  # every request recorded for the job, settled or not
    unsettled: int  # still `in_flight`: in progress, or lost when a process died
    unknown_cost: int  # requests with no reported usage (includes the unsettled ones)
    cost_usd: float  # known spend only
    cost_inr: float


class LLMCallRepository:
    """Ledger of provider requests: one row per request actually sent.

    `open_request` records the request before it is sent and `settle` records its outcome,
    so the caller should commit after each, and a crash in between still leaves the request
    counted. Insight-cache hits are not requests and have no way in here.
    """

    def __init__(self, session: Session) -> None:
        self._s = session

    def open_request(
        self,
        *,
        purpose: str,
        model: str,
        prompt_version: str,
        job_id: UUID | None = None,
        paper_id: str | None = None,
        subject_key: str | None = None,
        attempt: int = 1,
    ) -> LLMCall:
        if attempt < 1:
            raise ValueError(f"attempt must be >= 1, got {attempt}")
        call = LLMCall(
            job_id=job_id,
            paper_id=paper_id,
            subject_key=subject_key,
            purpose=purpose,
            model=model,
            prompt_version=prompt_version,
            attempt=attempt,
            status=LLMCallStatus.IN_FLIGHT,
        )
        self._s.add(call)
        self._s.flush()
        return call

    def settle(
        self,
        call: LLMCall,
        status: LLMCallStatus,
        *,
        latency_ms: int,
        usage: ReportedUsage | None = None,
        error: str | None = None,
    ) -> LLMCall:
        """Record how the request ended. A response always carries usage; an error never does."""
        if call.status is not LLMCallStatus.IN_FLIGHT:
            raise InvalidLLMCallTransition(f"request {call.id} is already {call.status.value}")
        if status is LLMCallStatus.IN_FLIGHT:
            raise InvalidLLMCallTransition("settle needs a final status")
        if (status in ANSWERED) != (usage is not None):
            raise InvalidLLMCallTransition(
                f"{status.value} must {'' if status in ANSWERED else 'not '}carry usage"
            )
        if latency_ms < 0:
            raise ValueError(f"latency cannot be negative, got {latency_ms}")
        call.status, call.latency_ms, call.error = status, latency_ms, error
        if usage is not None:
            call.input_tokens, call.output_tokens = usage.input_tokens, usage.output_tokens
            call.cost_usd, call.cost_inr = usage.cost_usd, usage.cost_inr
        self._s.flush()
        return call

    def usage_for_job(
        self, job_id: UUID, *, purposes: Collection[str] | None = None
    ) -> JobRequestUsage:
        """The job's requests, or only those whose `purpose` is in `purposes` (Phase 7: one
        job runs both LLM stages, and each stage budgets and reports its own requests)."""
        stmt = select(
            func.count(),
            func.count().filter(LLMCall.status == LLMCallStatus.IN_FLIGHT),
            func.count().filter(LLMCall.cost_usd.is_(None)),
            func.sum(LLMCall.cost_usd),
            func.sum(LLMCall.cost_inr),
        ).where(LLMCall.job_id == job_id)
        if purposes is not None:
            if not purposes:
                raise ValueError("purposes, when given, must name at least one purpose")
            stmt = stmt.where(LLMCall.purpose.in_(sorted(purposes)))
        requests, unsettled, unknown, usd, inr = self._s.execute(stmt).one()
        # SUM over no priced rows is NULL: nothing known has been spent yet.
        return JobRequestUsage(
            requests=requests,
            unsettled=unsettled,
            unknown_cost=unknown,
            cost_usd=usd or 0.0,
            cost_inr=inr or 0.0,
        )


# ------------------------------------------------------------------ concepts and graph
def vector_to_bytes(vector: np.ndarray) -> bytes:
    """A concept vector as stored in `concepts.embedding`: float32 little-endian."""
    array = np.asarray(vector, dtype="<f4")
    if array.ndim != 1 or array.size == 0:
        raise ValueError("a concept vector must be a non-empty 1-D array")
    return array.tobytes()


def vector_from_bytes(blob: bytes | None) -> np.ndarray | None:
    if not blob or len(blob) % 4:
        return None
    return np.frombuffer(blob, dtype="<f4").astype(np.float32)


@dataclass(frozen=True)
class StoredAlias:
    alias_norm: str
    label_norm: str  # of the concept it points to
    source: AliasSource


@dataclass(frozen=True)
class NewConcept:
    label_norm: str
    canonical_label: str
    kind: ConceptKind
    vector: np.ndarray


# The concept kind a paper -> concept edge implies; BUILDS_ON and IMPROVES imply none.
RELATION_KIND: Mapping[Relation, ConceptKind] = {
    Relation.INTRODUCES: ConceptKind.METHOD,
    Relation.USES: ConceptKind.TECHNIQUE,
    Relation.SURVEYS: ConceptKind.TECHNIQUE,
    Relation.ADDRESSES: ConceptKind.TASK,
    Relation.EVALUATES_ON: ConceptKind.DATASET,
}
_KIND_ORDER = {kind: i for i, kind in enumerate(ConceptKind)}


class ConceptRepository:
    """Concepts and their aliases. Concepts are global (one per `label_norm`)."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def all(self) -> list[Concept]:
        """Every concept, in id (creation) order."""
        return list(self._s.scalars(select(Concept).order_by(Concept.id)))

    def all_aliases(self) -> list[StoredAlias]:
        stmt = (
            select(ConceptAlias.alias_norm, Concept.label_norm, ConceptAlias.source)
            .join(Concept, Concept.id == ConceptAlias.concept_id)
            .order_by(ConceptAlias.alias_norm)
        )
        return [StoredAlias(a, k, src) for a, k, src in self._s.execute(stmt)]

    def by_ids(self, ids: Iterable[int]) -> dict[int, Concept]:
        found: dict[int, Concept] = {}
        for chunk in _chunks(sorted(set(ids))):
            found.update(
                {c.id: c for c in self._s.scalars(select(Concept).where(Concept.id.in_(chunk)))}
            )
        return found

    def by_label_norm(self, norms: Sequence[str]) -> dict[str, Concept]:
        found: dict[str, Concept] = {}
        for chunk in _chunks(list(dict.fromkeys(norms))):
            stmt = select(Concept).where(Concept.label_norm.in_(chunk))
            found.update({c.label_norm: c for c in self._s.scalars(stmt)})
        return found

    def add_many(self, concepts: Iterable[NewConcept]) -> dict[str, Concept]:
        """Insert new concepts with their vectors; returns label_norm -> row (ids flushed)."""
        rows: dict[str, Concept] = {}
        for c in concepts:
            if c.label_norm in rows:
                raise ValueError(f"concept {c.label_norm!r} added twice")
            row = Concept(
                canonical_label=c.canonical_label,
                label_norm=c.label_norm,
                kind=c.kind,
                embedding=vector_to_bytes(c.vector),
                mention_count=0,
            )
            self._s.add(row)
            rows[c.label_norm] = row
        self._s.flush()
        return rows

    def set_vector(self, concept: Concept, vector: np.ndarray) -> None:
        concept.embedding = vector_to_bytes(vector)
        self._s.flush()

    def upsert_aliases(self, aliases: Iterable[tuple[str, int, AliasSource]]) -> int:
        """Insert `(alias_norm, concept_id, source)` rows, repointing existing ones."""
        batch = {norm: (concept_id, source) for norm, concept_id, source in aliases}
        if not batch:
            return 0
        existing: dict[str, ConceptAlias] = {}
        for chunk in _chunks(list(batch)):
            stmt = select(ConceptAlias).where(ConceptAlias.alias_norm.in_(chunk))
            existing.update({row.alias_norm: row for row in self._s.scalars(stmt)})
        for norm, (concept_id, source) in batch.items():
            row = existing.get(norm)
            if row is None:
                self._s.add(ConceptAlias(alias_norm=norm, concept_id=concept_id, source=source))
            else:
                row.concept_id, row.source = concept_id, source
        self._s.flush()
        return len(batch)

    def delete_aliases(self, alias_norms: Iterable[str]) -> int:
        """Delete the alias rows with these norms; returns how many existed."""
        norms = list(dict.fromkeys(alias_norms))
        deleted = 0
        for chunk in _chunks(norms):
            for row in self._s.scalars(
                select(ConceptAlias).where(ConceptAlias.alias_norm.in_(chunk))
            ):
                self._s.delete(row)
                deleted += 1
        self._s.flush()
        return deleted

    def recompute(self, concept_ids: Iterable[int]) -> None:
        """Derive `mention_count`, `kind` and `first_seen_paper_id` from global edges.

        - `mention_count`: distinct papers with a global paper -> concept edge to it;
        - `kind`: plurality, over those papers, of the kinds their edge relations imply
          (`RELATION_KIND`; a paper counts once per implied kind), ties by `ConceptKind`
          declaration order; with no kind-bearing edge the stored kind is kept;
        - `first_seen_paper_id`: the earliest-published such paper (unknown dates last,
          ties by paper id); NULL when there is none.
        Recomputed, never incremented, so running it twice changes nothing.
        """
        ids = sorted(set(concept_ids))
        if not ids:
            return
        papers: dict[str, set[str]] = {str(i): set() for i in ids}
        kinds: dict[str, set[tuple[str, ConceptKind]]] = {str(i): set() for i in ids}
        for chunk in _chunks([str(i) for i in ids]):
            stmt = select(GraphEdge.dst_id, GraphEdge.src_id, GraphEdge.relation).where(
                GraphEdge.landscape_id.is_(None),
                GraphEdge.src_type == NodeType.PAPER,
                GraphEdge.dst_type == NodeType.CONCEPT,
                GraphEdge.dst_id.in_(chunk),
            )
            for dst, src, relation in self._s.execute(stmt):
                papers[dst].add(src)
                if (kind := RELATION_KIND.get(relation)) is not None:
                    kinds[dst].add((src, kind))

        all_papers = sorted({p for ps in papers.values() for p in ps})
        published: dict[str, datetime | None] = {}
        for chunk in _chunks(all_papers):
            dates = select(Paper.id, Paper.published_at).where(Paper.id.in_(chunk))
            published.update({pid: _utc(at) for pid, at in self._s.execute(dates)})

        def seen_order(pid: str) -> tuple[int, datetime, str]:
            at = published.get(pid)
            return (at is None, at or datetime.min.replace(tzinfo=UTC), pid)

        rows: list[Concept] = []
        for id_chunk in _chunks(ids):
            rows.extend(self._s.scalars(select(Concept).where(Concept.id.in_(id_chunk))))
        for concept in rows:
            key = str(concept.id)
            concept.mention_count = len(papers[key])
            counts = Counter(kind for _paper, kind in kinds[key])
            if counts:
                concept.kind = min(counts, key=lambda k: (-counts[k], _KIND_ORDER[k]))
            concept.first_seen_paper_id = min(papers[key], key=seen_order) if papers[key] else None
        self._s.flush()


@dataclass(frozen=True)
class EdgeRecord:
    src_type: NodeType
    src_id: str
    dst_type: NodeType
    dst_id: str
    relation: Relation
    weight: float
    insight_id: int | None  # must not be None: inserting it raises


@dataclass(frozen=True)
class EdgeReplacement:
    deleted: int
    inserted: int
    touched_concept_ids: frozenset[int]  # concept ends of deleted and inserted edges


class MissingProvenance(ValueError):
    """An edge without an insight id may not be stored."""


class GraphEdgeRepository:
    """Global graph edges (`landscape_id IS NULL`), and their landscape-scoped copies."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def for_papers(self, paper_ids: Sequence[str]) -> list[GraphEdge]:
        """Global edges whose source is one of `paper_ids`, in id order."""
        rows: list[GraphEdge] = []
        for chunk in _chunks(list(dict.fromkeys(paper_ids))):
            stmt = select(GraphEdge).where(
                GraphEdge.landscape_id.is_(None),
                GraphEdge.src_type == NodeType.PAPER,
                GraphEdge.src_id.in_(chunk),
            )
            rows.extend(self._s.scalars(stmt))
        return sorted(rows, key=lambda e: e.id)

    def delete_without_provenance(self) -> tuple[int, frozenset[int]]:
        """Delete every global edge whose `insight_id` is NULL, whatever its source.

        Such edges appear when an insight is deleted (re-extraction replaces the row and
        the foreign key sets the edge's provenance to NULL). Returns the number deleted
        and the concept ids those edges pointed at.
        """
        stmt = select(GraphEdge).where(
            GraphEdge.landscape_id.is_(None), GraphEdge.insight_id.is_(None)
        )
        touched: set[int] = set()
        deleted = 0
        for row in self._s.scalars(stmt).all():
            if row.dst_type is NodeType.CONCEPT:
                touched.add(int(row.dst_id))
            self._s.delete(row)
            deleted += 1
        self._s.flush()
        return deleted, frozenset(touched)

    def replace_for_papers(
        self, paper_ids: Sequence[str], edges: Iterable[EdgeRecord]
    ) -> EdgeReplacement:
        """Delete the global edges sourced at `paper_ids`, then insert `edges`.

        Every new edge must start at one of `paper_ids` and carry an insight id, so a
        re-run, or a re-extracted insight with a new id, leaves no stale edge and no edge
        without provenance for those papers.
        """
        scope = list(dict.fromkeys(paper_ids))
        allowed = set(scope)
        records = list(edges)
        for e in records:
            if e.insight_id is None:
                raise MissingProvenance(
                    f"edge {e.src_id} -{e.relation.value}-> {e.dst_id} has no insight_id"
                )
            if e.src_type is not NodeType.PAPER or e.src_id not in allowed:
                raise ValueError(f"edge source {e.src_id} is outside the papers being replaced")

        touched: set[int] = set()
        deleted = 0
        for old in self.for_papers(scope):
            if old.dst_type is NodeType.CONCEPT:
                touched.add(int(old.dst_id))
            self._s.delete(old)
            deleted += 1
        self._s.flush()  # the deletes must reach the database before the unique index sees inserts

        for e in records:
            if e.dst_type is NodeType.CONCEPT:
                touched.add(int(e.dst_id))
            self._s.add(
                GraphEdge(
                    landscape_id=None,
                    src_type=e.src_type,
                    src_id=e.src_id,
                    dst_type=e.dst_type,
                    dst_id=e.dst_id,
                    relation=e.relation,
                    weight=e.weight,
                    insight_id=e.insight_id,
                )
            )
        self._s.flush()
        return EdgeReplacement(deleted, len(records), frozenset(touched))

    def for_landscape(self, landscape_id: int) -> list[GraphEdge]:
        """The landscape-scoped edges of one landscape, in id order."""
        stmt = select(GraphEdge).where(GraphEdge.landscape_id == landscape_id)
        return sorted(self._s.scalars(stmt), key=lambda e: e.id)

    def copy_to_landscape(self, landscape_id: int, edges: Iterable[EdgeRecord]) -> int:
        """Insert landscape-scoped copies of `edges`; returns how many.

        Every copy must carry an insight id (`MissingProvenance` otherwise, before anything
        is written), so a landscape never stores an edge without a source.
        """
        records = list(edges)
        for e in records:
            if e.insight_id is None:
                raise MissingProvenance(
                    f"edge {e.src_id} -{e.relation.value}-> {e.dst_id} has no insight_id"
                )
        for e in records:
            self._s.add(
                GraphEdge(
                    landscape_id=landscape_id,
                    src_type=e.src_type,
                    src_id=e.src_id,
                    dst_type=e.dst_type,
                    dst_id=e.dst_id,
                    relation=e.relation,
                    weight=e.weight,
                    insight_id=e.insight_id,
                )
            )
        self._s.flush()
        return len(records)


# ----------------------------------------------------------------------- landscapes
@dataclass(frozen=True)
class LandscapeRecord:
    topic_id: int
    job_id: UUID
    version: int
    generated_at: datetime
    model: str
    prompt_version: str
    embedding_model: str


@dataclass(frozen=True)
class ThemeRecord:
    rank: int
    title: str
    description: str
    paper_ids: list[str]
    concept_ids: list[int]
    centroid: bytes | None
    coherence: float | None


@dataclass(frozen=True)
class LandscapePaperRecord:
    paper_id: str
    theme_rank: int
    rank: int
    final_score: float
    score_breakdown: dict[str, Any]
    role: PaperRole


class LandscapeRepository:
    """Versioned landscapes with their themes and papers. At most one landscape per topic
    is current (`is_current`; a partial unique index guarantees it): `create` makes the new
    version current, so the caller retires the previous one first, in the same transaction.
    """

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, landscape_id: int) -> Landscape | None:
        return self._s.get(Landscape, landscape_id)

    def current_for_topic(self, topic_id: int) -> Landscape | None:
        stmt = select(Landscape).where(
            Landscape.topic_id == topic_id, Landscape.is_current.is_(True)
        )
        return self._s.scalar(stmt)

    def by_version(self, topic_id: int, version: int) -> Landscape | None:
        stmt = select(Landscape).where(Landscape.topic_id == topic_id, Landscape.version == version)
        return self._s.scalar(stmt)

    def recent_current(self, limit: int) -> list[tuple[Landscape, Topic, int]]:
        """The current complete landscapes, newest first, each with its topic and the number
        of papers it selected (for the API's topic list)."""
        counts = (
            select(LandscapePaper.landscape_id, func.count().label("n"))
            .group_by(LandscapePaper.landscape_id)
            .subquery()
        )
        stmt = (
            select(Landscape, Topic, func.coalesce(counts.c.n, 0))
            .join(Topic, Topic.id == Landscape.topic_id)
            .outerjoin(counts, counts.c.landscape_id == Landscape.id)
            .where(Landscape.is_current.is_(True), Landscape.status == LandscapeStatus.COMPLETE)
            .order_by(Landscape.generated_at.desc(), Landscape.id.desc())
            .limit(limit)
        )
        found: list[tuple[Landscape, Topic, int]] = []
        for record in self._s.execute(stmt).all():
            row, topic, n = cast(tuple[Landscape, Topic, int], tuple(record))
            found.append((row, topic, int(n)))
        return found

    def next_version(self, topic_id: int) -> int:
        stmt = select(func.max(Landscape.version)).where(Landscape.topic_id == topic_id)
        latest = self._s.scalar(stmt)
        return 1 if latest is None else int(latest) + 1

    def retire_current(self, topic_id: int) -> list[int]:
        """Mark the topic's current landscape(s) not current; returns their ids."""
        retired = []
        for row in self._s.scalars(
            select(Landscape).where(Landscape.topic_id == topic_id, Landscape.is_current.is_(True))
        ).all():
            row.is_current = False
            retired.append(row.id)
        self._s.flush()  # before the new current row meets the partial unique index
        return retired

    def create(self, record: LandscapeRecord) -> Landscape:
        """Insert the new current landscape as `building` (retire the previous one first);
        `set_document` completes it. Both belong in one transaction."""
        row = Landscape(
            topic_id=record.topic_id,
            job_id=record.job_id,
            version=record.version,
            status=LandscapeStatus.BUILDING,
            model=record.model,
            prompt_version=record.prompt_version,
            embedding_model=record.embedding_model,
            generated_at=record.generated_at,
            is_current=True,
        )
        self._s.add(row)
        self._s.flush()
        return row

    def set_document(
        self,
        landscape: Landscape,
        *,
        overview_md: str,
        coverage: dict[str, Any],
        timeline: list[Any],
        open_problems: list[Any],
    ) -> Landscape:
        """Store the document's own columns and mark the landscape `complete`."""
        landscape.overview_md = overview_md
        landscape.coverage = coverage
        landscape.timeline = timeline
        landscape.open_problems = open_problems
        landscape.status = LandscapeStatus.COMPLETE
        self._s.flush()
        return landscape

    def add_themes(self, landscape: Landscape, themes: Iterable[ThemeRecord]) -> dict[int, Theme]:
        """Insert the themes; returns rank -> row (ids flushed)."""
        rows: dict[int, Theme] = {}
        for t in themes:
            if t.rank in rows:
                raise ValueError(f"theme rank {t.rank} added twice")
            row = Theme(
                landscape_id=landscape.id,
                rank=t.rank,
                title=t.title,
                description=t.description,
                paper_ids=list(t.paper_ids),
                concept_ids=list(t.concept_ids),
                centroid=t.centroid,
                coherence=t.coherence,
            )
            self._s.add(row)
            rows[t.rank] = row
        self._s.flush()
        return rows

    def add_papers(
        self,
        landscape: Landscape,
        themes: Mapping[int, Theme],
        papers: Iterable[LandscapePaperRecord],
    ) -> int:
        """Insert the landscape's papers, each in the theme of its `theme_rank`."""
        count = 0
        for p in papers:
            self._s.add(
                LandscapePaper(
                    landscape_id=landscape.id,
                    paper_id=p.paper_id,
                    theme_id=themes[p.theme_rank].id,
                    rank=p.rank,
                    final_score=p.final_score,
                    score_breakdown=dict(p.score_breakdown),
                    role=p.role,
                )
            )
            count += 1
        self._s.flush()
        return count

    def themes(self, landscape_id: int) -> list[Theme]:
        stmt = select(Theme).where(Theme.landscape_id == landscape_id).order_by(Theme.rank)
        return list(self._s.scalars(stmt))

    def papers(self, landscape_id: int) -> list[LandscapePaper]:
        stmt = (
            select(LandscapePaper)
            .where(LandscapePaper.landscape_id == landscape_id)
            .order_by(LandscapePaper.rank, LandscapePaper.paper_id)
        )
        return list(self._s.scalars(stmt))


# ------------------------------------------------------------- learning (R3.2 step B0)
@dataclass(frozen=True)
class SentenceRow:
    """One indexed sentence to store (`text` is `abstract[char_start:char_end]`)."""

    idx: int
    text: str
    char_start: int
    char_end: int
    role: SentenceRole


_IN_CHUNK = 500  # stay well below SQLite's bound-parameter limit


class EvidenceSentenceRepository:
    """The sentences of stored abstracts. A paper's sentences are replaced as a whole."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def stamps(self, paper_ids: Collection[str]) -> dict[str, tuple[str, str]]:
        """`paper_id -> (source_hash, index_version)` for papers that have sentences. A paper
        whose rows disagree on either value gets `("", "")`, so it is indexed again."""
        found: dict[str, set[tuple[str, str]]] = {}
        ids = sorted(paper_ids)
        for start in range(0, len(ids), _IN_CHUNK):
            stmt = (
                select(
                    EvidenceSentence.paper_id,
                    EvidenceSentence.source_hash,
                    EvidenceSentence.index_version,
                )
                .where(EvidenceSentence.paper_id.in_(ids[start : start + _IN_CHUNK]))
                .distinct()
            )
            for paper_id, source_hash, version in self._s.execute(stmt).all():
                found.setdefault(paper_id, set()).add((source_hash, version))
        return {p: (next(iter(v)) if len(v) == 1 else ("", "")) for p, v in found.items()}

    def replace(
        self, paper_id: str, rows: Sequence[SentenceRow], *, source_hash: str, index_version: str
    ) -> None:
        self._s.execute(delete(EvidenceSentence).where(EvidenceSentence.paper_id == paper_id))
        self._s.add_all(
            EvidenceSentence(
                paper_id=paper_id,
                idx=r.idx,
                text=r.text,
                char_start=r.char_start,
                char_end=r.char_end,
                role=r.role,
                source_hash=source_hash,
                index_version=index_version,
            )
            for r in rows
        )
        self._s.flush()

    def for_papers(self, paper_ids: Collection[str]) -> list[EvidenceSentence]:
        ids = sorted(paper_ids)
        rows: list[EvidenceSentence] = []
        for start in range(0, len(ids), _IN_CHUNK):
            stmt = select(EvidenceSentence).where(
                EvidenceSentence.paper_id.in_(ids[start : start + _IN_CHUNK])
            )
            rows.extend(self._s.scalars(stmt))
        rows.sort(key=lambda r: (r.paper_id, r.idx))
        return rows


class CourseRepository:
    """Versioned courses, counted per topic and format (`COURSE_FORMAT_B0` = 1, the concept
    course; `COURSE_FORMAT_A4` = 2). At most one course per topic and format is current (a
    partial unique index guarantees it): `create` retires the previous current course of the
    same format first, in the same transaction, and never touches the other format's."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def current_for_topic(self, topic_id: int, *, format: int = COURSE_FORMAT_B0) -> Course | None:
        stmt = select(Course).where(
            Course.topic_id == topic_id, Course.format == format, Course.is_current.is_(True)
        )
        return self._s.scalar(stmt)

    def all_current(self, *, format: int = COURSE_FORMAT_B0) -> list[Course]:
        """The current course of `format` of every topic that has one, by topic id."""
        stmt = (
            select(Course)
            .where(Course.format == format, Course.is_current.is_(True))
            .order_by(Course.topic_id)
        )
        return list(self._s.scalars(stmt))

    def next_version(self, topic_id: int, *, format: int = COURSE_FORMAT_B0) -> int:
        latest = self._s.scalar(
            select(func.max(Course.version)).where(
                Course.topic_id == topic_id, Course.format == format
            )
        )
        return 1 if latest is None else int(latest) + 1

    def create(
        self,
        *,
        topic_id: int,
        landscape_id: int | None,
        version: int,
        inputs: Mapping[str, Any],
        document: Mapping[str, Any],
        built_at: datetime,
        format: int = COURSE_FORMAT_B0,
        primer_sha256: str | None = None,
        primer_reviewed: bool | None = None,
    ) -> Course:
        """A B0 course needs its primer's sha256 and review flag; an A4 course has neither."""
        if format == COURSE_FORMAT_B0:
            if primer_sha256 is None or primer_reviewed is None:
                raise ValueError("a B0 course needs primer_sha256 and primer_reviewed")
        elif format == COURSE_FORMAT_A4:
            if primer_sha256 is not None or primer_reviewed is not None:
                raise ValueError("an A4 course has no primer")
        else:
            raise ValueError(f"unknown course format {format!r}")
        self._s.execute(
            update(Course)
            .where(
                Course.topic_id == topic_id,
                Course.format == format,
                Course.is_current.is_(True),
            )
            .values(is_current=False)
        )
        self._s.flush()
        row = Course(
            topic_id=topic_id,
            format=format,
            landscape_id=landscape_id,
            version=version,
            is_current=True,
            primer_sha256=primer_sha256,
            primer_reviewed=primer_reviewed,
            inputs=dict(inputs),
            document=dict(document),
            built_at=built_at,
        )
        self._s.add(row)
        self._s.flush()
        return row


# ------------------------------------------------------------- learning sources (A3)
@dataclass(frozen=True)
class SourceRecord:
    """One fetched document to store; `text` is already canonical (the storage normaliser)."""

    kind: SourceKind
    paper_id: str | None
    url: str
    version_label: str
    licence: str
    title: str
    text: str
    sha256: str
    parser_version: str
    fetched_at: datetime


@dataclass(frozen=True)
class PassageRecord:
    """A passage with its vector: `text` must equal `source.text[char_start:char_end]`."""

    idx: int
    section_path: str
    kind: PassageKind
    text: str
    char_start: int
    char_end: int
    vector: np.ndarray  # 1-D float32
    text_hash: str


@dataclass(frozen=True)
class SourceStamp:
    id: int
    paper_id: str | None
    url: str
    version_label: str
    parser_version: str
    title: str


class SourceRepository:
    """Fetched documents with their passages and passage vectors.

    `store` replaces the document's previous rows (another version, revision or parser) in
    the caller's transaction, but never a row with the same version and parser: a concurrent
    run that stored that one first makes the insert fail on the unique constraint
    (`IntegrityError`), which the caller reports as a duplicate."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def stamps_for_papers(self, paper_ids: Collection[str]) -> dict[str, list[SourceStamp]]:
        found: dict[str, list[SourceStamp]] = {}
        for chunk in _chunks(sorted(set(paper_ids))):
            stmt = select(Source).where(
                Source.kind == SourceKind.ARXIV_HTML, Source.paper_id.in_(chunk)
            )
            for row in self._s.scalars(stmt):
                assert row.paper_id is not None
                found.setdefault(row.paper_id, []).append(_stamp(row))
        return found

    def stamps_for_urls(self, kind: SourceKind, urls: Collection[str]) -> dict[str, SourceStamp]:
        found: dict[str, SourceStamp] = {}
        for chunk in _chunks(sorted(set(urls))):
            stmt = select(Source).where(Source.kind == kind, Source.url.in_(chunk))
            for row in self._s.scalars(stmt):
                found[row.url] = _stamp(row)
        return found

    def store(
        self,
        record: SourceRecord,
        passages: Sequence[PassageRecord],
        *,
        embedding_model: str,
        created_at: datetime,
    ) -> Source:
        for p in passages:
            if record.text[p.char_start : p.char_end] != p.text:
                raise ValueError(f"passage {p.idx} does not match the source text at its offsets")
            if p.vector.ndim != 1 or p.vector.size == 0:
                raise ValueError(f"passage {p.idx} needs a non-empty 1-D vector")
        same_document = (
            Source.paper_id == record.paper_id
            if record.kind is SourceKind.ARXIV_HTML
            else Source.url == record.url
        )
        replaced = self._s.scalars(
            select(Source).where(
                Source.kind == record.kind,
                same_document,
                ~(
                    (Source.version_label == record.version_label)
                    & (Source.parser_version == record.parser_version)
                ),
            )
        ).all()
        for old in replaced:  # through the ORM, so passages and vectors leave the session too
            self._s.delete(old)
        if replaced:
            self._s.flush()
        row = Source(
            kind=record.kind,
            paper_id=record.paper_id,
            url=record.url,
            version_label=record.version_label,
            licence=record.licence,
            title=record.title,
            text=record.text,
            sha256=record.sha256,
            parser_version=record.parser_version,
            fetched_at=record.fetched_at,
        )
        self._s.add(row)
        self._s.flush()
        for p in passages:
            vector = np.ascontiguousarray(p.vector, dtype=np.float32)
            passage = Passage(
                source_id=row.id,
                idx=p.idx,
                section_path=p.section_path,
                kind=p.kind,
                text=p.text,
                char_start=p.char_start,
                char_end=p.char_end,
            )
            passage.embedding = PassageEmbedding(
                model=embedding_model,
                dim=int(vector.shape[0]),
                vector=vector.tobytes(),
                text_hash=p.text_hash,
                created_at=created_at,
            )
            self._s.add(passage)
        self._s.flush()
        return row

    def exists(self, kind: SourceKind, url: str, version_label: str) -> bool:
        """Whether a source with this unique key is stored."""
        stmt = select(Source.id).where(
            Source.kind == kind, Source.url == url, Source.version_label == version_label
        )
        return self._s.scalar(stmt) is not None

    def purge(self, kind: SourceKind) -> int:
        """Delete every source of `kind` (passages and vectors go by cascade). Returns the
        number of documents deleted."""
        ids = list(self._s.scalars(select(Source.id).where(Source.kind == kind)))
        for chunk in _chunks(ids):
            # Passages and vectors go by the database's ON DELETE CASCADE.
            self._s.execute(
                delete(Source)
                .where(Source.id.in_(chunk))
                .execution_options(synchronize_session=False)
            )
        self._s.expire_all()
        self._s.flush()
        return len(ids)

    def count(self, kind: SourceKind | None = None) -> int:
        stmt = select(func.count()).select_from(Source)
        if kind is not None:
            stmt = stmt.where(Source.kind == kind)
        return self._s.scalar(stmt) or 0

    def passages(self, source_id: int) -> list[Passage]:
        stmt = select(Passage).where(Passage.source_id == source_id).order_by(Passage.idx)
        return list(self._s.scalars(stmt))


def _stamp(row: Source) -> SourceStamp:
    return SourceStamp(
        row.id, row.paper_id, row.url, row.version_label, row.parser_version, row.title
    )


class PaperExternalRepository:
    """OpenAlex and licence facts about papers. Citation counts live here, never in
    `papers.citation_count` (that column feeds the ranker)."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get_many(self, paper_ids: Collection[str]) -> dict[str, PaperExternal]:
        found: dict[str, PaperExternal] = {}
        for chunk in _chunks(sorted(set(paper_ids))):
            stmt = select(PaperExternal).where(PaperExternal.paper_id.in_(chunk))
            found.update({row.paper_id: row for row in self._s.scalars(stmt)})
        return found

    def _row(self, paper_id: str) -> PaperExternal:
        row = self._s.get(PaperExternal, paper_id)
        if row is None:
            row = PaperExternal(paper_id=paper_id)
            self._s.add(row)
        return row

    def record_openalex(
        self,
        paper_id: str,
        *,
        openalex_id: str | None,
        cited_by_count: int | None,
        fetched_at: datetime,
    ) -> None:
        row = self._row(paper_id)
        row.openalex_id = openalex_id
        row.cited_by_count = cited_by_count
        row.openalex_fetched_at = fetched_at
        self._s.flush()

    def record_licence(self, paper_id: str, licence: str, *, fetched_at: datetime) -> None:
        row = self._row(paper_id)
        row.arxiv_licence = licence
        row.licence_fetched_at = fetched_at
        self._s.flush()


@dataclass(frozen=True)
class ReferenceRecord:
    cited_openalex_id: str
    cited_arxiv_id: str | None
    cited_doi: str | None
    cited_title: str | None
    cited_year: int | None


class PaperReferenceRepository:
    """One level of references per paper, replaced as a whole."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def for_papers(self, paper_ids: Collection[str]) -> list[PaperReference]:
        rows: list[PaperReference] = []
        for chunk in _chunks(sorted(set(paper_ids))):
            stmt = select(PaperReference).where(PaperReference.citing_paper_id.in_(chunk))
            rows.extend(self._s.scalars(stmt))
        rows.sort(key=lambda r: (r.citing_paper_id, r.id))
        return rows

    def replace(self, paper_id: str, references: Sequence[ReferenceRecord]) -> int:
        self._s.execute(delete(PaperReference).where(PaperReference.citing_paper_id == paper_id))
        seen: set[str] = set()
        for ref in references:
            if ref.cited_openalex_id in seen:
                continue
            seen.add(ref.cited_openalex_id)
            self._s.add(
                PaperReference(
                    citing_paper_id=paper_id,
                    cited_openalex_id=ref.cited_openalex_id,
                    cited_arxiv_id=ref.cited_arxiv_id,
                    cited_doi=ref.cited_doi,
                    cited_title=ref.cited_title,
                    cited_year=ref.cited_year,
                )
            )
        self._s.flush()
        return len(seen)


@dataclass(frozen=True)
class FoundationRecord:
    openalex_id: str
    paper_id: str | None
    title: str
    year: int | None
    cited_by_pool: int
    rank: int


class TopicFoundationRepository:
    """A topic's foundation papers, replaced together on each build that changes them."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def for_topic(self, topic_id: int) -> list[TopicFoundation]:
        stmt = (
            select(TopicFoundation)
            .where(TopicFoundation.topic_id == topic_id)
            .order_by(TopicFoundation.rank)
        )
        return list(self._s.scalars(stmt))

    def replace(
        self,
        topic_id: int,
        rows: Sequence[FoundationRecord],
        *,
        rule_version: str,
        built_at: datetime,
    ) -> None:
        self._s.execute(delete(TopicFoundation).where(TopicFoundation.topic_id == topic_id))
        self._s.flush()
        self._s.add_all(
            TopicFoundation(
                topic_id=topic_id,
                openalex_id=r.openalex_id,
                paper_id=r.paper_id,
                title=r.title,
                year=r.year,
                cited_by_pool=r.cited_by_pool,
                rank=r.rank,
                rule_version=rule_version,
                built_at=built_at,
            )
            for r in rows
        )
        self._s.flush()


# ------------------------------------------------- curriculum, lessons, deep insights (A4)
@dataclass(frozen=True)
class CurriculumRecord:
    """One entry of the concept library to store (`data/curriculum/concepts.yaml`)."""

    slug: str
    label: str
    aliases: tuple[str, ...]
    kind: CurriculumKind
    level: int  # 1 beginner, 2 intermediate, 3 advanced
    origin: CurriculumOrigin
    concept_id: int | None = None  # the Phase 5 concept of the same idea


class CyclicPrerequisite(ValueError):
    """The prerequisite edge would close a cycle in the concept library."""


class CurriculumRepository:
    """The global concept library and its prerequisite edges.

    The prerequisite graph stays acyclic: `add_prerequisite` refuses an edge whose target
    already (transitively) requires its source. It reads the edges in this session, so two
    writers adding opposite edges concurrently are not caught; the library is written by one
    sync at a time (A4.4).
    """

    def __init__(self, session: Session) -> None:
        self._s = session

    def by_slug(self, slug: str) -> CurriculumConcept | None:
        return self._s.scalar(select(CurriculumConcept).where(CurriculumConcept.slug == slug))

    def all(self) -> list[CurriculumConcept]:
        return list(self._s.scalars(select(CurriculumConcept).order_by(CurriculumConcept.slug)))

    def upsert(self, record: CurriculumRecord) -> CurriculumConcept:
        """Insert the entry, or update the stored one with the same slug in place (its id
        and prerequisite edges are kept)."""
        if not 1 <= record.level <= 3:
            raise ValueError(f"level must be 1, 2 or 3, got {record.level}")
        row = self.by_slug(record.slug)
        if row is None:
            row = CurriculumConcept(slug=record.slug)
            self._s.add(row)
        row.label = record.label
        row.aliases = list(record.aliases)
        row.kind = record.kind
        row.level = record.level
        row.origin = record.origin
        row.concept_id = record.concept_id
        self._s.flush()
        return row

    def edges(self) -> list[tuple[int, int]]:
        """Every (concept_id, requires_id) pair, in a fixed order."""
        stmt = select(ConceptPrerequisite.concept_id, ConceptPrerequisite.requires_id).order_by(
            ConceptPrerequisite.concept_id, ConceptPrerequisite.requires_id
        )
        return [(int(a), int(b)) for a, b in self._s.execute(stmt).all()]

    def prerequisites(self, concept_id: int) -> list[CurriculumConcept]:
        """What `concept_id` directly requires, by slug."""
        stmt = (
            select(CurriculumConcept)
            .join(ConceptPrerequisite, ConceptPrerequisite.requires_id == CurriculumConcept.id)
            .where(ConceptPrerequisite.concept_id == concept_id)
            .order_by(CurriculumConcept.slug)
        )
        return list(self._s.scalars(stmt))

    def add_prerequisite(
        self, concept_id: int, requires_id: int, *, origin: CurriculumOrigin
    ) -> ConceptPrerequisite:
        """Record that `concept_id` requires `requires_id`; an existing edge is returned
        unchanged. Raises `CyclicPrerequisite` when the edge would close a cycle."""
        existing = self._s.get(ConceptPrerequisite, (concept_id, requires_id))
        if existing is not None:
            return existing
        if concept_id == requires_id or self._requires(requires_id, concept_id):
            raise CyclicPrerequisite(
                f"concept {requires_id} already requires {concept_id}: the edge would close a cycle"
            )
        edge = ConceptPrerequisite(concept_id=concept_id, requires_id=requires_id, origin=origin)
        self._s.add(edge)
        self._s.flush()
        return edge

    def remove_prerequisite(self, concept_id: int, requires_id: int) -> bool:
        result = self._s.execute(
            delete(ConceptPrerequisite).where(
                ConceptPrerequisite.concept_id == concept_id,
                ConceptPrerequisite.requires_id == requires_id,
            )
        )
        return bool(cast(CursorResult[Any], result).rowcount)

    def _requires(self, start: int, target: int) -> bool:
        """True when `start` requires `target`, directly or through other concepts."""
        graph: dict[int, list[int]] = {}
        for a, b in self.edges():
            graph.setdefault(a, []).append(b)
        seen: set[int] = set()
        stack = [start]
        while stack:
            node = stack.pop()
            if node == target:
                return True
            if node in seen:
                continue
            seen.add(node)
            stack.extend(graph.get(node, ()))
        return False


@dataclass(frozen=True)
class SupportRecord:
    """One support record of a claim (`claim_support`)."""

    method: SupportMethod
    passage_id: int | None = None
    verdict: SupportVerdict | None = None  # model_check only
    score: float | None = None


@dataclass(frozen=True)
class ClaimRecord:
    """One shown sentence of a lesson, in document order."""

    block_id: str
    idx: int  # position of the sentence in its block, from 0
    label: ClaimLabel
    text: str
    supports: tuple[SupportRecord, ...] = ()


@dataclass(frozen=True)
class LessonRecord:
    """A lesson version to store. Its claims must be the document's shown sentences."""

    key: str
    scope: LessonScope
    topic_id: int | None
    writer: str
    inputs: Mapping[str, Any]
    document: Mapping[str, Any]
    sha256: str
    verification_log: Sequence[Mapping[str, Any]]
    built_at: datetime


class LessonRepository:
    """Lesson versions, their claims and support, and reviews.

    A stored lesson is never edited: `create` always writes the next version of its key. A
    library lesson (no topic) is stored once and referenced by every course that uses it.
    """

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, key: str, version: int) -> Lesson | None:
        return self._s.scalar(select(Lesson).where(Lesson.key == key, Lesson.version == version))

    def versions(self, key: str) -> list[Lesson]:
        return list(
            self._s.scalars(select(Lesson).where(Lesson.key == key).order_by(Lesson.version))
        )

    def latest(self, key: str) -> Lesson | None:
        return self._s.scalar(
            select(Lesson).where(Lesson.key == key).order_by(Lesson.version.desc()).limit(1)
        )

    def find_by_inputs(self, key: str, inputs: Mapping[str, Any]) -> Lesson | None:
        """The newest version of `key` built from exactly these inputs (the re-run key)."""
        wanted = dict(inputs)
        for row in reversed(self.versions(key)):
            if row.inputs == wanted:
                return row
        return None

    def create(self, record: LessonRecord, claims: Sequence[ClaimRecord]) -> Lesson:
        if (record.scope is LessonScope.LIBRARY) != (record.topic_id is None):
            raise ValueError("a library lesson has no topic and a topic lesson has one")
        seen: set[tuple[str, int]] = set()
        for claim in claims:
            if (claim.block_id, claim.idx) in seen:
                raise ValueError(f"duplicate claim {claim.block_id}[{claim.idx}]")
            seen.add((claim.block_id, claim.idx))
            for sup in claim.supports:
                checked = sup.method is SupportMethod.MODEL_CHECK
                if checked != (sup.verdict is not None) or (checked and sup.passage_id is None):
                    raise ValueError(
                        "a model_check record needs a verdict and a passage; other methods "
                        "carry no verdict"
                    )
        latest = self.latest(record.key)
        row = Lesson(
            key=record.key,
            version=1 if latest is None else latest.version + 1,
            scope=record.scope,
            topic_id=record.topic_id,
            writer=record.writer,
            inputs=dict(record.inputs),
            document=dict(record.document),
            sha256=record.sha256,
            verification_log=[dict(entry) for entry in record.verification_log],
            built_at=record.built_at,
        )
        for claim in claims:  # in document order, so id order is reading order
            row.claims.append(
                LessonClaim(
                    block_id=claim.block_id,
                    idx=claim.idx,
                    label=claim.label,
                    text=claim.text,
                    supports=[
                        ClaimSupport(
                            passage_id=sup.passage_id,
                            method=sup.method,
                            verdict=sup.verdict,
                            score=sup.score,
                        )
                        for sup in claim.supports
                    ],
                )
            )
        self._s.add(row)
        self._s.flush()
        return row

    def add_review(
        self,
        lesson: Lesson,
        *,
        reviewer: str,
        reviewed_at: datetime,
        verdict: ReviewVerdict,
        notes: str | None = None,
    ) -> LessonReview:
        """Record a review of exactly this lesson version. The lesson is not changed."""
        review = LessonReview(
            lesson_id=lesson.id,
            lesson_version=lesson.version,
            reviewer=reviewer,
            reviewed_at=reviewed_at,
            verdict=verdict,
            notes=notes,
        )
        self._s.add(review)
        self._s.flush()
        return review

    def reviews(self, lesson_id: int) -> list[LessonReview]:
        stmt = (
            select(LessonReview)
            .where(LessonReview.lesson_id == lesson_id)
            .order_by(LessonReview.reviewed_at, LessonReview.id)
        )
        return list(self._s.scalars(stmt))


class DeepInsightRepository:
    """The deep extraction cache, keyed by paper, prompt version and model like Phase 4
    insights. A row is reusable only while the full text's sha256 is unchanged; `failed`
    rows are cached too and carry no document. Saving replaces any row for the key."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get_reusable(
        self, paper_id: str, prompt_version: str, model: str, source_sha256: str
    ) -> DeepInsight | None:
        row = self._s.scalar(
            select(DeepInsight).where(
                DeepInsight.paper_id == paper_id,
                DeepInsight.prompt_version == prompt_version,
                DeepInsight.model == model,
            )
        )
        if row is None or row.source_sha256 != source_sha256:
            return None
        return row

    def save(
        self,
        paper_id: str,
        prompt_version: str,
        model: str,
        source_sha256: str,
        *,
        status: InsightStatus,
        document: Mapping[str, Any] | None,
    ) -> DeepInsight:
        if (status is InsightStatus.FAILED) != (document is None):
            raise ValueError("a failed deep insight has no document; any other status has one")
        row = DeepInsight(
            paper_id=paper_id,
            prompt_version=prompt_version,
            model=model,
            source_sha256=source_sha256,
            status=status,
            document=None if document is None else dict(document),
        )
        with self._s.begin_nested():  # delete first: a concurrent writer waits, then replaces
            self._s.execute(
                delete(DeepInsight)
                .where(
                    DeepInsight.paper_id == paper_id,
                    DeepInsight.prompt_version == prompt_version,
                    DeepInsight.model == model,
                )
                .execution_options(synchronize_session="fetch")
            )
            self._s.add(row)
        return row
