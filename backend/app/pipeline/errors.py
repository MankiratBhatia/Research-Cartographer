"""Typed job failure codes and the classification of a stage's exception into one (Phase 7).

A pipeline job that fails records a `PipelineErrorCode` value in `jobs.error_type` and a short,
fixed, user-safe sentence in `jobs.error_message`; the API (S6) maps the code to an RFC 7807
problem. The stored message never carries an exception's own text: provider and arXiv errors
can contain URLs, request ids or echoed input, so the full exception is logged by the caller
and only the code's sentence and a few counted facts are stored.

Codes and how they are reached (`classify`):

- `NO_PAPERS_FOUND`: `NoPapersFound` (the search stored no paper); `RankError` in the rank
  stage when the job's `search` checkpoint lists no paper.
- `UPSTREAM_ARXIV_ERROR`: `ArxivError` or `httpx.HTTPError` in the search stage.
- `UPSTREAM_LLM_ERROR`: `FatalProviderError` (auth, billing, bad request: no retry fixes it).
- `LLM_BUDGET_EXCEEDED`: `BudgetExhausted` reaching the orchestrator; `InsufficientCoverage`
  when the job's `extract` checkpoint lists papers skipped by the budget.
- `EXTRACTION_MOSTLY_FAILED`: `InsufficientCoverage` otherwise.
- `SERVICE_NOT_CONFIGURED`: `LLMConfigError` (no API key, no `USD_TO_INR`, a deferred
  provider) and `UnknownModelPrice`.
- `INVALID_TOPIC`: `TopicError`. (`TopicMismatch` is `INTERNAL_ERROR`: the job's topic and
  its request text disagree, e.g. the alias table changed between enqueue and run.)
- `JOB_ABANDONED`: `JobAbandoned` (never stored by the orchestrator, see below).
- `INTERNAL_ERROR`: anything else, including `LandscapeNotReady`, `GraphError`,
  `ExtractError` and any other `RankError`: inside one pipeline job these mean the job's own
  checkpoints are inconsistent, which is a bug, not a user error.
- `TOPIC_TOO_BROAD`: never emitted. It is in the catalogue for the API, but there is no
  validated detector (owner decision).

Not classified: a transient database error (`is_transient_database_error`: SQLite's
`database is locked` / busy). The orchestrator does not fail the job for it; it returns the
outcome `interrupted` and the worker gives the job back for a bounded retry (S5 decision).

Reaped jobs. Jobs failed by recovery (`JobRepository.fail_stale` / `fail_unresumable`) keep
their existing `error_type`, `ABANDONED` ("Abandoned"), and their recovery message, which
holds only a duration and an attempt count. The orchestrator never stores `JOB_ABANDONED`:
a worker that finds its job reaped, cancelled or taken over writes nothing (outcome `lost`).
`code_for_error_type` is the one mapping from a stored `error_type` to a code: a code's own
value maps to itself, "Abandoned" to `JOB_ABANDONED`, and anything else (the CLI's exception
class names, which the API never shows) to `INTERNAL_ERROR`.

Dependency rule: a pipeline module; imports only the error classes it classifies.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.exc import OperationalError

from app.core.topic import TopicError
from app.graph.concepts import AliasTableError
from app.ingestion.arxiv_client import ArxivError
from app.llm.pricing import UnknownModelPrice
from app.llm.types import BudgetExhausted, FatalProviderError, LLMConfigError
from app.pipeline.ingest import TopicMismatch
from app.pipeline.landscape import InsufficientCoverage
from app.pipeline.rank import RankError
from app.storage.models import JobStage
from app.storage.repositories import ABANDONED, JobAbandoned


class PipelineErrorCode(enum.StrEnum):
    """Job failure codes, stored in `jobs.error_type`."""

    TOPIC_TOO_BROAD = "TOPIC_TOO_BROAD"  # catalogue only: never emitted
    NO_PAPERS_FOUND = "NO_PAPERS_FOUND"
    UPSTREAM_ARXIV_ERROR = "UPSTREAM_ARXIV_ERROR"
    UPSTREAM_LLM_ERROR = "UPSTREAM_LLM_ERROR"
    LLM_BUDGET_EXCEEDED = "LLM_BUDGET_EXCEEDED"
    EXTRACTION_MOSTLY_FAILED = "EXTRACTION_MOSTLY_FAILED"
    SERVICE_NOT_CONFIGURED = "SERVICE_NOT_CONFIGURED"
    INVALID_TOPIC = "INVALID_TOPIC"
    JOB_ABANDONED = "JOB_ABANDONED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# One fixed, user-safe sentence per code. Facts are appended only from counted integers.
MESSAGES: dict[PipelineErrorCode, str] = {
    PipelineErrorCode.TOPIC_TOO_BROAD: "The topic is too broad to map; try a narrower one.",
    PipelineErrorCode.NO_PAPERS_FOUND: "No arXiv papers were found for this topic.",
    PipelineErrorCode.UPSTREAM_ARXIV_ERROR: "The arXiv search failed; try again later.",
    PipelineErrorCode.UPSTREAM_LLM_ERROR: (
        "The language model provider rejected the request; the service needs attention."
    ),
    PipelineErrorCode.LLM_BUDGET_EXCEEDED: (
        "The job's language model budget ran out before enough papers were read."
    ),
    PipelineErrorCode.EXTRACTION_MOSTLY_FAILED: (
        "Too few papers could be read and verified to build a landscape."
    ),
    PipelineErrorCode.SERVICE_NOT_CONFIGURED: (
        "The service is not configured to build landscapes; the operator needs to fix it."
    ),
    PipelineErrorCode.INVALID_TOPIC: "The topic text is not usable; try another wording.",
    PipelineErrorCode.JOB_ABANDONED: "The job stopped without finishing and was abandoned.",
    PipelineErrorCode.INTERNAL_ERROR: "The job failed because of an internal error.",
}


class NoPapersFound(Exception):
    """The search stage found no paper for the topic: there is nothing to rank."""


@dataclass(frozen=True)
class Failure:
    """What a failed job records: `code` in `error_type`, `message` in `error_message`."""

    code: PipelineErrorCode
    message: str


def _usable_facts(exc: BaseException) -> str:
    assert isinstance(exc, InsufficientCoverage)
    return f" {int(exc.usable)} usable papers, {int(exc.minimum)} needed."


def _empty_pool(stage: JobStage | None, checkpoint: Mapping[str, Any]) -> bool:
    search = checkpoint.get("search")
    ids = search.get("paper_ids") if isinstance(search, Mapping) else None
    # The search stage recorded an empty list: a missing list is a broken checkpoint.
    return stage is JobStage.RANK and isinstance(ids, list) and not ids


def _budget_skipped(checkpoint: Mapping[str, Any]) -> bool:
    extract = checkpoint.get("extract")
    return isinstance(extract, Mapping) and bool(extract.get("skipped_budget"))


@dataclass(frozen=True)
class _Rule:
    """`types` raised in `stages` (None: any stage) and matching `when` give `code`."""

    types: tuple[type[BaseException], ...]
    code: PipelineErrorCode
    stages: frozenset[JobStage] | None = None
    when: Callable[[JobStage | None, Mapping[str, Any]], bool] | None = None
    facts: Callable[[BaseException], str] | None = None


# Checked in order; the first matching rule wins.
RULES: tuple[_Rule, ...] = (
    _Rule((NoPapersFound,), PipelineErrorCode.NO_PAPERS_FOUND),
    _Rule((RankError,), PipelineErrorCode.NO_PAPERS_FOUND, when=_empty_pool),
    _Rule(
        (TopicMismatch,), PipelineErrorCode.INTERNAL_ERROR
    ),  # before TopicError: a ValueError too
    _Rule((TopicError,), PipelineErrorCode.INVALID_TOPIC),
    _Rule(
        (LLMConfigError, UnknownModelPrice, AliasTableError),
        PipelineErrorCode.SERVICE_NOT_CONFIGURED,
    ),
    _Rule((FatalProviderError,), PipelineErrorCode.UPSTREAM_LLM_ERROR),
    _Rule((BudgetExhausted,), PipelineErrorCode.LLM_BUDGET_EXCEEDED),
    _Rule(
        (ArxivError, httpx.HTTPError),
        PipelineErrorCode.UPSTREAM_ARXIV_ERROR,
        stages=frozenset({JobStage.SEARCH}),
    ),
    _Rule(
        (InsufficientCoverage,),
        PipelineErrorCode.LLM_BUDGET_EXCEEDED,
        when=lambda _stage, checkpoint: _budget_skipped(checkpoint),
        facts=_usable_facts,
    ),
    _Rule((InsufficientCoverage,), PipelineErrorCode.EXTRACTION_MOSTLY_FAILED, facts=_usable_facts),
    _Rule((JobAbandoned,), PipelineErrorCode.JOB_ABANDONED),
)


def classify(
    exc: BaseException,
    stage: JobStage | None,
    *,
    checkpoint: Mapping[str, Any] | None = None,
) -> Failure:
    """The failure a job records for `exc`, raised while running `stage` (None: before any
    stage, during the configuration check). `checkpoint` is the job's committed checkpoint,
    which some rules read (an empty search, papers skipped by the budget). Pure."""
    context: Mapping[str, Any] = checkpoint or {}
    for rule in RULES:
        if not isinstance(exc, rule.types):
            continue
        if rule.stages is not None and stage not in rule.stages:
            continue
        if rule.when is not None and not rule.when(stage, context):
            continue
        message = MESSAGES[rule.code] + (rule.facts(exc) if rule.facts else "")
        return Failure(rule.code, message)
    return Failure(PipelineErrorCode.INTERNAL_ERROR, MESSAGES[PipelineErrorCode.INTERNAL_ERROR])


# SQLite primary result codes for "another connection holds the lock" (extended codes keep
# the primary code in their low byte).
_SQLITE_BUSY, _SQLITE_LOCKED = 5, 6
_LOCK_PHRASES = ("database is locked", "database table is locked")


def is_transient_database_error(exc: BaseException) -> bool:
    """Whether `exc` is a database error that a retry of the same work can clear: SQLite's
    busy / locked errors, which another connection holding the write lock past the driver's
    busy timeout causes. Every other database error is a real failure. Pure."""
    if not isinstance(exc, OperationalError):
        return False
    code = getattr(exc.orig, "sqlite_errorcode", None)
    if isinstance(code, int):
        return code & 0xFF in (_SQLITE_BUSY, _SQLITE_LOCKED)
    text = str(exc.orig).lower()
    return any(phrase in text for phrase in _LOCK_PHRASES)


def code_for_error_type(error_type: str | None) -> PipelineErrorCode | None:
    """The code of a stored `jobs.error_type` (None for a job that did not fail)."""
    if error_type is None:
        return None
    if error_type == ABANDONED:
        return PipelineErrorCode.JOB_ABANDONED
    try:
        return PipelineErrorCode(error_type)
    except ValueError:
        return PipelineErrorCode.INTERNAL_ERROR
