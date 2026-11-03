"""SciREX: verified precision on other papers, and the role-rule calibration (protocol 8, 9).

Our extractor runs on SciREX papers themselves (no matching to our pools). Gold is the set of
*salient* entities (members of a result tuple, `n_ary_relations`) with at least one mention
inside the abstract; SciREX's other mentions were not systematically corrected and are not used.

Two facts about the release could not be checked before downloading it, so they are named
here and must be confirmed against the real files at protocol step 7. If they do not hold and
the abstract cannot be found reliably, SciREX is dropped (protocol section 8), and any change to
these rules is a logged deviation:

- `SPAN_END_EXCLUSIVE`: word spans are `[start, end)`.
- The abstract rule (`locate_abstract`): the first section holds the title and the abstract;
  its first sentence is the title when it is short and followed by more text. Checked against
  the release on 2026-11-03: the first section starts with the marker "document :", which is
  stripped from the title, and documents without the marker are dropped (a logged deviation).

Matching is by position, because every shown name-like item occurs verbatim in the abstract and
every gold mention is a span: an item matches an entity if one of its occurrences overlaps a
mention of it by at least half of the shorter span (primary), by exactly the same span
(strict), or at all (lenient).
"""

from __future__ import annotations

import json
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.extraction.verifier import find_phrase, normalise  # noqa: E402
from eval.insight_metrics import (  # noqa: E402
    BOOTSTRAP_RESAMPLES,
    BOOTSTRAP_SEED,
    Estimate,
    ShownClaim,
    has_evaluation_cue,
    pooled,
)

SPAN_END_EXCLUSIVE = True  # confirmed against the release on 2026-11-03
# The release opens the title-and-abstract section with these two words (and other sections
# with "section :"); 334 of its 438 documents carry it. Documents without it are dropped.
DOCUMENT_MARKER = ("document", ":")
TITLE_MAX_WORDS = 25
ABSTRACT_MIN_WORDS = 30
ABSTRACT_MAX_WORDS = 500
SAMPLE_SIZE = 150
CALIBRATION_SIZE = 100
RELATION_TYPES = ("Material", "Method", "Metric", "Task")
TYPE_FOR_FIELD = {
    "datasets": "Material",
    "tasks": "Task",
    "metrics": "Metric",
    "method_name": "Method",
}
Level = Literal["strict", "primary", "lenient"]
LEVELS: tuple[Level, ...] = ("strict", "primary", "lenient")

# Section 9's conditions for reporting a corrected estimate.
MIN_CALIBRATION_ITEMS = 50  # of each class
MIN_YOUDEN_LOWER = 0.6


class ScirexFormatError(ValueError):
    """A document does not have the documented fields."""


# ------------------------------------------------------------------------ documents


@dataclass(frozen=True)
class Mention:
    start: int  # character offsets into the rebuilt abstract
    end: int


@dataclass(frozen=True)
class GoldEntity:
    name: str
    type: str
    mentions: tuple[Mention, ...]


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    abstract: str  # rebuilt from SciREX's words, joined by single spaces
    gold: tuple[GoldEntity, ...]


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _span(pair: Sequence[int]) -> tuple[int, int]:
    start, end = int(pair[0]), int(pair[1])
    return (start, end) if SPAN_END_EXCLUSIVE else (start, end + 1)


def locate_abstract(raw: dict[str, Any]) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """(title words, abstract words) as [start, end) word ranges, or None when the rule does
    not identify them confidently (the document is then dropped)."""
    sections = [_span(s) for s in raw["sections"]]
    if not sections:
        return None
    first_start, first_end = sections[0]
    marker = len(DOCUMENT_MARKER)
    if tuple(raw["words"][first_start : first_start + marker]) != DOCUMENT_MARKER:
        return None  # the release's own title-and-abstract section is not marked: drop
    sentences = [s for s in (_span(p) for p in raw["sentences"]) if first_start <= s[0] < first_end]
    if len(sentences) < 2:
        return None
    title = (sentences[0][0] + marker, sentences[0][1])
    if not 0 < title[1] - title[0] <= TITLE_MAX_WORDS:
        return None
    abstract = (title[1], first_end)
    if not ABSTRACT_MIN_WORDS <= abstract[1] - abstract[0] <= ABSTRACT_MAX_WORDS:
        return None
    return title, abstract


