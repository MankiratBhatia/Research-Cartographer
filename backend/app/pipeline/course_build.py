"""The A4 course stage (learning step A4.4; plan section 5, contract `contract_v1` CC1, CC2, CC6).

`build_course` is contract CC1. A4.4 builds the **development-session path** only: no model
client (`client_factory=None`), no job, no request, no network. Passing a client raises
`ClientNotSupported` before anything is read (A4.5 adds the planner, writer and checker and the
job path).

**Files** (every root from `settings.data_dir`, so the evaluator's harness can build under
`data/eval/courses/`, CC1):

- the concept library `<data_dir>/curriculum/concepts.yaml`;
- library lessons `<data_dir>/curriculum/lessons/<concept slug>.yaml` (key `library/<slug>`);
- the outline `<data_dir>/courses/<topic slug>/outline.yaml` and the topic's lessons
  `<data_dir>/courses/<topic slug>/lessons/<id>.yaml` (key `<topic slug>/<id>`);
- the reference allow-list `<data_dir>/reference_sources.yaml` (`app.pipeline.course_inputs`);
- the output `<data_dir>/out/<slug>.course2.json`.

`data/topic_aliases.yaml` is the app's own alias table (`app.core.topic`), not a data_dir file.

**Order** (the Phase 6 pattern):

1. **Not ready** (CC2, typed errors before any job, request, row or file): `NoLandscape` (the
   topic is not stored, or has no current complete landscape), `NoOutline` (no outline file;
   no client can plan one in A4.4), `InvalidLibrary`, `InvalidOutline`, `InvalidLessonFile`
   (a file fails to load, names a prerequisite that is neither a course lesson key nor a
   library slug, or the written files' prerequisites form a cycle), `NoCoursePapers` (no map
   paper has a stored abstract or passage), `InvalidReferenceList`.
2. **Read** the library, outline and lesson files, the course papers (map papers of the current
   landscape, the topic's stored foundation papers, and every paper a lesson cites), their
   passages, abstracts, insights, deep insights, authors and metadata, and the allow-listed
   reference sources.
3. **Plan check**: spine coverage (`cover_spine`, Part Gaps), prerequisite order (a
   prerequisite listed later triggers the deterministic reorder, `app.learn.outline.reorder`;
   there is no planner to retry), acyclicity (step 1).
4. **Re-run** (CS13): when the topic's current format-2 course has inputs equal to the inputs
   computed now, it is reloaded and returned: no job, no request, no row (its file is written
   again from the reload).
5. **Verify** every lesson (`app.learn.verify`): a library lesson in its own scope (its cited
   papers, its own short names, no exemption; contract 5.4, D-3), a topic lesson in the
   topic's; `apply_checks` exactly once per lesson, with None (no checker: every Teaching
   sentence "standard, not checked", A4-4), then the lesson cap, then the course cap over the
   topic lessons in outline order, the library lessons' quotes counted first.
6. **Lessons by inputs** (CS17): a lesson's re-run key is its own (below). A stored version
   with equal inputs is reused, never written again; a library lesson is thereby shared by
   every course that uses it. The document built now must equal the stored one, byte for byte
   in canonical form, with the same verification log, else `LessonDrift` (a rule changed
   without a new version) and nothing is stored.
7. **Assemble** (`app.learn.assemble`): the course document and its `version_hash`.
8. **Persist in ONE transaction**: the new lesson versions, their claim rows (one per shown
   sentence, in document order) and support rows, the course row (format 2, the next version,
   the previous current one retired). Then the **reload self-check** (CC6): the session is
   expired and the course is reloaded from the rows (`load_course_rows`); the claim and support
   rows must equal what the stored lesson documents imply (A4.2 handover: `support`,
   `support_checked` and reference quotes live only in the document), each lesson's sha256
   must match, and the canonical form must equal the one built. Any difference rolls back
   (`CourseReloadMismatch`). Then commit, then write the file from the reload (a temporary
   file unique to the write, then an atomic replace). A write that fails after the commit raises
   `CourseFileNotWritten`: the course is stored, and the next run reuses it and writes the file.

**Support rows** (contract 3.2, 5.8, D-4): a Research sentence gets a `span` record (its passage,
or none for an abstract quote); an `example` or `computed` sentence a `computed` record; a
`metadata` sentence a `metadata` record; a Teaching·referenced sentence one `model_check` record
per support record (verdict `supports`, on a passage of an allow-listed source, else the build
fails: no other verdict is ever stored); a Teaching·standard sentence, a widget caption, an
`about` sentence and a gap none.

**Re-run keys.** The course's (`inputs`): the stage, contract, verifier, assembly, compute,
retrieval and abstract-splitter versions; the outline's and every lesson file's sha256; the
library's sha256; prompts (none), writer, checker and provider identities; the embedding
model; the landscape (id, version, the graph job its build read); the foundation rows; a
fingerprint of every paper read (title, abstract hash, authors, insight and deep-insight rows
and the names taken from them, stored sources and passages, metadata); the topic alias table's
sha256 and the exempt names; the allow-list's sha256 and the reference papers. A library
lesson's: its file, the library, the versions and identities, the embedding model, the papers
it cites (fingerprints) and the reference sources. A topic lesson's: the same plus the topic's
course papers, the course's declared short names, the exemptions and the per-paper quote
counts the course cap starts from for it (the library lessons and the earlier topic lessons).

# contract: CC2 lists five errors; `InvalidOutline` (the outline file fails to load or names a
# key of the wrong shape) and `InvalidReferenceList` (a malformed `arxiv` section) are two more
# subclasses of `CourseNotReady`, raised at the same point.
# contract: a cycle among a written course's lesson prerequisites is `InvalidLessonFile`
# (`break_cycles` and its `prerequisite_cycle` log entry are for planner replies, C3).
# contract: a library lesson's prerequisites must be library slugs or `library/<slug>` keys
# (never a topic lesson), so the lesson does not depend on the course.
# contract: an `unavailable` order problem (a library slug whose lesson neither is in the
# outline nor has a file) is not an error: it is listed in the report's `plan_problems`.

Layering: `app/pipeline/` is the only place that touches storage and `app.learn` together.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import structlog
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.topic import DEFAULT_ALIASES_PATH, expand_topic
from app.learn.assemble import (
    ASSEMBLE_VERSION,
    assemble_course,
    assemble_lesson,
    canonical_bytes,
    lesson_bytes,
    lesson_hash,
    version_hash,
)
from app.learn.blocks import (
    CONTRACT_VERSION,
    DEVELOPMENT_SESSION,
    CourseDocument,
    DraftLesson,
    DraftMetadata,
    DraftResearch,
    LessonDocument,
    LogEntry,
    OutlinePart,
    ShownBlock,
)
from app.learn.compute import COMPUTE_VERSION
from app.learn.curriculum import SLUG, Library, LibraryError, load_library
from app.learn.lessonfile import LessonFileError, check_prerequisites, load_lesson
from app.learn.outline import (
    LIBRARY_PREFIX,
    Outline,
    OutlineError,
    cover_spine,
    lesson_cycle,
    load_outline,
    order_problems,
    reorder,
)
from app.learn.retrieve import (
    RETRIEVE_VERSION,
    Candidate,
    HybridRetrieval,
    PaperRanker,
    Retriever,
)
from app.learn.sentences import INDEX_VERSION, split_sentences
from app.learn.verify import (
    VERIFY_VERSION,
    PassageFacts,
    VerifiedLesson,
    VerifyScope,
    apply_checks,
    apply_course_cap,
    apply_lesson_cap,
    declared_short_names,
    verify_lesson,
)
from app.llm.providers import Provider
from app.ml.embedder import Embedder, paper_text, text_hash
from app.pipeline.course_inputs import (
    AllowList,
    ReferenceListError,
    StoredPaper,
    load_allow_list,
    load_papers,
)
from app.storage.models import (
    COURSE_FORMAT_A4,
    ClaimLabel,
    Course,
    Job,
    Landscape,
    LandscapeStatus,
    Lesson,
    LessonScope,
    ReviewVerdict,
    SupportMethod,
    SupportVerdict,
    Topic,
)
from app.storage.repositories import (
    ClaimRecord,
    CourseRepository,
    LandscapeRepository,
    LessonRecord,
    LessonRepository,
    SupportRecord,
    TopicFoundationRepository,
    TopicRepository,
)

log = structlog.get_logger(__name__)

COURSE_BUILD_VERSION = "course_build_v1"
OUT_SUFFIX = ".course2.json"
_LESSON_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")


# ----------------------------------------------------------------------------- errors (CC2)
class CourseNotReady(Exception):
    """The course cannot be built yet. `str()` is the subclass's fixed message; `detail`
    names the file, key or reason."""

    message = "The course cannot be built yet."

    def __init__(self, detail: str = "") -> None:
        super().__init__(self.message)
        self.detail = detail


class NoLandscape(CourseNotReady):
    message = "The topic has no current complete landscape."


class NoOutline(CourseNotReady):
    message = "The topic has no outline file and no client to plan one."


class InvalidLibrary(CourseNotReady):
    message = "The concept library is invalid or its prerequisites form a cycle."


class InvalidLessonFile(CourseNotReady):
    message = "A lesson file fails to load or names an unknown prerequisite."


class NoCoursePapers(CourseNotReady):
    message = "None of the map papers has a stored abstract or passage."


class InvalidOutline(CourseNotReady):
    message = "The outline file is invalid."


class InvalidReferenceList(CourseNotReady):
    message = "The reference allow-list is invalid."


class CourseBuildError(Exception):
    """The build failed after the not-ready checks; nothing was stored."""


class ClientNotSupported(CourseBuildError):
    """A4.4 builds development-session courses only; the model path is A4.5's."""


