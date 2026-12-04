"""Build a topic's concept course (R3.2 step B0): deterministic, no model, no network.

Inputs, all already stored:

- the topic's curated primer (`data/primers/<slug>.yaml`);
- the topic's whole search pool (the `search` checkpoint of its latest completed job), plus
  the pools of the primer's `related_topics` (a related topic that is not stored is listed
  in the course's coverage, not an error);
- the topic's current complete landscape: its papers mark evidence "on the map", and its
  theme concepts are the candidates for concept evidence.

Steps: index every in-scope abstract into sentences (a paper is indexed again only when its
abstract or `INDEX_VERSION` changed), select the course's evidence by the rules of
`app.learn.course`, then store a new course version. The re-run key is `inputs`: primer
hash, index and selection versions, landscape, topic text, scope, and fingerprints of the
pool ids, of every in-scope paper's title, year and abstract, and of the map concepts'
labels, kinds and terms (everything the document shows). Equal inputs reuse the current
course and store nothing, unless `force`; a current course stored in an older shape is
rebuilt.

The sentence index and the course are written in ONE transaction; the stored row is read
back from the database after the insert and must equal the course built (else nothing is
stored). After the commit the document
is also written to `<data_dir>/out/<slug>.course.json` for reading by eye.

No job is created: the stage is fast, writes no paper, insight or graph row, and sends no
request, so there is nothing to lease or resume.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

import structlog
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import expand_topic
from app.learn.course import (
    SELECTION_VERSION,
    MapConcept,
    PaperInfo,
    Scope,
    SentenceRecord,
    build_course,
)
from app.learn.dto import CourseDTO
from app.learn.primer import Primer, load_primer
from app.learn.sentences import INDEX_VERSION, abstract_hash, index_abstract
from app.storage.models import (
    Concept,
    ConceptAlias,
    Job,
    JobStatus,
    LandscapeStatus,
    Paper,
    Topic,
    utcnow,
)
from app.storage.repositories import (
    CourseRepository,
    EvidenceSentenceRepository,
    LandscapeRepository,
    SentenceRow,
    TopicRepository,
)

log = structlog.get_logger(__name__)


class CourseError(Exception):
    """The topic cannot get a course yet (not stored, no pool, or no landscape)."""


@dataclass(frozen=True)
class CourseReport:
    slug: str
    version: int
    reused: bool
    primer_reviewed: bool
    scope_topics: list[str]
    missing_topics: list[str]
    papers_in_scope: int
    papers_with_abstract: int
    papers_indexed: int
    sentences: int
    lessons: int
    gaps: int
    concepts_shown: int
    out_path: Path | None
    seconds: float


def search_pool(session: Session, topic: Topic) -> list[str] | None:
    """The paper ids of the topic's latest completed job that recorded a search pool."""
    stmt = (
        select(Job)
        .where(Job.topic_id == topic.id, Job.status == JobStatus.COMPLETE)
        .order_by(Job.finished_at.desc(), Job.started_at.desc(), Job.id.desc())
    )
    for job in session.scalars(stmt):
        ids = job.checkpoint.get("search", {}).get("paper_ids")
        if ids:
            return [str(i) for i in ids]
    return None


def _scope(
    session: Session, topic: Topic, primer: Primer
) -> tuple[list[str], list[str], list[str]]:
    """(paper ids, topics searched, related topics not stored), own pool first."""
    own = search_pool(session, topic)
    if not own:
        raise CourseError(f"topic {topic.slug!r} has no stored search pool; run `make ingest`")
    topics_repo = TopicRepository(session)
    ids = dict.fromkeys(own)
    searched, missing = [topic.slug], []
    for slug in primer.model.related_topics:
        related = topics_repo.get_by_slug(slug)
        pool = search_pool(session, related) if related is not None else None
        if not pool:
            missing.append(slug)
            continue
        searched.append(slug)
        ids.update(dict.fromkeys(pool))
    return list(ids), searched, missing


