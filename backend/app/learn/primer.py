"""Curated primers: the outline and background of a topic's course.

A primer (`data/primers/<slug>.yaml`) holds what no stored paper states: the order of the
lessons, their prerequisites, the search terms that find each lesson's evidence, and the
background text and examples at three levels. It is curated like `data/concept_aliases.yaml`:
written or drafted outside the app, reviewed by the owner, and versioned. `ai_drafted: true`
records that an AI assistant drafted the text, and `reviewed: false` marks a primer the owner
has not approved yet; the course's notice states both. A primer never makes research claims:
those come only from the course's evidence.

Validation refuses, naming the entry: unknown keys, a slug that is not the file's name,
duplicate lesson ids, a prerequisite that names no lesson, a prerequisite loop, an unknown
stage or role, a check whose answer is out of range, a term listed beside its own plural,
related topics that are not slugs, repeat or name the primer's own topic, and text that is not
plain (markup, links, control characters) or too long. The file's sha256 is part of the
course's re-run key.

Dependency rule: may import only `app.learn.*`, `app.storage.models` and the standard library
(plus PyYAML and Pydantic).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.learn.dto import Level
from app.storage.models import SentenceRole

LEVELS: tuple[Level, ...] = ("beginner", "intermediate", "technical")
STAGES = frozenset({"index", "embed", "search", "rerank", "generate"})
MAX_TEXT = 1200
_UNSAFE = re.compile(r"[<>]|https?://|www\.|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ID = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")


class PrimerError(ValueError):
    """The primer file is missing or malformed; the message names the offending entry."""


def _plain(value: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError("must not be empty")
    if len(text) > MAX_TEXT:
        raise ValueError(f"longer than {MAX_TEXT} characters")
    if _UNSAFE.search(text):
        raise ValueError("must be plain text: no markup, links or control characters")
    return text


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Block(_Strict):
    kind: Literal["general", "example", "app"]
    text: str

    @field_validator("text")
    @classmethod
    def _plain_text(cls, value: str) -> str:
        return _plain(value)


class Check(_Strict):
    question: str
    options: list[str] = Field(min_length=2, max_length=5)
    answer: int = Field(ge=0)
    why: str

    @field_validator("question", "why")
    @classmethod
    def _plain_text(cls, value: str) -> str:
        return _plain(value)

    @field_validator("options")
    @classmethod
    def _plain_options(cls, value: list[str]) -> list[str]:
        cleaned = [_plain(o) for o in value]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("options must differ")
        return cleaned


class Lesson(_Strict):
    id: str
    title: str
    short: str
    needs: list[str] = Field(default_factory=list)
    stages: list[str] = Field(default_factory=list)
    terms: list[str] = Field(default_factory=list)
    roles: dict[str, list[SentenceRole]] = Field(default_factory=dict)
    background: dict[str, list[Block]] = Field(default_factory=dict)
    gap_note: str | None = None
    check: Check | None = None

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID.match(value):
            raise ValueError("lowercase letters, digits and hyphens, starting with a letter")
        return value

    @field_validator("title", "short")
    @classmethod
    def _plain_text(cls, value: str) -> str:
        return _plain(value)

    @field_validator("gap_note")
    @classmethod
    def _plain_note(cls, value: str | None) -> str | None:
        return None if value is None else _plain(value)

    @field_validator("stages")
    @classmethod
    def _stages(cls, value: list[str]) -> list[str]:
        unknown = sorted(set(value) - STAGES)
        if unknown:
            raise ValueError(f"unknown stages {unknown}; allowed: {sorted(STAGES)}")
        return value

    @field_validator("terms")
    @classmethod
    def _terms(cls, value: list[str]) -> list[str]:
        cleaned = [t.strip().lower() for t in value]
        if any(not t or _UNSAFE.search(t) for t in cleaned):
            raise ValueError("terms must be non-empty plain text")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("terms must not repeat")
        # The matcher already accepts a plural `s`/`es`; listing both forms would count one
        # mention twice and favour plural sentences.
        plurals = sorted(
            t for t in cleaned for e in ("s", "es") if t.endswith(e) and t[: -len(e)] in cleaned
        )
        if plurals:
            raise ValueError(f"plural forms {plurals} are matched already; list the singular only")
        return cleaned

    @field_validator("roles", "background")
    @classmethod
    def _levels(cls, value: Mapping[str, object]) -> Mapping[str, object]:
        unknown = sorted(set(value) - set(LEVELS))
        if unknown:
            raise ValueError(f"unknown levels {unknown}; allowed: {list(LEVELS)}")
        return value


class PrimerModel(_Strict):
    slug: str
    title: str
    version: int = Field(ge=1)
    reviewed: bool
    # True when an AI assistant drafted the text; the course's notice says so.
    ai_drafted: bool
    related_topics: list[str] = Field(default_factory=list)
    lessons: list[Lesson] = Field(min_length=1)

    @field_validator("title")
    @classmethod
    def _plain_title(cls, value: str) -> str:
        return _plain(value)

    @field_validator("related_topics")
    @classmethod
    def _related(cls, value: list[str]) -> list[str]:
        bad = [s for s in value if not _SLUG.match(s)]
        if bad:
            raise ValueError(f"related topics must be slugs: {bad}")
        if len(set(value)) != len(value):
            raise ValueError("related topics must not repeat")
        return value


@dataclass(frozen=True)
class Primer:
    model: PrimerModel
    sha256: str
    path: Path

    @property
    def slug(self) -> str:
        return self.model.slug


def _check_structure(primer: PrimerModel) -> None:
    ids = [lesson.id for lesson in primer.lessons]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise PrimerError(f"duplicate lesson ids: {duplicates}")
    known = set(ids)
    for lesson in primer.lessons:
        missing = [n for n in lesson.needs if n not in known]
        if missing:
            raise PrimerError(f"lesson {lesson.id!r} needs unknown lessons {missing}")
        if lesson.id in lesson.needs:
            raise PrimerError(f"lesson {lesson.id!r} needs itself")
        if lesson.check is not None and lesson.check.answer >= len(lesson.check.options):
            raise PrimerError(f"lesson {lesson.id!r}: check answer is out of range")
    _check_acyclic(primer)


def _check_acyclic(primer: PrimerModel) -> None:
    needs = {lesson.id: list(lesson.needs) for lesson in primer.lessons}
    state: dict[str, int] = {}  # 1 = visiting, 2 = done

    def visit(node: str, path: list[str]) -> None:
        if state.get(node) == 2:
            return
        if state.get(node) == 1:
            loop = path[path.index(node) :] + [node]
            raise PrimerError(f"prerequisite loop: {' -> '.join(loop)}")
        state[node] = 1
        for nxt in needs[node]:
            visit(nxt, [*path, node])
        state[node] = 2

    for lesson in primer.lessons:
        visit(lesson.id, [])


def parse_primer(raw: object, *, sha256: str, path: Path) -> Primer:
    if not isinstance(raw, dict):
        raise PrimerError(f"{path}: the primer must be a mapping")
    try:
        model = PrimerModel.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise PrimerError(f"{path}: {where}: {first['msg']}") from None
    if model.slug != path.stem:
        raise PrimerError(f"{path}: slug {model.slug!r} is not the file's name {path.stem!r}")
    if model.slug in model.related_topics:
        raise PrimerError(f"{path}: related_topics names the primer's own topic")
    try:
        _check_structure(model)
    except PrimerError as exc:
        raise PrimerError(f"{path}: {exc}") from None
    return Primer(model=model, sha256=sha256, path=path)


def load_primer(primers_dir: Path, slug: str) -> Primer:
    """Read and validate `<primers_dir>/<slug>.yaml`."""
    path = primers_dir / f"{slug}.yaml"
    if not path.is_file():
        raise PrimerError(f"no primer for topic {slug!r} (expected {path})")
    data = path.read_bytes()
    try:
        raw = yaml.safe_load(data.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise PrimerError(f"{path}: not valid YAML: {exc}") from None
    return parse_primer(raw, sha256=hashlib.sha256(data).hexdigest(), path=path)