class LessonDrift(CourseBuildError):
    """A stored lesson version has the inputs of this build but another document or log."""


class CourseReloadMismatch(CourseBuildError):
    """The stored rows do not reload to the course built (CC6); the build was rolled back."""


class CourseFileNotWritten(CourseBuildError):
    """The course is stored (or reused) but `<slug>.course2.json` could not be written; the
    next run, which reuses the stored course, writes it again."""


# ----------------------------------------------------------------------------------- paths
def library_file(settings: Settings) -> Path:
    return settings.data_dir / "curriculum" / "concepts.yaml"


def library_lesson_file(settings: Settings, slug: str) -> Path:
    return settings.data_dir / "curriculum" / "lessons" / f"{slug}.yaml"


def outline_file(settings: Settings, topic_slug: str) -> Path:
    return settings.data_dir / "courses" / topic_slug / "outline.yaml"


def topic_lesson_file(settings: Settings, topic_slug: str, lesson_id: str) -> Path:
    return settings.data_dir / "courses" / topic_slug / "lessons" / f"{lesson_id}.yaml"


def reference_list_file(settings: Settings) -> Path:
    return settings.data_dir / "reference_sources.yaml"


def out_file(settings: Settings, topic_slug: str) -> Path:
    return settings.data_dir / "out" / f"{topic_slug}{OUT_SUFFIX}"


