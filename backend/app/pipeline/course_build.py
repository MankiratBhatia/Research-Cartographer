"""The A4 course stage (learning step A4.4; plan section 5, contract `contract_v1` CC1, CC2, CC6).

`build_course` is contract CC1. Two paths share the reading, verification, assembly,
persistence and reload below:

- **Development session** (`client_factory=None`, A4.4): no job, no request, no network; every
  lesson comes from a file and every Teaching sentence is "standard, not checked" (A4-4).
- **With a client** (A4.5): the planner (`app.learn.planner`, only when there is no outline
  file), the writer (`app.learn.writer`, for each outline lesson without a file) and the checker
  (`app.learn.checker`, every lesson built now) call the model through one job. See "The model
  path" below. In A4, `make course-build` wires only no client or the refusing stand-in
  (`OfflineProvider`); no live provider (Development Mode).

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
   topic is not stored, or has no current complete landscape), `NoOutline` (no outline file and
   no client to plan one), `InvalidLibrary`, `InvalidOutline`, `InvalidLessonFile`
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
   topic lessons in outline order, the library lessons' quotes counted first. Before the course
   cap, if the library lessons together quote one paper more than 12 times, `LibraryQuoteCap`
   (contract 17, C18: a `CourseBuildError`, nothing stored, no file; a library lesson is never
   changed).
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
retrieval, abstract-splitter and quote-rule (`spans.SPAN_RULES_VERSION`, C17 (h)) versions; the
outline's and every lesson file's sha256; the library's sha256; prompts (none), writer, checker
and provider identities; the embedding model; the landscape (id, version, the graph job its
build read); the foundation rows; a fingerprint of every paper read (title, abstract hash,
authors, insight and deep-insight rows and the names taken from them, stored sources and
passages, metadata); the topic alias table's sha256 and the exempt names; the allow-list's
sha256 and the reference papers. A library lesson's: its file, the library, the versions and
identities, the embedding model, the papers it cites (fingerprints) and the reference sources. A
topic lesson's: the same plus the topic's course papers, the course's declared short names, the
exemptions and the per-paper quote counts the course cap starts from for it (the library lessons
and the earlier topic lessons).

# contract: CC2 lists five errors; `InvalidOutline` (the outline file fails to load or names a
# key of the wrong shape) and `InvalidReferenceList` (a malformed `arxiv` section) are two more
# subclasses of `CourseNotReady`, raised at the same point.
# contract: a cycle among a written course's lesson prerequisites is `InvalidLessonFile`
# (`break_cycles` and its `prerequisite_cycle` log entry are for planner replies, C3).
# contract: a library lesson's prerequisites must be library slugs or `library/<slug>` keys
# (never a topic lesson), so the lesson does not depend on the course.
# contract: an `unavailable` order problem (a library slug whose lesson neither is in the
# outline nor has a file) is not an error: it is listed in the report's `plan_problems`.

**The model path** (a `client_factory`; plan section 5 "Jobs", contract CC7). Everything up to
the re-run check is read first, with these differences:

- No outline file: every lesson file present (`curriculum/lessons/*.yaml`, the topic's
  `lessons/*.yaml`) is loaded and validated now (a library file's prerequisites must be library
  concepts, C12; a cycle among the files is `InvalidLessonFile`, C11), and all of them are in
  the re-run key; the planner decides which are used. A topic file's prerequisites are not
  checked against the files present: they are checked against the planned outline right after
  planning (C15, step 1 below), so a file may need a lesson the writer is to write.
- An outline lesson without a file is written by the writer. Its outline entry is the library
  concept's (title its label, concepts `[slug]`, prerequisites its library prerequisites) for
  `library/<slug>`, else the bare lesson id as title with no concept or prerequisite.
- The re-run key's identities are the prompts' versions and sha256, the planner's, writer's and
  checker's ledger identities (`fixture/<model>`, `offline/<model>` or the model), the
  provider's name, the effort and `max_tokens`; with no outline file the key names `"outline":
  "planned"` instead of the outline's sha256.

Then (CS13) equal inputs reuse the current course with no job and no request. Otherwise, before
any job: `BudgetPolicy.from_settings` (no `USD_TO_INR`: `LLMConfigError`), a price probe of
every ledger identity the build can use (`worst_case_usd`; an unpriced model raises
`UnknownModelPrice`, as in `app.pipeline.stages`), every embedding is computed
(`_build_retrieval`). Then one job (`fail_stale` for the
topic, create, start; another active job of the topic is `ActiveJobExists`) at stage `course`,
with `DatabaseLedger` scoped to `COURSE_PURPOSES` and the stage budget (`MAX_LLM_REQUESTS_PER_JOB`
requests, `MAX_COST_INR_PER_JOB`). Every request is an `llm_calls` row with its purpose and
`subject_key` (`plan:<slug>`, `lesson:<key>`, `check:<key>`). In order:

1. **Plan** (no outline file): `Planner.plan`; the planned lessons with a file use the file
   exactly as written, whatever the plan holds (C11; so a shared library lesson never depends
   on a course: C12, D-3, CS17), the rest are written. Its `unknown_prerequisite` and
   `prerequisite_cycle` entries go to the dependant lesson's log (never a file's: the planner
   removes only model-proposed edges).
   A library file's prerequisite whose lesson is neither planned nor a file is listed in
   `plan_problems` as unavailable (C12). A topic lesson file the
   planned outline leaves out is listed in the report's `plan_problems` ("omitted"); the
   fallback outline leaves none out. A topic lesson file in the planned outline that names a
   prerequisite which is neither a lesson key of that outline nor a library concept slug fails
   the build with `InvalidLessonFile` right after this step, before any lesson is written (the
   job fails, nothing is stored, the plan requests already sent stay recorded).
2. **Write** each lesson without a file (`Writer.write`, outline order). A lesson the writer
   could not write is stored unwritten and marked (CS18).
3. **Verify, check, cap** each lesson, library lessons first, then topic lessons, each in
   outline order: a stored version with equal inputs is reused as stored (no request; no drift
   check, since its checker verdicts cannot be replayed without one); otherwise the code checks,
   then ONE checker call (`Checker.check`), then `apply_checks` exactly once with its outcome
   (None after a fallback), then the lesson cap and, for a topic lesson, the course cap with the
   running per-paper counts. After the last library lesson and before the first topic lesson,
   the library quotes (verified or reused) are checked against the course cap: over 12 for one
   paper raises `LibraryQuoteCap` (C18), which fails the job with nothing stored. A topic
   lesson's `quotes_before` is those counts, as in the development path.
4. **Assemble and persist** as above, in ONE transaction with the job's completion (its
   checkpoint `course` names the course row and what was written); the reload self-check rolls
   everything back on a mismatch.

The lease is renewed (`ensure_running`, then progress) before each planner, writer and checker
call; results are written only after `ensure_running`. A fatal provider error, a fixture error,
a lost or reaped job, or any other error rolls back and fails the job only if it is still
`running` (CS15: nothing of the course is stored; the requests already sent stay recorded);
cancellation cancels it the same way. Transport failures and budget exhaustion give each call's
fallback.

A lesson's re-run key on this path also holds its draft's sha256 (and for a written lesson its
brief's), the planner's log entries for it, or `"unwritten": true` for an unwritten lesson, so
a stored lesson is reused only when this build would store exactly it.

# contract: a model-written lesson is reused across builds only when the writer returns the same
# draft (its sha256 is in the lesson's key) or through the course's re-run key (CS13): the writer
# is called again for every lesson without a file on every new build. A cache of written drafts
# keyed by the writer's inputs needs somewhere to keep the draft and is left to A8 (plan
# section 2).
# contract: `coverage.checker` names the checker's ledger identity only when at least one lesson
# of the course has `support_state` checked or partly_checked; a course whose every check fell
# back (the refusing stand-in) names no checker.

Layering: `app/pipeline/` is the only place that touches storage and `app.learn` together.
"""

