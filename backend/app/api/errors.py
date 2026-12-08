"""Typed API errors as RFC 7807 problem responses (Phase 7, plan step B4 and section 14.2).

Every error the API returns is a `ProblemDetail`: `{type, title, status, detail, instance,
code}`, served as `application/problem+json`. `code` is the stable, machine-readable part: a
client branches on it, never on `title` or `detail`. The codes are the pipeline's
(`app.pipeline.errors.PipelineErrorCode`, for a failed job) and the API's own
(`ApiErrorCode`).

What a problem never contains: exception text, a traceback, provider or arXiv output, or the
request's own input echoed back. `detail` is a fixed sentence per code (`RATE_LIMITED` has
one per limit), or a sentence built from the request's field names and pydantic's message
templates (which do not include the input). An unexpected exception is logged with its
traceback and returned as `INTERNAL_ERROR` with that code's fixed sentence; a transient
database error (SQLite busy or locked) is `SERVICE_UNAVAILABLE` with `Retry-After`.

Layering: api; imports the pipeline's error catalogue only.
"""

from __future__ import annotations

import enum
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.pipeline.errors import MESSAGES, PipelineErrorCode, is_transient_database_error

log = structlog.get_logger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"
RETRY_SECONDS = 2  # plan 14.2: clients poll every 2 s


class ApiErrorCode(enum.StrEnum):
    """Errors of the API itself (a failed job reports a `PipelineErrorCode`)."""

    INVALID_REQUEST = "INVALID_REQUEST"
    INVALID_TOPIC = "INVALID_TOPIC"  # the same value as the pipeline's code
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    JOB_NOT_FOUND = "JOB_NOT_FOUND"
    JOB_NOT_ACTIVE = "JOB_NOT_ACTIVE"
    JOB_NOT_CANCELLED = "JOB_NOT_CANCELLED"
    LANDSCAPE_NOT_FOUND = "LANDSCAPE_NOT_FOUND"
    LANDSCAPE_UNAVAILABLE = "LANDSCAPE_UNAVAILABLE"
    PAPER_NOT_FOUND = "PAPER_NOT_FOUND"
    INSIGHT_NOT_FOUND = "INSIGHT_NOT_FOUND"
    COURSE_NOT_FOUND = "COURSE_NOT_FOUND"
    COURSE_UNAVAILABLE = "COURSE_UNAVAILABLE"
    CURRICULUM_COURSE_NOT_FOUND = "CURRICULUM_COURSE_NOT_FOUND"
    CURRICULUM_COURSE_UNAVAILABLE = "CURRICULUM_COURSE_UNAVAILABLE"
    LESSON_NOT_FOUND = "LESSON_NOT_FOUND"
    CONCEPT_NOT_FOUND = "CONCEPT_NOT_FOUND"
    PASSAGE_NOT_FOUND = "PASSAGE_NOT_FOUND"
    TOPIC_BUSY = "TOPIC_BUSY"
    RATE_LIMITED = "RATE_LIMITED"
    CANCEL_FORBIDDEN = "CANCEL_FORBIDDEN"
    NEW_JOBS_DISABLED = "NEW_JOBS_DISABLED"
    WORKER_UNAVAILABLE = "WORKER_UNAVAILABLE"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    HTTP_ERROR = "HTTP_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# Title and fixed sentence per API code.