# ---------------------------------------------------------------------------------- report
@dataclass(frozen=True)
class CourseBuildReport:
    """CC1's report: `course_id`, `document`, `verification_log`, `requests`, and more."""

    slug: str
    course_id: int
    version: int
    reused: bool
    document: CourseDocument
    lessons: dict[str, LessonDocument]
    verification_log: list[LogEntry]
    requests: dict[str, int]  # by purpose; always empty on the development-session path
    lessons_stored: list[str] = field(default_factory=list)
    lessons_reused: list[str] = field(default_factory=list)
    reordered: bool = False
    plan_problems: list[str] = field(default_factory=list)
    reference_papers: list[str] = field(default_factory=list)
    reference_missing: list[str] = field(default_factory=list)
    long_passages: int = 0
    out_path: Path | None = None
    seconds: float = 0.0


# ---------------------------------------------------------------------------- the read step
@dataclass
class _Plan:
    topic: Topic
    slug: str
    landscape: Landscape
    graph_job_id: str | None
    library: Library
    outline_sha: str
    outline: Outline
    spine: list[OutlinePart]
    reordered: bool
    problems: list[str]
    drafts: dict[str, DraftLesson]
    file_shas: dict[str, str]
    map_ids: list[str]
    foundations: list[list[Any]]
    course_paper_ids: frozenset[str]  # map and stored foundations
    papers: dict[str, StoredPaper]
    allow: AllowList
    reference_ids: list[str]
    allowed_sources: frozenset[int]
    exempt: tuple[str, ...]
    aliases_sha: str

    @property
    def keys(self) -> list[str]:
        return self.outline.keys()


def _is_library(key: str) -> bool:
    return key.startswith(LIBRARY_PREFIX)


def _lesson_path(settings: Settings, slug: str, library: Library, key: str) -> Path:
    if _is_library(key):
        concept = key.removeprefix(LIBRARY_PREFIX)
        if not SLUG.match(concept) or concept not in library.slugs():
            raise InvalidLessonFile(f"{key}: no library concept {concept!r}")
        return library_lesson_file(settings, concept)
    prefix, _, lesson_id = key.partition("/")
    if prefix != slug or not _LESSON_ID.match(lesson_id):
        raise InvalidOutline(
            f"lesson key {key!r}: expected 'library/<concept>' or '{slug}/<id>' (lowercase "
            "letters, digits, '.', '_' and '-')"
        )
    return topic_lesson_file(settings, slug, lesson_id)


def _cited(draft: DraftLesson) -> set[str]:
    return {b.paper_id for b in draft.blocks if isinstance(b, DraftResearch | DraftMetadata)}


def _graph_job_id(session: Session, landscape: Landscape) -> str | None:
    if landscape.job_id is None:
        return None
    job = session.get(Job, landscape.job_id)
    if job is None:
        return None
    value = job.checkpoint.get("map", {}).get("inputs", {}).get("graph_job_id")
    return None if value is None else str(value)


def _exempt_names(topic: Topic) -> tuple[str, ...]:
    expanded = expand_topic(topic.raw_query)
    names = [topic.raw_query, expanded.display, *(expanded.phrases)]
    if expanded.acronym:
        names.append(expanded.acronym)
    return tuple(sorted({n for n in names if n.strip()}, key=str.casefold))


