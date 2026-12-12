"""A course outline: spine coverage, prerequisite order and the deterministic reorder.

An outline (`data/courses/<slug>/outline.yaml`) maps spine part ids (`p01`…`p14`) to lesson
keys in reading order: `{topic: <slug>, parts: {p01: [library/vectors, rag/0-1], ...}}`. A
part may be absent or empty. Loading refuses an unknown field or part id, a topic other than
the expected one and a lesson key listed twice.

- **Coverage** (`cover_spine`, protocol CS1, CP21): every part in spine order; a part with no
  lesson carries the contract's Part Gap sentence.
- **Order** (`order_problems`, CS2): each prerequisite of a lesson must be a lesson earlier in
  the outline, or a shared library lesson available to the course (`library/<slug>` named by key
  or by its concept slug). A prerequisite that names a later lesson is `later`; one that is
  neither a course lesson key nor a library concept slug is `unknown`; a library slug or key
  whose lesson is not available is `unavailable`.
- **Unknown prerequisites in model replies** (`drop_unknown_prerequisites`, contract section 1,
  CP18): the edge is removed and logged (`unknown_prerequisite`, outcome `dropped`), never shown
  as satisfied.
- **Cycles** (`break_cycles`, CP16): edges among the outline's lessons are added in a fixed
  order (by the dependant's outline position, then the prerequisite key); an edge that would
  close a cycle (a self-loop included) is removed and logged (contract section 12, C3: rule
  `prerequisite_cycle`, outcome `dropped`, `original` `"<dependant> -> <prerequisite>"`,
  `block_id` empty). The edges of `fixed` dependants (lesson files, library and topic, whose
  prerequisites no model proposed) are kept first and never removed; fixed edges that form a
  cycle on their own raise `ValueError`.
- **Reorder** (`reorder`, CP17): the lessons are sorted topologically, ties by outline position.
  A prerequisite moves earlier, into the part of its earliest dependant when that part comes
  first; within each part lessons follow the topological order.

# contract: the contract and plan name a "deterministic reorder" without fixing it; the rule
# above (prerequisites move earlier, never dependants later) is this module's choice.
# Contract section 12, C3: a removed edge is written `<dependant> -> <prerequisite>`, a library
# lesson as its concept slug (`library/<slug>` -> `<slug>`) and a topic lesson as its lesson key;
# the entry's `lesson_key` is the dependant's key. An edge is not a written unit (empty
# `block_id`), so it never counts toward `many_dropped`.

Dependency rule: `app.learn.*`, the standard library, PyYAML and Pydantic.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from app.learn.blocks import PART_GAP, LogEntry, OutlinePart
from app.learn.curriculum import find_cycle, topological_order
from app.learn.spine import PART_IDS, PART_INDEX, SPINE

LIBRARY_PREFIX = "library/"


class OutlineError(ValueError):
    """The outline file is malformed."""


class Outline(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    topic: str
    parts: dict[str, list[str]]

    @field_validator("parts")
    @classmethod
    def _parts(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        unknown = sorted(set(value) - set(PART_IDS))
        if unknown:
            raise ValueError(f"unknown spine parts {unknown}")
        keys = [k for part in value.values() for k in part]
        if len(set(keys)) != len(keys):
            raise ValueError("a lesson is listed twice")
        return {pid: list(value[pid]) for pid in PART_IDS if pid in value}

    def keys(self) -> list[str]:
        """Every lesson key in reading order."""
        return [k for pid in PART_IDS for k in self.parts.get(pid, [])]

    def part_of(self) -> dict[str, str]:
        return {k: pid for pid in PART_IDS for k in self.parts.get(pid, [])}


def parse_outline(raw: Mapping[str, Any] | None, *, topic: str) -> Outline:
    try:
        outline = Outline.model_validate(raw if raw is not None else {})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise OutlineError(f"outline: {first['loc']}: {first['msg']}") from exc
    if outline.topic != topic:
        raise OutlineError(f"outline: topic {outline.topic!r} is not {topic!r}")
    return outline


def load_outline(path: Path, *, topic: str) -> tuple[Outline, str]:
    """The outline and its file's sha256 (part of the course's re-run key)."""
    try:
        data = path.read_bytes()
        raw = yaml.safe_load(data.decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise OutlineError(f"{path.name}: cannot be read as YAML") from exc
    if raw is not None and not isinstance(raw, dict):
        raise OutlineError(f"{path.name}: expected a mapping")
    return parse_outline(raw, topic=topic), hashlib.sha256(data).hexdigest()


def cover_spine(outline: Outline) -> list[OutlinePart]:
    """Every spine part in order; an empty part gets the Part Gap sentence."""
    out: list[OutlinePart] = []
    for part in SPINE:
        lessons = list(outline.parts.get(part.id, []))
        out.append(
            OutlinePart(
                part=part.id, title=part.title, lessons=lessons, gap=None if lessons else PART_GAP
            )
        )
    return out


def resolve(prereq: str, lesson_keys: Collection[str]) -> str:
    """The outline node a prerequisite names: a lesson key, or a slug's library lesson."""
    if prereq in lesson_keys or "/" in prereq:  # a lesson key; a library slug has no "/"
        return prereq
    return LIBRARY_PREFIX + prereq


@dataclass(frozen=True)
class OrderProblem:
    lesson: str
    prerequisite: str
    kind: Literal["later", "unknown", "unavailable"]


