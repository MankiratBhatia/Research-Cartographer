"""SciREX full text for courses: the loader, the sample and the CV1 to CV3 matchers (protocol
section 8; Verified (other papers) once run, which needs paid step V).

- **Input** (8.2): the document's tokens joined by single spaces, split into passages by the
  release's section boundaries. Passage `i` is section `i`'s words joined by single spaces;
  passages are separated by one space in the full text, so word offsets map to both.
- **Gold** (8.2): salient clusters (entities named in an n-ary relation) with at least one
  mention in the text; result relations with a score.
- **CV1**: Phase 4's matching rule (`eval.scirex.occurrences` and `overlaps`, reused) applied
  to the whole text: an item matches a gold entity if one of its occurrences overlaps one of
  the entity's mentions; strict, primary (half of the shorter span) and lenient levels; a match
  to a cluster of another type is a role error (confusion table).
- **CV2**: a finding is in gold scope if its method, dataset and metric each match (primary)
  the corresponding cluster of one gold relation; in-scope precision is the share of those whose
  value equals that relation's score (after removing `%` and whitespace, compared at the gold's
  number of decimals); recall is the share of gold relations with a score matched in all four
  fields by some finding (task ignored).
- **CV3**: every kept quote passes the quote match against the rebuilt passage text, at its
  declared offsets (C17 (e)).
- **Sample**: 50 documents, `random.Random(20261205)`, from the documents not in Phase 4's 150
  (ids from `data/eval/runs/scirex-2/record.json`), in the recorded random order.

C17 (e) declares the result document (protocol D-10): kept findings under `findings`, each with
`statement`, `quote`, `passage_id`, `section`, `char_start`, `char_end`, `method`, `dataset`,
`metric`, `value` and `condition`. CV1 reads `method`, `dataset` and `metric`; there is **no task
field**, so CV1 for tasks is reported **not measured** (`cv1_tasks_not_measured`). CV3 reads the
declared offsets: the quote must match the passage text at `[char_start, char_end)`.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from eval import course_rules as R
from eval.insight_metrics import Estimate, pooled
from eval.scirex import (
    LEVELS,
    RELATION_TYPES,
    Level,
    Mention,
    ScirexFormatError,
    _span,
    load_jsonl,
    occurrences,
    overlaps,
    salient_types,
)

SEED = 20261205
SAMPLE = 50
FIELD_TYPES: Mapping[str, str] = {
    "dataset": "Material",
    "task": "Task",
    "metric": "Metric",
    "method": "Method",
}


@dataclass(frozen=True)
class FullPassage:
    id: str
    section: str
    text: str
    offset: int  # start of the passage in the full text


@dataclass(frozen=True)
class FullEntity:
    name: str
    type: str
    mentions: tuple[Mention, ...]  # character spans in the full text


@dataclass(frozen=True)
class GoldRelation:
    entities: Mapping[str, str]  # type -> cluster name (Material, Method, Metric, Task)
    score: str


@dataclass(frozen=True)
class FullDocument:
    doc_id: str
    text: str
    passages: tuple[FullPassage, ...]
    gold: tuple[FullEntity, ...]
    relations: tuple[GoldRelation, ...]

    def entity(self, name: str, kind: str) -> FullEntity | None:
        return next((e for e in self.gold if e.name == name and e.type == kind), None)


def to_full_document(raw: Mapping[str, Any]) -> FullDocument:
    for key in ("doc_id", "words", "sections", "coref", "n_ary_relations"):
        if key not in raw:
            raise ScirexFormatError(f"document is missing '{key}'")
    words: list[str] = list(raw["words"])
    starts: list[int] = []
    position = 0
    for word in words:
        starts.append(position)
        position += len(word) + 1
    text = " ".join(words)
    passages: list[FullPassage] = []
    for i, pair in enumerate(raw["sections"]):
        start, end = _span(pair)
        if end <= start:
            continue
        passages.append(
            FullPassage(
                f"{raw['doc_id']}:{i}", f"section {i}", " ".join(words[start:end]), starts[start]
            )
        )
    gold: list[FullEntity] = []
    for name, kinds in sorted(salient_types(dict(raw)).items()):
        mentions = []
        for pair in raw["coref"].get(name, []):
            start, end = _span(pair)
            if 0 <= start < end <= len(words):
                mentions.append(Mention(starts[start], starts[end - 1] + len(words[end - 1])))
        if mentions:
            gold.extend(FullEntity(name, kind, tuple(mentions)) for kind in sorted(kinds))
    relations: list[GoldRelation] = []
    seen: set[tuple[Any, ...]] = set()
    for rel in raw["n_ary_relations"]:
        score = rel.get("score")
        if not isinstance(score, str) or not score.strip():
            continue
        entities = {
            k: str(rel[k]) for k in RELATION_TYPES if isinstance(rel.get(k), str) and rel[k]
        }
        marker = (tuple(sorted(entities.items())), score.strip())
        if marker not in seen:
            seen.add(marker)
            relations.append(GoldRelation(entities, score))
    return FullDocument(str(raw["doc_id"]), text, tuple(passages), tuple(gold), tuple(relations))


def load_release(directory: Path) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for split in ("train", "dev", "test"):
        path = directory / f"{split}.jsonl"
        if path.is_file():
            docs.extend(load_jsonl(path))
    return docs


def draw_sample(all_ids: Iterable[str], phase4_ids: Iterable[str], n: int = SAMPLE) -> list[str]:
    """8.2: n documents from those not used by Phase 4, in a recorded random order."""
    eligible = sorted(set(all_ids) - set(phase4_ids))
    return random.Random(SEED).sample(eligible, min(n, len(eligible)))


# ---------------------------------------------------------------- extracted items


CV1_TASKS_NOT_MEASURED = (
    "not measured: the deep insight declares no task field (contract C17 (e), protocol D-10);"
    " adding one needs a new prompt version, outside A4"
)


def cv1_tasks_not_measured() -> dict[str, Any]:
    """CV1 for tasks, reported as section 3 requires for a need the contract cannot meet."""
    return {
        "measure": "CV1",
        "field": "task",
        "verdict": "not measured",
        "reason": CV1_TASKS_NOT_MEASURED,
    }


@dataclass(frozen=True)
class Finding:
    method: str | None
    dataset: str | None
    metric: str | None
    value: str | None
    quote: str | None = None
    passage_id: str | None = None
    char_start: int | None = None
    char_end: int | None = None


@dataclass(frozen=True)
class NameItem:
    field: str  # dataset | task | metric | method
    text: str


def findings_from(document: Mapping[str, Any]) -> list[Finding]:
    """Reading of a deep insight document: its `findings` list, CC8's fields."""
    out: list[Finding] = []
    for item in document.get("findings", []) or []:
        if not isinstance(item, Mapping):
            continue

        def text(name: str, item: Mapping[str, Any] = item) -> str | None:
            value = item.get(name)
            return str(value) if value not in (None, "") else None

        def offset(name: str, item: Mapping[str, Any] = item) -> int | None:
            value = item.get(name)
            return value if isinstance(value, int) and not isinstance(value, bool) else None

        out.append(
            Finding(
                text("method"),
                text("dataset"),
                text("metric"),
                text("value"),
                text("quote"),
                text("passage_id"),
                offset("char_start"),
                offset("char_end"),
            )
        )
    return out