def _read(topic_text: str, session: Session, settings: Settings) -> _Plan:
    """Steps 1 to 3 of the module docstring: reads only, raises `CourseNotReady`."""
    slug = expand_topic(topic_text).slug
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise NoLandscape(f"topic {slug!r} is not stored")
    landscapes = LandscapeRepository(session)
    landscape = landscapes.current_for_topic(topic.id)
    if landscape is None or landscape.status is not LandscapeStatus.COMPLETE:
        raise NoLandscape(f"topic {slug!r} has no current complete landscape")
    outline_path = outline_file(settings, slug)
    if not outline_path.is_file():
        raise NoOutline(f"no {outline_path}")
    try:
        library = load_library(library_file(settings))
    except LibraryError as exc:
        raise InvalidLibrary(str(exc)) from exc
    try:
        outline, outline_sha = load_outline(outline_path, topic=slug)
    except OutlineError as exc:
        raise InvalidOutline(str(exc)) from exc

    keys = outline.keys()
    drafts: dict[str, DraftLesson] = {}
    shas: dict[str, str] = {}
    for key in keys:
        path = _lesson_path(settings, slug, library, key)
        try:
            loaded = load_lesson(path, expected_key=key)
        except LessonFileError as exc:
            raise InvalidLessonFile(str(exc)) from exc
        drafts[key], shas[key] = loaded.lesson, loaded.sha256
    library_keys = {LIBRARY_PREFIX + s for s in library.slugs()}
    for key, draft in drafts.items():
        try:
            if _is_library(key):
                check_prerequisites(draft, lesson_keys=library_keys, library_slugs=library.slugs())
            else:
                check_prerequisites(draft, lesson_keys=keys, library_slugs=library.slugs())
        except LessonFileError as exc:
            raise InvalidLessonFile(str(exc)) from exc
    prerequisites = {k: list(d.prerequisites) for k, d in drafts.items()}
    cycle = lesson_cycle(outline, prerequisites)
    if cycle:
        raise InvalidLessonFile(f"prerequisite cycle: {' -> '.join(cycle)}")

    try:
        allow = load_allow_list(reference_list_file(settings))
    except ReferenceListError as exc:
        raise InvalidReferenceList(str(exc)) from exc

    map_ids = sorted({lp.paper_id for lp in landscapes.papers(landscape.id)})
    foundation_rows = TopicFoundationRepository(session).for_topic(topic.id)
    foundations = [
        [f.openalex_id, f.paper_id, f.rank, f.rule_version]
        for f in sorted(foundation_rows, key=lambda f: f.rank)
    ]
    foundation_ids = {f.paper_id for f in foundation_rows if f.paper_id is not None}
    cited = {p for d in drafts.values() for p in _cited(d)}
    papers = load_papers(session, set(map_ids) | foundation_ids | cited | set(allow.reviewed))
    if not any(
        pid in papers and (papers[pid].facts.abstract is not None or papers[pid].passages)
        for pid in map_ids
    ):
        raise NoCoursePapers(f"topic {slug!r}: {len(map_ids)} map papers, none with text")

    reference_ids = [pid for pid in allow.reviewed if pid in papers and papers[pid].passages]
    allowed_sources = frozenset(s for pid in reference_ids for s in papers[pid].source_ids)

    available = {
        LIBRARY_PREFIX + s
        for s in library.slugs()
        if LIBRARY_PREFIX + s in drafts or library_lesson_file(settings, s).is_file()
    }
    problems = order_problems(
        outline, prerequisites, library_slugs=library.slugs(), available_library=available
    )
    reordered = any(p.kind == "later" for p in problems)
    if reordered:
        outline = reorder(outline, prerequisites)
        log.info("course_outline_reordered", topic=slug)
    remaining = [
        f"{p.lesson} needs {p.prerequisite} ({p.kind})" for p in problems if p.kind != "later"
    ]
    aliases_sha = hashlib.sha256(DEFAULT_ALIASES_PATH.read_bytes()).hexdigest()
    return _Plan(
        topic=topic,
        slug=slug,
        landscape=landscape,
        graph_job_id=_graph_job_id(session, landscape),
        library=library,
        outline_sha=outline_sha,
        outline=outline,
        spine=cover_spine(outline),
        reordered=reordered,
        problems=remaining,
        drafts=drafts,
        file_shas=shas,
        map_ids=map_ids,
        foundations=foundations,
        course_paper_ids=frozenset(p for p in set(map_ids) | foundation_ids if p in papers),
        papers=papers,
        allow=allow,
        reference_ids=reference_ids,
        allowed_sources=allowed_sources,
        exempt=_exempt_names(topic),
        aliases_sha=aliases_sha,
    )


# --------------------------------------------------------------------------- re-run keys
def _versions() -> dict[str, str]:
    return {
        "stage": COURSE_BUILD_VERSION,
        "contract": CONTRACT_VERSION,
        "verify": VERIFY_VERSION,
        "assemble": ASSEMBLE_VERSION,
        "compute": COMPUTE_VERSION,
        "retrieve": RETRIEVE_VERSION,
        "abstract_split": INDEX_VERSION,
    }


def _identities(embedding_model: str) -> dict[str, Any]:
    return {
        "prompts": {},
        "writer": DEVELOPMENT_SESSION,
        "checker": None,
        "provider": None,
        "embedding_model": embedding_model,
    }


def _prints(plan: _Plan, ids: Sequence[str] | set[str] | frozenset[str]) -> dict[str, str]:
    return {pid: plan.papers[pid].fingerprint for pid in sorted(ids) if pid in plan.papers}


def _references(plan: _Plan) -> dict[str, Any]:
    return {"list_sha256": plan.allow.sha256, "papers": _prints(plan, plan.reference_ids)}


def course_inputs(plan: _Plan, embedding_model: str) -> dict[str, Any]:
    cited = {p for d in plan.drafts.values() for p in _cited(d)}
    return {
        "versions": _versions(),
        **_identities(embedding_model),
        "topic": plan.slug,
        "outline_sha256": plan.outline_sha,
        "lesson_files": dict(sorted(plan.file_shas.items())),
        "library_sha256": plan.library.sha256,
        "landscape": {
            "id": plan.landscape.id,
            "version": plan.landscape.version,
            "graph_job_id": plan.graph_job_id,
        },
        "foundations": plan.foundations,
        "papers": _prints(plan, set(plan.course_paper_ids) | cited),
        "topic_aliases_sha256": plan.aliases_sha,
        "exempt_names": list(plan.exempt),
        "references": _references(plan),
    }


