"""Grounding a model output against its paper. The fixture paper (SparseRAG) is fictional."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.extraction.grounding import GroundedInsight, GroundedMetric, ground
from app.extraction.schemas import ExtractionOutput

FIXTURES = Path(__file__).parent / "fixtures" / "llm"
PAPER: dict[str, str] = json.loads((FIXTURES / "sparse_rag_paper.json").read_text())
TITLE, ABSTRACT = PAPER["title"], PAPER["abstract"]

Q_METHOD = (
    "a retrieval-augmented generator that indexes passages with learned sparse vectors and "
    "an inverted index"
)
Q_RESULT = (
    "SparseRAG improves exact match on Natural Questions by 2.1 points while reducing "
    "retrieval latency by 63%"
)
FAKE_QUOTE = "SparseRAG outperforms every previous system on all open-domain benchmarks"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text())
    return data


def run(data: dict[str, Any]) -> GroundedInsight:
    return ground(ExtractionOutput.model_validate(data), title=TITLE, abstract=ABSTRACT)


def empty_output() -> dict[str, Any]:
    data = load("good")
    for key in ("problem", "method_name", "method_summary", "novelty_claim"):
        data[key] = None
    for key in ("contributions", "techniques", "tasks", "datasets", "metrics", "limitations"):
        data[key] = []
    data["builds_on"] = []
    return data


def test_a_fully_supported_output_keeps_everything_and_is_verified():
    insight = run(load("good"))

    assert insight.verified and insight.usable
    assert (insight.claims_returned, insight.claims_dropped) == (13, 0)
    assert insight.dropped_fields == ()
    assert insight.method_name == "SparseRAG"
    assert insight.datasets == ("Natural Questions", "TriviaQA")
    assert insight.builds_on == ("DPR", "BART")
    assert insight.metrics == (GroundedMetric("exact match", "2.1 points", "Natural Questions"),)
    assert insight.novelty_claim is None and insight.paper_type == "method"
    assert {s.field for s in insight.spans} == {
        "problem",
        "method_name",
        "method_summary",
        "contributions[0]",
        "techniques[0]",
        "techniques[1]",
        "tasks[0]",
        "datasets[0]",
        "datasets[1]",
        "metrics[0]",
        "limitations[0]",
        "builds_on[0]",
        "builds_on[1]",
    }


def test_every_span_is_a_real_slice_of_the_paper():
    for span in run(load("good")).spans:
        raw = ABSTRACT if span.source == "abstract" else TITLE
        assert raw[span.char_start : span.char_end] == span.quote
        assert span.match_score == 1.0


def test_a_hallucinated_quote_drops_its_field_but_keeps_the_insight():
    """The most important test in the repo (plan Phase 4): an invented quote is never
    accepted as evidence; its claim is dropped and recorded, and the rest survives."""
    insight = run(load("hallucinated_quote"))

    assert insight.contributions == ()
    assert insight.dropped_fields == ("contributions[0]",)
    assert not insight.verified
    assert insight.usable  # 1 of 13 claims dropped; the insight is still kept
    assert (insight.claims_returned, insight.claims_dropped) == (13, 1)
    assert all(s.field != "contributions[0]" for s in insight.spans)
    assert all(FAKE_QUOTE not in s.quote for s in insight.spans)
    assert insight.problem is not None and insight.method_summary is not None


def test_a_claim_with_no_quotes_is_dropped():
    data = load("good")
    data["problem"]["evidence"] = []
    insight = run(data)
    assert insight.problem is None and insight.dropped_fields == ("problem",)


def test_a_changed_meaning_quote_is_not_evidence():
    data = load("good")
    data["contributions"][0]["evidence"] = [Q_RESULT.replace("2.1 points", "9.1 points")]
    data["metrics"][0]["evidence"] = [Q_RESULT.replace("improves", "degrades")]
    insight = run(data)
    assert insight.contributions == () and insight.metrics == ()
    assert insight.dropped_fields == ("contributions[0]", "metrics[0]")


def test_one_good_quote_is_enough_and_duplicate_places_become_one_span():
    data = load("good")
    data["method_summary"]["evidence"] = [FAKE_QUOTE, Q_METHOD, Q_METHOD.upper()]
    insight = run(data)
    assert insight.method_summary is not None and "method_summary" not in insight.dropped_fields
    assert [s.field for s in insight.spans].count("method_summary") == 1


def test_name_like_items_must_appear_in_the_paper_themselves():
    data = load("good")
    data["techniques"].append({"text": "graph neural network", "evidence": [Q_METHOD]})
    data["datasets"].append({"text": "SQuAD", "evidence": [Q_RESULT]})
    data["builds_on"].append({"text": "T5", "evidence": [Q_RESULT]})
    insight = run(data)
    assert insight.techniques == ("learned sparse vectors", "inverted index")
    assert insight.datasets == ("Natural Questions", "TriviaQA")
    assert insight.builds_on == ("DPR", "BART")
    assert insight.dropped_fields == ("techniques[2]", "datasets[2]", "builds_on[2]")


def test_free_text_claims_are_checked_for_a_real_quote_only():
    data = load("good")
    data["limitations"][0]["text"] = "Needs several passages for multi-hop questions"
    assert run(data).limitations == ("Needs several passages for multi-hop questions",)


def test_a_metric_value_must_appear_in_one_of_its_quotes():
    data = load("good")
    data["metrics"].append(
        {"name": "latency", "value": "63%", "dataset": None, "evidence": [Q_RESULT]}
    )
    data["metrics"].append(
        {"name": "recall", "value": "71.2", "dataset": None, "evidence": [Q_RESULT]}
    )
    insight = run(data)
    assert [m.value for m in insight.metrics] == ["2.1 points", "63%"]
    assert insight.dropped_fields == ("metrics[2]",)


def test_a_metric_dataset_missing_from_the_paper_is_nulled_not_kept():
    data = load("good")
    data["metrics"][0]["dataset"] = "MS MARCO"
    insight = run(data)
    assert insight.metrics == (GroundedMetric("exact match", "2.1 points", None),)
    assert insight.dropped_fields == ("metrics[0].dataset",)
    assert insight.claims_dropped == 0  # the metric itself is kept
    assert not insight.verified and insight.usable


def test_method_name_must_appear_in_the_paper_and_gets_a_span():
    insight = run(load("good"))
    span = next(s for s in insight.spans if s.field == "method_name")
    assert span.source == "abstract" and span.quote == "SparseRAG"

    data = load("good")
    data["method_name"] = "DenseRAG++"
    insight = run(data)
    assert insight.method_name is None and insight.dropped_fields == ("method_name",)


def test_spans_follow_the_kept_list_and_drops_use_the_models_numbering():
    data = load("good")
    real = data["contributions"][0]
    data["contributions"] = [{"text": "Invented", "evidence": [FAKE_QUOTE]}, real]
    insight = run(data)
    assert insight.contributions == (real["text"],)
    assert insight.dropped_fields == ("contributions[0]",)  # the model's first item
    assert "contributions[0]" in {s.field for s in insight.spans}  # the first kept item


def test_more_than_half_dropped_is_unusable_and_exactly_half_is_not():
    data = empty_output()
    data["problem"] = load("good")["problem"]
    data["contributions"] = [{"text": "Invented", "evidence": [FAKE_QUOTE]}]
    half = run(data)
    assert (half.claims_returned, half.claims_dropped) == (2, 1) and half.usable

    data["limitations"] = [{"text": "Also invented", "evidence": [FAKE_QUOTE]}]
    over = run(data)
    assert (over.claims_returned, over.claims_dropped) == (3, 2) and not over.usable
    assert over.problem is not None  # what survived is still reported


def test_an_output_that_claims_nothing_is_unusable_not_verified():
    insight = run(empty_output())
    assert insight.claims_returned == 0
    assert not insight.usable and not insight.verified
    assert insight.spans == () and insight.dropped_fields == ()


@pytest.mark.parametrize("confidence", [0.0, 0.42, 1.0])
def test_paper_type_and_confidence_pass_through_and_are_not_claims(confidence: float):
    data = empty_output()
    data["paper_type"], data["confidence"] = "survey", confidence
    insight = run(data)
    assert (insight.paper_type, insight.confidence) == ("survey", confidence)
    assert insight.claims_returned == 0
