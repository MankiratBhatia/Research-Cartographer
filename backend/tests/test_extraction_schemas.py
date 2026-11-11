from __future__ import annotations

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from app.extraction.schemas import (
    MAX_CLAIM_CHARS,
    MAX_CONTRIBUTIONS,
    MAX_OTHER_ITEMS,
    MAX_QUOTES_PER_CLAIM,
    MAX_TECHNIQUES,
    ExtractionOutput,
    PaperTypeName,
)
from app.storage.models import PaperType

FIXTURES = Path(__file__).parent / "fixtures" / "llm"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text())
    return data


def claim(text: str = "A claim", quotes: int = 1) -> dict[str, Any]:
    return {"text": text, "evidence": ["a quote of at least five words"] * quotes}


def test_a_well_formed_output_parses():
    output = ExtractionOutput.model_validate(load("good"))
    assert output.method_name == "SparseRAG" and output.paper_type == "method"
    assert output.problem is not None and len(output.problem.evidence) == 1
    assert [d.text for d in output.datasets] == ["Natural Questions", "TriviaQA"]


def test_the_recorded_schema_violation_is_rejected():
    with pytest.raises(ValidationError, match="contributions"):
        ExtractionOutput.model_validate(load("schema_violation"))


@pytest.mark.parametrize(
    ("field", "limit"),
    [
        ("contributions", MAX_CONTRIBUTIONS),
        ("techniques", MAX_TECHNIQUES),
        ("tasks", MAX_OTHER_ITEMS),
        ("datasets", MAX_OTHER_ITEMS),
        ("limitations", MAX_OTHER_ITEMS),
        ("builds_on", MAX_OTHER_ITEMS),
    ],
)
def test_list_lengths_are_capped(field: str, limit: int):
    data = load("good")
    data[field] = [claim()] * limit
    ExtractionOutput.model_validate(data)
    data[field] = [claim()] * (limit + 1)
    with pytest.raises(ValidationError, match=field):
        ExtractionOutput.model_validate(data)


def test_metrics_are_capped():
    data = load("good")
    data["metrics"] = data["metrics"] * (MAX_OTHER_ITEMS + 1)
    with pytest.raises(ValidationError, match="metrics"):
        ExtractionOutput.model_validate(data)


def test_claim_text_is_capped_and_must_not_be_blank():
    data = load("good")
    data["problem"] = claim("x" * MAX_CLAIM_CHARS)
    ExtractionOutput.model_validate(data)
    for text in ("x" * (MAX_CLAIM_CHARS + 1), "   "):
        data["problem"] = claim(text)
        with pytest.raises(ValidationError, match="problem"):
            ExtractionOutput.model_validate(data)


def test_method_name_and_metric_strings_are_capped():
    data = load("good")
    data["method_name"] = "M" * (MAX_CLAIM_CHARS + 1)
    with pytest.raises(ValidationError, match="method_name"):
        ExtractionOutput.model_validate(data)
    data = load("good")
    data["metrics"][0]["value"] = "9" * (MAX_CLAIM_CHARS + 1)
    with pytest.raises(ValidationError, match="metrics"):
        ExtractionOutput.model_validate(data)


def test_quotes_per_claim_are_capped():
    data = load("good")
    data["problem"] = claim(quotes=MAX_QUOTES_PER_CLAIM)
    ExtractionOutput.model_validate(data)
    data["problem"] = claim(quotes=MAX_QUOTES_PER_CLAIM + 1)
    with pytest.raises(ValidationError, match="evidence"):
        ExtractionOutput.model_validate(data)


@pytest.mark.parametrize("confidence", [-0.1, 1.01])
def test_confidence_must_be_within_zero_and_one(confidence: float):
    data = load("good")
    data["confidence"] = confidence
    with pytest.raises(ValidationError, match="confidence"):
        ExtractionOutput.model_validate(data)


def test_every_field_is_required_and_no_extra_field_is_allowed():
    data = load("good")
    del data["novelty_claim"]  # "nothing" must be said with null, not by omission
    with pytest.raises(ValidationError, match="novelty_claim"):
        ExtractionOutput.model_validate(data)
    data = load("good")
    data["citation_count"] = 120  # never ask the model for a fact we already have
    with pytest.raises(ValidationError, match="citation_count"):
        ExtractionOutput.model_validate(data)


def test_unknown_paper_type_is_rejected():
    data = load("good")
    data["paper_type"] = "tutorial"
    with pytest.raises(ValidationError, match="paper_type"):
        ExtractionOutput.model_validate(data)


def test_paper_types_match_the_storage_enum():
    assert set(get_args(PaperTypeName)) == {member.value for member in PaperType}