def _index(session: Session, papers: list[Paper]) -> int:
    """Index the abstracts whose sentences are missing or stale; how many were indexed."""
    repo = EvidenceSentenceRepository(session)
    stamps = repo.stamps([p.id for p in papers])
    indexed = 0
    for paper in papers:
        digest = abstract_hash(paper.abstract)
        if stamps.get(paper.id) == (digest, INDEX_VERSION):
            continue
        rows = [
            SentenceRow(
                idx=s.idx, text=s.text, char_start=s.char_start, char_end=s.char_end, role=s.role
            )
            for s in index_abstract(paper.abstract)
        ]
        repo.replace(paper.id, rows, source_hash=digest, index_version=INDEX_VERSION)
        indexed += 1
    return indexed


_T = TypeVar("_T")
_IN_CHUNK = 500  # stays under SQLite's bound-parameter limit on any version


def _chunks(items: list[_T]) -> list[list[_T]]:
    return [items[i : i + _IN_CHUNK] for i in range(0, len(items), _IN_CHUNK)]


def _map_concepts(session: Session, concept_ids: list[int]) -> list[MapConcept]:
    if not concept_ids:
        return []
    concepts: list[Concept] = []
    aliases: dict[int, list[str]] = {}
    for chunk in _chunks(concept_ids):
        concepts.extend(session.scalars(select(Concept).where(Concept.id.in_(chunk))))
        for alias in session.scalars(
            select(ConceptAlias).where(ConceptAlias.concept_id.in_(chunk))
        ):
            aliases.setdefault(alias.concept_id, []).append(alias.alias_norm)
    found: list[MapConcept] = []
    for c in sorted(concepts, key=lambda x: x.id):
        terms = [c.canonical_label.lower(), c.label_norm, *sorted(aliases.get(c.id, []))]
        found.append(
            MapConcept(
                concept_id=c.id,
                label=c.canonical_label,
                kind=c.kind.value,
                terms=tuple(dict.fromkeys(t for t in terms if t.strip())),
            )
        )
    return found


def _fingerprint(items: list[str]) -> str:
    return hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()


def _year(value: datetime | None) -> int | None:
    return value.year if value is not None else None


