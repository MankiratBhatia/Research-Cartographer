"""Concept resolution: string rules, alias table, embedding merge (plan section 11.2).

`load_alias_table` reads and strictly validates `data/concept_aliases.yaml`.
`ConceptRegistry` resolves extracted labels to canonical concept keys (a concept's key is
its `label_norm`) and records what it added, so the caller can persist it.
`make_resolver` is the pure scoring entry point used by the evaluation.

Resolution of one label's norm, first match wins (cheap to expensive):

1. `exact`: the norm is a canonical of the alias file, or an existing concept;
2. `alias`: the norm is an alias in the alias file, or a learned alias (seeded from the
   database, learned from a trailing acronym such as "X (ADMM)", or from an earlier
   embedding merge);
3. `embedding`: the label's prepared base text is embedded (document mode) and compared
   by cosine with the vector of every concept whose current kind equals the item's kind.
   The nearest one (ties: the earliest created) is merged into iff the similarity is
   >= the threshold and the pair is not in the file's `never_merge`. If the nearest is
   blocked by `never_merge`, the second nearest is NOT tried: a new concept is made.
   A merge registers the label's norm as a `cluster` alias of that concept;
4. `new`: a new concept keyed by the norm, whose vector is its display label's.

The alias file always wins: its canonicals and aliases are checked before anything
else, and a learned alias is never registered over a file entry. A label with an empty
norm is dropped and counted, never a concept.

Vectors: one per concept, the embedding of its display label (for an alias-file concept,
the file's spelling), computed once and never updated by a merge. Items are compared
with concept vectors only, never with aliases or other merged labels, so merges cannot
chain or drift (A ~ B and B ~ C does not pull C into A's concept).

Kind: identity is kind-agnostic (one concept per norm), but a merge stays within a kind.
The kind used by the embedding-merge filter is, for a concept seeded with a stored kind,
that stored kind for the whole lifetime of the registry (this batch's mentions never
change it); for a concept created in this registry (new, or materialised from the alias
file), the plurality kind of the mentions resolved to it so far (ties: the earlier kind in
`ConceptKind` declaration order). `kind()` and `ConceptRecord.kind` report the plurality of
this registry's mentions (the stored kind while there are none); `mention_counts` is the
raw count. A kind mismatch can only miss a merge, never make one.

What is order-dependent within a batch, and why:
- every embedding decision, because the candidates are the concepts that exist (and
  their current kinds) when the item is reached; items are processed in the given order;
- the display label, and so the vector, of a new concept is its first-seen label;
- the first mention of a new concept is `new`, later ones `exact`;
- when two trailing acronyms in a batch name different concepts, the first one wins;
- the order of `new_concepts` / `new_aliases`.
Exact and alias decisions do not depend on order. Acronyms are learned from the whole
batch before any label is resolved, so "ADMM" resolves the same whether it appears before
or after "... (ADMM)"; if "ADMM" comes first it decides its long form's concept (stage
`embedding` or `new`) on the long form's text.

Dependency rule: pure and in memory. May import `app.graph.*`, `app.config` and enums
from `app.storage.models`; the embedder is injected (`ConceptEmbedder`). No session,
repository, LLM or network.
"""

from __future__ import annotations

import enum
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import yaml

from app.config import get_settings
from app.graph.normalise import (
    fold_case,
    normalise_label,
    prepare,
    split_parenthetical,
    tokenise,
)
from app.storage.models import AliasSource, ConceptKind

ALIAS_FILE_VERSION = 1
_TOP_LEVEL_KEYS = frozenset({"version", "concepts", "never_merge", "ambiguous_acronyms"})

