"""The global concept library (`data/curriculum/concepts.yaml`; plan section 4.1).

A library entry is a concept a course may teach: `slug`, `label`, `aliases`, `kind` (one of
`CURRICULUM_KINDS`, pinned equal to `app.storage.models.CurriculumKind` by a test), `level`
(1 beginner, 2 intermediate, 3 advanced), `prerequisites` (slugs) and optional `link_terms`
(labels of Phase 5 concepts the stage may link it to).

Validation refuses, naming the entry: unknown keys, a malformed or duplicate slug, an unknown
kind, a level outside 1 to 3, text that is not plain, a prerequisite that names no entry, a
self-loop, and any cycle (depth-first search; the error names the cycle). Nothing in the
library is exempt from the research-in-Teaching rule (contract 5.4), so an entry can never
narrow a check.

Graph helpers shared with `app.learn.outline`:

- `find_cycle`: depth-first search over nodes in sorted order and their edges in sorted
  order; returns the first cycle found as a closed path (`[a, b, a]`), or None. A self-loop is a
  cycle.
- `topological_order`: Kahn's algorithm where, among the nodes whose prerequisites are all
  placed, the smallest by the given key comes first (the slug by default), so the order depends
  only on the graph.

Dependency rule: `app.learn.*`, the standard library, PyYAML and Pydantic.
"""

from __future__ import annotations

import hashlib
import heapq
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.learn.blocks import sentence_problem

CurriculumKindValue = Literal[
    "foundation", "technique", "architecture", "evaluation", "application"
]
CURRICULUM_KINDS: tuple[str, ...] = (
    "foundation",
    "technique",
    "architecture",
    "evaluation",
    "application",
)
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")


class LibraryError(ValueError):
    """The concept library is malformed or its prerequisite graph has a cycle."""


class LibraryConcept(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    slug: str
    label: str
    aliases: tuple[str, ...] = ()
    kind: CurriculumKindValue
    level: int = Field(ge=1, le=3)
    prerequisites: tuple[str, ...] = ()
    link_terms: tuple[str, ...] = ()

    @field_validator("slug")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not SLUG.match(value):
            raise ValueError("lowercase letters, digits and hyphens")
        return value

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        problem = sentence_problem(value)
        if problem:
            raise ValueError(problem)
        return value

    @field_validator("aliases", "link_terms")
    @classmethod
    def _plain_list(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            problem = sentence_problem(item)
            if problem:
                raise ValueError(f"{item!r}: {problem}")
        return value


class Library(BaseModel):
    """A validated library: concepts sorted by slug, acyclic prerequisites."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    concepts: tuple[LibraryConcept, ...]
    sha256: str

    def slugs(self) -> frozenset[str]:
        return frozenset(c.slug for c in self.concepts)

    def by_slug(self) -> dict[str, LibraryConcept]:
        return {c.slug: c for c in self.concepts}

    def edges(self) -> list[tuple[str, str]]:
        """(concept, requires) pairs, sorted."""
        return sorted((c.slug, p) for c in self.concepts for p in c.prerequisites)

    def order(self) -> list[str]:
        """Prerequisites first; ties by slug."""
        return topological_order([c.slug for c in self.concepts], self.edges())


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concepts: list[LibraryConcept]


def find_cycle(nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> list[str] | None:
    """The first cycle of the graph (`node -> requires`), as a closed path, or None."""
    graph: dict[str, list[str]] = {n: [] for n in nodes}
    for node, req in edges:
        graph.setdefault(node, []).append(req)
        graph.setdefault(req, [])
    for targets in graph.values():
        targets.sort()
    state: dict[str, int] = {}  # 1 on the stack, 2 done
    path: list[str] = []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        path.append(node)
        for nxt in graph[node]:
            if state.get(nxt) == 1:
                return [*path[path.index(nxt) :], nxt]
            if nxt not in state:
                found = visit(nxt)
                if found:
                    return found
        path.pop()
        state[node] = 2
        return None

    for start in sorted(graph):
        if start not in state:
            found = visit(start)
            if found:
                return found
    return None


def topological_order(
    nodes: Iterable[str],
    edges: Iterable[tuple[str, str]],
    key: Callable[[str], Any] | None = None,
) -> list[str]:
    """Prerequisites before the nodes that need them; ties broken by `key` (the node itself
    by default). Raises `LibraryError` on a cycle."""
    sort_key: Callable[[str], Any] = key or (lambda n: n)
    needs: dict[str, set[str]] = {n: set() for n in nodes}
    users: dict[str, set[str]] = {n: set() for n in needs}
    for node, req in edges:
        needs.setdefault(node, set()).add(req)
        users.setdefault(req, set()).add(node)
        needs.setdefault(req, set())
        users.setdefault(node, set())
    heap = [(sort_key(n), n) for n, reqs in needs.items() if not reqs]
    heapq.heapify(heap)
    remaining = {n: len(reqs) for n, reqs in needs.items()}
    out: list[str] = []
    while heap:
        _, node = heapq.heappop(heap)
        out.append(node)
        for user in sorted(users[node]):
            remaining[user] -= 1
            if remaining[user] == 0:
                heapq.heappush(heap, (sort_key(user), user))
    if len(out) != len(needs):
        cycle = find_cycle(needs, ((n, r) for n, reqs in needs.items() for r in reqs))
        raise LibraryError(f"prerequisite cycle: {' -> '.join(cycle or [])}")
    return out


def parse_library(raw: Mapping[str, Any] | None, *, sha256: str) -> Library:
    """Validate a parsed library file (module docstring)."""
    try:
        parsed = _File.model_validate(raw if raw is not None else {})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise LibraryError(f"concept library: {first['loc']}: {first['msg']}") from exc
    seen: set[str] = set()
    for concept in parsed.concepts:
        if concept.slug in seen:
            raise LibraryError(f"concept library: duplicate slug {concept.slug!r}")
        seen.add(concept.slug)
    for concept in parsed.concepts:
        for req in concept.prerequisites:
            if req == concept.slug:
                raise LibraryError(f"concept {concept.slug!r} requires itself")
            if req not in seen:
                raise LibraryError(f"concept {concept.slug!r} requires unknown concept {req!r}")
        if len(set(concept.prerequisites)) != len(concept.prerequisites):
            raise LibraryError(f"concept {concept.slug!r} lists a prerequisite twice")
    concepts = tuple(sorted(parsed.concepts, key=lambda c: c.slug))
    edges = [(c.slug, p) for c in concepts for p in c.prerequisites]
    cycle = find_cycle([c.slug for c in concepts], edges)
    if cycle:
        raise LibraryError(f"prerequisite cycle: {' -> '.join(cycle)}")
    return Library(concepts=concepts, sha256=sha256)


def load_library(path: Path) -> Library:
    """Read and validate `path`; its sha256 is part of every course's re-run key."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise LibraryError(f"concept library {path.name}: {exc.strerror}") from exc
    try:
        raw = yaml.safe_load(data.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise LibraryError(f"concept library {path.name}: not valid YAML") from exc
    if raw is not None and not isinstance(raw, dict):
        raise LibraryError(f"concept library {path.name}: expected a mapping")
    return parse_library(raw, sha256=hashlib.sha256(data).hexdigest())
