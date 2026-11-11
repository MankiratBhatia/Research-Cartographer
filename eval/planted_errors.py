"""Planted-error tests: what the grounding safety net catches (protocol section 7).

Each plant takes a real model output for a paper, changes exactly one claim into a known-wrong
one, and grounds the changed output against the same paper. The plant is *caught* when that
claim is dropped. A plant is only valid if the same claim was kept before the change (the
control), so a catch is caused by the planted error and nothing else.

This measures the safety net, not how often the model makes these errors. Kinds:

    foreign_name           a dataset, task or technique name from another paper
    changed_metric_value   a digit of a metric value changed
    changed_claim_number   a digit in a free-text claim changed (claim text is not verified)
    foreign_quote          a claim's evidence replaced by a sentence from another paper
    reworded_quote         two words of a quote replaced by synonyms
    negated_claim          a free-text claim negated, its real quote kept
    metric_quote_mismatch  a metric's evidence replaced by a real quote lacking its value

`EXPECTED_CAUGHT` records what the design should do. A kind expected *not* to be caught shows
an error that only a judgement of meaning could find.
"""

from __future__ import annotations

import random
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.extraction.extractor import PaperText  # noqa: E402
from app.extraction.grounding import ground  # noqa: E402
from app.extraction.schemas import MAX_CLAIM_CHARS, Claim, ExtractionOutput, Metric  # noqa: E402
from app.extraction.verifier import (  # noqa: E402
    MAX_QUOTE_WORDS,
    MIN_QUOTE_WORDS,
    find_phrase,
    normalise,
)

KINDS = (
    "foreign_name",
    "changed_metric_value",
    "changed_claim_number",
    "foreign_quote",
    "reworded_quote",
    "negated_claim",
    "metric_quote_mismatch",
)
EXPECTED_CAUGHT: dict[str, bool] = {
    "foreign_name": True,  # names must occur in the paper
    "changed_metric_value": True,  # a metric value must occur in an accepted quote
    "changed_claim_number": False,  # free-text claim wording is never checked
    "foreign_quote": True,  # the quote is not in the paper
    "reworded_quote": True,  # each word of 4+ letters must occur, give or take one edit
    "negated_claim": False,  # the quote is real; only the meaning changed
    "metric_quote_mismatch": True,  # the value is not in the new quote
}
NAME_FIELDS = ("datasets", "tasks", "techniques")
TEXT_FIELDS = ("problem", "method_summary", "contributions", "limitations", "novelty_claim")
LIST_TEXT_FIELDS = ("contributions", "limitations")

# Common academic words and a replacement that changes the wording, used by reworded_quote.
SYNONYMS: dict[str, str] = {
    "improves": "increases",
    "improve": "increase",
    "reduces": "lowers",
    "reducing": "lowering",
    "propose": "present",
    "proposes": "presents",
    "method": "approach",
    "approach": "method",
    "model": "system",
    "models": "systems",
    "results": "findings",
    "show": "demonstrate",
    "shows": "demonstrates",
    "achieves": "attains",
    "performance": "accuracy",
    "accuracy": "performance",
    "large": "big",
    "efficient": "fast",
    "novel": "new",
    "using": "with",
    "while": "whilst",
    "outperforms": "beats",
    "existing": "prior",
    "passages": "documents",
    "retrieval": "search",
    "learned": "trained",
    "dataset": "corpus",
    "datasets": "corpora",
    "task": "problem",
    "tasks": "problems",
}

_DIGIT = re.compile(r"\d")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Plant:
    kind: str
    paper_id: str
    target: str  # the claim's id as grounding reports drops, e.g. "datasets[1]"
    output: ExtractionOutput  # the model output with exactly this one claim changed
    note: str  # what was changed, for the report


@dataclass(frozen=True)
class PlantResult:
    kind: str
    paper_id: str
    target: str
    caught: bool
    expected: bool
    note: str


@dataclass(frozen=True)
class KindSummary:
    kind: str
    caught: int
    total: int
    expected_caught: bool

    @property
    def rate(self) -> float | None:
        return None if self.total == 0 else self.caught / self.total

    @property
    def as_expected(self) -> bool:
        if self.total == 0:
            return True
        return self.caught == (self.total if self.expected_caught else 0)


# ------------------------------------------------------------------- helpers


def _mentions(phrase: str, paper: PaperText) -> bool:
    needle = normalise(phrase).text
    return any(
        find_phrase(needle, normalise(text).text) != -1 for text in (paper.title, paper.abstract)
    )