def _rebuild(words: Sequence[str], start: int, end: int) -> tuple[str, list[int]]:
    """The words joined by single spaces, and each word's character start."""
    starts: list[int] = []
    position = 0
    for word in words[start:end]:
        starts.append(position)
        position += len(word) + 1
    return " ".join(words[start:end]), starts


def salient_types(raw: dict[str, Any]) -> dict[str, set[str]]:
    types: dict[str, set[str]] = {}
    for relation in raw.get("n_ary_relations", []):
        for kind in RELATION_TYPES:
            name = relation.get(kind)
            if isinstance(name, str) and name:
                types.setdefault(name, set()).add(kind)
    return types


def to_document(raw: dict[str, Any]) -> Document | None:
    """The document's title, abstract and abstract-mentioned salient entities, or None when the
    abstract cannot be located."""
    for key in ("doc_id", "words", "sentences", "sections", "coref", "n_ary_relations"):
        if key not in raw:
            raise ScirexFormatError(f"document is missing '{key}'")
    located = locate_abstract(raw)
    if located is None:
        return None
    (t_start, t_end), (a_start, a_end) = located
    words: list[str] = raw["words"]
    title, _ = _rebuild(words, t_start, t_end)
    abstract, char_starts = _rebuild(words, a_start, a_end)

    gold: list[GoldEntity] = []
    for name, kinds in sorted(salient_types(raw).items()):
        mentions: list[Mention] = []
        for pair in raw["coref"].get(name, []):
            start, end = _span(pair)
            if a_start <= start and end <= a_end and end > start:
                first, last = start - a_start, end - 1 - a_start
                mentions.append(
                    Mention(char_starts[first], char_starts[last] + len(words[end - 1]))
                )
        if mentions:
            gold.extend(GoldEntity(name, kind, tuple(mentions)) for kind in sorted(kinds))
    return Document(str(raw["doc_id"]), title, abstract, tuple(gold))


def select_documents(
    documents: Sequence[Document], *, seed: int, size: int = SAMPLE_SIZE
) -> tuple[list[Document], list[Document]]:
    """A random sample of documents with at least one gold entity, split into the calibration
    set (the first `CALIBRATION_SIZE`) and the held-out check (the rest)."""
    eligible = sorted((d for d in documents if d.gold), key=lambda d: d.doc_id)
    rng = random.Random(seed)
    sample = rng.sample(eligible, min(size, len(eligible)))
    cut = round(len(sample) * CALIBRATION_SIZE / SAMPLE_SIZE)
    return sample[:cut], sample[cut:]


# ------------------------------------------------------------------------- matching


def occurrences(phrase: str, text: str) -> list[tuple[int, int]]:
    """Every whole-word occurrence of `phrase` in `text`, as raw character spans."""
    needle = normalise(phrase).text
    haystack = normalise(text)
    found: list[tuple[int, int]] = []
    offset = 0
    while needle:
        index = find_phrase(needle, haystack.text[offset:])
        if index == -1:
            break
        start = offset + index
        found.append(haystack.raw_span(start, start + len(needle)))
        offset = start + 1
    return found


def overlaps(a: tuple[int, int], b: Mention, level: Level) -> bool:
    shared = min(a[1], b.end) - max(a[0], b.start)
    if level == "strict":
        return a == (b.start, b.end)
    if level == "lenient":
        return shared > 0
    return shared > 0 and shared >= 0.5 * min(a[1] - a[0], b.end - b.start)


def matched(item: str, doc: Document, level: Level) -> list[GoldEntity]:
    spans = occurrences(item, doc.abstract)
    return [e for e in doc.gold if any(overlaps(s, m, level) for s in spans for m in e.mentions)]


Outcome = Literal["correct", "wrong_type", "unmatched"]


def judge_item(item: str, field_name: str, doc: Document, level: Level) -> Outcome:
    hits = matched(item, doc, level)
    if any(e.type == TYPE_FOR_FIELD[field_name] for e in hits):
        return "correct"
    return "wrong_type" if hits else "unmatched"