def _lesson_inputs(
    plan: _Plan,
    key: str,
    embedding_model: str,
    *,
    short_names: Sequence[str],
    quotes_before: Mapping[str, int] | None,
) -> dict[str, Any]:
    draft = plan.drafts[key]
    common: dict[str, Any] = {
        "versions": _versions(),
        **_identities(embedding_model),
        "key": key,
        "file_sha256": plan.file_shas[key],
        "library_sha256": plan.library.sha256,
        "references": _references(plan),
    }
    if _is_library(key):
        return {**common, "scope": "library", "papers": _prints(plan, _cited(draft))}
    return {
        **common,
        "scope": "topic",
        "topic": plan.slug,
        "papers": _prints(plan, set(plan.course_paper_ids) | _cited(draft)),
        "short_names": sorted(short_names),
        "exempt_names": list(plan.exempt),
        "topic_aliases_sha256": plan.aliases_sha,
        "quotes_before": dict(sorted((quotes_before or {}).items())),
    }


# ------------------------------------------------------------------------- retrieval
@dataclass(frozen=True)
class _Retrieval:
    hybrid: HybridRetrieval
    ranker: PaperRanker
    long_passages: int


def _passage_candidate(p: PassageFacts) -> Candidate:
    return Candidate(
        paper_id=p.paper_id, text=p.text, passage_id=p.passage_id, source_id=p.source_id
    )


def _build_retrieval(plan: _Plan, embedder: Embedder) -> _Retrieval:
    """Course-paper candidates (passages and abstract sentences of every course and cited
    paper; each lesson's retrieval is scoped to its own course papers), reference candidates
    (passages of the allow-listed sources) and the paper ranker of `computed` blocks. Stored
    passage vectors of the embedding model are reused; everything else is encoded now, before
    any write (SQLite's write lock is never held while the model works)."""
    cited = {p for d in plan.drafts.values() for p in _cited(d)}
    retrieval_ids = sorted(p for p in set(plan.course_paper_ids) | cited if p in plan.papers)
    course: list[Candidate] = []
    reference: list[Candidate] = []
    stored: dict[int, np.ndarray] = {}

    def add_passages(pid: str, into: list[Candidate]) -> None:
        sp = plan.papers[pid]
        for p in sp.passages:
            into.append(_passage_candidate(p))
            vec = sp.vectors.get(p.passage_id)
            if (
                vec is not None
                and vec.model == embedder.model_name
                and vec.text_hash == text_hash(p.text)
            ):
                stored[p.passage_id] = vec.vector

    for pid in retrieval_ids:
        add_passages(pid, course)
        abstract = plan.papers[pid].facts.abstract
        if abstract is not None:
            for start, end in split_sentences(abstract):
                course.append(Candidate(paper_id=pid, text=abstract, start=start, end=end))
    for pid in plan.reference_ids:
        add_passages(pid, reference)

    needed = [
        c.window
        for c in (*course, *reference)
        if c.passage_id is None or c.passage_id not in stored
    ]
    ranked_ids = sorted(set(retrieval_ids))
    paper_texts = {
        pid: paper_text(plan.papers[pid].facts.title, plan.papers[pid].facts.abstract or "")
        for pid in ranked_ids
    }
    try:
        fresh = list(embedder.encode(list(dict.fromkeys(needed)))) if needed else []
        paper_vectors: Any = (
            embedder.encode([paper_texts[p] for p in ranked_ids]) if ranked_ids else []
        )
        long_passages = embedder.backend.count_truncated(
            [c.window for c in (*course, *reference) if c.passage_id is not None]
        )
    except OSError as exc:
        raise CourseBuildError(
            f"the embedding model {embedder.model_name!r} could not be loaded; it must be "
            "cached locally (run `make rank` once with network access)"
        ) from exc
    by_text = dict(zip(dict.fromkeys(needed), fresh, strict=True))

    def vectors(cands: list[Candidate]) -> np.ndarray:
        if not cands:
            dim = len(paper_vectors[0]) if len(paper_vectors) else 1
            return np.zeros((0, dim), dtype=np.float32)
        rows = [
            stored[c.passage_id]
            if c.passage_id is not None and c.passage_id in stored
            else by_text[c.window]
            for c in cands
        ]
        try:
            return np.stack(rows)
        except ValueError as exc:
            raise CourseBuildError(
                "stored passage vectors and the embedder disagree on the dimension"
            ) from exc

    hybrid = HybridRetrieval(
        Retriever(course, vectors(course), embedder),
        Retriever(reference, vectors(reference), embedder),
    )
    ranker = PaperRanker(
        paper_texts,
        dict(zip(ranked_ids, list(paper_vectors), strict=True)),
        embedder,
    )
    return _Retrieval(hybrid=hybrid, ranker=ranker, long_passages=int(long_passages))


# ----------------------------------------------------------------------------- verify
def _all_passages(plan: _Plan) -> dict[int, PassageFacts]:
    return {p.passage_id: p for sp in plan.papers.values() for p in sp.passages}


def _reference_passages(plan: _Plan) -> dict[int, PassageFacts]:
    return {p.passage_id: p for pid in plan.reference_ids for p in plan.papers[pid].passages}


def _scope_of(plan: _Plan, paper_ids: set[str]) -> tuple[list[str], dict[int, PassageFacts]]:
    ids = sorted(p for p in paper_ids if p in plan.papers)
    passages = {p.passage_id: p for pid in ids for p in plan.papers[pid].passages}
    passages.update(_reference_passages(plan))
    return ids, passages