def _kept(output: ExtractionOutput, paper: PaperText) -> set[str]:
    """Ids of every claim the unchanged output keeps (the control)."""
    dropped = set(ground(output, title=paper.title, abstract=paper.abstract).dropped_fields)
    ids: list[str] = []
    for field in ("problem", "method_summary", "novelty_claim"):
        if getattr(output, field) is not None:
            ids.append(field)
    for field in (*NAME_FIELDS, *LIST_TEXT_FIELDS, "metrics", "builds_on"):
        ids.extend(f"{field}[{i}]" for i in range(len(getattr(output, field))))
    return {claim_id for claim_id in ids if claim_id not in dropped}


def _text_claims(output: ExtractionOutput) -> list[tuple[str, str, int | None, Claim]]:
    """(id, field, list index or None, claim) for every free-text claim."""
    claims: list[tuple[str, str, int | None, Claim]] = []
    for field in ("problem", "method_summary", "novelty_claim"):
        claim = getattr(output, field)
        if claim is not None:
            claims.append((field, field, None, claim))
    for field in LIST_TEXT_FIELDS:
        for i, claim in enumerate(getattr(output, field)):
            claims.append((f"{field}[{i}]", field, i, claim))
    return claims


def _replace_claim(
    output: ExtractionOutput, field: str, index: int | None, claim: Claim
) -> ExtractionOutput:
    if index is None:
        return output.model_copy(update={field: claim})
    items = list(getattr(output, field))
    items[index] = claim
    return output.model_copy(update={field: items})


def _replace_metric(output: ExtractionOutput, index: int, metric: Metric) -> ExtractionOutput:
    metrics = list(output.metrics)
    metrics[index] = metric
    return output.model_copy(update={"metrics": metrics})


def _bump_digit(text: str) -> str | None:
    match = _DIGIT.search(text)
    if match is None:
        return None
    digit = (int(match.group()) + 1) % 10
    return f"{text[: match.start()]}{digit}{text[match.end() :]}"


def _sentences(abstract: str) -> list[str]:
    return [
        s.strip()
        for s in _SENTENCE.split(abstract)
        if MIN_QUOTE_WORDS <= len(s.split()) <= MAX_QUOTE_WORDS
    ]


def _reword(quote: str) -> str | None:
    """Replace the first two words found in SYNONYMS; None if fewer than two are found."""
    words = quote.split(" ")
    changed = 0
    for i, word in enumerate(words):
        bare = word.strip(".,;:()").casefold()
        if bare in SYNONYMS and changed < 2:
            words[i] = word.casefold().replace(bare, SYNONYMS[bare])
            changed += 1
    return " ".join(words) if changed == 2 else None


def _negate(text: str) -> str | None:
    negated = f"It is not the case that {text[0].lower()}{text[1:]}"
    return negated if len(negated) <= MAX_CLAIM_CHARS else None


# -------------------------------------------------------------------- planting