# -------------------------------------------------------------------------- scoring


@dataclass(frozen=True)
class ScoredDoc:
    doc: Document
    shown: tuple[ShownClaim, ...]  # the extractor's shown claims for this document


def _items(scored: ScoredDoc, field_name: str) -> list[ShownClaim]:
    if field_name == "metrics":  # shown metrics read "name: value"; only the name is scored
        return [
            ShownClaim("metrics", c.text.split(": ", 1)[0], c.quotes)
            for c in scored.shown
            if c.field == "metrics"
        ]
    return [c for c in scored.shown if c.field == field_name]


@dataclass(frozen=True)
class FieldScore:
    field: str
    level: Level
    precision: Estimate
    recall: Estimate  # for method_name: documents where a salient method was found
    wrong_type: int
    unmatched: int


def score_field(docs: Sequence[ScoredDoc], field_name: str, level: Level) -> FieldScore:
    kind = TYPE_FOR_FIELD[field_name]
    precision_parts: list[tuple[float, float]] = []
    recall_parts: list[tuple[float, float]] = []
    wrong = unmatched = 0
    for scored in docs:
        items = _items(scored, field_name)
        outcomes = [judge_item(c.text, field_name, scored.doc, level) for c in items]
        wrong += outcomes.count("wrong_type")
        unmatched += outcomes.count("unmatched")
        precision_parts.append((outcomes.count("correct"), len(items)))
        gold = [e for e in scored.doc.gold if e.type == kind]
        found = {
            e.name for c in items for e in matched(c.text, scored.doc, level) if e.type == kind
        }
        if field_name == "method_name":
            recall_parts.append((1 if found else 0, 1 if gold else 0))
        else:
            recall_parts.append((len(found & {e.name for e in gold}), len(gold)))
    return FieldScore(
        field_name, level, pooled(precision_parts), pooled(recall_parts), wrong, unmatched
    )


def score_all(docs: Sequence[ScoredDoc]) -> list[FieldScore]:
    return [score_field(docs, f, level) for f in TYPE_FOR_FIELD for level in LEVELS]


# ---------------------------------------------------------------- role-rule correction


@dataclass(frozen=True)
class CueItem:
    doc_id: str
    salient: bool  # a salient Material (primary match): the dataset is evaluated on
    cue: bool  # the item's quotes carry an evaluation cue


def cue_items(docs: Sequence[ScoredDoc]) -> list[CueItem]:
    return [
        CueItem(
            scored.doc.doc_id,
            judge_item(c.text, "datasets", scored.doc, "primary") == "correct",
            any(has_evaluation_cue(q) for q in c.quotes),
        )
        for scored in docs
        for c in _items(scored, "datasets")
    ]


def sensitivity_specificity(items: Sequence[CueItem]) -> tuple[float | None, float | None]:
    positives = [i for i in items if i.salient]
    negatives = [i for i in items if not i.salient]
    se = sum(i.cue for i in positives) / len(positives) if positives else None
    sp = sum(not i.cue for i in negatives) / len(negatives) if negatives else None
    return se, sp


def rogan_gladen(cue_rate: float, se: float, sp: float) -> float | None:
    """Estimated share of items truly evaluated-on, from the observed share with a cue."""
    youden = se + sp - 1
    return None if youden <= 0 else (cue_rate + sp - 1) / youden


@dataclass(frozen=True)
class Correction:
    reported: bool
    reasons: tuple[str, ...]  # why it is not reported (empty when it is)
    positives: int
    negatives: int
    se: float | None
    sp: float | None
    se_interval: tuple[float, float] | None
    sp_interval: tuple[float, float] | None
    youden_lower: float | None
    heldout_se: float | None
    heldout_sp: float | None
    cue_rate: float | None  # on our topics
    estimate: float | None  # provisional datasets precision on our topics
    interval: tuple[float, float] | None
    level: str = field(default="provisional")