def _library_scope(plan: _Plan, draft: DraftLesson) -> VerifyScope:
    """Contract 5.4 (D-3): only what the lesson itself cites (and the reference passages), so
    the lesson is the same in every course."""
    ids, passages = _scope_of(plan, _cited(draft))
    return VerifyScope(
        scope="library",
        papers={pid: plan.papers[pid].facts for pid in ids},
        passages=passages,
        metadata={pid: plan.papers[pid].metadata for pid in ids},
    )


def _topic_scope(plan: _Plan, draft: DraftLesson, short_names: frozenset[str]) -> VerifyScope:
    """The topic's course papers and the papers this lesson cites (and the reference
    passages): exactly the papers its re-run key fingerprints."""
    ids, passages = _scope_of(plan, set(plan.course_paper_ids) | _cited(draft))
    return VerifyScope(
        scope="topic",
        papers={pid: plan.papers[pid].facts for pid in ids},
        passages=passages,
        course_paper_ids=plan.course_paper_ids,
        exempt_names=plan.exempt,
        short_names=short_names,
        metadata={pid: plan.papers[pid].metadata for pid in ids},
    )


def _verify(
    plan: _Plan, world: _Retrieval
) -> tuple[dict[str, VerifiedLesson], dict[str, dict[str, int]], frozenset[str]]:
    """Step 5: every lesson verified once; `apply_checks` exactly once per lesson (with None:
    no checker), then the caps. Returns the verified lessons, the quote counts each topic
    lesson's course cap started from, and the course's declared short names."""
    short = declared_short_names(plan.drafts.values())
    verified: dict[str, VerifiedLesson] = {}
    for key in plan.keys:
        draft = plan.drafts[key]
        if _is_library(key):
            scope = _library_scope(plan, draft)
        else:
            scope = _topic_scope(plan, draft, short)
        lesson = verify_lesson(draft, scope, world.hybrid, ranker=world.ranker)
        # Exactly once per lesson, with None: there is no checker (contract 12, C2).
        apply_checks(
            lesson, None, allow_listed_sources=plan.allowed_sources, passages=scope.passages
        )
        apply_lesson_cap(lesson)
        verified[key] = lesson
    counts: Counter[str] = Counter()
    for key in plan.keys:
        if _is_library(key):
            counts.update(verified[key].quote_counts())
    topic_keys = [k for k in plan.keys if not _is_library(k)]
    apply_course_cap([verified[k] for k in topic_keys], dict(counts))
    before: dict[str, dict[str, int]] = {}
    for key in topic_keys:  # the counts each lesson's cap started from, after the caps
        before[key] = {p: n for p, n in counts.items() if n}
        counts.update(verified[key].quote_counts())
    return verified, before, short


# ------------------------------------------------------------------------ claim rows
def claim_records(doc: LessonDocument) -> list[ClaimRecord]:
    """The claim and support rows a lesson document implies, in document order (module
    docstring). The reload compares the stored rows with these."""
    out: list[ClaimRecord] = []
    for block in doc.blocks:
        label = ClaimLabel(block.label)
        for idx, sentence in enumerate(block.sentences):
            out.append(
                ClaimRecord(
                    block_id=block.id,
                    idx=idx,
                    label=label,
                    text=sentence,
                    supports=_supports(block, idx),
                )
            )
    return out


def _supports(block: ShownBlock, idx: int) -> tuple[SupportRecord, ...]:
    if block.kind == "research":
        return (SupportRecord(method=SupportMethod.SPAN, passage_id=block.passage_id),)
    if block.kind in ("example", "computed"):
        return (SupportRecord(method=SupportMethod.COMPUTED),)
    if block.kind == "metadata":
        return (SupportRecord(method=SupportMethod.METADATA),)
    if block.label == "teaching":
        support = getattr(block, "sentence_support", [])
        if idx < len(support):
            return tuple(
                SupportRecord(
                    method=SupportMethod.MODEL_CHECK,
                    passage_id=rec.passage_id,
                    verdict=SupportVerdict(rec.verdict),
                )
                for rec in support[idx].support_records
            )
    return ()


def _stored_claims(session: Session, lesson_id: int) -> list[ClaimRecord]:
    row = session.get(Lesson, lesson_id)
    assert row is not None
    return [
        ClaimRecord(
            block_id=c.block_id,
            idx=c.idx,
            label=c.label,
            text=c.text,
            supports=tuple(
                SupportRecord(
                    method=s.method, passage_id=s.passage_id, verdict=s.verdict, score=s.score
                )
                for s in c.supports
            ),
        )
        for c in row.claims
    ]


def _check_support_rows(
    claims: Sequence[ClaimRecord], allowed_sources: frozenset[int], passages: Mapping[int, Any]
) -> None:
    """A4.2 handover, contract 5.8 and D-4: the only `model_check` record ever stored is a
    `supports` verdict on a passage of an allow-listed source."""
    for claim in claims:
        for sup in claim.supports:
            if sup.method is not SupportMethod.MODEL_CHECK:
                continue
            passage = passages.get(sup.passage_id) if sup.passage_id is not None else None
            if sup.verdict is not SupportVerdict.SUPPORTS or (
                passage is None or passage.source_id not in allowed_sources
            ):
                raise CourseBuildError(
                    f"refusing to store a {sup.verdict} model_check record on passage "
                    f"{sup.passage_id}: only `supports` on an allow-listed passage is stored"
                )