from __future__ import annotations

import asyncio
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
from uuid import UUID

import numpy as np
import structlog
from pydantic import ValidationError
from sqlalchemy import select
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
    unwritten_lesson,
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
    ShownResearch,
)
from app.learn.checker import PURPOSE_CHECK, Checker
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
from app.learn.planner import (
    PURPOSE_PLAN,
    PURPOSE_PLAN_RETRY,
    LessonFileInfo,
    PlannedEntry,
    Planner,
    PlanOutcome,
    PlanSheet,
)
from app.learn.retrieve import (
    RETRIEVE_VERSION,
    Candidate,
    HybridRetrieval,
    PaperRanker,
    Retriever,
)
from app.learn.sentences import INDEX_VERSION, split_sentences
from app.learn.spans import SPAN_RULES_VERSION
from app.learn.verify import (
    COURSE_QUOTE_CAP,
    VERIFY_VERSION,
    PassageFacts,
    VerifiedLesson,
    VerifyScope,
    apply_checks,
    apply_course_cap,
    apply_lesson_cap,
    declared_short_names,
    library_cap_excess,
    verify_lesson,
)
from app.learn.writer import (
    PURPOSE_LESSON,
    PURPOSE_LESSON_REPAIR,
    LessonBrief,
    PacketItem,
    Prerequisite,
    Writer,
    render_brief,
)
from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy
from app.llm.pricing import worst_case_usd
from app.llm.prompts.registry import Prompt, check_prompt, lesson_prompt, plan_prompt
from app.llm.providers import Provider
from app.ml.embedder import Embedder, paper_text, text_hash
from app.pipeline.course_inputs import (
    AllowList,
    ReferenceListError,
    StoredPaper,
    load_allow_list,
    load_papers,
)
from app.pipeline.llm_ledger import DatabaseLedger
from app.storage.models import (
    COURSE_FORMAT_A4,
    ClaimLabel,
    Course,
    Job,
    JobStage,
    JobStatus,
    Landscape,
    LandscapeStatus,
    Lesson,
    LessonScope,
    LLMCall,
    ReviewVerdict,
    SupportMethod,
    SupportVerdict,
    Topic,
)
from app.storage.repositories import (
    JOB_KIND_COURSE,
    JOB_KIND_KEY,
    ClaimRecord,
    CourseRepository,
    JobRepository,
    LandscapeRepository,
    LessonRecord,
    LessonRepository,
    LLMCallRepository,
    SupportRecord,
    TopicFoundationRepository,
    TopicRepository,
)

log = structlog.get_logger(__name__)

COURSE_BUILD_VERSION = "course_build_v1"
OUT_SUFFIX = ".course2.json"
# Every request purpose the course stage sends and budgets (contract CC7).
COURSE_PURPOSES = frozenset(
    {PURPOSE_PLAN, PURPOSE_PLAN_RETRY, PURPOSE_LESSON, PURPOSE_LESSON_REPAIR, PURPOSE_CHECK}
)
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


class ReservedTopicSlug(CourseNotReady):
    """Contract section 15, C16: lesson keys are `library/<concept>` or `<topic slug>/<id>`, so
    a topic whose slug is `library` would make its lessons indistinguishable from library
    lessons. It is refused before anything is read."""

    message = "This topic name is reserved for the shared concept library."


class CourseBuildError(Exception):
    """The build failed after the not-ready checks; nothing was stored."""


class LessonDrift(CourseBuildError):
    """A stored lesson version has the inputs of this build but another document or log."""


