"""Development-session lesson files (`data/curriculum/lessons/<concept>.yaml`,
`data/courses/<slug>/lessons/<id>.yaml`; plan section 4.1) loaded into `DraftLesson`.

A lesson file is YAML with exactly the fields of `app.learn.blocks.DraftLesson`: `key`,
`title`, `writer` (always "development session" in a file), `concept_ids`, `prerequisites`
and `blocks`. Loading refuses, naming the file: unreadable text or YAML, an unknown field, an
unknown label, layer or block kind, a label the kind does not allow, a missing required field,
a `key` other than the one the caller expects (the file's place decides its key), and a
writer other than "development session". `check_prerequisites` refuses a prerequisite that is
neither a lesson key of the course nor a library concept slug (contract CC2, protocol CP18 for
written files). The plain-text rule is not a load error: the verifier drops and logs a failing
sentence (contract 5.6).

Dependency rule: `app.learn.*`, the standard library, PyYAML and Pydantic.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from app.learn.blocks import DEVELOPMENT_SESSION, DraftLesson


class LessonFileError(ValueError):
    """A lesson file fails to load or names an unknown prerequisite (contract CC2)."""


@dataclass(frozen=True)
class LoadedLesson:
    lesson: DraftLesson
    sha256: str  # of the file's bytes: part of the lesson's re-run key


def parse_lesson(text: str, *, expected_key: str, name: str = "lesson") -> DraftLesson:
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise LessonFileError(f"{name}: not valid YAML") from exc
    if not isinstance(raw, dict):
        raise LessonFileError(f"{name}: expected a mapping")
    try:
        lesson = DraftLesson.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise LessonFileError(f"{name}: {where}: {first['msg']}") from exc
    if lesson.key != expected_key:
        raise LessonFileError(f"{name}: key {lesson.key!r} is not {expected_key!r}")
    if lesson.writer != DEVELOPMENT_SESSION:
        raise LessonFileError(f"{name}: a lesson file is written by {DEVELOPMENT_SESSION!r}")
    return lesson


def load_lesson(path: Path, *, expected_key: str) -> LoadedLesson:
    try:
        data = path.read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise LessonFileError(f"{path.name}: cannot be read as UTF-8 text") from exc
    lesson = parse_lesson(text, expected_key=expected_key, name=path.name)
    return LoadedLesson(lesson=lesson, sha256=hashlib.sha256(data).hexdigest())


def check_prerequisites(
    lesson: DraftLesson, *, lesson_keys: Collection[str], library_slugs: Collection[str]
) -> None:
    """Refuse a prerequisite that is neither a course lesson key nor a library slug."""
    unknown = [p for p in lesson.prerequisites if p not in lesson_keys and p not in library_slugs]
    if unknown:
        raise LessonFileError(f"{lesson.key}: unknown prerequisite {unknown[0]!r}")
