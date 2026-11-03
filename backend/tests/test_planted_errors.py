"""The planted-error harness (protocol section 7), on fictional papers. Offline."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest
from eval.planted_errors import (
    EXPECTED_CAUGHT,
    KINDS,
    evaluate,
    plant_all,
    run,
    summarise,
)

from app.extraction.extractor import PaperText
from app.extraction.grounding import ground
from app.extraction.schemas import ExtractionOutput

FIXTURES = Path(__file__).parent / "fixtures" / "llm"
_SPARSE = json.loads((FIXTURES / "sparse_rag_paper.json").read_text())
SPARSE = PaperText("2401.00001", _SPARSE["title"], _SPARSE["abstract"])

DONOR = PaperText(
    "2401.00002",
    "BenchQA: A Benchmark for Multi-Hop Question Answering over Tables",
    "We introduce BenchQA, a benchmark of 12,000 questions that require reasoning over tables "
    "and text. Existing systems reach only 41.3 F1 on BenchQA while humans reach 88.0 F1. "
    "We evaluate on HybridQA and WikiTableQuestions to compare table reasoning methods. Our "
    "analysis shows that current retrievers fail when evidence spans several tables.",
)
DONOR_QUOTE = "We evaluate on HybridQA and WikiTableQuestions to compare table reasoning methods"


def sparse_output() -> ExtractionOutput:
    data: dict[str, Any] = json.loads((FIXTURES / "good.json").read_text())
    # Give one free-text claim a number, so changed_claim_number has a target.
    data["contributions"][0]["text"] = "Exact match on Natural Questions up by 2.1 points"
    return ExtractionOutput.model_validate(data)


def donor_output() -> ExtractionOutput:
    claim = {"text": "", "evidence": [DONOR_QUOTE]}
    return ExtractionOutput.model_validate(
        {
            "problem": None,
            "method_name": None,
            "method_summary": None,
            "contributions": [],
            "techniques": [],
            "tasks": [],
            "datasets": [{**claim, "text": "HybridQA"}, {**claim, "text": "WikiTableQuestions"}],
            "metrics": [],
            "limitations": [],
            "builds_on": [],
            "paper_type": "benchmark",
            "novelty_claim": None,
            "confidence": 0.8,
        }
    )


CASES = [(SPARSE, sparse_output()), (DONOR, donor_output())]


def claim_ids(output: ExtractionOutput) -> dict[str, Any]:
    flat = output.model_dump()
    ids: dict[str, Any] = {}
    for key, value in flat.items():
        if isinstance(value, list):
            for i, item in enumerate(value):
                ids[f"{key}[{i}]"] = item
        else:
            ids[key] = value
    return ids


def test_every_kind_is_planted_on_a_paper_that_offers_targets():
    plants = plant_all(SPARSE, sparse_output(), DONOR, donor_output(), random.Random(0))
    assert {p.kind for p in plants} == set(KINDS)


def test_each_plant_changes_exactly_its_target_claim():
    original = claim_ids(sparse_output())
    for plant in plant_all(SPARSE, sparse_output(), DONOR, donor_output(), random.Random(0)):
        changed = claim_ids(plant.output)
        differing = {k for k in original if original[k] != changed[k]}
        assert differing == {plant.target}, plant.kind


def test_each_kind_is_caught_exactly_as_designed():
    summaries = {s.kind: s for s in summarise(run(CASES, seed=0))}
    for kind in KINDS:
        summary = summaries[kind]
        assert summary.total >= 1, kind
        assert summary.as_expected, (kind, summary.caught, summary.total)
    # The two kinds the design cannot catch are exactly the ones about meaning.
    assert {k for k, v in EXPECTED_CAUGHT.items() if not v} == {
        "changed_claim_number",
        "negated_claim",
    }
    assert summaries["negated_claim"].rate == 0.0
    assert summaries["foreign_quote"].rate == 1.0


def test_only_claims_kept_before_the_change_are_planted():
    data = json.loads((FIXTURES / "hallucinated_quote.json").read_text())
    output = ExtractionOutput.model_validate(data)
    assert (
        "contributions[0]"
        in ground(output, title=SPARSE.title, abstract=SPARSE.abstract).dropped_fields
    )
    for seed in range(20):
        plants = plant_all(SPARSE, output, DONOR, donor_output(), random.Random(seed))
        assert all(p.target != "contributions[0]" for p in plants)


def test_a_foreign_name_must_really_be_foreign():
    # The donor names here all occur in the SparseRAG abstract, so no foreign_name plant.
    data = donor_output().model_dump()
    data["datasets"] = [
        {"text": "Natural Questions", "evidence": [DONOR_QUOTE]},
        {"text": "TriviaQA", "evidence": [DONOR_QUOTE]},
    ]
    native = ExtractionOutput.model_validate(data)
    plants = plant_all(SPARSE, sparse_output(), DONOR, native, random.Random(0))
    assert "foreign_name" not in {p.kind for p in plants}


def test_results_are_reproducible_for_a_seed():
    assert run(CASES, seed=7) == run(CASES, seed=7)


def test_planting_needs_a_donor():
    with pytest.raises(ValueError, match="at least two"):
        run(CASES[:1], seed=0)


def test_evaluate_reports_the_expectation_alongside_the_outcome():
    plant = next(
        p
        for p in plant_all(SPARSE, sparse_output(), DONOR, donor_output(), random.Random(0))
        if p.kind == "negated_claim"
    )
    result = evaluate(plant, SPARSE)
    assert (result.caught, result.expected) == (False, False)
    assert result.note.startswith("'") and "It is not the case that" in result.note