class CourseReloadMismatch(CourseBuildError):
    """The stored rows do not reload to the course built (CC6); the build was rolled back."""


class LibraryQuoteCap(CourseBuildError):
    """Contract 17, C18: the course's library lessons (each within its own cap of 3) together
    quote one paper more than 12 times. No topic lesson can absorb the excess and a library
    lesson is never changed per course (CS17), so the course is refused: nothing is stored and
    no file is written (on the model path the job fails, the requests sent stay recorded). The
    detail names each such paper and the library lessons quoting it, in outline order."""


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
    # The model path (A4.5); defaults on the development-session path.
    job_id: UUID | None = None
    outline_source: str = "file"  # file | model | fallback
    written: list[str] = field(default_factory=list)  # lessons the writer wrote in this build
    unwritten: list[str] = field(default_factory=list)  # lessons left unwritten (CS18)
    events: list[str] = field(default_factory=list)  # each model fallback, as "<call>: <kind>"


# ---------------------------------------------------------------------------- the read step
@dataclass
class _Plan:
    topic: Topic
    slug: str
    landscape: Landscape
    graph_job_id: str | None
    library: Library
    outline_sha: str | None  # None when the outline is planned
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
    # The model path (A4.5).
    planned: bool = False  # no outline file: the planner decides the outline
    entries: dict[str, PlannedEntry] = field(default_factory=dict)  # lessons to write
    themes: list[str] = field(default_factory=list)
    foundation_titles: list[str] = field(default_factory=list)

    @property
    def keys(self) -> list[str]:
        return self.outline.keys()

    @property
    def missing(self) -> list[str]:
        """Outline lessons with no file: written by the writer (outline order)."""
        return [k for k in self.keys if k not in self.drafts]


def _is_library(key: str) -> bool:
    return key.startswith(LIBRARY_PREFIX)


def _lesson_path(settings: Settings, slug: str, library: Library, key: str) -> Path:
    if _is_library(key):
        concept = key.removeprefix(LIBRARY_PREFIX)
        if not SLUG.match(concept):  # the key's shape (C10, C17 (c)): the outline is invalid
            raise InvalidOutline(
                f"lesson key {key!r}: expected 'library/<concept slug>' (lowercase letters, "
                "digits and '-')"
            )
        if concept not in library.slugs():  # well formed, but no such library concept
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


def _load(path: Path, key: str) -> tuple[DraftLesson, str]:
    try:
        loaded = load_lesson(path, expected_key=key)
    except LessonFileError as exc:
        raise InvalidLessonFile(str(exc)) from exc
    return loaded.lesson, loaded.sha256


def _all_lesson_files(
    settings: Settings, slug: str, library: Library
) -> tuple[dict[str, DraftLesson], dict[str, str]]:
    """Every lesson file present, by key (the model path with no outline file)."""
    drafts: dict[str, DraftLesson] = {}
    shas: dict[str, str] = {}
    folder = settings.data_dir / "curriculum" / "lessons"
    for path in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        if path.stem not in library.slugs():
            raise InvalidLessonFile(f"{path.name}: no library concept {path.stem!r}")
        key = LIBRARY_PREFIX + path.stem
        drafts[key], shas[key] = _load(path, key)
    folder = settings.data_dir / "courses" / slug / "lessons"
    for path in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        if not _LESSON_ID.match(path.stem):
            raise InvalidLessonFile(f"{path.name}: not a lesson id")
        key = f"{slug}/{path.stem}"
        drafts[key], shas[key] = _load(path, key)
    return drafts, shas


def _default_entry(key: str, library: Library) -> PlannedEntry:
    """The outline entry of a lesson to write when no planner gave one (module docstring)."""
    if _is_library(key):
        concept = library.by_slug()[key.removeprefix(LIBRARY_PREFIX)]
        return PlannedEntry(key, concept.label, (concept.slug,), concept.prerequisites, "")
    return PlannedEntry(key, key.partition("/")[2], (), (), "")


def _read(
    topic_text: str, session: Session, settings: Settings, *, with_client: bool = False
) -> _Plan:
    """Steps 1 to 3 of the module docstring: reads only, raises `CourseNotReady`."""
    slug = expand_topic(topic_text).slug
    if slug == LIBRARY_PREFIX.rstrip("/"):
        raise ReservedTopicSlug(f"topic slug {slug!r} is reserved")
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise NoLandscape(f"topic {slug!r} is not stored")
    landscapes = LandscapeRepository(session)
    landscape = landscapes.current_for_topic(topic.id)
    if landscape is None or landscape.status is not LandscapeStatus.COMPLETE:
        raise NoLandscape(f"topic {slug!r} has no current complete landscape")
    outline_path = outline_file(settings, slug)
    planned = not outline_path.is_file()
    if planned and not with_client:
        raise NoOutline(f"no {outline_path}")
    try:
        library = load_library(library_file(settings))
    except LibraryError as exc:
        raise InvalidLibrary(str(exc)) from exc
    outline_sha: str | None = None
    if planned:
        outline = Outline(topic=slug, parts={})
    else:
        try:
            outline, outline_sha = load_outline(outline_path, topic=slug)
        except OutlineError as exc:
            raise InvalidOutline(str(exc)) from exc

    keys = outline.keys()
    drafts: dict[str, DraftLesson] = {}
    shas: dict[str, str] = {}
    entries: dict[str, PlannedEntry] = {}
    if planned:
        drafts, shas = _all_lesson_files(settings, slug, library)
    for key in keys:
        path = _lesson_path(settings, slug, library, key)
        if with_client and not path.is_file():
            entries[key] = _default_entry(key, library)
            continue
        drafts[key], shas[key] = _load(path, key)
    library_keys = {LIBRARY_PREFIX + s for s in library.slugs()}
    for key, draft in drafts.items():
        try:
            if _is_library(key):  # C12: library concepts only, on both paths
                check_prerequisites(draft, lesson_keys=library_keys, library_slugs=library.slugs())
            elif not planned:  # the outline is known: CP18 for written files, at load
                check_prerequisites(draft, lesson_keys=keys, library_slugs=library.slugs())
            # Planned: a topic file's prerequisites are checked against the planned outline
            # right after planning (C15, `_apply_plan`), never against the files present.
        except LessonFileError as exc:
            raise InvalidLessonFile(str(exc)) from exc
    prerequisites = {k: list(d.prerequisites) for k, d in drafts.items()}
    prerequisites.update({k: list(e.prerequisites) for k, e in entries.items()})
    files_outline = Outline(topic=slug, parts={"p01": sorted(drafts)}) if planned else outline
    cycle = lesson_cycle(files_outline, prerequisites)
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

    outline, reordered, remaining = _order(settings, library, outline, drafts, prerequisites)
    if reordered:
        log.info("course_outline_reordered", topic=slug)
    aliases_sha = hashlib.sha256(DEFAULT_ALIASES_PATH.read_bytes()).hexdigest()
    themes: list[str] = []
    foundation_titles: list[str] = []
    if planned:  # the planner's sheet
        themes = [t.title for t in landscapes.themes(landscape.id)]
        foundation_titles = [
            papers[pid].facts.title for pid in sorted(foundation_ids) if pid in papers
        ]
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
        planned=planned,
        entries=entries,
        themes=themes,
        foundation_titles=foundation_titles,
    )


