"""Build-level structural checks CS12 to CS17 (protocol section 6.1) and C18's refusal (protocol
D-13), and the one place the evaluator reaches the course stage (contract CC1).

`bind_stage` imports `build_course` from `app.pipeline.course_build` (plan section 3.3 names
the module; the contract declares the signature) and nothing else of the stage. Errors are
recognised by class name along the raised error's MRO (`CourseNotReady` and its declared
subclasses, CC2 with C10, C11, C15, C16), so the evaluator imports no application error type.
Report fields are read by the names CC1 declares (`course_id`, `document`,
`verification_log`, `requests`), as attributes or mapping keys.

The checks compare states captured around builds (`eval.course_snapshot.db_state`,
`tree_state`); the build scenarios themselves (which snapshot, which files, which provider)
are supplied by the caller.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from eval import course_rules as R
from eval.course_checks import CheckResult
from eval.course_providers import ClientFactory
from eval.course_snapshot import DbState, Facts

NOT_READY = "CourseNotReady"
DECLARED_NOT_READY: frozenset[str] = frozenset(
    {
        "NoLandscape",
        "NoOutline",
        "InvalidLibrary",
        "InvalidLessonFile",
        "NoCoursePapers",
        "InvalidOutline",  # C10
        "InvalidReferenceList",  # C10
        "ReservedTopicSlug",  # C16
    }
)
PLAN_PURPOSES = frozenset({"plan", "plan_retry"})


@dataclass(frozen=True)
class Stage:
    build: Callable[..., Any]


def bind_stage() -> Stage:
    """CC1, bound late: the only import of the course stage."""
    module: Any = importlib.import_module("app.pipeline.course_build")
    return Stage(build=module.build_course)


@dataclass
class BuildOutcome:
    report: Any | None
    error: BaseException | None

    @property
    def error_names(self) -> list[str]:
        return [c.__name__ for c in type(self.error).__mro__] if self.error else []

    @property
    def error_name(self) -> str | None:
        return type(self.error).__name__ if self.error else None

    @property
    def not_ready(self) -> bool:
        return NOT_READY in self.error_names

    def field(self, name: str) -> Any:
        if self.report is None:
            return None
        if isinstance(self.report, Mapping):
            return self.report.get(name)
        return getattr(self.report, name, None)

    @property
    def document(self) -> dict[str, Any] | None:
        document = self.field("document")
        if document is None:
            return None
        if hasattr(document, "model_dump"):
            dumped: dict[str, Any] = document.model_dump(mode="json", by_alias=True)
            return dumped
        return dict(document)

    @property
    def log(self) -> list[dict[str, Any]]:
        entries = self.field("verification_log") or []
        return [e.model_dump(mode="json") if hasattr(e, "model_dump") else dict(e) for e in entries]


def run_build(
    stage: Stage,
    topic: str,
    session: Session,
    *,
    settings: Settings,
    client_factory: ClientFactory | None,
    embedder: Any,
    now: datetime,
) -> BuildOutcome:
    """One call of CC1. A raised error is the outcome, never re-raised."""
    try:
        result = stage.build(
            topic,
            session,
            settings=settings,
            client_factory=client_factory,
            embedder=embedder,
            now=now,
        )
        if inspect.isawaitable(result):
            result = asyncio.run(_await(result))
    except Exception as error:  # the outcome under test
        session.rollback()
        return BuildOutcome(None, error)
    return BuildOutcome(result, None)


async def _await(value: Any) -> Any:
    return await value


def out_path(settings: Settings, slug: str) -> Path:
    """Contract 7: `data/out/<slug>.course2.json`, under `settings.data_dir`."""
    return Path(settings.data_dir) / "out" / f"{slug}.course2.json"


def lessons_of(course: Mapping[str, Any], facts: Facts) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, summary in course.get("lessons", {}).items():
        row = facts.lessons.get((key, int(summary.get("version", 0))))
        if row is not None:
            out[key] = row.document
    return out


def course_hash(course: Mapping[str, Any], facts: Facts) -> str:
    """The evaluator's course version hash (protocol 4, contract 5.9) over the course document
    and the stored lesson documents it names."""
    return R.version_hash(course, lessons_of(course, facts))


# ----------------------------------------------------------------------------- CS12


def cs12_determinism(first: Facts, second: Facts) -> CheckResult:
    """Two builds from copies of one snapshot with the same replies: equal canonical sha256."""
    result = CheckResult("CS12", True)
    a, b = first.current_course(), second.current_course()
    if a is None or b is None:
        return CheckResult("CS12", False, ["a build stored no current course"])
    ha, hb = course_hash(a["document"], first), course_hash(b["document"], second)
    result.counts = {"first": ha, "second": hb}
    if ha != hb:
        result.passed = False
        result.failures.append(f"canonical sha256 differ: {ha} vs {hb}")
    for name, facts, mine in (("first", first, ha), ("second", second, hb)):
        current = facts.current_course()
        shown = (current or {}).get("document", {}).get("version_hash")
        if shown is not None and shown != mine:
            result.notes.append(
                f"{name}: stored version_hash {shown[:12]}… differs from the evaluator's"
                f" {mine[:12]}…"
            )
    return result


# ----------------------------------------------------------------------------- CS13


def cs13_rerun(
    before: DbState, after: DbState, first: BuildOutcome, second: BuildOutcome
) -> CheckResult:
    """A second build with equal inputs adds no `llm_calls` row and no course version."""
    result = CheckResult("CS13", True)
    if second.error is not None:
        result.failures.append(f"second build raised {second.error_name}")
    if after.llm_calls != before.llm_calls:
        result.failures.append(f"{after.llm_calls - before.llm_calls} new llm_calls rows")
    if after.courses != before.courses:
        result.failures.append("course rows changed")
    if (after.lessons, after.claims, after.supports) != (
        before.lessons,
        before.claims,
        before.supports,
    ):
        result.failures.append("lesson, claim or support rows changed")
    if first.field("course_id") != second.field("course_id"):
        result.failures.append("the second build reports another course id")
    result.passed = not result.failures
    return result


# ----------------------------------------------------------------------------- CS14


def cs14_reload(path: Path, facts: Facts) -> CheckResult:
    """The output file equals the stored document reloaded straight after the build (CC6).
    Reading (the file's layout is not declared): the file is either the course document or
    `{"course": ..., "lessons": {...}}`; it is compared with the stored rows in that form."""
    result = CheckResult("CS14", True)
    current = facts.current_course()
    if current is None:
        return CheckResult("CS14", False, ["no current course stored"])
    if not path.is_file():
        return CheckResult("CS14", False, [f"{path.name} was not written"])
    shown = json.loads(path.read_text(encoding="utf-8"))
    reload_course = current["document"]
    if isinstance(shown, Mapping) and "course" in shown and "lessons" in shown:
        expected: Any = {"course": reload_course, "lessons": lessons_of(reload_course, facts)}
        result.notes.append("file layout: course and lessons")
    else:
        expected = reload_course
        result.notes.append("file layout: course document only")
    if shown != expected:
        result.passed = False
        result.failures.append("output file differs from the stored rows")
    return result


# ----------------------------------------------------------------------------- CS15


def cs15_transaction(
    before: DbState, after: DbState, outcome: BuildOutcome, *, where: str
) -> CheckResult:
    """A fatal provider error injected during `where` (lesson writing, checking): the build
    fails, no course, lesson, claim or support row of it is stored, and the previous current
    version is unchanged."""
    result = CheckResult("CS15", True, counts={"where": where})
    if outcome.error is None:
        result.failures.append(f"{where}: the build did not fail")
    if after.courses != before.courses:
        result.failures.append(f"{where}: course rows changed")
    if (after.lessons, after.claims, after.supports) != (
        before.lessons,
        before.claims,
        before.supports,
    ):
        result.failures.append(f"{where}: lesson, claim or support rows were stored")
    new_jobs = [
        j for j in after.jobs if j not in before.jobs and j[0] not in {b[0] for b in before.jobs}
    ]
    if any(status == "complete" for _, _, status in new_jobs):
        result.failures.append(f"{where}: a new job completed")
    result.passed = not result.failures
    return result


# ----------------------------------------------------------------------------- CS16


@dataclass(frozen=True)
class NotReadyCase:
    name: str
    expected: frozenset[str]  # acceptable error class names (one, unless several apply)
    post_planning: bool = False  # D-8 (C15): failed job and plan requests expected


def cs16_not_ready(
    case: NotReadyCase,
    outcome: BuildOutcome,
    before: DbState,
    after: DbState,
    tree_before: Mapping[str, str],
    tree_after: Mapping[str, str],
    new_purposes: Iterable[str] = (),
) -> CheckResult:
    result = CheckResult("CS16", True, counts={"case": case.name, "raised": outcome.error_name})
    if not outcome.not_ready:
        result.failures.append(f"{case.name}: raised {outcome.error_name}, not a CourseNotReady")
    elif outcome.error_name not in case.expected:
        result.failures.append(
            f"{case.name}: raised {outcome.error_name}, expected {sorted(case.expected)}"
        )
    if case.post_planning:
        new_jobs = [j for j in after.jobs if j[0] not in {b[0] for b in before.jobs}]
        if len(new_jobs) != 1 or new_jobs[0][2] != "failed":
            result.failures.append(f"{case.name}: expected one failed job, got {new_jobs}")
        purposes = list(new_purposes)
        if not purposes or set(purposes) - PLAN_PURPOSES:
            result.failures.append(f"{case.name}: requests {purposes}, expected plan requests only")
        if after.llm_calls - before.llm_calls != len(purposes):
            result.failures.append(f"{case.name}: ledger rows and logged requests disagree")
        same = (after.courses, after.lessons, after.claims, after.supports)
        if same != (before.courses, before.lessons, before.claims, before.supports):
            result.failures.append(f"{case.name}: course, lesson, claim or support rows stored")
    elif after != before:
        result.failures.append(f"{case.name}: the database changed ({before} -> {after})")
    if dict(tree_after) != dict(tree_before):
        changed = sorted(set(tree_after.items()) ^ set(tree_before.items()))
        result.failures.append(f"{case.name}: files changed {changed[:5]}")
    result.passed = not result.failures
    return result


# ----------------------------------------------------------------------------- C18

LIBRARY_QUOTE_CAP = "LibraryQuoteCap"


def c18_library_quote_cap(
    outcome: BuildOutcome,
    before: DbState,
    after: DbState,
    tree_before: Mapping[str, str],
    tree_after: Mapping[str, str],
    *,
    with_client: bool,
    new_purposes: Iterable[str] = (),
) -> CheckResult:
    """Contract C18 (protocol D-13): a course whose library lessons together hold more than
    12 full-text quotes of one paper is refused with `LibraryQuoteCap` (a `CourseBuildError`,
    not a `CourseNotReady`, raised after the library lessons are verified). Nothing of the
    course is stored and no file is written. With no client (the development-session path)
    there is no job, so the database is unchanged; with a client the one new job fails and
    the requests already sent are recorded (as C15)."""
    result = CheckResult(
        "C18", True, counts={"raised": outcome.error_name, "with_client": with_client}
    )
    if outcome.error_name != LIBRARY_QUOTE_CAP:
        result.failures.append(f"raised {outcome.error_name}, expected {LIBRARY_QUOTE_CAP}")
    if with_client:
        new_jobs = [j for j in after.jobs if j[0] not in {b[0] for b in before.jobs}]
        if len(new_jobs) != 1 or new_jobs[0][2] != "failed":
            result.failures.append(f"expected one failed job, got {new_jobs}")
        if after.llm_calls - before.llm_calls != len(list(new_purposes)):
            result.failures.append("ledger rows and logged requests disagree")
        same = (after.courses, after.lessons, after.claims, after.supports)
        if same != (before.courses, before.lessons, before.claims, before.supports):
            result.failures.append("course, lesson, claim or support rows stored")
    elif after != before:
        result.failures.append(f"the database changed ({before} -> {after})")
    if dict(tree_after) != dict(tree_before):
        changed = sorted(set(tree_after.items()) ^ set(tree_before.items()))
        result.failures.append(f"files changed {changed[:5]}")
    result.passed = not result.failures
    return result


# ----------------------------------------------------------------------------- CS17


def _subject_names(subject: str, key: str) -> bool:
    """CC7 subject keys are `<kind>:<key>` (`lesson:<key>`, `check:<key>`; a repair reuses its
    call's subject). Any kind naming the lesson counts, so a lesson, check or repair request
    for a shared library lesson fails CS17."""
    _, _, rest = subject.partition(":")
    return rest == key or rest.startswith(key + ":")


def cs17_library_reuse(
    first: Mapping[str, Any],
    second: Mapping[str, Any],
    facts: Facts,
    second_build_subjects: Iterable[str | None],
) -> CheckResult:
    """A shared library lesson in two courses is the same version, byte for byte (the same
    stored row and sha256), and the second build sends no request of any kind (lesson,
    check, repair) for it."""
    result = CheckResult("CS17", True)
    shared = sorted(
        k
        for k in set(first.get("lessons", {})) & set(second.get("lessons", {}))
        if k.startswith("library/")
    )
    result.counts = {"shared_library_lessons": len(shared)}
    if not shared:
        result.notes.append("no library lesson is shared by the two courses: nothing to compare")
    subjects = {s for s in second_build_subjects if s}
    for key in shared:
        va, vb = first["lessons"][key].get("version"), second["lessons"][key].get("version")
        if va != vb:
            result.failures.append(f"{key}: versions {va} and {vb}")
            continue
        row = facts.lessons.get((key, int(va)))
        if row is None:  # (key, version) is unique, so one row is one byte-identical document
            result.failures.append(f"{key}: no stored row for version {va}")
        about = sorted(s for s in subjects if _subject_names(s, key))
        if about:
            result.failures.append(f"{key}: the second build sent requests for it: {about}")
    result.passed = not result.failures
    return result
