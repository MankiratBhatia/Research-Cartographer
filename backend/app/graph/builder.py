"""Insights -> concepts and typed, provenance-carrying edges (plan section 11.1).

`mentions` lists the concept labels an insight contributes, in a fixed order (the
evaluation's contract). `build_graph` resolves them through `ConceptRegistry` (string
rules, alias table, embedding merge) and derives deduplicated edges.

Ontology (only grounded content becomes an edge):

- `method_name` -> a method concept, edge INTRODUCES;
- `techniques[]` -> technique concepts, edge USES (SURVEYS when `paper_type == survey`);
- `tasks[]` -> task concepts, edge ADDRESSES;
- `datasets[]` -> dataset concepts, edge EVALUATES_ON;
- `builds_on[]` -> BUILDS_ON, never a new concept and never the embedding stage: to
  another paper of this build whose title has the same norm, else to an existing concept
  found by exact or alias lookup (read-only), else nothing (counted as unresolved). A
  reference to the paper itself, or to the concept the same insight introduces, is a
  self-reference and is dropped. IMPROVES (same target, in addition) only for a concept
  target and only when one of that item's evidence quotes has a comparative cue
  (`COMPARATIVE_CUE`).

`problem` (a sentence), metric names, contributions, limitations and novelty_claim never
become concepts. A NULL or empty field is a dropped claim and contributes nothing; only
`ok` insights may be passed (anything else raises).

Provenance is structural: an `EdgeCandidate` or `EdgeDraft` cannot be built without an
integer `insight_id`. Edges with the same (source, target, relation) collapse to one whose
weight is the number of collapsed candidates and whose `insight_id` is the first one's.
Edge derivation is a list of `EdgeDeriver`s, each mapping one insight to typed
candidates, so a future extraction field can add a deriver without restructuring.

Concept endpoints are concept keys (`label_norm`); the pipeline maps them to ids.

Dependency rule: pure. May import `app.graph.*`, `app.config` and enums from
`app.storage.models`; no session, LLM or network (the embedder is injected).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from app.graph.concepts import (
    AcronymOutcome,
    AliasRecord,
    AliasTable,
    ConceptEmbedder,
    ConceptRecord,
    ConceptRegistry,
    Resolution,
    SeedConcept,
    SeedConflict,
    Stage,
)
from app.graph.normalise import normalise_label
from app.storage.models import (
    AliasSource,
    ConceptKind,
    InsightStatus,
    NodeType,
    PaperType,
    Relation,
)

# Comparative cues for IMPROVES, matched case-insensitively on word boundaries:
# outperform*, surpass*, exceed*, improve/improves/improved/improving on|over|upon,
# better than, superior to.
COMPARATIVE_CUE = re.compile(
    r"\b(?:outperform\w*|surpass\w*|exceed\w*|improv(?:e|es|ed|ing)\s+(?:on|over|upon)"
    r"|better\s+than|superior\s+to)\b",
    re.IGNORECASE,
)

_FIELD_KIND: tuple[tuple[str, ConceptKind], ...] = (
    ("method_name", ConceptKind.METHOD),
    ("techniques", ConceptKind.TECHNIQUE),
    ("tasks", ConceptKind.TASK),
    ("datasets", ConceptKind.DATASET),
)


class ProvenanceError(ValueError):
    """An edge without an integer insight id."""


class UnusableInsight(ValueError):
    """Only `ok` insights may be built into the graph."""


@dataclass(frozen=True)
class InsightView:
    """What the builder sees of one `ok` insight and its paper (never an ORM object)."""

    insight_id: int
    paper_id: str
    title: str
    status: InsightStatus
    paper_type: PaperType | None
    method_name: str | None
    techniques: tuple[str, ...] = ()
    tasks: tuple[str, ...] = ()
    datasets: tuple[str, ...] = ()
    builds_on: tuple[str, ...] = ()
    builds_on_quotes: tuple[tuple[str, ...], ...] = ()  # evidence quotes per builds_on[i]


@dataclass(frozen=True)
class Mention:
    label: str
    kind: ConceptKind
    paper_id: str
    insight_id: int
    field: str  # "method_name", "techniques[0]", ...


def _check_insight_id(insight_id: object) -> None:
    if not isinstance(insight_id, int) or isinstance(insight_id, bool):
        raise ProvenanceError(f"an edge needs an integer insight_id, got {insight_id!r}")


@dataclass(frozen=True)
class EdgeCandidate:
    """One edge from one insight, before deduplication."""

    src_type: NodeType
    src_id: str  # paper id
    dst_type: NodeType
    dst_id: str  # paper id, or concept key (label_norm)
    relation: Relation
    insight_id: int

    def __post_init__(self) -> None:
        _check_insight_id(self.insight_id)

    @property
    def endpoint(self) -> tuple[NodeType, str, NodeType, str, Relation]:
        return (self.src_type, self.src_id, self.dst_type, self.dst_id, self.relation)


@dataclass(frozen=True)
class EdgeDraft:
    """A deduplicated edge: `weight` candidates collapsed, provenance of the first."""

    src_type: NodeType
    src_id: str
    dst_type: NodeType
    dst_id: str
    relation: Relation
    insight_id: int
    weight: int

    def __post_init__(self) -> None:
        _check_insight_id(self.insight_id)
        if self.weight < 1:
            raise ValueError(f"edge weight must be >= 1, got {self.weight}")


@dataclass(frozen=True)
class UnresolvedReference:
    paper_id: str
    insight_id: int
    text: str


@dataclass(frozen=True)
class GraphBuild:
    mentions: tuple[Mention, ...]
    resolutions: tuple[Resolution, ...]  # aligned with `mentions`
    edges: tuple[EdgeDraft, ...]  # in first-derived order
    stage_counts: Mapping[Stage, int]
    acronym_counts: Mapping[AcronymOutcome, int]
    unresolved_builds_on: tuple[UnresolvedReference, ...]
    self_references: int
    new_concepts: tuple[ConceptRecord, ...]
    new_aliases: tuple[AliasRecord, ...]
    computed_vectors: Mapping[str, np.ndarray]
    seed_conflicts: tuple[SeedConflict, ...]

    @property
    def dropped_labels(self) -> int:
        return self.stage_counts.get(Stage.DROPPED, 0)

    @property
    def edges_by_relation(self) -> dict[Relation, int]:
        return dict(Counter(e.relation for e in self.edges))


# --------------------------------------------------------------------------------------
# Mentions
# --------------------------------------------------------------------------------------


def _check_insights(insights: Sequence[InsightView]) -> None:
    ids: set[int] = set()
    papers: set[str] = set()
    for view in insights:
        if view.status is not InsightStatus.OK:
            raise UnusableInsight(
                f"insight {view.insight_id} ({view.paper_id}) is {view.status.value}; "
                "only ok insights may be built"
            )
        _check_insight_id(view.insight_id)
        if view.insight_id in ids:
            raise ValueError(f"insight {view.insight_id} passed twice")
        if view.paper_id in papers:
            raise ValueError(f"paper {view.paper_id} has more than one insight in this build")
        if len(view.builds_on_quotes) not in (0, len(view.builds_on)):
            raise ValueError(f"insight {view.insight_id}: builds_on_quotes misaligned")
        ids.add(view.insight_id)
        papers.add(view.paper_id)


def mentions(insights: Sequence[InsightView]) -> list[Mention]:
    """Concept mentions in order: insights as given (rank order), then fields in the order
    method_name, techniques[], tasks[], datasets[]. A NULL field emits nothing."""
    _check_insights(insights)
    out: list[Mention] = []
    for view in insights:
        for name, kind in _FIELD_KIND:
            value = getattr(view, name)
            if value is None:
                continue
            if isinstance(value, str):
                out.append(Mention(value, kind, view.paper_id, view.insight_id, name))
                continue
            for index, label in enumerate(value):
                out.append(Mention(label, kind, view.paper_id, view.insight_id, f"{name}[{index}]"))
    return out


# --------------------------------------------------------------------------------------
# Edge derivation
# --------------------------------------------------------------------------------------


class ReadOnlyLookup:
    """Exact and alias lookup (stages 1-2) after resolution; never creates anything.

    Mirrors `ConceptRegistry`'s order: file canonical, file alias, concept, learned alias.
    Learned aliases are the seeded non-`seed` ones, overridden by this build's aliases.
    """

    def __init__(
        self,
        table: AliasTable,
        concept_keys: Iterable[str],
        aliases: Iterable[AliasRecord],
        new_aliases: Iterable[AliasRecord],
    ) -> None:
        self._table = table
        self._concepts = frozenset(concept_keys)
        self._learned = {a.alias_norm: a.key for a in aliases if a.source is not AliasSource.SEED}
        self._learned.update({a.alias_norm: a.key for a in new_aliases})

    def find(self, norm: str) -> str | None:
        """The key of an existing concept for `norm`, or None."""
        if not norm:
            return None
        key = self._table.resolve(norm)
        if key is None and norm in self._concepts:
            key = norm
        if key is None:
            key = self._learned.get(norm)
        return key if key in self._concepts else None


@dataclass
class InsightContext:
    """Everything a deriver may use for one insight."""

    view: InsightView
    concept_keys: Mapping[str, str | None]  # mention field -> resolved key (None: dropped)
    lookup: ReadOnlyLookup
    titles: Mapping[str, tuple[str, ...]]  # title norm -> paper ids, in build order
    unresolved: list[UnresolvedReference] = field(default_factory=list)
    self_references: int = 0


EdgeDeriver = Callable[[InsightContext], Iterable[EdgeCandidate]]


def _paper_to_concept(view: InsightView, key: str, relation: Relation) -> EdgeCandidate:
    return EdgeCandidate(
        NodeType.PAPER, view.paper_id, NodeType.CONCEPT, key, relation, view.insight_id
    )


def concept_edges(ctx: InsightContext) -> Iterable[EdgeCandidate]:
    """INTRODUCES / USES (or SURVEYS) / ADDRESSES / EVALUATES_ON from resolved mentions."""
    view = ctx.view
    uses = Relation.SURVEYS if view.paper_type is PaperType.SURVEY else Relation.USES
    relation_of = {
        "method_name": Relation.INTRODUCES,
        "techniques": uses,
        "tasks": Relation.ADDRESSES,
        "datasets": Relation.EVALUATES_ON,
    }
    for name, key in ctx.concept_keys.items():
        if key is not None:
            yield _paper_to_concept(view, key, relation_of[name.split("[", 1)[0]])


def builds_on_edges(ctx: InsightContext) -> Iterable[EdgeCandidate]:
    """BUILDS_ON to a paper (title match) or an existing concept; IMPROVES on a cue."""
    view = ctx.view
    introduced = ctx.concept_keys.get("method_name")
    for index, text in enumerate(view.builds_on):
        norm = normalise_label(text)
        papers = ctx.titles.get(norm, ()) if norm else ()
        if papers:
            others = [p for p in papers if p != view.paper_id]
            if not others:
                ctx.self_references += 1
                continue
            paper = others[0]
            yield EdgeCandidate(
                NodeType.PAPER,
                view.paper_id,
                NodeType.PAPER,
                paper,
                Relation.BUILDS_ON,
                view.insight_id,
            )
            continue
        key = ctx.lookup.find(norm)
        if key is None:
            ctx.unresolved.append(UnresolvedReference(view.paper_id, view.insight_id, text))
            continue
        if key == introduced:
            ctx.self_references += 1
            continue
        yield _paper_to_concept(view, key, Relation.BUILDS_ON)
        quotes = view.builds_on_quotes[index] if view.builds_on_quotes else ()
        if any(COMPARATIVE_CUE.search(q) for q in quotes):
            yield _paper_to_concept(view, key, Relation.IMPROVES)


DEFAULT_DERIVERS: tuple[EdgeDeriver, ...] = (concept_edges, builds_on_edges)


def dedupe(candidates: Iterable[EdgeCandidate]) -> list[EdgeDraft]:
    """Collapse same-endpoint candidates: weight = count, provenance = the first."""
    first: dict[tuple[NodeType, str, NodeType, str, Relation], EdgeCandidate] = {}
    weight: Counter[tuple[NodeType, str, NodeType, str, Relation]] = Counter()
    for c in candidates:
        first.setdefault(c.endpoint, c)
        weight[c.endpoint] += 1
    return [
        EdgeDraft(c.src_type, c.src_id, c.dst_type, c.dst_id, c.relation, c.insight_id, weight[k])
        for k, c in first.items()
    ]


# --------------------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------------------


def build_graph(
    insights: Sequence[InsightView],
    *,
    table: AliasTable,
    embedder: ConceptEmbedder,
    concepts: Sequence[SeedConcept] = (),
    aliases: Sequence[AliasRecord] = (),
    threshold: float | None = None,
    derivers: Sequence[EdgeDeriver] = DEFAULT_DERIVERS,
) -> GraphBuild:
    """Resolve every mention of `insights` (in order) and derive deduplicated edges.

    `concepts` / `aliases` seed the existing graph; `threshold` None means
    `Settings.concept_merge_threshold`.
    """
    found = mentions(insights)
    registry = ConceptRegistry(table, embedder, concepts=concepts, aliases=aliases)
    batch = registry.resolve_all([(m.label, m.kind) for m in found], threshold=threshold)

    keys_by_insight: dict[int, dict[str, str | None]] = {v.insight_id: {} for v in insights}
    for mention, resolution in zip(found, batch.resolutions, strict=True):
        keys_by_insight[mention.insight_id][mention.field] = resolution.key

    lookup = ReadOnlyLookup(
        table,
        [c.key for c in concepts] + [c.key for c in registry.new_concepts],
        aliases,
        registry.new_aliases,
    )
    titles: dict[str, tuple[str, ...]] = {}
    for view in insights:
        norm = normalise_label(view.title)
        if norm:
            titles[norm] = (*titles.get(norm, ()), view.paper_id)

    candidates: list[EdgeCandidate] = []
    unresolved: list[UnresolvedReference] = []
    self_references = 0
    for view in insights:
        ctx = InsightContext(view, keys_by_insight[view.insight_id], lookup, titles)
        for derive in derivers:
            candidates.extend(derive(ctx))
        unresolved.extend(ctx.unresolved)
        self_references += ctx.self_references

    return GraphBuild(
        mentions=tuple(found),
        resolutions=batch.resolutions,
        edges=tuple(dedupe(candidates)),
        stage_counts=batch.stage_counts,
        acronym_counts=batch.acronym_counts,
        unresolved_builds_on=tuple(unresolved),
        self_references=self_references,
        new_concepts=registry.new_concepts,
        new_aliases=registry.new_aliases,
        computed_vectors=registry.computed_vectors,
        seed_conflicts=registry.seed_conflicts,
    )