def _order(
    settings: Settings,
    library: Library,
    outline: Outline,
    drafts: Mapping[str, DraftLesson],
    prerequisites: Mapping[str, Sequence[str]],
) -> tuple[Outline, bool, list[str]]:
    """Step 3: the order problems, the deterministic reorder when a prerequisite comes later,
    and the remaining problems as text."""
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
    remaining = [
        f"{p.lesson} needs {p.prerequisite} ({p.kind})" for p in problems if p.kind != "later"
    ]
    return outline, reordered, remaining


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
        "spans": SPAN_RULES_VERSION,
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


def course_inputs(
    plan: _Plan, embedding_model: str, *, ids: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The course's re-run key (module docstring). `ids` are the model path's identities."""
    cited = {p for d in plan.drafts.values() for p in _cited(d)}
    planned = {"outline": "planned"} if plan.planned else {}
    return {
        "versions": _versions(),
        **(dict(ids) if ids is not None else _identities(embedding_model)),
        **planned,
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
    ids: Mapping[str, Any] | None = None,
    draft: DraftLesson | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """A lesson's re-run key (module docstring). The model path passes its identities, the
    lesson's draft (written, or None when unwritten) and its own `extra` entries."""
    if draft is None and key in plan.drafts:
        draft = plan.drafts[key]
    cited = _cited(draft) if draft is not None else set()
    common: dict[str, Any] = {
        "versions": _versions(),
        **(dict(ids) if ids is not None else _identities(embedding_model)),
        "key": key,
        "file_sha256": plan.file_shas.get(key),
        "library_sha256": plan.library.sha256,
        "references": _references(plan),
        **(dict(extra) if extra is not None else {}),
    }
    if _is_library(key):
        return {**common, "scope": "library", "papers": _prints(plan, cited)}
    return {
        **common,
        "scope": "topic",
        "topic": plan.slug,
        "papers": _prints(plan, set(plan.course_paper_ids) | cited),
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
    library_keys = [k for k in plan.keys if _is_library(k)]
    library_counts = {k: verified[k].quote_counts() for k in library_keys}
    _check_library_cap(library_keys, library_counts)  # C18, before anything is stored
    counts: Counter[str] = Counter()
    for key in library_keys:
        counts.update(library_counts[key])
    topic_keys = [k for k in plan.keys if not _is_library(k)]
    apply_course_cap([verified[k] for k in topic_keys], dict(counts))
    before: dict[str, dict[str, int]] = {}
    for key in topic_keys:  # the counts each lesson's cap started from, after the caps
        before[key] = {p: n for p, n in counts.items() if n}
        counts.update(verified[key].quote_counts())
    return verified, before, short


def _check_library_cap(keys: Sequence[str], per_lesson: Mapping[str, Mapping[str, int]]) -> None:
    """C18: raise `LibraryQuoteCap` when the library lessons' full-text quotes of one paper
    together exceed the course cap. `keys` are the course's library lessons in outline order,
    `per_lesson` their quote counts (after each lesson's own cap). Changes nothing."""
    totals: Counter[str] = Counter()
    for key in keys:
        totals.update(per_lesson.get(key, {}))
    excess = library_cap_excess(totals)
    if excess:
        raise LibraryQuoteCap(
            "; ".join(
                f"paper {pid}: {totals[pid]} full-text quotes (at most {COURSE_QUOTE_CAP}) in "
                + ", ".join(k for k in keys if per_lesson.get(k, {}).get(pid))
                for pid in excess
            )
        )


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
def _reused_report(
    settings: Settings, session: Session, plan: _Plan, current: Course, started: float
) -> CourseBuildReport:
    """CS13: the current course has the inputs computed now; reload it, write its file."""
    loaded = load_course_rows(session, current)
    session.rollback()  # nothing was written; end the read transaction
    out = _write_file(settings, plan.slug, loaded)
    log.info("course2_reused", topic=plan.slug, version=loaded.version)
    keys = [k for part in loaded.document.outline for k in part.lessons]
    return CourseBuildReport(
        slug=plan.slug,
        course_id=loaded.course_id,
        version=loaded.version,
        reused=True,
        document=loaded.document,
        lessons=loaded.lessons,
        verification_log=[e for k in keys for e in loaded.logs.get(k, [])],
        requests={},
        lessons_reused=list(loaded.lessons),
        reordered=plan.reordered,
        plan_problems=plan.problems,
        reference_papers=plan.reference_ids,
        reference_missing=sorted(set(plan.allow.reviewed) - set(plan.reference_ids)),
        out_path=out,
        seconds=time.monotonic() - started,
    )


def _persist(
    session: Session,
    plan: _Plan,
    *,
    docs: Mapping[str, LessonDocument],
    logs: Mapping[str, Sequence[LogEntry]],
    lesson_inputs: Mapping[str, Mapping[str, Any]],
    reuse: Mapping[str, int],
    drift_check: bool,
    course: CourseDocument,
    inputs: Mapping[str, Any],
    now: datetime,
) -> tuple[LoadedCourse, list[str]]:
    """Step 8 (module docstring) up to, not including, the commit: the new lesson versions with
    their claim and support rows (`_check_support_rows` on every one), the course row, then the
    reload self-check. A reused lesson is drift-checked when `drift_check` (the development
    path). Returns the reload and the keys stored now; raises on any mismatch."""
    lessons_repo = LessonRepository(session)
    courses = CourseRepository(session)
    passages = _all_passages(plan)
    stored: list[str] = []
    for key in plan.keys:
        doc = docs[key]
        log_dump = [e.model_dump(mode="json") for e in logs[key]]
        if key in reuse:
            if not drift_check:
                continue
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
                inputs=dict(lesson_inputs[key]),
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
        inputs=dict(inputs),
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
    return loaded, stored


def build_course(
    topic: str,
    session: Session,
    *,
    settings: Settings,
    client_factory: Callable[[Settings], Provider] | None,
    embedder: Embedder,
    now: datetime,
) -> CourseBuildReport:
    """Contract CC1 (module docstring). Raises a `CourseNotReady` subclass before any job,
    request, row or file; any later failure rolls the whole build back and stores nothing.
    With a client this runs `build_course_async` in a new event loop (call that one from a
    running loop)."""
    if client_factory is None:
        return _build_development(topic, session, settings=settings, embedder=embedder, now=now)
    return asyncio.run(
        build_course_async(
            topic,
            session,
            settings=settings,
            client_factory=client_factory,
            embedder=embedder,
            now=now,
        )
    )


def _build_development(
    topic: str, session: Session, *, settings: Settings, embedder: Embedder, now: datetime
) -> CourseBuildReport:
    """The development-session path (A4.4): no job, no request."""
    started = time.monotonic()
    try:
        plan = _read(topic, session, settings)
        inputs = course_inputs(plan, embedder.model_name)
        courses = CourseRepository(session)
        current = courses.current_for_topic(plan.topic.id, format=COURSE_FORMAT_A4)
        if current is not None and current.inputs == inputs:
            return _reused_report(settings, session, plan, current, started)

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
        loaded, stored = _persist(
            session,
            plan,
            docs=docs,
            logs={k: verified[k].log for k in plan.keys},
            lesson_inputs=lesson_inputs,
            reuse=reuse,
            drift_check=True,
            course=course,
            inputs=inputs,
            now=now,
        )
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


# ------------------------------------------------------------------------ the model path
@dataclass(frozen=True)
class _Models:
    provider: Provider
    prompts: tuple[Prompt, Prompt, Prompt]  # plan, lesson, check
    planner: str  # ledger identities
    writer: str
    checker: str


def _models(provider: Provider, settings: Settings) -> _Models:
    return _Models(
        provider=provider,
        prompts=(plan_prompt(), lesson_prompt(), check_prompt()),
        planner=provider.ledger_model(settings.course_planner_model),
        writer=provider.ledger_model(settings.course_writer_model),
        checker=provider.ledger_model(settings.course_checker_model),
    )


def _identities_in_use(plan: _Plan, models: _Models) -> list[str]:
    """The ledger identities this build can send requests under: the planner only without an
    outline file, the writer only when a lesson may need writing, the checker always."""
    used = [models.checker]
    if plan.planned or plan.missing:
        used.append(models.writer)
    if plan.planned:
        used.append(models.planner)
    return used


def _model_identities(models: _Models, settings: Settings, embedding_model: str) -> dict[str, Any]:
    """The identities part of every re-run key on the model path (module docstring)."""
    return {
        "prompts": {p.version: p.sha256 for p in models.prompts},
        "writer": models.writer,
        "checker": models.checker,
        "planner": models.planner,
        "provider": models.provider.name,
        "effort": settings.course_effort,
        "max_tokens": settings.course_max_tokens,
        "embedding_model": embedding_model,
    }


def _digest(obj: Any) -> str:
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _doc_quote_counts(doc: LessonDocument, passages: Mapping[int, Any]) -> Counter[str]:
    """Full-text quotes per paper of a stored lesson document: the same count as
    `VerifiedLesson.quote_counts` gives for the lesson it was assembled from."""
    counts: Counter[str] = Counter()
    for block in doc.blocks:
        if isinstance(block, ShownResearch):
            if not block.abstract:
                counts[block.paper_id] += 1
            continue
        for support in getattr(block, "sentence_support", []):
            for rec in support.support_records:
                if rec.reference_quote is not None and rec.passage_id in passages:
                    counts[passages[rec.passage_id].paper_id] += 1
    return counts


def _plan_sheet(plan: _Plan) -> PlanSheet:
    names: list[str] = []
    for pid in sorted(plan.course_paper_ids):
        facts = plan.papers[pid].facts
        names.extend([*facts.methods, *facts.datasets])
    return PlanSheet(
        topic=plan.slug,
        topic_name=plan.topic.raw_query,
        library=plan.library,
        existing={k: list(d.prerequisites) for k, d in sorted(plan.drafts.items())},
        files={
            k: LessonFileInfo(title=d.title, concept_ids=tuple(d.concept_ids))
            for k, d in sorted(plan.drafts.items())
            if not _is_library(k)
        },
        themes=plan.themes,
        foundations=plan.foundation_titles,
        names=sorted(set(names), key=str.casefold),
    )


def _apply_plan(plan: _Plan, settings: Settings, outcome: PlanOutcome) -> None:
    """The planned outline replaces the empty one: planned lessons with a file use it exactly as
    written (C11, C12, D-3; a change by the plan raises `CourseBuildError`), the others are
    to be written; then step 3's order check, whose `unavailable` problems include a library
    file's prerequisite the plan left out with no lesson file.
    First, a topic lesson file in the outline whose prerequisite is neither a key of the planned
    outline nor a library slug raises `InvalidLessonFile` (before any lesson is written).
    A topic lesson file the planned outline leaves out is listed in `plan_problems` (as an
    unavailable prerequisite is in A4.4); a library file left out is not, the library is shared."""
    keys = outcome.outline.keys()
    slugs = plan.library.slugs()
    for key in keys:  # a topic lesson file's prerequisites must name the planned outline
        draft = plan.drafts.get(key)
        if draft is None or _is_library(key):
            continue
        unknown = [p for p in draft.prerequisites if p not in keys and p not in slugs]
        if unknown:
            raise InvalidLessonFile(
                f"{key}: prerequisite(s) {', '.join(unknown)} name neither a lesson of the "
                "planned outline nor a library concept slug"
            )
    plan_drafts_before = list(plan.drafts)
    drafts: dict[str, DraftLesson] = {}
    for key in keys:
        draft = plan.drafts.get(key)
        if draft is None:
            continue
        # A lesson file is used as written, whatever the plan (C11, C12, D-3).
        if list(outcome.entries[key].prerequisites) != list(dict.fromkeys(draft.prerequisites)):
            raise CourseBuildError(f"{key}: the plan changed a lesson file's prerequisites")
        drafts[key] = draft
    plan.drafts = drafts
    plan.entries = {k: outcome.entries[k] for k in keys if k not in drafts}
    prerequisites = {k: list(outcome.entries[k].prerequisites) for k in keys}
    plan.outline, reordered, plan.problems = _order(
        settings, plan.library, outcome.outline, drafts, prerequisites
    )
    omitted = sorted(k for k in plan_drafts_before if not _is_library(k) and k not in keys)
    plan.problems = plan.problems + [
        f"{k}: lesson file left out of the planned outline (omitted)" for k in omitted
    ]
    plan.reordered = outcome.reordered or reordered
    plan.spine = cover_spine(plan.outline)


def _ref(c: Candidate) -> str:
    if c.passage_id is not None:
        return f"p{c.passage_id}"
    return f"a:{c.paper_id}:{c.start}"


def _brief(plan: _Plan, world: _Retrieval, key: str) -> LessonBrief:
    """What the writer sees for one lesson (`app.learn.writer` module docstring)."""
    entry = plan.entries[key]
    concepts = plan.library.by_slug()
    labels = tuple(concepts[c].label for c in entry.concept_ids if c in concepts)
    query = " ".join(part for part in (entry.title, entry.aim, *labels) if part).strip() or key
    research = world.hybrid.course(query, plan.course_paper_ids)
    reference = world.hybrid.reference(query)

    def describe(prereq: str) -> Prerequisite:
        node = prereq if "/" in prereq else LIBRARY_PREFIX + prereq
        if node in plan.entries:
            return Prerequisite(prereq, plan.entries[node].title, plan.entries[node].aim)
        if node in plan.drafts:
            return Prerequisite(prereq, plan.drafts[node].title, "")
        concept = concepts.get(node.removeprefix(LIBRARY_PREFIX))
        return Prerequisite(prereq, concept.label if concept else prereq, "")

    return LessonBrief(
        key=key,
        title=entry.title,
        aim=entry.aim,
        concept_ids=entry.concept_ids,
        concept_labels=labels,
        prerequisites=tuple(describe(p) for p in entry.prerequisites),
        research=tuple(
            PacketItem(_ref(c), c.paper_id or "", c.passage_id, c.text, c.start, c.end)
            for c in research
            if c.paper_id is not None
        ),
        reference=tuple(
            PacketItem(f"r{c.passage_id}", c.paper_id or "", c.passage_id, c.text)
            for c in reference
            if c.passage_id is not None
        ),
    )


def _renew(session: Session, jobs: JobRepository, job_id: UUID, progress: float) -> None:
    """Reload the job (`JobAbandoned` / `LeaseLost` if it is not ours to run any more) and
    renew its lease with its progress, before a request."""
    job = jobs.ensure_running(job_id)
    jobs.update_progress(job, max(min(progress, 1.0), job.progress))
    session.commit()


def _requests_by_purpose(session: Session, job_id: UUID) -> dict[str, int]:
    out: Counter[str] = Counter(
        session.scalars(select(LLMCall.purpose).where(LLMCall.job_id == job_id)).all()
    )
    return dict(sorted(out.items()))


def _still_running(jobs: JobRepository, job_id: UUID) -> bool:
    job = jobs.get(job_id)
    return job is not None and job.status is JobStatus.RUNNING


@dataclass(frozen=True)
class _Built:
    loaded: LoadedCourse
    stored: list[str]
    reused: list[str]
    logs: dict[str, list[LogEntry]]
    written: list[str]
    unwritten: list[str]
    events: list[str]
    outline_source: str
    long_passages: int


async def build_course_async(
    topic: str,
    session: Session,
    *,
    settings: Settings,
    client_factory: Callable[[Settings], Provider] | None,
    embedder: Embedder,
    now: datetime,
) -> CourseBuildReport:
    """`build_course` for a running event loop (module docstring, "The model path")."""
    if client_factory is None:
        return _build_development(topic, session, settings=settings, embedder=embedder, now=now)
    started = time.monotonic()
    try:
        plan = _read(topic, session, settings, with_client=True)
        models = _models(client_factory(settings), settings)
        ids = _model_identities(models, settings, embedder.model_name)
        inputs = course_inputs(plan, embedder.model_name, ids=ids)
        current = CourseRepository(session).current_for_topic(
            plan.topic.id, format=COURSE_FORMAT_A4
        )
        if current is not None and current.inputs == inputs:
            return _reused_report(settings, session, plan, current, started)
        policy = BudgetPolicy.from_settings(settings)  # no USD_TO_INR: fails before a job
        for identity in _identities_in_use(plan, models):
            worst_case_usd(identity, 1, 1)  # UnknownModelPrice before any job (as stages.py)
        world = _build_retrieval(plan, embedder)  # every document vector, before any write
        topic_id = plan.topic.id
        session.rollback()  # end the read transaction
    except BaseException:
        session.rollback()
        raise

    jobs = JobRepository(session)
    if abandoned := jobs.fail_stale(topic_id=topic_id):
        session.commit()
        log.warning("stale_jobs_reaped", topic=plan.slug, job_ids=[str(j.id) for j in abandoned])
    # The kind marker is in the job's first commit, so the API never takes it for a landscape
    # job (`app.api.job_kinds`), even before it enters stage `course`.
    job = jobs.create(topic_id, checkpoint={JOB_KIND_KEY: JOB_KIND_COURSE})
    jobs.start(job)
    session.commit()
    job_id = job.id
    try:
        built = await _run_with_client(
            session, job_id, plan, world, models, ids, policy, settings, embedder, inputs, now
        )
    except asyncio.CancelledError:
        session.rollback()
        if _still_running(jobs, job_id):
            jobs.cancel(jobs.ensure_running(job_id))
            session.commit()
        raise
    except Exception as exc:
        session.rollback()
        # A reaped job is already `failed`; recording another failure would hide `exc`.
        if _still_running(jobs, job_id):
            jobs.fail(jobs.ensure_running(job_id), type(exc).__name__, str(exc))
            session.commit()
        log.warning("course2_failed", topic=plan.slug, job_id=str(job_id), error=str(exc))
        raise

    out = _write_file(settings, plan.slug, built.loaded)
    log.info(
        "course2_built",
        topic=plan.slug,
        version=built.loaded.version,
        job_id=str(job_id),
        lessons_stored=len(built.stored),
        lessons_reused=len(built.reused),
        written=len(built.written),
        unwritten=len(built.unwritten),
    )
    return CourseBuildReport(
        slug=plan.slug,
        course_id=built.loaded.course_id,
        version=built.loaded.version,
        reused=False,
        document=built.loaded.document,
        lessons=built.loaded.lessons,
        verification_log=[e for k in plan.keys for e in built.logs[k]],
        requests=_requests_by_purpose(session, job_id),
        lessons_stored=built.stored,
        lessons_reused=built.reused,
        reordered=plan.reordered,
        plan_problems=plan.problems,
        reference_papers=plan.reference_ids,
        reference_missing=sorted(set(plan.allow.reviewed) - set(plan.reference_ids)),
        long_passages=built.long_passages,
        out_path=out,
        seconds=time.monotonic() - started,
        job_id=job_id,
        outline_source=built.outline_source,
        written=built.written,
        unwritten=built.unwritten,
        events=built.events,
    )


async def _run_with_client(
    session: Session,
    job_id: UUID,
    plan: _Plan,
    world: _Retrieval,
    models: _Models,
    ids: Mapping[str, Any],
    policy: BudgetPolicy,
    settings: Settings,
    embedder: Embedder,
    inputs: Mapping[str, Any],
    now: datetime,
) -> _Built:
    """Steps 1 to 4 of "The model path"; commits only the job's progress until the one
    transaction that stores the course and completes the job."""
    jobs = JobRepository(session)
    job = jobs.ensure_running(job_id)
    jobs.enter_stage(job, JobStage.COURSE, progress=0.0)
    session.commit()
    ledger = DatabaseLedger(session, job, policy, purposes=COURSE_PURPOSES)
    client = LLMClient(models.provider, ledger, concurrency=settings.llm_concurrency)
    plan_p, lesson_p, check_p = models.prompts
    effort, max_tokens = settings.course_effort, settings.course_max_tokens
    events: list[str] = []
    planner_log: dict[str, list[LogEntry]] = {}
    outline_source = "file"

    # 1. Plan.
    if plan.planned:
        _renew(session, jobs, job_id, 0.0)
        planner = Planner(
            client,
            plan_p,
            model=settings.course_planner_model,
            effort=effort,
            max_tokens=max_tokens,
        )
        outcome = await planner.plan(_plan_sheet(plan))
        events.extend(f"{e.call}: {e.kind}" for e in outcome.events)
        _apply_plan(plan, settings, outcome)
        for removed in outcome.log:
            planner_log.setdefault(removed.lesson_key, []).append(removed)
        outline_source = outcome.source

    # 2. Write every lesson without a file.
    writer = Writer(
        client, lesson_p, model=settings.course_writer_model, effort=effort, max_tokens=max_tokens
    )
    steps = max(1, len(plan.missing) + len(plan.keys))
    written: dict[str, DraftLesson | None] = {}
    briefs: dict[str, str] = {}
    for n, key in enumerate(plan.missing):
        brief = _brief(plan, world, key)
        briefs[key] = hashlib.sha256(render_brief(brief).encode("utf-8")).hexdigest()
        _renew(session, jobs, job_id, 0.1 + 0.8 * n / steps)
        result = await writer.write(brief, prerequisites=plan.entries[key].prerequisites)
        events.extend(f"{e.call} {key}: {e.kind}" for e in result.events)
        written[key] = result.draft

    # 3. Verify, check and cap, library lessons first, then topic lessons.
    checker = Checker(
        client, check_p, model=settings.course_checker_model, effort=effort, max_tokens=max_tokens
    )
    drafts: dict[str, DraftLesson] = dict(plan.drafts)
    drafts.update({k: d for k, d in written.items() if d is not None})
    short = declared_short_names(drafts.values())
    passages = _all_passages(plan)
    lessons_repo = LessonRepository(session)
    counts: Counter[str] = Counter()
    docs: dict[str, LessonDocument] = {}
    logs: dict[str, list[LogEntry]] = {}
    lesson_inputs: dict[str, dict[str, Any]] = {}
    reuse: dict[str, int] = {}
    library_order = [k for k in plan.keys if _is_library(k)]
    order = library_order + [k for k in plan.keys if not _is_library(k)]
    library_quotes: dict[str, Counter[str]] = {}
    for n, key in enumerate(order):
        if n == len(library_order):  # every library lesson done, no topic lesson verified yet
            _check_library_cap(library_order, library_quotes)  # C18: fails the job
        library = _is_library(key)
        draft = drafts.get(key)
        own_log = planner_log.get(key, [])
        extra: dict[str, Any] = {
            "plan_log": [e.model_dump(mode="json") for e in own_log],
            "draft_sha256": None if draft is None else _digest(draft.model_dump(mode="json")),
        }
        if key in briefs:
            extra["brief_sha256"] = briefs[key]
        if draft is None:
            extra["unwritten"] = True
        lesson_inputs[key] = _lesson_inputs(
            plan,
            key,
            embedder.model_name,
            short_names=sorted(short),
            quotes_before=None if library else {p: c for p, c in counts.items() if c},
            ids=ids,
            draft=draft,
            extra=extra,
        )
        existing = lessons_repo.find_by_inputs(key, lesson_inputs[key])
        if existing is not None:
            docs[key] = LessonDocument.model_validate(existing.document)
            logs[key] = [LogEntry.model_validate(e) for e in existing.verification_log]
            reuse[key] = existing.id
            quoted = _doc_quote_counts(docs[key], passages)
            if library:
                library_quotes[key] = quoted
            counts.update(quoted)
            continue
        latest = lessons_repo.latest(key)
        version = 1 if latest is None else latest.version + 1
        if draft is None:
            entry = plan.entries[key]
            docs[key] = unwritten_lesson(
                key=key,
                title=entry.title,
                version=version,
                writer=models.writer,
                shared=library,
                concept_ids=entry.concept_ids,
                prerequisites=entry.prerequisites,
            )
            logs[key] = list(own_log)
            continue
        scope = _library_scope(plan, draft) if library else _topic_scope(plan, draft, short)
        lesson = verify_lesson(draft, scope, world.hybrid, ranker=world.ranker)
        lesson.log[:0] = own_log
        _renew(session, jobs, job_id, 0.1 + 0.8 * (len(plan.missing) + n) / steps)
        checked = await checker.check(lesson)
        events.extend(f"check {key}: {e.kind}" for e in checked.events)
        # Exactly once per lesson: the checker's outcome, or None after a fallback (C2).
        apply_checks(
            lesson,
            checked.outcome,
            allow_listed_sources=plan.allowed_sources,
            passages=scope.passages,
        )
        apply_lesson_cap(lesson)
        if library:
            library_quotes[key] = lesson.quote_counts()
        else:
            apply_course_cap([lesson], dict(counts))
        counts.update(lesson.quote_counts())
        docs[key] = assemble_lesson(lesson, version=version, shared=library)
        logs[key] = lesson.log
    if len(order) == len(library_order):  # a course of library lessons only
        _check_library_cap(library_order, library_quotes)

    # 4. Assemble, persist and complete the job in one transaction.
    checked_any = any(d.support_state in ("checked", "partly_checked") for d in docs.values())
    course = assemble_course(
        plan.slug, plan.spine, docs, checker=models.checker if checked_any else None
    )
    job = jobs.ensure_running(job_id)
    loaded, stored = _persist(
        session,
        plan,
        docs=docs,
        logs=logs,
        lesson_inputs=lesson_inputs,
        reuse=reuse,
        drift_check=False,
        course=course,
        inputs=inputs,
        now=now,
    )
    job = jobs.ensure_running(job_id)
    usage = LLMCallRepository(session).usage_for_job(job_id)
    unwritten = [k for k in plan.keys if not docs[k].written]
    jobs.update_progress(
        job,
        checkpoint={
            "course": {
                "course_id": loaded.course_id,
                "version": loaded.version,
                "outline": outline_source,
                "stored": stored,
                "written": [k for k in plan.missing if written.get(k) is not None],
                "unwritten": unwritten,
                "events": events,
            }
        },
    )
    jobs.complete(job, cost_inr=usage.cost_inr)
    session.commit()
    return _Built(
        loaded=loaded,
        stored=stored,
        reused=[k for k in plan.keys if k in reuse],
        logs=logs,
        written=[k for k in plan.missing if written.get(k) is not None],
        unwritten=unwritten,
        events=events,
        outline_source=outline_source,
        long_passages=world.long_passages,
    )