# Words that may be skipped when matching an acronym against its long form
# ("alternating direction method of multipliers" -> ADMM).
_SKIPPABLE_WORDS = frozenset(
    {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "the", "to", "via", "with"}
)
# Short English words that a learned acronym must never become ("Interconnected Fusion
# (IF)" would otherwise make every later "if" a concept alias).
_COMMON_WORDS = frozenset(
    {
        "am", "an", "as", "at", "be", "by", "do", "go", "he", "if", "in", "is", "it", "me",
        "my", "no", "of", "on", "or", "so", "to", "up", "us", "we", "all", "and", "any",
        "are", "but", "can", "for", "has", "its", "not", "one", "our", "the", "two", "was",
        "who", "why", "you", "ours", "this", "that", "with",
    }
)  # fmt: skip


class AliasTableError(ValueError):
    """The alias file is malformed; the message names the offending entry."""


class SeedError(ValueError):
    """Seeded concepts or aliases are inconsistent with each other."""


class Stage(enum.StrEnum):
    EXACT = "exact"
    ALIAS = "alias"
    EMBEDDING = "embedding"
    NEW = "new"
    DROPPED = "dropped"  # empty norm: no concept


class AcronymOutcome(enum.StrEnum):
    LEARNED = "learned"
    KNOWN = "known"  # already resolves to the same concept
    NOT_INITIALISM = "not_initialism"
    BLOCKED = "blocked"  # listed as ambiguous, or a common English word
    CONFLICT = "conflict"  # already names a different concept


@dataclass(frozen=True)
class AliasTable:
    """The validated alias file, entirely in normalised form."""

    canonicals: Mapping[str, str]  # canonical norm -> display label (file spelling)
    aliases: Mapping[str, str]  # alias norm -> canonical norm
    never_merge: frozenset[tuple[str, str]]  # sorted pairs of resolved keys
    ambiguous: frozenset[str]  # acronym norms never learned from data

    def resolve(self, norm: str) -> str | None:
        """The canonical key for `norm` under the file alone, or None."""
        if norm in self.canonicals:
            return norm
        return self.aliases.get(norm)

    def aliases_of(self, key: str) -> tuple[str, ...]:
        return tuple(a for a, k in self.aliases.items() if k == key)

    def is_never_merge(self, key_a: str, key_b: str) -> bool:
        """True when the file says these two concept keys must stay apart."""
        return tuple(sorted((key_a, key_b))) in self.never_merge


EMPTY_ALIAS_TABLE = AliasTable({}, {}, frozenset(), frozenset())


class ConceptEmbedder(Protocol):
    """Embeds texts as `(len(texts), dim)` float32 unit rows; `app.ml.embedder.Embedder`."""

    def encode(self, texts: Sequence[str]) -> np.ndarray: ...


@dataclass(frozen=True)
class SeedConcept:
    """An existing concept (from storage). A missing vector is computed from `display`."""

    key: str  # label_norm
    display: str  # canonical_label
    kind: ConceptKind
    vector: np.ndarray | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ConceptRecord:
    """A concept this registry created, as of when it was read."""

    key: str  # label_norm
    display: str  # canonical_label
    kind: ConceptKind  # current plurality kind
    kind_counts: Mapping[ConceptKind, int]  # mentions resolved to it in this registry
    vector: np.ndarray = field(compare=False, repr=False)  # float32, unit length


@dataclass(frozen=True)
class AliasRecord:
    alias_norm: str
    key: str  # label_norm of the concept it points to
    source: AliasSource


@dataclass(frozen=True)
class SeedConflict:
    """A seeded row that the alias file overrides (non-fatal; the caller may repair it)."""

    norm: str
    reason: str


@dataclass(frozen=True)
class Resolution:
    label: str
    kind: ConceptKind
    norm: str  # the label's own norm ("" when dropped)
    key: str | None  # the concept's label_norm; None when dropped
    display: str | None
    stage: Stage
    similarity: float | None = None  # cosine to the merged concept; `embedding` stage only


class Resolver(Protocol):
    """The evaluation's scoring contract (see `make_resolver`)."""

    def __call__(
        self, items: Sequence[tuple[str, str]], *, threshold: float
    ) -> list[Resolution]: ...