def correct_datasets_precision(
    calibration: Sequence[ScoredDoc],
    heldout: Sequence[ScoredDoc],
    topic_parts: Sequence[tuple[float, float]],
    *,
    seed: int = BOOTSTRAP_SEED,
) -> Correction:
    """Section 9: a provisional `datasets` precision for our topics, from the evaluation-cue
    rate on our topics (`topic_parts`: per topic, items with a cue and dataset items),
    corrected with the rule's sensitivity and specificity measured on SciREX. Reported only if
    every condition of section 9 holds."""
    items = cue_items(calibration)
    by_doc: dict[str, list[CueItem]] = {}
    for item in items:
        by_doc.setdefault(item.doc_id, []).append(item)
    positives = sum(i.salient for i in items)
    negatives = len(items) - positives
    se, sp = sensitivity_specificity(items)
    held_se, held_sp = sensitivity_specificity(cue_items(heldout))
    cue_total = sum(p[1] for p in topic_parts)
    cue_rate = sum(p[0] for p in topic_parts) / cue_total if cue_total else None

    reasons: list[str] = []
    if positives < MIN_CALIBRATION_ITEMS or negatives < MIN_CALIBRATION_ITEMS:
        reasons.append(
            f"too few calibration items ({positives} positive, {negatives} negative; "
            f"{MIN_CALIBRATION_ITEMS} of each needed)"
        )
    if se is None or sp is None or cue_rate is None:
        reasons.append("no estimate possible (an empty class or no dataset items on our topics)")
        return Correction(
            False,
            tuple(reasons),
            positives,
            negatives,
            se,
            sp,
            None,
            None,
            None,
            held_se,
            held_sp,
            cue_rate,
            None,
            None,
        )

    rng = np.random.default_rng(seed)
    docs = sorted(by_doc)
    parts = np.array(topic_parts, dtype=float)
    ses, sps, youdens, estimates = [], [], [], []
    for _ in range(BOOTSTRAP_RESAMPLES):
        resampled = [i for d in rng.choice(docs, size=len(docs)) for i in by_doc[str(d)]]
        b_se, b_sp = sensitivity_specificity(resampled)
        picks = parts[rng.integers(0, len(parts), size=len(parts))]
        b_cue = picks[:, 0].sum() / picks[:, 1].sum() if picks[:, 1].sum() else None
        if b_se is None or b_sp is None or b_cue is None:
            continue
        ses.append(b_se)
        sps.append(b_sp)
        youdens.append(b_se + b_sp - 1)
        b_est = rogan_gladen(b_cue, b_se, b_sp)
        estimates.append(np.nan if b_est is None else b_est)

    def interval(values: Sequence[float]) -> tuple[float, float]:
        return float(np.nanquantile(values, 0.025)), float(np.nanquantile(values, 0.975))

    se_int, sp_int = interval(ses), interval(sps)
    youden_lower = float(np.quantile(youdens, 0.025))
    if youden_lower < MIN_YOUDEN_LOWER:
        reasons.append(f"Youden index lower bound {youden_lower:.2f} < {MIN_YOUDEN_LOWER}")
    estimate = rogan_gladen(cue_rate, se, sp)
    est_int = interval(estimates) if estimates and not np.all(np.isnan(estimates)) else None
    if estimate is None or est_int is None or np.isnan(estimates).any():
        reasons.append("the correction is undefined in some bootstrap draws")
    elif not (est_int[0] >= 0.0 and est_int[1] <= 1.0 and 0.0 <= estimate <= 1.0):
        reasons.append("the estimate leaves [0, 1] across the bootstrap")
    if held_se is None or held_sp is None:
        reasons.append("the held-out check has an empty class")
    elif not (se_int[0] <= held_se <= se_int[1] and sp_int[0] <= held_sp <= sp_int[1]):
        reasons.append(
            "the held-out sensitivity or specificity falls outside the calibration interval"
        )

    reported = not reasons
    return Correction(
        reported,
        tuple(reasons),
        positives,
        negatives,
        se,
        sp,
        se_int,
        sp_int,
        youden_lower,
        held_se,
        held_sp,
        cue_rate,
        estimate if reported else None,
        est_int if reported else None,
    )
