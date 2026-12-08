"""Snapshots and the stored facts the course checks read (protocol sections 2.1, 5.1, 6.1).

- **Snapshots** are made by the main session under `data/eval/courses/snapshots/` (CD13: the
  evaluator never opens `data/app.db`). `register_snapshot` records a snapshot's sha256 in a
  manifest beside it; `working_copy` makes a byte copy for one build (never overwriting, always
  under the evaluation root), so every build of a check starts from the same bytes.
- **Facts** (`load_facts`) are what the evaluator reads from a database after a build: papers,
  abstracts, authors, insights, deep insights, sources, passages, external records, the map and
  foundation papers, the allow-list, the stored course, lesson, claim, support and review rows,
  the ledger and jobs. Read through the storage models only (allowed by protocol 6.1).
- **State** (`db_state`, `tree_state`) is the before/after picture CS13, CS15 and CS16 compare.

Nothing here imports `app.learn` or a course stage.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.storage.models import (
    COURSE_FORMAT_A4,
    Author,
    ClaimSupport,
    ConceptPrerequisite,
    Course,
    CurriculumConcept,
    DeepInsight,
    Insight,
    InsightStatus,
    Job,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    Lesson,
    LessonClaim,
    LessonReview,
    LLMCall,
    Paper,
    PaperAuthor,
    PaperExternal,
    Passage,
    Source,
    SourceKind,
    Topic,
    TopicFoundation,
)
from eval.topic_runner import EVAL_ROOT, LIVE_DATABASE, EvalSafetyError

COURSES_ROOT = EVAL_ROOT / "courses"
SNAPSHOTS = COURSES_ROOT / "snapshots"
MANIFEST = "manifest.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _inside(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def refuse_live(path: Path) -> None:
    if path.resolve() == LIVE_DATABASE.resolve():
        raise EvalSafetyError("refusing data/app.db: the main session supplies a snapshot (CD13)")


def register_snapshot(database: Path, *, root: Path = COURSES_ROOT) -> dict[str, Any]:
    """Record a snapshot's sha256 (protocol 2.1) in `<dir>/manifest.json`. The snapshot must be
    under the courses root; an existing manifest with another digest is a refusal (a snapshot
    is never replaced)."""
    refuse_live(database)
    if not _inside(database, root):
        raise EvalSafetyError(f"{database} is outside {root}")
    if not database.is_file():
        raise EvalSafetyError(f"{database} does not exist")
    digest = sha256_file(database)
    manifest_path = database.parent / MANIFEST
    entries: dict[str, Any] = {}
    if manifest_path.exists():
        entries = json.loads(manifest_path.read_text(encoding="utf-8"))
        known = entries.get(database.name)
        if known is not None and known["sha256"] != digest:
            raise EvalSafetyError(
                f"{database.name} changed since it was registered ({known['sha256'][:12]}…)"
            )
        if known is not None:
            return dict(known)
    record = {
        "file": database.name,
        "sha256": digest,
        "registered_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    entries[database.name] = record
    manifest_path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    return record


def working_copy(snapshot: Path, target: Path, *, root: Path = COURSES_ROOT) -> str:
    """A byte copy of `snapshot` at `target` (which must not exist), both under `root`;
    returns the copy's sha256, which must equal the snapshot's."""
    refuse_live(snapshot)
    refuse_live(target)
    for path in (snapshot, target):
        if not _inside(path, root):
            raise EvalSafetyError(f"{path} is outside {root}")
    if target.exists():
        raise EvalSafetyError(f"{target} exists: a working copy is never overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(snapshot, target)
    digest = sha256_file(target)
    if digest != sha256_file(snapshot):
        raise EvalSafetyError("copy differs from the snapshot")
    return digest


# ------------------------------------------------------------------------ facts


@dataclass(frozen=True)
class PaperFact:
    id: str
    title: str
    abstract: str
    published_year: int | None
    updated_on: str | None  # UTC date of papers.updated_at (C13)


@dataclass(frozen=True)
class SourceFact:
    id: int
    paper_id: str | None
    kind: str
    sha256: str
    licence: str
    version_label: str


@dataclass(frozen=True)
class PassageFact:
    id: int
    source_id: int
    idx: int
    text: str


@dataclass(frozen=True)
class ExternalFact:
    cited_by_count: int | None
    openalex_on: str | None
    arxiv_licence: str | None
    licence_on: str | None


@dataclass(frozen=True)
class LessonRow:
    id: int
    key: str
    version: int
    scope: str
    writer: str
    document: dict[str, Any]
    sha256: str
    verification_log: list[dict[str, Any]]
    claims: list[tuple[str, int, str, str]]  # (block_id, idx, label, text) in id order
    supports: list[tuple[str, int, int | None, str, str | None]]  # block, idx, passage, method, v


@dataclass
class Facts:
    topic_slug: str
    topic_id: int | None
    topic_text: str | None
    map_paper_ids: list[str] = field(default_factory=list)
    foundation_paper_ids: list[str] = field(default_factory=list)
    papers: dict[str, PaperFact] = field(default_factory=dict)
    authors: dict[str, list[str]] = field(default_factory=dict)
    methods: dict[str, set[str]] = field(default_factory=dict)  # insight + deep method names
    datasets: dict[str, set[str]] = field(default_factory=dict)
    sources: dict[int, SourceFact] = field(default_factory=dict)
    passages: dict[int, PassageFact] = field(default_factory=dict)
    external: dict[str, ExternalFact] = field(default_factory=dict)
    allow_listed_papers: set[str] = field(default_factory=set)
    allow_list_problems: list[str] = field(default_factory=list)
    exempt_names: set[str] = field(default_factory=set)
    library_requires: dict[str, set[str]] = field(default_factory=dict)  # slug -> slugs
    courses: list[dict[str, Any]] = field(default_factory=list)  # format 2 rows, by version
    lessons: dict[tuple[str, int], LessonRow] = field(default_factory=dict)
    reviews: dict[int, list[int]] = field(default_factory=dict)  # lesson row id -> versions
    review_ids: dict[int, list[int]] = field(default_factory=dict)  # lesson row id -> review ids
    llm_calls: list[dict[str, Any]] = field(default_factory=list)

    def current_course(self) -> dict[str, Any] | None:
        current = [c for c in self.courses if c["is_current"]]
        return current[-1] if current else None

    def passage_text_source(self, passage_id: int) -> tuple[PassageFact, SourceFact] | None:
        passage = self.passages.get(passage_id)
        if passage is None:
            return None
        source = self.sources.get(passage.source_id)
        return (passage, source) if source is not None else None


def _date(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)  # SQLite returns naive values; stored as UTC
    return value.astimezone(UTC).date().isoformat()


def topic_exemptions(slug: str, raw_query: str | None, aliases_path: Path) -> set[str]:
    """Contract 5.4: "only the topic's own name and its alias expansions in
    `data/topic_aliases.yaml`". Reading: the topic's own name is its slug (with `-` as a space
    too) and the text it was entered with; the expansions are those of the alias entry whose
    key is the slug."""
    names = {slug, slug.replace("-", " ")}
    if raw_query:
        names.add(raw_query)
    if aliases_path.is_file():
        table = yaml.safe_load(aliases_path.read_text(encoding="utf-8")) or {}
        for key, expansions in table.items():
            if str(key) == slug or str(key).replace(" ", "-") == slug:
                names.add(str(key))
                names.update(str(e) for e in expansions or [])
    return {n for n in names if n}


def allow_list(path: Path, stored_fulltext: set[str]) -> tuple[set[str], list[str]]:
    """C10: `arxiv` entries `{arxiv_id, reviewed, title?}`; an entry counts only with
    `reviewed: true` and the paper's full text stored. Returns the counted paper ids and any
    problems found reading the file (the stage itself must refuse an invalid file: CS16)."""
    if not path.is_file():
        return set(), []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        return set(), [f"not YAML: {error}"]
    entries = data.get("arxiv", []) if isinstance(data, Mapping) else None
    if entries is None:
        return set(), []
    if not isinstance(entries, list):
        return set(), ["`arxiv` is not a list"]
    counted: set[str] = set()
    problems: list[str] = []
    for entry in entries:
        if not isinstance(entry, Mapping) or set(entry) - {"arxiv_id", "reviewed", "title"}:
            problems.append(f"bad entry {entry!r}")
            continue
        if entry.get("reviewed") is True and str(entry.get("arxiv_id")) in stored_fulltext:
            counted.add(str(entry["arxiv_id"]))
    return counted, problems


def _deep_names(document: Any) -> tuple[set[str], set[str]]:
    """Method and dataset fields of a deep insight document. Reading (the document's shape is
    not declared beyond CC8): the `method` and `dataset` fields of its `findings`."""
    methods: set[str] = set()
    datasets: set[str] = set()
    findings = document.get("findings", []) if isinstance(document, Mapping) else []
    for finding in findings if isinstance(findings, list) else []:
        if not isinstance(finding, Mapping):
            continue
        if isinstance(finding.get("method"), str) and finding["method"].strip():
            methods.add(finding["method"])
        if isinstance(finding.get("dataset"), str) and finding["dataset"].strip():
            datasets.add(finding["dataset"])
    return methods, datasets


def load_facts(
    session: Session,
    slug: str,
    *,
    data_dir: Path,
    aliases_path: Path | None = None,
) -> Facts:
    """Everything the checks read for one topic, from the database `session` points to and the
    allow-list under `data_dir`."""
    session.expire_all()
    topic = session.scalar(select(Topic).where(Topic.slug == slug))
    facts = Facts(slug, topic.id if topic else None, topic.raw_query if topic else None)
    aliases = aliases_path or (Path(__file__).resolve().parents[1] / "data" / "topic_aliases.yaml")
    facts.exempt_names = topic_exemptions(slug, facts.topic_text, aliases)

    if topic is not None:
        landscape = session.scalar(
            select(Landscape).where(
                Landscape.topic_id == topic.id,
                Landscape.is_current.is_(True),
                Landscape.status == LandscapeStatus.COMPLETE,
            )
        )
        if landscape is not None:
            facts.map_paper_ids = [
                row.paper_id
                for row in session.scalars(
                    select(LandscapePaper)
                    .where(LandscapePaper.landscape_id == landscape.id)
                    .order_by(LandscapePaper.rank)
                )
            ]
        facts.foundation_paper_ids = [
            row.paper_id
            for row in session.scalars(
                select(TopicFoundation)
                .where(TopicFoundation.topic_id == topic.id)
                .order_by(TopicFoundation.rank)
            )
            if row.paper_id
        ]

    for paper in session.scalars(select(Paper)):
        facts.papers[paper.id] = PaperFact(
            paper.id,
            paper.title,
            paper.abstract,
            paper.published_at.year if paper.published_at else None,
            _date(paper.updated_at),
        )
    for link, author in session.execute(
        select(PaperAuthor, Author)
        .join(Author, Author.id == PaperAuthor.author_id)
        .order_by(PaperAuthor.paper_id, PaperAuthor.position)
    ):
        facts.authors.setdefault(link.paper_id, []).append(author.name)
    for insight in session.scalars(select(Insight).where(Insight.status == InsightStatus.OK)):
        if insight.method_name:
            facts.methods.setdefault(insight.paper_id, set()).add(insight.method_name)
        facts.datasets.setdefault(insight.paper_id, set()).update(
            d for d in insight.datasets if isinstance(d, str)
        )
    for deep in session.scalars(select(DeepInsight)):
        if getattr(deep.status, "value", deep.status) != "ok":
            continue
        methods, datasets = _deep_names(deep.document)
        facts.methods.setdefault(deep.paper_id, set()).update(methods)
        facts.datasets.setdefault(deep.paper_id, set()).update(datasets)

    for source in session.scalars(select(Source)):
        facts.sources[source.id] = SourceFact(
            source.id,
            source.paper_id,
            source.kind.value,
            source.sha256,
            source.licence,
            source.version_label,
        )
    for passage in session.scalars(select(Passage)):
        facts.passages[passage.id] = PassageFact(
            passage.id, passage.source_id, passage.idx, passage.text
        )
    for ext in session.scalars(select(PaperExternal)):
        facts.external[ext.paper_id] = ExternalFact(
            ext.cited_by_count,
            _date(ext.openalex_fetched_at),
            ext.arxiv_licence,
            _date(ext.licence_fetched_at),
        )
    fulltext = {
        s.paper_id for s in facts.sources.values() if s.kind == SourceKind.ARXIV_HTML and s.paper_id
    }
    facts.allow_listed_papers, facts.allow_list_problems = allow_list(
        data_dir / "reference_sources.yaml", fulltext
    )

    slugs = {c.id: c.slug for c in session.scalars(select(CurriculumConcept))}
    facts.library_requires = {s: set() for s in slugs.values()}
    for edge in session.scalars(select(ConceptPrerequisite)):
        facts.library_requires[slugs[edge.concept_id]].add(slugs[edge.requires_id])

    if topic is not None:
        for course in session.scalars(
            select(Course)
            .where(Course.topic_id == topic.id, Course.format == COURSE_FORMAT_A4)
            .order_by(Course.version)
        ):
            facts.courses.append(
                {
                    "id": course.id,
                    "version": course.version,
                    "is_current": bool(course.is_current),
                    "document": course.document,
                    "inputs": course.inputs,
                }
            )
    for lesson in session.scalars(select(Lesson).order_by(Lesson.id)):
        claims = list(
            session.scalars(
                select(LessonClaim)
                .where(LessonClaim.lesson_id == lesson.id)
                .order_by(LessonClaim.id)
            )
        )
        supports: list[tuple[str, int, int | None, str, str | None]] = []
        for claim in claims:
            for support in session.scalars(
                select(ClaimSupport)
                .where(ClaimSupport.claim_id == claim.id)
                .order_by(ClaimSupport.id)
            ):
                supports.append(
                    (
                        claim.block_id,
                        claim.idx,
                        support.passage_id,
                        support.method.value,
                        support.verdict.value if support.verdict else None,
                    )
                )
        facts.lessons[(lesson.key, lesson.version)] = LessonRow(
            lesson.id,
            lesson.key,
            lesson.version,
            lesson.scope.value,
            lesson.writer,
            lesson.document,
            lesson.sha256,
            list(lesson.verification_log or []),
            [(c.block_id, c.idx, c.label.value, c.text) for c in claims],
            supports,
        )
    for review in session.scalars(select(LessonReview)):
        facts.reviews.setdefault(review.lesson_id, []).append(review.lesson_version)
        facts.review_ids.setdefault(review.lesson_id, []).append(review.id)
    for call in session.scalars(select(LLMCall).order_by(LLMCall.id)):
        facts.llm_calls.append(
            {
                "id": call.id,
                "job_id": str(call.job_id) if call.job_id else None,
                "purpose": call.purpose,
                "subject_key": call.subject_key,
                "paper_id": call.paper_id,
                "model": call.model,
                "status": call.status.value,
            }
        )
    return facts


# ------------------------------------------------------------------------ state


@dataclass(frozen=True)
class DbState:
    """The rows CS13, CS15 and CS16 compare before and after a build."""

    jobs: tuple[tuple[str, str, str], ...]  # (id, stage, status)
    llm_calls: int
    courses: tuple[tuple[int, int, bool], ...]  # (id, version, is_current), format 2
    lessons: int
    claims: int
    supports: int
    concepts: int
    prerequisites: int


def _count(session: Session, model: Any) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def db_state(session: Session) -> DbState:
    session.expire_all()
    return DbState(
        jobs=tuple(
            (str(j.id), j.stage.value, j.status.value)
            for j in session.scalars(select(Job).order_by(Job.created_at, Job.id))
        ),
        llm_calls=_count(session, LLMCall),
        courses=tuple(
            (c.id, c.version, bool(c.is_current))
            for c in session.scalars(
                select(Course).where(Course.format == COURSE_FORMAT_A4).order_by(Course.id)
            )
        ),
        lessons=_count(session, Lesson),
        claims=_count(session, LessonClaim),
        supports=_count(session, ClaimSupport),
        concepts=_count(session, CurriculumConcept),
        prerequisites=_count(session, ConceptPrerequisite),
    )


def tree_state(root: Path) -> dict[str, str]:
    """Every file under `root` (relative path -> sha256): "no file written" (CC2, CS16)."""
    if not root.exists():
        return {}
    return {
        str(path.relative_to(root)): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
