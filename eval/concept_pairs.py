"""Phase 5 pair builder: SciCo pairs, SciREX negatives, acronym pairs and cross-kind traps.

Implements `docs/EVALUATION_PROTOCOL_PHASE_5.md` sections 3, 4.2 to 4.6, 5, 6 and 8. Everything
here is fixed by the protocol before any SciCo data is seen; a change is a logged deviation.

Pure functions over rows already loaded from disk, so they are tested on synthetic data. Nothing
here runs the merger: pairs are built (and frozen) before the merger sees them, and
`eval/merge_eval.py` scores them through the resolver contract.

Two facts about SciCo cannot be known before the data is downloaded (protocol section 4.2), so
the builder refuses to run until they are supplied explicitly: whether a mention's `end` is
inclusive, and whether mentions carry a type. `format_report` prints what is needed to decide
them, on the train split, before any pair is built.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sqlite3
import sys
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingestion.acronyms import find_definitions  # noqa: E402
from eval.scirex import salient_types  # noqa: E402

SEED = 20261113
DEFAULT_KIND = "method"  # SciCo without mention types (section 4.5) and acronym pairs (section 6)
# Section 4.2's format checks on the SciCo train split, 2026-11-13 (deviation log, section 17):
# 483 mentions have start == end, so `end` is inclusive; no per-mention type field exists.
SCICO_END_INCLUSIVE = True
SCICO_TYPES_FIELD: str | None = None
FORMAT_SAMPLE = 20

# Section 4.4, rule 1: a key is generic if every one of its words is in this list.
_GENERIC = (
    "a an the it its this that these those they them their we our which such both other "
    "same above following one ones new novel proposed existing previous method methods "
    "approach approaches model models task tasks technique techniques system systems "
    "framework frameworks algorithm algorithms problem problems work paper"
)
GENERIC_WORDS = frozenset(_GENERIC.split())

# Section 4.3: the only detokenisation rules.
NO_SPACE_BEFORE = frozenset((",", ".", ";", ":", ")", "]", "'s", "n't", "-", "/"))
NO_SPACE_AFTER = frozenset(("(", "[", "-", "/"))

# Section 5: SciREX types and the kinds they are passed as. `Metric` has no concept kind.
SCIREX_KINDS = {"Method": "method", "Task": "task", "Material": "dataset"}
# Section 5, rule 2's first clause (same base before the first `_`). The format check of
# 2026-11-13 (deviation log, section 17) found that `_` mostly stands for a space inside one name
# ("3D_Face_Reconstruction", "Average_PSNR"), so the convention does not hold and, as
# pre-registered, only the prefix clause is used.
UNDERSCORE_BASE_RULE = False

# Section 8: cross-kind traps are labels of different kinds at least this similar.
TRAP_MIN_JACCARD = 0.5

Gold = Literal["positive", "negative"]


class PairFormatError(ValueError):
    """A row does not have the documented fields, or a required format decision is missing."""


# --------------------------------------------------------------------------- labels


def label_key(text: str) -> str:
    """Section 3: NFKC, case folding, whitespace collapsed. Deliberately weaker than the
    application's normaliser and independent of it."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def detokenise(tokens: Sequence[str]) -> str:
    out: list[str] = []
    previous: str | None = None
    for token in tokens:
        if out and token not in NO_SPACE_BEFORE and previous not in NO_SPACE_AFTER:
            out.append(" ")
        out.append(token)
        previous = token
    return "".join(out)


def words(key: str) -> list[str]:
    return re.findall(r"[^\W_]+", key)


def is_generic(key: str) -> bool:
    if len(key) <= 1 or not any(c.isalpha() for c in key):
        return True
    return all(w in GENERIC_WORDS for w in words(key))


def trigrams(key: str) -> frozenset[str]:
    padded = f"  {key} "
    return frozenset(padded[i : i + 3] for i in range(len(padded) - 2))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


# ------------------------------------------------------------------------ structures


@dataclass(frozen=True)
class Item:
    label: str  # passed to the resolver
    kind: str
    key: str  # the evaluator's label key


@dataclass(frozen=True)
class Pair:
    a: int  # indexes into the unit's items, a < b
    b: int
    gold: Gold
    tags: tuple[str, ...] = ()  # "hierarchical", "variant", "cross_kind", "conflicting"