def order_problems(
    outline: Outline,
    prerequisites: Mapping[str, Sequence[str]],
    *,
    library_slugs: Collection[str],
    available_library: Collection[str],
) -> list[OrderProblem]:
    """CS2 for every lesson of the outline, in reading order (module docstring).
    `available_library` holds the keys (`library/<slug>`) of library lessons the course has."""
    keys = outline.keys()
    position = {k: i for i, k in enumerate(keys)}
    problems: list[OrderProblem] = []
    for key in keys:
        for prereq in prerequisites.get(key, []):
            if prereq in position:
                if position[prereq] >= position[key]:
                    problems.append(OrderProblem(key, prereq, "later"))
                continue
            slug = prereq.removeprefix(LIBRARY_PREFIX)
            if slug not in library_slugs:
                problems.append(OrderProblem(key, prereq, "unknown"))
                continue
            node = LIBRARY_PREFIX + slug
            if node in position:
                if position[node] >= position[key]:
                    problems.append(OrderProblem(key, prereq, "later"))
            elif node not in available_library:
                problems.append(OrderProblem(key, prereq, "unavailable"))
    return problems


def drop_unknown_prerequisites(
    lesson_key: str,
    prerequisites: Sequence[str],
    *,
    lesson_keys: Collection[str],
    library_slugs: Collection[str],
) -> tuple[list[str], list[LogEntry]]:
    """Remove and log every prerequisite of a model reply that names nothing (CP18)."""
    kept: list[str] = []
    log: list[LogEntry] = []
    for prereq in prerequisites:
        if prereq in lesson_keys or prereq in library_slugs:
            kept.append(prereq)
        else:
            log.append(
                LogEntry(
                    lesson_key=lesson_key,
                    block_id="prerequisites",
                    original=prereq,
                    rule="unknown_prerequisite",
                    outcome="dropped",
                )
            )
    return kept, log


def _edges(
    keys: Sequence[str], prerequisites: Mapping[str, Sequence[str]]
) -> list[tuple[str, str]]:
    """(lesson, prerequisite lesson) among the outline's lessons, in the fixed order."""
    present = set(keys)
    out: list[tuple[str, str]] = []
    for key in keys:
        targets = sorted({resolve(p, present) for p in prerequisites.get(key, [])})
        out.extend((key, t) for t in targets if t in present)
    return out


def lesson_cycle(outline: Outline, prerequisites: Mapping[str, Sequence[str]]) -> list[str] | None:
    """The first cycle of the course's lesson-prerequisite graph (CS3), or None."""
    keys = outline.keys()
    return find_cycle(keys, _edges(keys, prerequisites))


def _node_name(node: str) -> str:
    return node.removeprefix(LIBRARY_PREFIX)


def break_cycles(
    outline: Outline,
    prerequisites: Mapping[str, Sequence[str]],
    *,
    fixed: Collection[str] = (),
) -> tuple[dict[str, list[str]], list[LogEntry]]:
    """Prerequisites with every cycle-closing edge removed, and one `prerequisite_cycle` log
    entry per removed edge, in the order the edges were tried (module docstring).

    `fixed` names dependants whose prerequisites are not a model's proposal (lesson files,
    library and topic: C3's removal applies to planner replies only, C11): their edges are kept
    first and never removed, so only a model-proposed edge can close a cycle and be removed.
    Precondition: the fixed edges alone are acyclic (the stage refuses a cycle among written
    files at load, C11); if they are not, `ValueError` is raised rather than a cyclic graph
    returned."""
    keys = outline.keys()
    present = set(keys)
    edges = _edges(keys, prerequisites)
    kept: list[tuple[str, str]] = [e for e in edges if e[0] in fixed]
    if any(a == b for a, b in kept) or find_cycle(keys, kept) is not None:
        raise ValueError("the fixed prerequisites (lesson files) form a cycle")
    removed: list[tuple[str, str]] = []
    for edge in edges:
        if edge[0] in fixed:
            continue
        if edge[0] == edge[1] or find_cycle(keys, [*kept, edge]) is not None:
            removed.append(edge)
        else:
            kept.append(edge)
    gone = set(removed)
    cleaned = {
        key: [p for p in prerequisites.get(key, []) if (key, resolve(p, present)) not in gone]
        for key in keys
    }
    log = [
        LogEntry(
            lesson_key=lesson,
            block_id="",
            original=f"{_node_name(lesson)} -> {_node_name(req)}",
            rule="prerequisite_cycle",
            outcome="dropped",
        )
        for lesson, req in removed
    ]
    return cleaned, log


def reorder(outline: Outline, prerequisites: Mapping[str, Sequence[str]]) -> Outline:
    """The deterministic reorder (module docstring). The prerequisite graph must be acyclic
    (`break_cycles` first)."""
    keys = outline.keys()
    position = {k: i for i, k in enumerate(keys)}
    edges = _edges(keys, prerequisites)
    order = topological_order(keys, edges, key=lambda k: position[k])
    rank = {k: i for i, k in enumerate(order)}
    part = {k: PART_INDEX[p] for k, p in outline.part_of().items()}
    dependants: dict[str, list[str]] = {k: [] for k in keys}
    for lesson, req in edges:
        dependants[req].append(lesson)
    for key in reversed(order):
        if dependants[key]:
            part[key] = min(part[key], *(part[d] for d in dependants[key]))
    parts: dict[str, list[str]] = {}
    for key in sorted(keys, key=lambda k: (part[k], rank[k])):
        parts.setdefault(PART_IDS[part[key]], []).append(key)
    return Outline(topic=outline.topic, parts=parts)