def build_topic_course(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    force: bool = False,
    now: datetime | None = None,
    write_file: bool = True,
) -> CourseReport:
    """Build (or reuse) the course of `topic_text`. Raises `CourseError` or `PrimerError`
    before anything is written; any later error rolls the whole build back."""
    started = time.monotonic()
    settings = settings or get_settings()
    slug = expand_topic(topic_text).slug
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise CourseError(f"topic {slug!r} has not been ingested; run `make ingest`")
    primer = load_primer(settings.primers_dir, slug)
    landscapes = LandscapeRepository(session)
    landscape = landscapes.current_for_topic(topic.id)
    if landscape is None or landscape.status is not LandscapeStatus.COMPLETE:
        raise CourseError(f"topic {slug!r} has no current landscape; run `make landscape` first")
    paper_ids, scope_topics, missing_topics = _scope(session, topic, primer)

    papers = [
        p
        for chunk in _chunks(paper_ids)
        for p in session.scalars(select(Paper).where(Paper.id.in_(chunk)))
    ]
    papers.sort(key=lambda p: p.id)
    with_abstract = [p for p in papers if p.abstract and p.abstract.strip()]
    on_map = frozenset(lp.paper_id for lp in landscapes.papers(landscape.id))
    concept_ids = sorted({int(c) for t in landscapes.themes(landscape.id) for c in t.concept_ids})
    map_concepts = _map_concepts(session, concept_ids)

    try:
        indexed = _index(session, with_abstract)
        inputs: dict[str, Any] = {
            "primer_sha256": primer.sha256,
            "index_version": INDEX_VERSION,
            "selection_version": SELECTION_VERSION,
            "landscape_id": landscape.id,
            "landscape_version": landscape.version,
            "topic": topic.raw_query,
            "scope_topics": scope_topics,
            "missing_topics": missing_topics,
            "pool": _fingerprint(paper_ids),
            "papers": _fingerprint(
                [
                    f"{p.id}:{_year(p.published_at)}:{p.title}:{abstract_hash(p.abstract or '')}"
                    for p in papers
                ]
            ),
            "concepts": _fingerprint(
                [f"{c.concept_id}:{c.label}:{c.kind}:{'|'.join(c.terms)}" for c in map_concepts]
            ),
        }
        courses = CourseRepository(session)
        current = courses.current_for_topic(topic.id)
        reusable: CourseDTO | None = None
        if current is not None and current.inputs == inputs and not force:
            try:
                reusable = CourseDTO.model_validate(current.document)
            except ValidationError:
                reusable = None  # stored in an older shape: build it again
        if reusable is not None:
            session.commit()  # keeps any sentences indexed again (rows that disagreed)
            return _report(reusable, reused=True, indexed=indexed, out=None, started=started)

        rows = EvidenceSentenceRepository(session).for_papers([p.id for p in with_abstract])
        sentences = [
            SentenceRecord(
                paper_id=r.paper_id,
                idx=r.idx,
                text=r.text,
                char_start=r.char_start,
                char_end=r.char_end,
                role=r.role,
            )
            for r in rows
        ]
        dto = build_course(
            primer,
            topic=topic.raw_query,
            version=courses.next_version(topic.id),
            built_at=now or utcnow(),
            landscape_version=landscape.version,
            index_version=INDEX_VERSION,
            sentences=sentences,
            papers={p.id: PaperInfo(title=p.title, year=_year(p.published_at)) for p in papers},
            on_map=on_map,
            map_concepts=map_concepts,
            scope=Scope(
                topics=tuple(scope_topics),
                missing_topics=tuple(missing_topics),
                papers_in_scope=len(paper_ids),
                papers_with_abstract=len(with_abstract),
            ),
        )
        document = dto.model_dump(mode="json")
        row = courses.create(
            topic_id=topic.id,
            landscape_id=landscape.id,
            version=dto.version,
            primer_sha256=primer.sha256,
            primer_reviewed=primer.model.reviewed,
            inputs=inputs,
            document=document,
            built_at=dto.built_at,
        )
        session.expire(row)  # the next read comes from the database, not the session
        if CourseDTO.model_validate(row.document) != dto:
            raise RuntimeError("the stored course does not reload to the course built")
        session.commit()
    except BaseException:
        session.rollback()
        raise

    out: Path | None = None
    if write_file:
        out = settings.data_dir / "out" / f"{slug}.course.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        partial = out.with_name(out.name + ".partial")
        partial.write_text(
            json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        partial.replace(out)  # atomic: a killed run never leaves a truncated file
    log.info("course_built", topic=slug, version=dto.version, indexed=indexed)
    return _report(dto, reused=False, indexed=indexed, out=out, started=started)


def load_course(session: Session, slug: str) -> CourseDTO | None:
    """The current course of `slug`, or None when the topic or its course does not exist.
    Raises `pydantic.ValidationError` when the stored document no longer has the DTO's shape."""
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        return None
    row = CourseRepository(session).current_for_topic(topic.id)
    return None if row is None else CourseDTO.model_validate(row.document)


def _report(
    doc: CourseDTO, *, reused: bool, indexed: int, out: Path | None, started: float
) -> CourseReport:
    cov = doc.coverage
    return CourseReport(
        slug=doc.slug,
        version=doc.version,
        reused=reused,
        primer_reviewed=doc.primer.reviewed,
        scope_topics=list(cov.scope_topics),
        missing_topics=list(cov.missing_topics),
        papers_in_scope=cov.papers_in_scope,
        papers_with_abstract=cov.papers_with_abstract,
        papers_indexed=indexed,
        sentences=cov.sentences,
        lessons=len(doc.lessons),
        gaps=len(cov.gaps),
        concepts_shown=cov.concepts_shown,
        out_path=out,
        seconds=time.monotonic() - started,
    )