@dataclass(frozen=True)
class Unit:
    """A bootstrap unit: a SciCo topic, a SciREX document or a development pool."""

    unit_id: str
    items: tuple[Item, ...]  # in the fixed topic-batch order
    pairs: tuple[Pair, ...]
    tags: tuple[str, ...] = ()  # e.g. "hard_20"
    # Section 4.6: distinct surface forms under one key, for trivial-pair recall.
    variants: tuple[tuple[Item, Item], ...] = ()


@dataclass
class BuildCounts:
    units: int = 0
    mentions: int = 0
    keys: int = 0
    dropped_generic: int = 0
    dropped_context_dependent: int = 0
    dropped_other: dict[str, int] = field(default_factory=dict)
    kept_keys: int = 0
    pairs: int = 0
    positives: int = 0

    def drop(self, reason: str, n: int = 1) -> None:
        self.dropped_other[reason] = self.dropped_other.get(reason, 0) + n

    def add(self, unit: Unit) -> None:
        self.units += 1
        self.kept_keys += len(unit.items)
        self.pairs += len(unit.pairs)
        self.positives += sum(p.gold == "positive" for p in unit.pairs)


def units_sha256(units: Sequence[Unit]) -> str:
    """The digest recorded when a pair file is frozen (section 4.6)."""
    payload = json.dumps([asdict(u) for u in units], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_units(units: Sequence[Unit], path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(u) for u in units], ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return units_sha256(units)


def read_units(path: Path) -> list[Unit]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [
        Unit(
            unit_id=u["unit_id"],
            items=tuple(Item(**i) for i in u["items"]),
            pairs=tuple(Pair(p["a"], p["b"], p["gold"], tuple(p["tags"])) for p in u["pairs"]),
            tags=tuple(u["tags"]),
            variants=tuple((Item(**a), Item(**b)) for a, b in u["variants"]),
        )
        for u in raw
    ]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


# ---------------------------------------------------------------------------- SciCo


def _descendants(relations: Iterable[Sequence[Any]]) -> dict[Any, set[Any]]:
    children: dict[Any, set[Any]] = {}
    for relation in relations:
        parent, child = relation[0], relation[1]
        children.setdefault(parent, set()).add(child)
    closure: dict[Any, set[Any]] = {}
    for start in children:
        seen: set[Any] = set()
        stack = list(children[start])
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            stack.extend(children.get(node, ()))
        closure[start] = seen
    return closure


def scico_unit(
    row: Mapping[str, Any],
    *,
    end_inclusive: bool,
    mention_types: Sequence[str] | None = None,
    counts: BuildCounts | None = None,
) -> Unit:
    """One SciCo topic as a unit (sections 4.3 to 4.6). `mention_types`, parallel to
    `row["mentions"]`, is given only if the data carries types (section 4.2, check 3)."""
    for name in ("id", "tokens", "mentions", "relations"):
        if name not in row:
            raise PairFormatError(f"SciCo topic is missing '{name}'")
    mentions = row["mentions"]
    if mention_types is not None and len(mention_types) != len(mentions):
        raise PairFormatError("mention_types must be parallel to mentions")
    counts = counts if counts is not None else BuildCounts()

    forms: dict[str, Counter[str]] = {}
    clusters: dict[str, set[Any]] = {}
    kinds: dict[str, Counter[str]] = {}
    first: dict[str, tuple[int, int]] = {}
    for index, mention in enumerate(mentions):
        paragraph, start, end, cluster = mention[0], mention[1], mention[2], mention[3]
        stop = end + 1 if end_inclusive else end
        surface = detokenise(row["tokens"][paragraph][start:stop])
        key = label_key(surface)
        counts.mentions += 1
        forms.setdefault(key, Counter())[surface] += 1
        clusters.setdefault(key, set()).add(cluster)
        kind = mention_types[index].lower() if mention_types is not None else DEFAULT_KIND
        kinds.setdefault(key, Counter())[kind] += 1
        position = (int(paragraph), int(start))
        first[key] = min(first.get(key, position), position)

    counts.keys += len(forms)
    kept: list[str] = []
    for key in forms:
        if is_generic(key):
            counts.dropped_generic += 1
        elif len(clusters[key]) > 1:
            counts.dropped_context_dependent += 1
        else:
            kept.append(key)
    kept.sort(key=lambda k: (first[k], k))

    def representative(key: str) -> str:
        best = max(forms[key].values())
        return min(f for f, n in forms[key].items() if n == best)

    def plurality_kind(key: str) -> str:
        best = max(kinds[key].values())
        return min(k for k, n in kinds[key].items() if n == best)

    items = tuple(Item(representative(k), plurality_kind(k), k) for k in kept)
    cluster_of = [next(iter(clusters[k])) for k in kept]
    below = _descendants(row["relations"])

    pairs: list[Pair] = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            ci, cj = cluster_of[i], cluster_of[j]
            tags: list[str] = []
            if ci != cj and (cj in below.get(ci, ()) or ci in below.get(cj, ())):
                tags.append("hierarchical")
            if items[i].kind != items[j].kind:
                tags.append("cross_kind")
            pairs.append(Pair(i, j, "positive" if ci == cj else "negative", tuple(tags)))

    variants: list[tuple[Item, Item]] = []
    for key, item in zip(kept, items, strict=True):
        surfaces = sorted(forms[key])
        for i in range(len(surfaces)):
            for j in range(i + 1, len(surfaces)):
                variants.append(
                    (Item(surfaces[i], item.kind, key), Item(surfaces[j], item.kind, key))
                )

    unit_tags = tuple(t for t in ("hard_10", "hard_20") if row.get(t))
    unit = Unit(str(row["id"]), items, tuple(pairs), unit_tags, tuple(variants))
    counts.add(unit)
    return unit


def scico_units(
    rows: Sequence[Mapping[str, Any]],
    *,
    end_inclusive: bool | None,
    types_field: str | None = None,
) -> tuple[list[Unit], BuildCounts]:
    """Every topic of a split. `end_inclusive` must be decided by section 4.2's check first;
    `types_field` names the per-mention type list if the data has one."""
    if end_inclusive is None:
        raise PairFormatError(
            "whether SciCo's mention `end` is inclusive is not decided: run the section 4.2 "
            "format check on the train split and log the result first"
        )
    counts = BuildCounts()
    units = [
        scico_unit(
            row,
            end_inclusive=end_inclusive,
            mention_types=row[types_field] if types_field else None,
            counts=counts,
        )
        for row in rows
    ]
    return units, counts


def split_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Section 4.2, check 4: the only thing printed for the validation and test splits."""
    return {
        "topics": len(rows),
        "mentions": sum(len(row.get("mentions", [])) for row in rows),
        "clusters": sum(len({m[3] for m in row.get("mentions", [])}) for row in rows),
        "relations": sum(len(row.get("relations", [])) for row in rows),
    }


def mention_keys(rows: Sequence[Mapping[str, Any]], *, end_inclusive: bool) -> set[str]:
    """The label key of every mention, kept or dropped: section 4.8's "occurs in a development
    topic" for the unseen-pair figures."""
    keys: set[str] = set()
    for row in rows:
        for paragraph, start, end, _ in row["mentions"]:
            stop = end + 1 if end_inclusive else end
            keys.add(label_key(detokenise(row["tokens"][paragraph][start:stop])))
    return keys


def format_report(rows: Sequence[Mapping[str, Any]], *, seed: int = SEED) -> dict[str, Any]:
    """Section 4.2's checks, on the format only (no merger is involved): field names, counts,
    mentions with start == end, and a seeded sample of mentions under both conventions."""
    fields = Counter(name for row in rows for name in row)
    mentions = [(row, m) for row in rows for m in row.get("mentions", [])]
    zero_width = sum(1 for _, m in mentions if m[1] == m[2])
    sample = random.Random(seed).sample(mentions, min(FORMAT_SAMPLE, len(mentions)))
    shown = []
    for row, m in sample:
        paragraph = row["tokens"][m[0]]
        shown.append(
            {
                "topic": row.get("id"),
                "context": " ".join(paragraph[max(0, m[1] - 3) : m[2] + 4]),
                "end_exclusive": " ".join(paragraph[m[1] : m[2]]),
                "end_inclusive": " ".join(paragraph[m[1] : m[2] + 1]),
            }
        )
    return {
        "topics": len(rows),
        "mentions": len(mentions),
        "clusters": sum(len({m[3] for m in row.get("mentions", [])}) for row in rows),
        "relations": sum(len(row.get("relations", [])) for row in rows),
        "fields": dict(sorted(fields.items())),
        "mentions_with_start_equal_end": zero_width,
        "end_rule": (
            "inclusive (a zero-width span exists)"
            if zero_width
            else "undecided: inspect the sample (protocol section 4.2, check 1)"
        ),
        "sample": shown,
    }


# --------------------------------------------------------------------------- SciREX


def scirex_label(name: str) -> str:
    return " ".join(name.replace("_", " ").split())


def is_variant(name_a: str, name_b: str, *, underscore_base: bool = UNDERSCORE_BASE_RULE) -> bool:
    """Section 5, rule 2: one label's alphanumeric words (case-folded) a prefix of the other's;
    and, only if `underscore_base`, the same base before the first `_`."""
    if underscore_base and (
        name_a.split("_", 1)[0].casefold() == name_b.split("_", 1)[0].casefold()
    ):
        return True
    wa, wb = words(label_key(scirex_label(name_a))), words(label_key(scirex_label(name_b)))
    shorter, longer = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    return bool(shorter) and longer[: len(shorter)] == shorter


def scirex_unit(raw: Mapping[str, Any], counts: BuildCounts | None = None) -> Unit:
    """Distinct salient entities of one type in one document: all negatives (section 5)."""
    for name in ("doc_id", "n_ary_relations"):
        if name not in raw:
            raise PairFormatError(f"SciREX document is missing '{name}'")
    counts = counts if counts is not None else BuildCounts()
    names: list[str] = []
    for name, types in sorted(salient_types(dict(raw)).items()):
        counts.keys += 1
        if len(types) > 1:
            counts.drop("several_types")
        elif next(iter(types)) not in SCIREX_KINDS:
            counts.drop("metric")
        else:
            names.append(name)
    type_of = {n: next(iter(salient_types(dict(raw))[n])) for n in names}
    items = tuple(
        Item(scirex_label(n), SCIREX_KINDS[type_of[n]], label_key(scirex_label(n))) for n in names
    )
    pairs: list[Pair] = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if items[i].kind != items[j].kind:
                continue
            if items[i].key == items[j].key:
                counts.drop("trivial_pair")
                continue
            tags = ("variant",) if is_variant(names[i], names[j]) else ()
            pairs.append(Pair(i, j, "negative", tags))
    unit = Unit(str(raw["doc_id"]), items, tuple(pairs))
    counts.add(unit)
    return unit


def scirex_units(docs: Sequence[Mapping[str, Any]]) -> tuple[list[Unit], BuildCounts]:
    counts = BuildCounts()
    return [scirex_unit(d, counts) for d in docs], counts


def underscore_report(docs: Sequence[Mapping[str, Any]], *, seed: int = SEED) -> dict[str, Any]:
    """Section 5's format check: canonical names containing `_`, with a seeded sample."""
    names = sorted({n for d in docs for n in salient_types(dict(d))})
    underscored = [n for n in names if "_" in n]
    sample = random.Random(seed).sample(underscored, min(FORMAT_SAMPLE, len(underscored)))
    return {"names": len(names), "with_underscore": len(underscored), "sample": sample}


# ------------------------------------------------------------- cross-kind traps (section 8)


def cross_kind_traps(units: Sequence[Unit], *, min_jaccard: float = TRAP_MIN_JACCARD) -> Unit:
    """Pairs of different keys and different kinds whose labels are lexically close. They test
    the kind-scoped embedding rule, not accuracy: no such pair may merge at the embedding
    stage. (The same string under two kinds is one concept by design, so it is no trap.)"""
    seen: dict[tuple[str, str], Item] = {}
    for unit in units:
        for item in unit.items:
            seen.setdefault((item.key, item.kind), item)
    items = tuple(seen[k] for k in sorted(seen))
    grams = [trigrams(i.key) for i in items]
    pairs = [
        Pair(i, j, "negative", ("cross_kind",))
        for i in range(len(items))
        for j in range(i + 1, len(items))
        if items[i].kind != items[j].kind
        and items[i].key != items[j].key
        and jaccard(grams[i], grams[j]) >= min_jaccard
    ]
    return Unit("cross_kind_traps", items, tuple(pairs))


# ------------------------------------------------------------------ acronyms (section 6)


@dataclass(frozen=True)
class Paper:
    title: str
    abstract: str


def acronym_units(pools: Mapping[str, Sequence[Paper]]) -> tuple[list[Unit], BuildCounts]:
    """Author-defined `(ACR, Long Form)` pairs, one unit per development pool. Pairs are
    de-duplicated by their two label keys across pools (kept in the first pool, by name);
    an acronym with two or more long forms is flagged `conflicting`."""
    counts = BuildCounts()
    found: dict[str, list[tuple[str, str]]] = {}
    expansions: dict[str, set[str]] = {}
    claimed: set[tuple[str, str]] = set()
    for pool in sorted(pools):
        for paper in pools[pool]:
            for short, long_form in find_definitions(f"{paper.title}. {paper.abstract}"):
                counts.mentions += 1
                if not (2 <= len(short) <= 10 and sum(c.isupper() for c in short) >= 2):
                    counts.drop("short_form_rule")
                    continue
                if len(long_form.split()) < 2:
                    counts.drop("long_form_rule")
                    continue
                pair_key = (label_key(short), label_key(long_form))
                expansions.setdefault(pair_key[0], set()).add(pair_key[1])
                if pair_key in claimed:
                    counts.drop("duplicate")
                    continue
                claimed.add(pair_key)
                found.setdefault(pool, []).append((short, long_form))

    units: list[Unit] = []
    for pool in sorted(found):
        index: dict[str, int] = {}
        items: list[Item] = []
        pairs: list[Pair] = []
        for short, long_form in found[pool]:
            ends = []
            for label in (short, long_form):
                key = label_key(label)
                if key not in index:
                    index[key] = len(items)
                    items.append(Item(label, DEFAULT_KIND, key))
                ends.append(index[key])
            a, b = sorted(ends)
            tags = ("conflicting",) if len(expansions[label_key(short)]) > 1 else ()
            pairs.append(Pair(a, b, "positive", tags))
        unit = Unit(pool, tuple(items), tuple(pairs))
        counts.add(unit)
        units.append(unit)
    return units, counts


def frozen_pools(directory: Path) -> dict[str, list[Paper]]:
    """The frozen development pools (`eval/pools/*.json`)."""
    pools: dict[str, list[Paper]] = {}
    for path in sorted(directory.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        pools[str(raw["slug"])] = [Paper(p["title"], p["abstract"]) for p in raw["papers"]]
    return pools


def run_pools(db_path: Path, *, prefix: str = "") -> dict[str, list[Paper]]:
    """The pools of an evaluation run's database, read-only: for each topic, the papers its
    jobs' `search` checkpoints list."""
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        jobs = connection.execute(
            "SELECT topics.slug, jobs.checkpoint FROM jobs JOIN topics ON topics.id = jobs.topic_id"
        ).fetchall()
        ids: dict[str, list[str]] = {}
        for slug, checkpoint in jobs:
            data = json.loads(checkpoint) if isinstance(checkpoint, str) else checkpoint or {}
            for paper_id in data.get("search", {}).get("paper_ids", []):
                if paper_id not in ids.setdefault(slug, []):
                    ids[slug].append(paper_id)
        pools: dict[str, list[Paper]] = {}
        for slug, paper_ids in ids.items():
            papers = []
            for paper_id in paper_ids:
                row = connection.execute(
                    "SELECT title, abstract FROM papers WHERE id = ?", (paper_id,)
                ).fetchone()
                if row is not None:
                    papers.append(Paper(row[0], row[1]))
            pools[prefix + slug] = papers
        return pools
    finally:
        connection.close()


# ------------------------------------------------------------------- freezing (4.6)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCICO_DIR = REPO_ROOT / "data" / "eval_external" / "scico"
SCIREX_DIR = REPO_ROOT / "data" / "eval_external" / "scirex" / "release_data"
POOLS_DIR = REPO_ROOT / "eval" / "pools"
RUNS_DIR = REPO_ROOT / "data" / "eval" / "runs"
FROZEN_DIR = REPO_ROOT / "data" / "eval" / "phase5" / "pairs"
DEVELOPMENT_RUNS = ("pilot-1", "pilot-2", "pilot-3")
SCICO_SPLITS = {"scico-train": "train", "scico-validation": "dev", "scico-test": "test"}
MANIFEST_NAME = "manifest.json"


class FrozenError(RuntimeError):
    """A frozen pair file exists already, or no longer matches its recorded digest."""


def describe(units: Sequence[Unit], counts: BuildCounts) -> dict[str, Any]:
    """The counts reported for a frozen pair file (no merger output exists at this point)."""
    pairs = [p for u in units for p in u.pairs]
    positives = sum(p.gold == "positive" for p in pairs)
    return {
        "units": len(units),
        "mentions": counts.mentions,
        "keys": counts.keys,
        "kept_keys": counts.kept_keys,
        "dropped": {
            "generic": counts.dropped_generic,
            "context_dependent": counts.dropped_context_dependent,
            **counts.dropped_other,
        },
        "pairs": len(pairs),
        "positive": positives,
        "negative": len(pairs) - positives,
        "hierarchical": sum("hierarchical" in p.tags for p in pairs),
        "variant": sum("variant" in p.tags for p in pairs),
        "cross_kind": sum("cross_kind" in p.tags for p in pairs),
        "conflicting": sum("conflicting" in p.tags for p in pairs),
        "base_rate": positives / len(pairs) if pairs else None,
        "trivial_variant_pairs": sum(len(u.variants) for u in units),
        "hard_20_units": sum("hard_20" in u.tags for u in units),
    }


def build_all() -> dict[str, tuple[list[Unit], BuildCounts]]:
    """Every pair set of the protocol, from the files on disk (offline)."""
    built: dict[str, tuple[list[Unit], BuildCounts]] = {}
    for name, split in SCICO_SPLITS.items():
        built[name] = scico_units(
            load_jsonl(SCICO_DIR / f"{split}.jsonl"),
            end_inclusive=SCICO_END_INCLUSIVE,
            types_field=SCICO_TYPES_FIELD,
        )
    docs = [
        d for split in ("train", "dev", "test") for d in load_jsonl(SCIREX_DIR / f"{split}.jsonl")
    ]
    built["scirex"] = scirex_units(docs)
    traps = cross_kind_traps(built["scirex"][0])
    trap_counts = BuildCounts()
    trap_counts.add(traps)
    built["traps"] = ([traps], trap_counts)
    pools = dict(frozen_pools(POOLS_DIR))
    for run in DEVELOPMENT_RUNS:
        pools.update(run_pools(RUNS_DIR / run / "eval.db", prefix=f"{run}/"))
    built["acronyms"] = acronym_units(pools)
    return built


def freeze(directory: Path = FROZEN_DIR) -> dict[str, Any]:
    """Write every pair file once and record its sha256 and counts in the manifest. Refuses to
    overwrite: a frozen file is never rebuilt silently."""
    manifest_path = directory / MANIFEST_NAME
    if manifest_path.exists():
        raise FrozenError(f"{manifest_path} exists: the pair files are already frozen")
    manifest: dict[str, Any] = {"frozen_at": None, "files": {}}
    for name, (units, counts) in build_all().items():
        digest = write_units(units, directory / f"{name}.json")
        manifest["files"][name] = {"sha256": digest, "counts": describe(units, counts)}
    manifest["frozen_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def load_frozen(name: str, directory: Path = FROZEN_DIR) -> list[Unit]:
    """A frozen pair file, checked against the digest recorded when it was frozen."""
    manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    units = read_units(directory / f"{name}.json")
    expected = manifest["files"][name]["sha256"]
    if units_sha256(units) != expected:
        raise FrozenError(f"{name}: the pair file no longer matches its frozen sha256 {expected}")
    return units


# ------------------------------------------------------------------------------ CLI


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m eval.concept_pairs inspect-scico <split.jsonl> [--counts-only]`,
    `inspect-scirex <dir>` (the format checks of sections 4.2 and 5) and `freeze` (section 4.6:
    every pair file written once under data/eval/phase5/pairs/, with its sha256). Offline."""
    parser = argparse.ArgumentParser(description="Phase 5 format checks (offline).")
    sub = parser.add_subparsers(dest="command", required=True)
    scico = sub.add_parser("inspect-scico", help="section 4.2 checks on one SciCo split file")
    scico.add_argument("path", type=Path)
    scico.add_argument(
        "--counts-only",
        action="store_true",
        help="print only topic, mention, cluster and relation counts (validation and test)",
    )
    scirex = sub.add_parser("inspect-scirex", help="section 5 underscore check")
    scirex.add_argument("directory", type=Path)
    sub.add_parser("freeze", help="build and freeze every pair file under data/eval/phase5/")
    args = parser.parse_args(argv)
    if args.command == "freeze":
        manifest = freeze()
        report = {n: f["counts"] for n, f in manifest["files"].items()}
        report["sha256"] = {n: f["sha256"] for n, f in manifest["files"].items()}
    elif args.command == "inspect-scico":
        rows = load_jsonl(args.path)
        report = split_counts(rows) if args.counts_only else format_report(rows)
    else:
        docs = [
            d
            for split in ("train", "dev", "test")
            for d in load_jsonl(args.directory / f"{split}.jsonl")
        ]
        report = underscore_report(docs)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