def name_items(findings: Sequence[Finding]) -> list[NameItem]:
    items: list[NameItem] = []
    for f in findings:
        for field_name in ("method", "dataset", "metric"):
            value = getattr(f, field_name)
            if value:
                items.append(NameItem(field_name, value))
    return list(dict.fromkeys(items))


# ------------------------------------------------------------------------ CV1


def matched_entities(item: str, doc: FullDocument, level: Level) -> list[FullEntity]:
    spans = occurrences(item, doc.text)
    return [e for e in doc.gold if any(overlaps(s, m, level) for s in spans for m in e.mentions)]


@dataclass
class FieldScore:
    name: str
    level: Level
    precision: Estimate
    recall: Estimate
    confusion: dict[str, int] = field(default_factory=dict)  # gold type -> count (role errors)
    unmatched: int = 0


def score_names(
    docs: Sequence[tuple[FullDocument, Sequence[NameItem]]], field_name: str, level: Level
) -> FieldScore:
    kind = FIELD_TYPES[field_name]
    precision_parts: list[tuple[float, float]] = []
    recall_parts: list[tuple[float, float]] = []
    confusion: Counter[str] = Counter()
    unmatched = 0
    for doc, items in docs:
        mine = [i for i in items if i.field == field_name]
        correct = 0
        found: set[str] = set()
        for item in mine:
            hits = matched_entities(item.text, doc, level)
            right = [e for e in hits if e.type == kind]
            if right:
                correct += 1
                found.update(e.name for e in right)
            elif hits:
                confusion.update({e.type for e in hits})
            else:
                unmatched += 1
        precision_parts.append((correct, len(mine)))
        gold = {e.name for e in doc.gold if e.type == kind}
        recall_parts.append((len(found & gold), len(gold)))
    return FieldScore(
        field_name,
        level,
        pooled(precision_parts, seed=SEED),
        pooled(recall_parts, seed=SEED),
        dict(confusion),
        unmatched,
    )