# ---------------------------------------------------------------------------- reload (CC6)
@dataclass(frozen=True)
class LoadedCourse:
    course_id: int
    version: int
    inputs: dict[str, Any]
    document: CourseDocument
    lessons: dict[str, LessonDocument]
    logs: dict[str, list[LogEntry]]


def _approved_review(repo: LessonRepository, lesson_id: int, version: int) -> int | None:
    approved = [
        r.id
        for r in repo.reviews(lesson_id)
        if r.verdict is ReviewVerdict.APPROVED and r.lesson_version == version
    ]
    return approved[-1] if approved else None


def _with_review(doc: LessonDocument, review: int | None) -> LessonDocument:
    footer = doc.footer.model_copy(
        update={"review_state": "reviewed" if review is not None else "not_reviewed"}
    )
    return doc.model_copy(update={"review": review, "footer": footer})


def load_course_rows(session: Session, row: Course) -> LoadedCourse:
    """Reload a format-2 course from its rows (CC6). Raises `CourseReloadMismatch` when the
    rows do not agree with each other: a lesson row is missing or names another version, its
    sha256 does not match its document, its claim and support rows differ from those its
    document implies, a summary differs from its lesson, or `version_hash` does not match.
    Review ids are filled in from `lesson_reviews` (volatile, contract 5.9)."""
    if row.format != COURSE_FORMAT_A4:
        raise CourseReloadMismatch(f"course {row.id} is not a format-2 course")
    try:
        course = CourseDocument.model_validate(row.document)
    except ValidationError as exc:
        raise CourseReloadMismatch(f"course {row.id}: stored document has another shape") from exc
    repo = LessonRepository(session)
    lessons: dict[str, LessonDocument] = {}
    logs: dict[str, list[LogEntry]] = {}
    summaries = dict(course.lessons)
    for key, summary in course.lessons.items():
        lrow = repo.get(key, summary.version)
        if lrow is None:
            raise CourseReloadMismatch(f"{key} v{summary.version} is not stored")
        try:
            doc = LessonDocument.model_validate(lrow.document)
            logs[key] = [LogEntry.model_validate(e) for e in lrow.verification_log]
        except ValidationError as exc:
            raise CourseReloadMismatch(f"{key} v{lrow.version}: another shape") from exc
        if doc.key != key or doc.version != lrow.version:
            raise CourseReloadMismatch(f"{key} v{lrow.version}: the document names another")
        if lesson_hash(doc) != lrow.sha256:
            raise CourseReloadMismatch(f"{key} v{lrow.version}: sha256 does not match")
        if _stored_claims(session, lrow.id) != claim_records(doc):
            raise CourseReloadMismatch(f"{key} v{lrow.version}: claim rows differ")
        review = _approved_review(repo, lrow.id, lrow.version)
        doc = _with_review(doc, review)
        if doc.summary().model_copy(update={"review": None}) != summary.model_copy(
            update={"review": None}
        ):
            raise CourseReloadMismatch(f"{key}: the course summary differs from the lesson")
        lessons[key] = doc
        summaries[key] = doc.summary()
    course = course.model_copy(update={"lessons": summaries})
    if course.version_hash != version_hash(course, lessons):
        raise CourseReloadMismatch(f"course {row.id}: version_hash does not match its rows")
    return LoadedCourse(
        course_id=row.id,
        version=row.version,
        inputs=dict(row.inputs),
        document=course,
        lessons=lessons,
        logs=logs,
    )


def load_course_v2(session: Session, slug: str) -> LoadedCourse | None:
    """The current format-2 course of `slug`, or None (for A4.6's read endpoints)."""
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        return None
    row = CourseRepository(session).current_for_topic(topic.id, format=COURSE_FORMAT_A4)
    return None if row is None else load_course_rows(session, row)


def course_file_object(loaded: LoadedCourse) -> dict[str, Any]:
    """What `<slug>.course2.json` holds: the reloaded course and its lessons (CS14)."""
    return {
        "course": loaded.document.model_dump(mode="json"),
        "lessons": {k: d.model_dump(mode="json") for k, d in loaded.lessons.items()},
    }


def _write_file(settings: Settings, slug: str, loaded: LoadedCourse) -> Path:
    """Write the reload to `<slug>.course2.json` through a temporary file unique to this
    write, in the same folder, then an atomic replace; the temporary file is removed on any
    failure. Raises `CourseFileNotWritten` (the rows are already committed)."""
    out = out_file(settings, slug)
    text = json.dumps(course_file_object(loaded), indent=2, ensure_ascii=False) + "\n"
    partial: Path | None = None
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=out.parent, prefix=f".{out.name}.", suffix=".partial")
        partial = Path(name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(partial, out)  # atomic: a killed run never leaves a truncated file
        partial = None
    except OSError as exc:
        raise CourseFileNotWritten(f"{out}: {exc.strerror or exc}") from exc
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)
    return out


