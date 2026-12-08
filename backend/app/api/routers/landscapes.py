"""Landscapes: create or fetch one, and read it whole or in parts (plan 14.1, steps B5, B7).

`POST /api/landscapes` is idempotent on the topic's slug (plan 14.2):

1. a topic with a current landscape answers 200 `cached: true` and creates nothing, unless
   `force_refresh`;
2. a topic with a job in flight (queued or running) answers 202 with that job (`joined`),
   with or without `force_refresh`: two jobs for one topic never run at once (the partial
   unique index on active jobs is the guarantee). A job in flight of another kind (a course or
   deep-extraction job, `app.api.job_kinds`) is never joined: the request is refused with 409
   `TOPIC_BUSY` (learning step A4.6), before the generation switch, as a join would be;
3. otherwise a new job is queued with the request in its checkpoint (`JobRequest`), and the
   worker runs it. Only this path is rate limited, since only it spends money.

The read routes reload the stored landscape document (`load_landscape_row`); `/graph` and
`/papers` are views of that document.

Layering: api.
"""

from __future__ import annotations

import secrets
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import (
    CANCEL_KEY,
    Limits,
    LimitScope,
    cancel_token_hash,
    client_address,
    get_limits,
    get_session,
    get_settings_dep,
)
from app.api.errors import RATE_LIMITED_OVERALL_DETAIL, ApiError, ApiErrorCode, problems
from app.api.job_kinds import is_landscape_job
from app.api.readiness import generation_status
from app.api.schemas import CreateLandscapeRequest, JobAccepted, LandscapeCached, PapersPage
from app.config import Settings
from app.core.topic import TopicError, expand_topic
from app.graph.dto import GraphDTO
from app.landscape.dto import LandscapeDTO
from app.learn.dto import CourseDTO
from app.pipeline.course import load_course
from app.pipeline.landscape import CHECKPOINT as MAP_CHECKPOINT
from app.pipeline.landscape import LandscapeError, load_landscape_row
from app.pipeline.orchestrator import JobRequest
from app.storage.models import ConceptKind, Job, Landscape, LandscapeStatus, PaperRole, Topic
from app.storage.repositories import (
    ActiveJobExists,
    JobRepository,
    LandscapeRepository,
    TopicRepository,
)

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/landscapes", tags=["landscapes"])

SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def _accepted(
    job: Job, slug: str, *, joined: bool, response: Response, cancel_token: str | None = None
) -> JobAccepted:
    response.status_code = 202
    response.headers["Location"] = f"/api/jobs/{job.id}"
    return JobAccepted(
        job_id=job.id,
        slug=slug,
        joined=joined,
        status_url=f"/api/jobs/{job.id}",
        cancel_token=cancel_token,
    )


def _topic(session: Session, slug: str, display: str) -> Topic:
    """The topic row, created if new. Two requests creating the same new topic at once both
    pass the read; the loser's insert hits the unique slug and reads the winner's row."""
    topics = TopicRepository(session)
    try:
        with session.begin_nested():
            topic, _ = topics.get_or_create(slug, display)
    except IntegrityError:
        found = topics.get_by_slug(slug)
        if found is None:
            raise
        topic = found
    return topic


def _reloadable(session: Session, row: Landscape) -> bool:
    """Whether a stored landscape can still be served (its build record is on its job)."""
    if row.status is not LandscapeStatus.COMPLETE or row.job_id is None:
        return False
    job = session.get(Job, row.job_id)
    return job is not None and isinstance(job.checkpoint.get(MAP_CHECKPOINT), dict)