# ------------------------------------------------------------------------ CV2


def _clean(value: str) -> str:
    return re.sub(r"\s+", "", value.replace("%", ""))


def values_equal(found: str, gold: str) -> bool:
    """After removing `%` and whitespace, equal at the gold's number of decimals."""
    try:
        g = Decimal(_clean(gold))
        f = Decimal(_clean(found))
    except InvalidOperation:
        return False
    exponent = g.as_tuple().exponent
    places = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    quantum = Decimal(1).scaleb(-places)
    return f.quantize(quantum, rounding=ROUND_HALF_EVEN) == g.quantize(
        quantum, rounding=ROUND_HALF_EVEN
    )


def _matches(
    item: str | None, doc: FullDocument, name: str | None, kind: str, level: Level
) -> bool:
    if not item or not name:
        return False
    entity = doc.entity(name, kind)
    if entity is None:
        return False
    return any(overlaps(s, m, level) for s in occurrences(item, doc.text) for m in entity.mentions)


def in_scope(finding: Finding, doc: FullDocument, level: Level = "primary") -> list[GoldRelation]:
    return [
        rel
        for rel in doc.relations
        if _matches(finding.method, doc, rel.entities.get("Method"), "Method", level)
        and _matches(finding.dataset, doc, rel.entities.get("Material"), "Material", level)
        and _matches(finding.metric, doc, rel.entities.get("Metric"), "Metric", level)
    ]


@dataclass
class ResultScore:
    precision: Estimate  # in-gold-scope precision
    in_scope_share: Estimate
    recall: Estimate


def score_results(
    docs: Sequence[tuple[FullDocument, Sequence[Finding]]], level: Level = "primary"
) -> ResultScore:
    precision_parts: list[tuple[float, float]] = []
    scope_parts: list[tuple[float, float]] = []
    recall_parts: list[tuple[float, float]] = []
    for doc, findings in docs:
        with_value = [f for f in findings if f.value]
        scoped = [(f, in_scope(f, doc, level)) for f in with_value]
        scoped = [(f, rels) for f, rels in scoped if rels]
        right = sum(
            1 for f, rels in scoped if any(values_equal(f.value or "", r.score) for r in rels)
        )
        precision_parts.append((right, len(scoped)))
        scope_parts.append((len(scoped), len(with_value)))
        hit = sum(
            1
            for rel in doc.relations
            if any(rel in rels and values_equal(f.value or "", rel.score) for f, rels in scoped)
        )
        recall_parts.append((hit, len(doc.relations)))
    return ResultScore(
        pooled(precision_parts, seed=SEED),
        pooled(scope_parts, seed=SEED),
        pooled(recall_parts, seed=SEED),
    )


# ------------------------------------------------------------------------ CV3


def span_valid(finding: Finding, doc: FullDocument) -> bool:
    """A kept quote passes protocol 4's quote match against its passage at its declared
    offsets (C17 (e): `char_start`, `char_end`). A finding without offsets fails."""
    if not finding.quote or finding.char_start is None or finding.char_end is None:
        return False
    passage = next((p for p in doc.passages if p.id == finding.passage_id), None)
    if passage is None:
        return False
    return R.quote_matches(finding.quote, passage.text, finding.char_start, finding.char_end)


def all_levels() -> tuple[Level, ...]:
    return LEVELS