def plant_all(
    paper: PaperText,
    output: ExtractionOutput,
    donor: PaperText,
    donor_output: ExtractionOutput,
    rng: random.Random,
) -> list[Plant]:
    """At most one plant of each kind for this paper; a kind with no valid target is skipped."""
    kept = _kept(output, paper)
    plants: list[Plant] = []

    # The control: every target below is chosen among claims the unchanged output keeps, so
    # a catch can only be caused by the planted error.
    def add(kind: str, target: str, changed: ExtractionOutput, note: str) -> None:
        plants.append(Plant(kind, paper.paper_id, target, changed, note))

    # foreign_name
    targets = [(f, i) for f in NAME_FIELDS for i in range(len(getattr(output, f)))]
    foreign = [
        claim.text
        for f in NAME_FIELDS
        for claim in getattr(donor_output, f)
        if not _mentions(claim.text, paper)
    ]
    targets = [(f, i) for f, i in targets if f"{f}[{i}]" in kept]
    if targets and foreign:
        field, index = rng.choice(targets)
        name = rng.choice(foreign)
        original: Claim = getattr(output, field)[index]
        changed = _replace_claim(output, field, index, Claim(text=name, evidence=original.evidence))
        add("foreign_name", f"{field}[{index}]", changed, f"{original.text!r} -> {name!r}")

    # changed_metric_value and metric_quote_mismatch
    metric_targets = [i for i in range(len(output.metrics)) if f"metrics[{i}]" in kept]
    if metric_targets:
        index = rng.choice(metric_targets)
        metric = output.metrics[index]
        bumped = _bump_digit(metric.value)
        if bumped is not None:
            changed = _replace_metric(output, index, metric.model_copy(update={"value": bumped}))
            add("changed_metric_value", f"metrics[{index}]", changed, f"{metric.value} -> {bumped}")
        value = normalise(metric.value).text
        other_quotes = [
            q
            for _, _, _, claim in _text_claims(output)
            for q in claim.evidence
            if find_phrase(value, normalise(q).text) == -1
        ]
        if other_quotes:
            quote = rng.choice(other_quotes)
            changed = _replace_metric(
                output, index, metric.model_copy(update={"evidence": [quote]})
            )
            add("metric_quote_mismatch", f"metrics[{index}]", changed, f"evidence -> {quote!r}")

    text_claims = [c for c in _text_claims(output) if c[0] in kept]

    # changed_claim_number
    numbered = [c for c in text_claims if _DIGIT.search(c[3].text)]
    if numbered:
        t_id, t_field, t_index, t_claim = rng.choice(numbered)
        bumped = _bump_digit(t_claim.text)
        assert bumped is not None
        changed = _replace_claim(
            output, t_field, t_index, Claim(text=bumped, evidence=t_claim.evidence)
        )
        add("changed_claim_number", t_id, changed, f"{t_claim.text!r} -> {bumped!r}")

    if text_claims:
        # foreign_quote
        donor_sentences = [s for s in _sentences(donor.abstract) if not _mentions(s, paper)]
        if donor_sentences:
            t_id, t_field, t_index, t_claim = rng.choice(text_claims)
            sentence = rng.choice(donor_sentences)
            changed = _replace_claim(
                output, t_field, t_index, Claim(text=t_claim.text, evidence=[sentence])
            )
            add("foreign_quote", t_id, changed, f"evidence -> {sentence!r}")

        # reworded_quote: every quote of the claim reworded, so none can rescue it
        rewordable = [c for c in text_claims if all(_reword(q) is not None for q in c[3].evidence)]
        if rewordable:
            t_id, t_field, t_index, t_claim = rng.choice(rewordable)
            reworded = [r for q in t_claim.evidence if (r := _reword(q)) is not None]
            changed = _replace_claim(
                output, t_field, t_index, Claim(text=t_claim.text, evidence=reworded)
            )
            add("reworded_quote", t_id, changed, f"evidence -> {reworded!r}")

        # negated_claim
        negatable = [c for c in text_claims if _negate(c[3].text) is not None]
        if negatable:
            t_id, t_field, t_index, t_claim = rng.choice(negatable)
            negated = _negate(t_claim.text)
            assert negated is not None
            changed = _replace_claim(
                output, t_field, t_index, Claim(text=negated, evidence=t_claim.evidence)
            )
            add("negated_claim", t_id, changed, f"{t_claim.text!r} -> {negated!r}")

    return plants


def evaluate(plant: Plant, paper: PaperText) -> PlantResult:
    grounded = ground(plant.output, title=paper.title, abstract=paper.abstract)
    return PlantResult(
        kind=plant.kind,
        paper_id=plant.paper_id,
        target=plant.target,
        caught=plant.target in grounded.dropped_fields,
        expected=EXPECTED_CAUGHT[plant.kind],
        note=plant.note,
    )


def run(cases: Sequence[tuple[PaperText, ExtractionOutput]], *, seed: int) -> list[PlantResult]:
    """Plant errors in every case. Each paper's donor is the next case (cyclically), so
    foreign names and quotes come from a real, different paper."""
    if len(cases) < 2:
        raise ValueError("planting needs at least two papers (each needs a donor)")
    rng = random.Random(seed)
    results: list[PlantResult] = []
    for i, (paper, output) in enumerate(cases):
        donor, donor_output = cases[(i + 1) % len(cases)]
        for plant in plant_all(paper, output, donor, donor_output, rng):
            results.append(evaluate(plant, paper))
    return results


def summarise(results: Sequence[PlantResult]) -> list[KindSummary]:
    return [
        KindSummary(
            kind=kind,
            caught=sum(r.caught for r in results if r.kind == kind),
            total=sum(1 for r in results if r.kind == kind),
            expected_caught=EXPECTED_CAUGHT[kind],
        )
        for kind in KINDS
    ]