@router.post(
    "",
    response_model=LandscapeCached | JobAccepted,
    summary="Create (or fetch) the landscape of a topic",
    responses={
        200: {"model": LandscapeCached, "description": "A current landscape exists."},
        202: {"model": JobAccepted, "description": "A job builds it; poll the job."},
        **problems(409, 422, 429, 503),
    },
)
def create_landscape(
    body: CreateLandscapeRequest,
    request: Request,
    request_response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limits: Annotated[Limits, Depends(get_limits)],
    address: Annotated[str, Depends(client_address)],
) -> LandscapeCached | JobAccepted:
    if len(body.topic) > settings.topic_max_length:
        raise ApiError(
            ApiErrorCode.INVALID_TOPIC,
            422,
            detail=f"The topic is longer than {settings.topic_max_length} characters.",
        )
    try:
        expanded = expand_topic(body.topic)
    except TopicError:
        raise ApiError(ApiErrorCode.INVALID_TOPIC, 422) from None

    topic = _topic(session, expanded.slug, expanded.display)
    if not body.force_refresh:
        current = LandscapeRepository(session).current_for_topic(topic.id)
        if current is not None and _reloadable(session, current):
            session.commit()
            return LandscapeCached(
                slug=expanded.slug, landscape_id=current.id, version=current.version
            )

    jobs = JobRepository(session)
    if (active := jobs.find_active_for_topic(topic.id)) is not None:
        if not is_landscape_job(active):
            session.rollback()
            raise ApiError(ApiErrorCode.TOPIC_BUSY, 409)
        session.commit()
        return _accepted(active, expanded.slug, joined=True, response=request_response)

    # From here on, the request would start a new paid job. `/api/health` reports the same rule.
    generation = generation_status(settings, request.app.state.worker)
    if generation.reason is not None:
        session.rollback()
        raise ApiError(generation.reason, 503)
    refusal = limits.try_acquire(address)
    if refusal is not None:
        session.rollback()
        # The fixed sentence names the limit that refused: the per-address one blames the
        # caller's address, the overall one the whole service (never the caller).
        overall = refusal.scope is LimitScope.OVERALL
        raise ApiError(
            ApiErrorCode.RATE_LIMITED,
            429,
            detail=RATE_LIMITED_OVERALL_DETAIL if overall else None,
            headers={"Retry-After": str(int(refusal.wait + 0.999))},
        )
    token = secrets.token_urlsafe(24)
    checkpoint = {
        **JobRequest(topic=expanded.display, force_refresh=body.force_refresh).to_checkpoint(),
        CANCEL_KEY: {"token_sha256": cancel_token_hash(token)},
    }
    try:
        job = jobs.create(topic.id, checkpoint=checkpoint)
        session.commit()
    except ActiveJobExists as exc:  # another request queued it a moment ago
        limits.refund(address)
        if not is_landscape_job(exc.job):  # or another kind of build started first
            session.rollback()
            raise ApiError(ApiErrorCode.TOPIC_BUSY, 409) from None
        session.commit()
        return _accepted(exc.job, expanded.slug, joined=True, response=request_response)
    except BaseException:
        limits.refund(address)
        raise
    return _accepted(
        job, expanded.slug, joined=False, response=request_response, cancel_token=token
    )


# ------------------------------------------------------------------------------ reads
def _row(session: Session, slug: str, version: int | None) -> Landscape:
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise ApiError(ApiErrorCode.LANDSCAPE_NOT_FOUND, 404)
    repo = LandscapeRepository(session)
    row = (
        repo.current_for_topic(topic.id) if version is None else repo.by_version(topic.id, version)
    )
    if row is None or row.status is not LandscapeStatus.COMPLETE:
        raise ApiError(ApiErrorCode.LANDSCAPE_NOT_FOUND, 404)
    return row


def load(session: Session, slug: str, version: int | None = None) -> LandscapeDTO:
    row = _row(session, slug, version)
    try:
        return load_landscape_row(session, row)
    except (LandscapeError, KeyError, ValueError, TypeError) as exc:
        # The build record is gone (its job row was deleted), or rows it reads have changed
        # shape since the build: this version cannot be rebuilt as it was.
        log.warning("landscape_unavailable", landscape_id=row.id, error_type=type(exc).__name__)
        raise ApiError(ApiErrorCode.LANDSCAPE_UNAVAILABLE, 410) from None


MAX_INT = 2**31 - 1
Version = Annotated[
    int | None, Query(ge=1, le=MAX_INT, description="A past version; default: current.")
]


@router.get(
    "/{slug}",
    response_model=LandscapeDTO,
    summary="The full landscape document",
    responses=problems(404, 410, 422),
)
def get_landscape(slug: str, session: SessionDep, version: Version = None) -> LandscapeDTO:
    return load(session, slug, version)