_API: dict[ApiErrorCode, tuple[str, str]] = {
    ApiErrorCode.INVALID_REQUEST: ("Invalid request", "The request is not valid."),
    ApiErrorCode.INVALID_TOPIC: (
        "Invalid topic",
        MESSAGES[PipelineErrorCode.INVALID_TOPIC],
    ),
    ApiErrorCode.NOT_FOUND: ("Not found", "There is nothing at this address."),
    ApiErrorCode.METHOD_NOT_ALLOWED: (
        "Method not allowed",
        "This address does not accept that method.",
    ),
    ApiErrorCode.JOB_NOT_FOUND: ("Job not found", "There is no job with this id."),
    ApiErrorCode.JOB_NOT_ACTIVE: (
        "Job not active",
        "The job has already finished, so it cannot be cancelled.",
    ),
    ApiErrorCode.JOB_NOT_CANCELLED: (
        "Job not cancelled",
        "The job changed state while it was being cancelled; try again.",
    ),
    ApiErrorCode.LANDSCAPE_NOT_FOUND: (
        "Landscape not found",
        "No landscape has been built for this topic (or this version).",
    ),
    ApiErrorCode.LANDSCAPE_UNAVAILABLE: (
        "Landscape unavailable",
        "This landscape version can no longer be loaded; request the current one.",
    ),
    ApiErrorCode.PAPER_NOT_FOUND: ("Paper not found", "There is no stored paper with this id."),
    ApiErrorCode.INSIGHT_NOT_FOUND: (
        "Insight not found",
        "This paper has no insight with this id.",
    ),
    ApiErrorCode.COURSE_NOT_FOUND: (
        "Course not found",
        "No concept course has been built for this topic.",
    ),
    ApiErrorCode.COURSE_UNAVAILABLE: (
        "Course unavailable",
        "This course was stored in an older format; it must be built again.",
    ),
    ApiErrorCode.CURRICULUM_COURSE_NOT_FOUND: (
        "Course not found",
        "No course of lessons has been built for this topic.",
    ),
    ApiErrorCode.CURRICULUM_COURSE_UNAVAILABLE: (
        "Course unavailable",
        "This course can no longer be loaded as it was built; it must be built again.",
    ),
    ApiErrorCode.LESSON_NOT_FOUND: (
        "Lesson not found",
        "This course has no lesson with this key.",
    ),
    ApiErrorCode.CONCEPT_NOT_FOUND: (
        "Concept not found",
        "There is no library concept with this name.",
    ),
    ApiErrorCode.PASSAGE_NOT_FOUND: (
        "Passage not found",
        "No current lesson quotes this passage of this paper.",
    ),
    ApiErrorCode.TOPIC_BUSY: (
        "Topic busy",
        "This topic is busy with another kind of build; try again when it has finished.",
    ),
    ApiErrorCode.RATE_LIMITED: (
        "Too many landscape requests",
        "Too many new landscapes were requested from this address; try again later.",
    ),
    ApiErrorCode.CANCEL_FORBIDDEN: (
        "Cancel not allowed",
        "Only the request that started this job can cancel it (send its cancel token).",
    ),
    ApiErrorCode.NEW_JOBS_DISABLED: (
        "New landscapes paused",
        "New landscapes are not being built right now; existing ones can still be read.",
    ),
    ApiErrorCode.WORKER_UNAVAILABLE: (
        "Builder unavailable",
        "The service cannot build landscapes right now; the operator needs to fix it.",
    ),
    ApiErrorCode.SERVICE_UNAVAILABLE: (
        "Service busy",
        "The service is busy; try again in a moment.",
    ),
    ApiErrorCode.HTTP_ERROR: ("Request failed", "The request could not be served."),
    ApiErrorCode.INTERNAL_ERROR: (
        "Internal error",
        "The request failed because of an internal error.",
    ),
}


# `RATE_LIMITED`'s sentence when the limit for all addresses together refused the request (the
# one in `_API` is for the per-address limit): the caller's own address is not to blame.
RATE_LIMITED_OVERALL_DETAIL = (
    "Too many new landscapes were requested on this service in the last hour; try again later."
)


def api_message(code: ApiErrorCode) -> tuple[str, str]:
    """The fixed title and sentence of an API code (the ones its problem response carries)."""
    return _API[code]


# Titles for the pipeline's failure codes (their sentences are `MESSAGES`).
PIPELINE_TITLES: dict[PipelineErrorCode, str] = {
    PipelineErrorCode.TOPIC_TOO_BROAD: "Topic too broad",
    PipelineErrorCode.NO_PAPERS_FOUND: "No papers found",
    PipelineErrorCode.UPSTREAM_ARXIV_ERROR: "arXiv search failed",
    PipelineErrorCode.UPSTREAM_LLM_ERROR: "Language model provider error",
    PipelineErrorCode.LLM_BUDGET_EXCEEDED: "Language model budget exceeded",
    PipelineErrorCode.EXTRACTION_MOSTLY_FAILED: "Extraction mostly failed",
    PipelineErrorCode.SERVICE_NOT_CONFIGURED: "Service not configured",
    PipelineErrorCode.INVALID_TOPIC: "Invalid topic",
    PipelineErrorCode.JOB_ABANDONED: "Job abandoned",
    PipelineErrorCode.INTERNAL_ERROR: "Internal error",
}