@dataclass(frozen=True)
class BatchResult:
    resolutions: tuple[Resolution, ...]  # aligned with the input items
    stage_counts: Mapping[Stage, int]
    acronym_counts: Mapping[AcronymOutcome, int]

    @property
    def dropped(self) -> int:
        return self.stage_counts.get(Stage.DROPPED, 0)


# --------------------------------------------------------------------------------------
# Loading the alias file
# --------------------------------------------------------------------------------------


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys instead of keeping the last."""


def _construct_mapping(loader: _StrictLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    seen: set[Any] = set()
    for key_node, _value in node.value:
        key = loader.construct_object(key_node)
        if key in seen:
            raise AliasTableError(f"duplicate key {key!r} (line {key_node.start_mark.line + 1})")
        seen.add(key)
    return loader.construct_mapping(node)


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping,
)


def load_alias_table(path: Path | None = None) -> AliasTable:
    """Read and validate the alias file (default: `Settings.concept_aliases_path`)."""
    file = path or get_settings().concept_aliases_path
    text = file.read_text(encoding="utf-8")
    try:
        raw = yaml.load(text, Loader=_StrictLoader)  # noqa: S506 - a SafeLoader subclass
    except yaml.YAMLError as exc:
        raise AliasTableError(f"{file}: not valid YAML: {exc}") from exc
    return parse_alias_table(raw)


def _label(value: object, where: str) -> str:
    """A label must be a YAML string (not a number, bool or null) with a non-empty norm."""
    if not isinstance(value, str):
        raise AliasTableError(f"{where}: {value!r} is not a string")
    if split_parenthetical(value)[1] is not None:
        raise AliasTableError(f"{where}: {value!r} ends with a parenthetical short form")
    norm = normalise_label(value)
    if not norm:
        raise AliasTableError(f"{where}: {value!r} has an empty normalised form")
    return norm


def parse_alias_table(raw: object) -> AliasTable:
    """Validate parsed YAML. Every failure names the entry that caused it."""
    if not isinstance(raw, dict):
        raise AliasTableError("the alias file must be a mapping")
    unknown = set(raw) - _TOP_LEVEL_KEYS
    if unknown:
        raise AliasTableError(f"unknown top-level keys: {sorted(map(str, unknown))}")
    if raw.get("version") != ALIAS_FILE_VERSION:
        raise AliasTableError(f"version must be {ALIAS_FILE_VERSION}, got {raw.get('version')!r}")

    concepts = raw.get("concepts")
    if not isinstance(concepts, dict):
        raise AliasTableError("'concepts' must be a mapping of canonical label -> aliases")

    canonicals: dict[str, str] = {}
    canonical_source: dict[str, str] = {}
    for label, _ in concepts.items():
        norm = _label(label, "canonical")
        if norm in canonicals:
            raise AliasTableError(
                f"canonical {label!r}: same norm {norm!r} as canonical {canonical_source[norm]!r}"
            )
        canonicals[norm] = prepare(str(label))
        canonical_source[norm] = str(label)

    aliases: dict[str, str] = {}
    alias_source: dict[str, str] = {}
    for label, values in concepts.items():
        key = normalise_label(label)
        if values is None:
            values = []
        if not isinstance(values, list):
            raise AliasTableError(f"canonical {label!r}: aliases must be a list")
        for value in values:
            norm = _label(value, f"alias of {label!r}")
            if norm == key:
                raise AliasTableError(
                    f"alias {value!r} of {label!r}: redundant, same norm {norm!r}"
                )
            if norm in canonicals:
                raise AliasTableError(
                    f"alias {value!r} of {label!r}: is canonical "
                    f"{canonical_source[norm]!r} (no chains)"
                )
            if norm in aliases:
                raise AliasTableError(
                    f"alias {value!r} of {label!r}: norm {norm!r} already an alias "
                    f"({alias_source[norm]!r} of {canonicals[aliases[norm]]!r})"
                )
            aliases[norm] = key
            alias_source[norm] = str(value)

    def file_key(norm: str) -> str:
        return aliases.get(norm, norm)

    never_merge: set[tuple[str, str]] = set()
    pairs = raw.get("never_merge") or []
    if not isinstance(pairs, list):
        raise AliasTableError("'never_merge' must be a list of label pairs")
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise AliasTableError(f"never_merge entry {pair!r}: must be a pair of labels")
        a, b = (_label(x, f"never_merge {pair!r}") for x in pair)
        if a == b:
            raise AliasTableError(f"never_merge {pair!r}: both labels have norm {a!r}")
        ka, kb = file_key(a), file_key(b)
        if ka == kb:
            raise AliasTableError(
                f"never_merge {pair!r}: the alias table already maps both to {ka!r}"
            )
        ordered = (ka, kb) if ka < kb else (kb, ka)
        if ordered in never_merge:
            raise AliasTableError(f"never_merge {pair!r}: duplicate pair")
        never_merge.add(ordered)

    ambiguous: set[str] = set()
    acronyms = raw.get("ambiguous_acronyms") or []
    if not isinstance(acronyms, list):
        raise AliasTableError("'ambiguous_acronyms' must be a list")
    for value in acronyms:
        norm = _label(value, "ambiguous_acronyms")
        if norm in ambiguous:
            raise AliasTableError(f"ambiguous acronym {value!r}: duplicate norm {norm!r}")
        if norm in canonicals or norm in aliases:
            raise AliasTableError(
                f"ambiguous acronym {value!r}: also mapped in 'concepts' (to "
                f"{canonicals[file_key(norm)]!r})"
            )
        ambiguous.add(norm)

    return AliasTable(
        canonicals=canonicals,
        aliases=aliases,
        never_merge=frozenset(never_merge),
        ambiguous=frozenset(ambiguous),
    )


# --------------------------------------------------------------------------------------
# Acronym rule
# --------------------------------------------------------------------------------------


def is_initialism(short: str, base: str) -> bool:
    """True when `short` is an initialism of `base`.

    The rule: `short` is letters only (an optional plural "s" after an upper-case
    letter is ignored: "LLMs"). Its letters, case-insensitively, must be the initials
    of the whitespace-separated words of `base`, in order and using every word, where
    each word contributes either its first letter or the first letters of each of its
    hyphen/slash parts ("Fusion-Guided" gives "f" or "fg"), and the words "of", "and",
    "the", "a", "for", ... may be skipped ("method of multipliers" -> "mm" or "mom").
    So "ADMM", "FGIN", "sDNC", "MAP" (maximum a posteriori) and "GPT" (generative
    pre-trained transformer) pass; "(ours)", "(INF)" for a five-word name, and "(GPT-4)"
    do not.
    """
    letters = short
    if len(letters) > 2 and letters.endswith("s") and letters[-2].isupper():
        letters = letters[:-1]
    if not letters.isalpha():
        return False
    target = letters.lower()
    words: list[tuple[set[str], bool]] = []
    for word in base.split():
        parts = tokenise(fold_case(word))
        if not parts:
            continue
        options = {parts[0][0], "".join(p[0] for p in parts)}
        words.append((options, " ".join(parts) in _SKIPPABLE_WORDS))

    @cache
    def match(i: int, j: int) -> bool:
        if i == len(words):
            return j == len(target)
        options, skippable = words[i]
        if skippable and match(i + 1, j):
            return True
        return any(target.startswith(o, j) and match(i + 1, j + len(o)) for o in options)

    return bool(words) and match(0, 0)


# --------------------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------------------

_KIND_ORDER: dict[ConceptKind, int] = {kind: i for i, kind in enumerate(ConceptKind)}


@dataclass
class _Concept:
    key: str
    display: str
    row: int  # index into the vector matrix; also the creation order
    stored_kind: ConceptKind | None  # seeded concepts only
    counts: Counter[ConceptKind] = field(default_factory=Counter)

    def kind(self) -> ConceptKind | None:
        """Plurality kind of the mentions so far (ties: declaration order), else stored."""
        if not self.counts:
            return self.stored_kind
        return min(self.counts, key=lambda k: (-self.counts[k], _KIND_ORDER[k]))

    def merge_kind(self) -> ConceptKind | None:
        """The kind the embedding-merge filter uses: stored kind if seeded, else plurality."""
        return self.stored_kind if self.stored_kind is not None else self.kind()


def _unit_rows(vectors: np.ndarray, expected_rows: int) -> np.ndarray:
    array = np.asarray(vectors, dtype=np.float64)
    if array.ndim != 2 or array.shape[0] != expected_rows or array.shape[1] == 0:
        raise ValueError(f"embedder returned shape {array.shape}, expected ({expected_rows}, dim)")
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    return np.asarray(array / np.where(norms == 0.0, 1.0, norms), dtype=np.float32)


def default_merge_threshold() -> float:
    return get_settings().concept_merge_threshold


def _check_threshold(threshold: float) -> float:
    if not 0.0 < threshold <= 1.0:
        raise ValueError(f"threshold must be in (0, 1], got {threshold!r}")
    return float(threshold)


class ConceptRegistry:
    """In-memory concepts and aliases, seeded from storage, extended by `resolve_all`.

    `concepts` and `aliases` seed what already exists (the database). Seeded rows must be
    consistent among themselves (`SeedError` otherwise); a seeded row that the alias file
    overrides is kept out of resolution and reported in `seed_conflicts`. A seeded
    concept without a vector gets one computed from its display label here.
    """

    def __init__(
        self,
        table: AliasTable,
        embedder: ConceptEmbedder,
        *,
        concepts: Iterable[SeedConcept] = (),
        aliases: Iterable[AliasRecord] = (),
    ) -> None:
        self._table = table
        self._embedder = embedder
        self._concepts: dict[str, _Concept] = {}
        self._rows: list[_Concept] = []
        self._matrix = np.zeros((0, 0), dtype=np.float32)
        self._kind_index = np.zeros(0, dtype=np.int16)  # current kind per row, -1 = none
        self._text_vectors: dict[str, np.ndarray] = {}
        self._learned: dict[str, str] = {}  # alias norm -> key (not from the file)
        self._present: set[tuple[str, str]] = set()  # (alias norm, key) already stored
        self._added_aliases: dict[str, AliasRecord] = {}  # alias norm -> record
        self._new_keys: list[str] = []
        self._computed: list[str] = []  # keys whose vector was computed here
        self._definitions: dict[str, str] = {}  # acronym target norm -> long-form text
        self._conflicts: list[SeedConflict] = []
        self._seed(list(concepts), list(aliases))

    # ---- vectors ----------------------------------------------------------------------

    def _encode(self, texts: Iterable[str]) -> None:
        """Embed the texts not embedded yet, in one call, in first-seen order."""
        missing = [t for t in dict.fromkeys(texts) if t not in self._text_vectors]
        if not missing:
            return
        rows = _unit_rows(self._embedder.encode(missing), len(missing))
        for text, vector in zip(missing, rows, strict=True):
            self._text_vectors[text] = vector

    def _vector(self, text: str) -> np.ndarray:
        self._encode([text])
        return self._text_vectors[text]

    def _add_row(self, concept: _Concept, vector: np.ndarray) -> None:
        vector = np.asarray(vector, dtype=np.float32).reshape(-1)
        if self._matrix.shape[1] == 0:
            self._matrix = np.zeros((16, vector.shape[0]), dtype=np.float32)
            self._kind_index = np.full(16, -1, dtype=np.int16)
        if vector.shape[0] != self._matrix.shape[1]:
            raise ValueError(
                f"vector for {concept.key!r} has dimension {vector.shape[0]}, "
                f"expected {self._matrix.shape[1]}"
            )
        if concept.row >= self._matrix.shape[0]:
            grow = self._matrix.shape[0]
            self._matrix = np.vstack([self._matrix, np.zeros_like(self._matrix[:grow])])
            self._kind_index = np.concatenate([self._kind_index, np.full(grow, -1, np.int16)])
        self._matrix[concept.row] = vector
        self._sync_kind(concept)

    def _sync_kind(self, concept: _Concept) -> None:
        kind = concept.merge_kind()
        self._kind_index[concept.row] = -1 if kind is None else _KIND_ORDER[kind]

    def _create(
        self, key: str, display: str, vector: np.ndarray, stored_kind: ConceptKind | None
    ) -> _Concept:
        concept = _Concept(key, display, len(self._rows), stored_kind)
        self._concepts[key] = concept
        self._rows.append(concept)
        self._add_row(concept, vector)
        return concept

    # ---- seeding ----------------------------------------------------------------------

    def _seed(self, concepts: list[SeedConcept], aliases: list[AliasRecord]) -> None:
        keys: set[str] = set()
        for c in concepts:
            if not c.key or normalise_label(c.key) != c.key:
                raise SeedError(f"concept key {c.key!r} is not a normalised label")
            if c.key in keys:
                raise SeedError(f"concept key {c.key!r} seeded twice")
            keys.add(c.key)
        displays = {c.key: self._table.canonicals.get(c.key, c.display) for c in concepts}
        self._encode(displays[c.key] for c in concepts if c.vector is None)
        for c in concepts:
            if c.vector is None:
                vector = self._text_vectors[displays[c.key]]
                self._computed.append(c.key)
            else:
                vector = _unit_rows(np.asarray(c.vector).reshape(1, -1), 1)[0]
            self._create(c.key, displays[c.key], vector, c.kind)
            file_key = self._table.aliases.get(c.key)
            if file_key is not None:
                self._conflicts.append(
                    SeedConflict(c.key, f"concept is an alias of {file_key!r} in the alias file")
                )
        seen: set[str] = set()
        for a in aliases:
            if not a.alias_norm or normalise_label(a.alias_norm) != a.alias_norm:
                raise SeedError(f"alias {a.alias_norm!r} is not a normalised label")
            if a.alias_norm in seen:
                raise SeedError(f"alias {a.alias_norm!r} seeded twice")
            seen.add(a.alias_norm)
            if a.key not in self._concepts:
                raise SeedError(f"alias {a.alias_norm!r} points to unknown concept {a.key!r}")
            if a.alias_norm in self._concepts:
                raise SeedError(f"alias {a.alias_norm!r} is also a concept key")
            file_key = self._table.resolve(a.alias_norm)
            if file_key is not None:
                if file_key == a.key:
                    self._present.add((a.alias_norm, a.key))
                else:
                    self._conflicts.append(
                        SeedConflict(
                            a.alias_norm, f"alias of {a.key!r}, but {file_key!r} in the alias file"
                        )
                    )
                continue
            if a.source is AliasSource.SEED:
                self._conflicts.append(
                    SeedConflict(a.alias_norm, "seed alias no longer in the alias file")
                )
                continue
            self._learned[a.alias_norm] = a.key
            self._present.add((a.alias_norm, a.key))

    # ---- what was added (for the caller to persist) -----------------------------------

    @property
    def new_concepts(self) -> tuple[ConceptRecord, ...]:
        """Concepts created here, in creation order, with their current kind and vector."""
        return tuple(self._record(self._concepts[k]) for k in self._new_keys)

    @property
    def new_aliases(self) -> tuple[AliasRecord, ...]:
        return tuple(self._added_aliases.values())

    @property
    def computed_vectors(self) -> Mapping[str, np.ndarray]:
        """Every vector computed here (new concepts, and seeded ones that had none)."""
        return {k: self._matrix[self._concepts[k].row].copy() for k in self._computed}

    @property
    def mention_counts(self) -> Mapping[str, Mapping[ConceptKind, int]]:
        """Kind counts of the mentions resolved here, per concept key (seeded or new)."""
        return {c.key: dict(c.counts) for c in self._rows if c.counts}

    @property
    def seed_conflicts(self) -> tuple[SeedConflict, ...]:
        return tuple(self._conflicts)

    @property
    def table(self) -> AliasTable:
        return self._table

    def display(self, key: str) -> str:
        return self._concepts[key].display

    def kind(self, key: str) -> ConceptKind | None:
        return self._concepts[key].kind()

    def _record(self, c: _Concept) -> ConceptRecord:
        kind = c.kind()
        assert kind is not None  # a created concept always has a mention
        return ConceptRecord(c.key, c.display, kind, dict(c.counts), self._matrix[c.row].copy())

    # ---- lookup -----------------------------------------------------------------------

    def _lookup(self, norm: str) -> tuple[str, Stage] | None:
        """Stages 1-2 for one norm, alias file first. Read-only."""
        if norm in self._table.canonicals:
            return norm, Stage.EXACT
        if norm in self._table.aliases:
            return self._table.aliases[norm], Stage.ALIAS
        if norm in self._concepts:
            return norm, Stage.EXACT
        if norm in self._learned:
            return self._learned[norm], Stage.ALIAS
        return None

    def _ensure_file_concept(self, key: str) -> None:
        """Materialise an alias-file concept on first use, with its file aliases."""
        if key not in self._table.canonicals:
            return
        if key not in self._concepts:
            display = self._table.canonicals[key]
            self._create(key, display, self._vector(display), None)
            self._new_keys.append(key)
            self._computed.append(key)
        for alias in self._table.aliases_of(key):
            if (alias, key) not in self._present:
                self._add_alias(alias, key, AliasSource.SEED)

    def _add_alias(self, alias: str, key: str, source: AliasSource) -> None:
        self._present.add((alias, key))
        self._added_aliases[alias] = AliasRecord(alias, key, source)
        if source is not AliasSource.SEED:
            self._learned[alias] = key

    def _repoint(self, old: str, new: str) -> None:
        """Learned aliases that point at `old` (now itself an alias) point at `new`."""
        for alias, key in list(self._learned.items()):
            if key == old:
                self._present.discard((alias, old))
                self._add_alias(alias, new, self._added_aliases[alias].source)

    # ---- acronyms ---------------------------------------------------------------------

    def _learn_acronym(self, base: str, short: str, targets: set[str]) -> AcronymOutcome:
        base_norm = normalise_label(base)
        if not is_initialism(short, base):
            return AcronymOutcome.NOT_INITIALISM
        acronym = normalise_label(short)
        if acronym in self._table.ambiguous or acronym in _COMMON_WORDS:
            return AcronymOutcome.BLOCKED
        found = self._lookup(base_norm)
        target = found[0] if found else base_norm
        existing = self._lookup(acronym)
        if existing is not None:
            return AcronymOutcome.KNOWN if existing[0] == target else AcronymOutcome.CONFLICT
        if acronym == target:
            return AcronymOutcome.KNOWN
        if acronym in targets:  # would turn an alias learned earlier into a chain
            return AcronymOutcome.CONFLICT
        targets.add(target)
        if found is None:
            self._definitions.setdefault(target, base)
        self._add_alias(acronym, target, AliasSource.CLUSTER)
        return AcronymOutcome.LEARNED

    # ---- stages 3 and 4 ---------------------------------------------------------------

    def _decide(
        self, norm: str, text: str, kind: ConceptKind, threshold: float
    ) -> tuple[str, Stage, float | None]:
        """Embedding merge, else a new concept, for a norm that stages 1-2 left open."""
        vector = self._vector(text)
        n = len(self._rows)
        if n:
            sims = self._matrix[:n].astype(np.float64) @ vector.astype(np.float64)
            sims[self._kind_index[:n] != _KIND_ORDER[kind]] = -np.inf
            best = int(np.argmax(sims))  # the first maximum: the earliest created
            similarity = float(sims[best])
            target = self._rows[best].key
            if similarity >= threshold and not self._table.is_never_merge(norm, target):
                self._add_alias(norm, target, AliasSource.CLUSTER)
                self._repoint(norm, target)
                return target, Stage.EMBEDDING, similarity
        self._create(norm, text, vector, None)
        self._new_keys.append(norm)
        self._computed.append(norm)
        return norm, Stage.NEW, None

    def _mention(self, key: str, kind: ConceptKind) -> None:
        concept = self._concepts[key]
        concept.counts[kind] += 1
        self._sync_kind(concept)

    # ---- resolution -------------------------------------------------------------------

    def resolve_all(
        self, items: Sequence[tuple[str, ConceptKind]], *, threshold: float | None = None
    ) -> BatchResult:
        """Resolve `(label, kind)` items in order. Results align with `items`.

        `threshold` is the embedding-merge cosine threshold; None means
        `Settings.concept_merge_threshold`. Pass 1 learns trailing acronyms from the
        whole batch; pass 2 resolves each item in order through stages 1-4.
        """
        limit = _check_threshold(default_merge_threshold() if threshold is None else threshold)
        prepared = [(label, kind, *split_parenthetical(label)) for label, kind in items]

        acronym_counts: Counter[AcronymOutcome] = Counter()
        targets: set[str] = set()
        for _label, _kind, base, short in prepared:
            if short is not None and normalise_label(base):
                acronym_counts[self._learn_acronym(base, short, targets)] += 1

        # Embed up front, in one call, every text stages 1-2 cannot settle now.
        wanted: list[str] = []
        for _label, _kind, base, _short in prepared:
            norm = normalise_label(base)
            match = self._lookup(norm) if norm else None
            if norm and match is None:
                wanted.append(base)
            elif match is not None and match[0] not in self._concepts:
                key = match[0]
                wanted.append(self._table.canonicals.get(key) or self._definitions[key])
        self._encode(wanted)

        resolutions: list[Resolution] = []
        for label, kind, base, _short in prepared:
            norm = normalise_label(base)
            if not norm:
                resolutions.append(Resolution(label, kind, "", None, None, Stage.DROPPED))
                continue
            similarity: float | None = None
            match = self._lookup(norm)
            if match is None:
                key, stage, similarity = self._decide(norm, base, kind, limit)
            else:
                key, stage = match
                if key in self._table.canonicals:
                    self._ensure_file_concept(key)
                elif key not in self._concepts:  # an acronym's long form, not yet decided
                    key, stage, similarity = self._decide(key, self._definitions[key], kind, limit)
            self._mention(key, kind)
            resolutions.append(
                Resolution(label, kind, norm, key, self.display(key), stage, similarity)
            )

        return BatchResult(
            resolutions=tuple(resolutions),
            stage_counts=dict(Counter(r.stage for r in resolutions)),
            acronym_counts=dict(acronym_counts),
        )


def make_resolver(table: AliasTable, embedder: ConceptEmbedder) -> Resolver:
    """The scoring contract: a pure callable over a frozen alias table and embedder.

    Every call starts from an empty concept set, converts each kind string to a
    `ConceptKind` (an unknown kind raises), and resolves the items in the given order.
    """

    def resolve(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Resolution]:
        registry = ConceptRegistry(table, embedder)
        typed = [(label, ConceptKind(kind)) for label, kind in items]
        return list(registry.resolve_all(typed, threshold=threshold).resolutions)

    return resolve