CONCEPT_KINDS = frozenset(k.value for k in ConceptKind)


def filter_graph(graph: GraphDTO, *, max_nodes: int, kinds: frozenset[str] | None) -> GraphDTO:
    """Keep every paper node and at most `max_nodes` concept nodes (of `kinds`, if given),
    the most mentioned first; drop edges that lose an endpoint. Writes nothing."""
    concepts = [
        n for n in graph.nodes if n.type == "concept" and (kinds is None or n.kind in kinds)
    ]
    concepts.sort(key=lambda n: (-(n.mention_count or 0), n.label, n.id))
    keep = {n.id for n in graph.nodes if n.type == "paper"} | {n.id for n in concepts[:max_nodes]}
    nodes = [n for n in graph.nodes if n.id in keep]
    edges = [e for e in graph.edges if e.source in keep and e.target in keep]
    meta = {
        **graph.meta,
        "filter": {
            "max_nodes": max_nodes,
            "kinds": sorted(kinds) if kinds is not None else None,
            "concepts_dropped": sum(1 for n in graph.nodes if n.type == "concept")
            - sum(1 for n in nodes if n.type == "concept"),
        },
    }
    return GraphDTO(nodes=nodes, edges=edges, meta=meta)


def _kinds(raw: str | None) -> frozenset[str] | None:
    if raw is None or not raw.strip():
        return None
    kinds = frozenset(k.strip() for k in raw.split(",") if k.strip())
    if not kinds <= CONCEPT_KINDS:
        raise ApiError(
            ApiErrorCode.INVALID_REQUEST,
            422,
            detail=f"kinds: each must be one of {', '.join(sorted(CONCEPT_KINDS))}.",
        )
    return kinds


@router.get(
    "/{slug}/graph",
    response_model=GraphDTO,
    summary="The landscape's graph only (lazy load)",
    responses=problems(404, 410, 422),
)
def get_graph(
    slug: str,
    session: SessionDep,
    settings: SettingsDep,
    version: Version = None,
    max_nodes: Annotated[
        int | None, Query(ge=1, le=MAX_INT, description="Concept nodes kept (papers always are).")
    ] = None,
    kinds: Annotated[
        str | None, Query(max_length=200, description="Comma-separated concept kinds.")
    ] = None,
) -> GraphDTO:
    wanted = _kinds(kinds)
    cap = min(max_nodes or settings.max_concept_nodes, settings.max_concept_nodes)
    return filter_graph(load(session, slug, version).graph, max_nodes=cap, kinds=wanted)


@router.get(
    "/{slug}/course",
    response_model=CourseDTO,
    summary="The topic's concept course (built by fixed rules; no model text)",
    responses=problems(404, 410),
)
def get_course(slug: str, session: SessionDep) -> CourseDTO:
    try:
        course = load_course(session, slug)
    except ValidationError:
        log.warning("course_unavailable", slug=slug)
        raise ApiError(ApiErrorCode.COURSE_UNAVAILABLE, 410) from None
    if course is None:
        raise ApiError(ApiErrorCode.COURSE_NOT_FOUND, 404)
    return course


ROLES = frozenset(r.value for r in PaperRole)


@router.get(
    "/{slug}/papers",
    response_model=PapersPage,
    summary="The landscape's ranked papers",
    responses=problems(404, 410, 422),
)
def get_papers(
    slug: str,
    session: SessionDep,
    version: Version = None,
    theme_id: Annotated[int | None, Query(ge=0, le=MAX_INT)] = None,
    role: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_INT)] = 0,
) -> PapersPage:
    if role is not None and role not in ROLES:
        raise ApiError(
            ApiErrorCode.INVALID_REQUEST,
            422,
            detail=f"role: must be one of {', '.join(sorted(ROLES))}.",
        )
    papers = [
        p
        for p in load(session, slug, version).papers
        if (theme_id is None or p.theme_id == theme_id) and (role is None or p.role == role)
    ]
    return PapersPage(
        total=len(papers), limit=limit, offset=offset, items=papers[offset : offset + limit]
    )