# ------------------------------------------------------------------------------ the stage
def build_course(
    topic: str,
    session: Session,
    *,
    settings: Settings,
    client_factory: Callable[[Settings], Provider] | None,
    embedder: Embedder,
    now: datetime,
) -> CourseBuildReport:
    """Contract CC1 (module docstring). Raises a `CourseNotReady` subclass before any row or
    file; any later failure rolls the whole build back and stores nothing."""
    started = time.monotonic()
    if client_factory is not None:
        raise ClientNotSupported(
            "model-written courses (planner, writer, checker) are learning step A4.5; "
            "A4.4 builds development-session courses only (client_factory=None)"
        )
    try:
        plan = _read(topic, session, settings)
        inputs = course_inputs(plan, embedder.model_name)
        courses = CourseRepository(session)
        current = courses.current_for_topic(plan.topic.id, format=COURSE_FORMAT_A4)
        if current is not None and current.inputs == inputs:
            loaded = load_course_rows(session, current)
            session.rollback()  # nothing was written; end the read transaction
            out = _write_file(settings, plan.slug, loaded)
            log.info("course2_reused", topic=plan.slug, version=loaded.version)
            return CourseBuildReport(
                slug=plan.slug,
                course_id=loaded.course_id,
                version=loaded.version,
                reused=True,
                document=loaded.document,
                lessons=loaded.lessons,
                verification_log=[e for k in plan.keys for e in loaded.logs.get(k, [])],
                requests={},
                lessons_reused=list(loaded.lessons),
                reordered=plan.reordered,
                plan_problems=plan.problems,
                reference_papers=plan.reference_ids,
                reference_missing=sorted(set(plan.allow.reviewed) - set(plan.reference_ids)),
                out_path=out,
                seconds=time.monotonic() - started,
            )

        world = _build_retrieval(plan, embedder)
        verified, quotes_before, short = _verify(plan, world)
        lessons_repo = LessonRepository(session)
        lesson_inputs: dict[str, dict[str, Any]] = {}
        reuse: dict[str, int] = {}  # key -> stored lesson id
        docs: dict[str, LessonDocument] = {}
        for key in plan.keys:
            lesson_inputs[key] = _lesson_inputs(
                plan,
                key,
                embedder.model_name,
                short_names=sorted(short),
                quotes_before=quotes_before.get(key),
            )
            existing = lessons_repo.find_by_inputs(key, lesson_inputs[key])
            if existing is not None:
                version = existing.version
                reuse[key] = existing.id
            else:
                latest = lessons_repo.latest(key)
                version = 1 if latest is None else latest.version + 1
            # Stored documents carry no review (volatile); the reload fills it in.
            docs[key] = assemble_lesson(verified[key], version=version, shared=_is_library(key))
        course = assemble_course(plan.slug, plan.spine, docs, checker=None)

        passages = _all_passages(plan)
        stored: list[str] = []
        for key in plan.keys:
            doc = docs[key]
            log_dump = [e.model_dump(mode="json") for e in verified[key].log]
            if key in reuse:
                row = lessons_repo.get(key, doc.version)
                assert row is not None and row.id == reuse[key]
                same_doc = lesson_bytes(LessonDocument.model_validate(row.document)) == (
                    lesson_bytes(doc)
                )
                if not same_doc or list(row.verification_log) != log_dump:
                    raise LessonDrift(
                        f"{key} v{row.version} was stored from these inputs but this build "
                        "gives another document or log: a rule changed without a new version"
                    )
                continue
            claims = claim_records(doc)
            _check_support_rows(claims, plan.allowed_sources, passages)
            row = lessons_repo.create(
                LessonRecord(
                    key=key,
                    scope=LessonScope.LIBRARY if _is_library(key) else LessonScope.TOPIC,
                    topic_id=None if _is_library(key) else plan.topic.id,
                    writer=doc.writer,
                    inputs=lesson_inputs[key],
                    document=doc.model_dump(mode="json"),
                    sha256=lesson_hash(doc),
                    verification_log=log_dump,
                    built_at=now,
                ),
                claims,
            )
            if row.version != doc.version:
                raise CourseBuildError(f"{key}: stored as v{row.version}, built as v{doc.version}")
            stored.append(key)
        course_row = courses.create(
            topic_id=plan.topic.id,
            landscape_id=plan.landscape.id,
            version=courses.next_version(plan.topic.id, format=COURSE_FORMAT_A4),
            inputs=inputs,
            document=course.model_dump(mode="json"),
            built_at=now,
            format=COURSE_FORMAT_A4,
        )
        course_id = course_row.id
        session.flush()
        session.expire_all()  # the reload reads the rows, not the objects built
        reloaded_row = session.get(Course, course_id)
        assert reloaded_row is not None
        loaded = load_course_rows(session, reloaded_row)
        if canonical_bytes(loaded.document, loaded.lessons) != canonical_bytes(course, docs):
            raise CourseReloadMismatch("the stored rows do not reload to the course built")
        session.commit()
    except BaseException:
        session.rollback()
        raise

    out = _write_file(settings, plan.slug, loaded)
    log.info(
        "course2_built",
        topic=plan.slug,
        version=loaded.version,
        lessons_stored=len(stored),
        lessons_reused=len(reuse),
    )
    return CourseBuildReport(
        slug=plan.slug,
        course_id=loaded.course_id,
        version=loaded.version,
        reused=False,
        document=loaded.document,
        lessons=loaded.lessons,
        verification_log=[e for k in plan.keys for e in verified[k].log],
        requests={},
        lessons_stored=stored,
        lessons_reused=[k for k in plan.keys if k in reuse],
        reordered=plan.reordered,
        plan_problems=plan.problems,
        reference_papers=plan.reference_ids,
        reference_missing=sorted(set(plan.allow.reviewed) - set(plan.reference_ids)),
        long_passages=world.long_passages,
        out_path=out,
        seconds=time.monotonic() - started,
    )