class ProblemDetail(BaseModel):
    """An RFC 7807 problem, plus the machine-readable `code`."""

    type: str = Field(description="A URI naming the problem type (derived from `code`).")
    title: str = Field(description="A short, fixed summary of the problem type.")
    status: int = Field(description="The HTTP status code.")
    detail: str = Field(description="A sentence for a person; never exception text.")
    instance: str | None = Field(default=None, description="The request path.")
    code: str = Field(description="The stable error code a client branches on.")


def problem_type(code: str) -> str:
    return f"urn:research-cartographer:problem:{code.lower().replace('_', '-')}"


class ApiError(Exception):
    """Raised by a route to return a typed problem."""

    def __init__(
        self,
        code: ApiErrorCode,
        status: int,
        *,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        title, sentence = _API[code]
        super().__init__(code.value)
        self.code, self.status, self.title = code, status, title
        self.detail = detail or sentence
        self.headers = headers or {}


def problem_response(
    request: Request,
    *,
    code: str,
    status: int,
    title: str,
    detail: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ProblemDetail(
        type=problem_type(code),
        title=title,
        status=status,
        detail=detail,
        instance=request.url.path,
        code=code,
    )
    return JSONResponse(
        body.model_dump(),
        status_code=status,
        headers=headers,
        media_type=PROBLEM_MEDIA_TYPE,
    )


def _api_problem(request: Request, code: ApiErrorCode, status: int, **kw: Any) -> JSONResponse:
    title, sentence = _API[code]
    return problem_response(
        request,
        code=code.value,
        status=status,
        title=title,
        detail=kw.pop("detail", None) or sentence,
        **kw,
    )


# ----------------------------------------------------------------------------- handlers
async def _on_api_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return problem_response(
        request,
        code=exc.code.value,
        status=exc.status,
        title=exc.title,
        detail=exc.detail,
        headers=exc.headers,
    )


def _validation_detail(exc: RequestValidationError) -> str:
    """Field locations and pydantic's message templates; never the rejected input."""
    parts = []
    for error in exc.errors()[:5]:
        where = ".".join(str(p) for p in error.get("loc", ()) if p != "body") or "request"
        parts.append(f"{where}: {error.get('msg', 'invalid')}")
    return "; ".join(parts) or _API[ApiErrorCode.INVALID_REQUEST][1]


async def _on_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return _api_problem(request, ApiErrorCode.INVALID_REQUEST, 422, detail=_validation_detail(exc))


async def _on_http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = {404: ApiErrorCode.NOT_FOUND, 405: ApiErrorCode.METHOD_NOT_ALLOWED}.get(
        exc.status_code, ApiErrorCode.HTTP_ERROR
    )
    headers = dict(exc.headers) if exc.headers else None
    return _api_problem(request, code, exc.status_code, headers=headers)


async def _on_database_error(request: Request, exc: Exception) -> JSONResponse:
    if is_transient_database_error(exc):
        log.warning("api_database_busy", path=request.url.path, error_type=type(exc).__name__)
        return _api_problem(
            request,
            ApiErrorCode.SERVICE_UNAVAILABLE,
            503,
            headers={"Retry-After": str(RETRY_SECONDS)},
        )
    return await _on_unexpected(request, exc)


async def _on_unexpected(request: Request, exc: Exception) -> JSONResponse:
    log.error(
        "api_unexpected_error",
        path=request.url.path,
        method=request.method,
        error_type=type(exc).__name__,
        exc_info=exc,
    )
    return _api_problem(request, ApiErrorCode.INTERNAL_ERROR, 500)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _on_api_error)
    app.add_exception_handler(RequestValidationError, _on_validation_error)
    app.add_exception_handler(StarletteHTTPException, _on_http_error)
    app.add_exception_handler(OperationalError, _on_database_error)
    app.add_exception_handler(Exception, _on_unexpected)


# Shared OpenAPI declarations for routes.
def problems(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {
        status: {"model": ProblemDetail, "content": {PROBLEM_MEDIA_TYPE: {}}} for status in statuses
    }
