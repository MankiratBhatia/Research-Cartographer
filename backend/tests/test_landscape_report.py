"""The Phase 6 report builder presents what a result file holds (presentation only)."""

from __future__ import annotations

from typing import Any

import pytest
from eval.landscape_report import fallback_usage, render, s12_summary, worst_case_logged


def _check(id_: str, passed: bool | None = True, **details: Any) -> dict[str, Any]:
    return {"id": id_, "passed": passed, "failures": [] if passed else ["x"], "details": details}


def _topic(name: str, *, s12_passed: bool, silhouette: float) -> dict[str, Any]:
    checks = {
        "S1": _check("S1", themes=2),
        "S3": _check("S3", evaluator=silhouette),
        "S8": _check("S8", limitations=4, share_grouped=0.5, groups_size_2_plus=1),
        "S13": _check("S13", scoped_edges=10, versions=1),
    }
    return {
        "topic": name,
        "group": "in_scope",
        "usable": 8,
        "error": None,
        "requests": 4,
        "landscape_worst_inr": 1.0,
        "checks": checks,
        "s12": {
            "id": "S12",
            "passed": s12_passed,
            "failures": [] if s12_passed else ["1 llm_calls rows added"],
            "details": {"reused": s12_passed},
        },
        "dto": {
            "themes": [
                {"label_source": "fallback", "fallback_basis": "concepts"},
                {"label_source": "fallback", "fallback_basis": "top_paper_title"},
            ],
            "overview_source": "template",
            "open_problems": [{"frequency": 3}, {"frequency": 1}],
            "coverage": {
                "llm": {
                    "requests": 4,
                    "events": [
                        {"section": "label", "kind": "unusable"},
                        {"section": "label", "kind": "unusable"},
                        {"section": "overview", "kind": "unusable"},
                        {"section": "overview", "kind": "unusable"},
                    ],
                }
            },
        },
    }


def _result() -> dict[str, Any]:
    good = _topic("good", s12_passed=True, silhouette=0.25)
    bad = _topic("bad", s12_passed=False, silhouette=0.05)
    planted = [
        {"topic": t, "type": "P7", "applicable": False, "detail": "every theme has a plain label"}
        for t in ("good", "bad")
    ] + [{"topic": t, "type": "P1", "applicable": True, "detail": "ok"} for t in ("good", "bad")]
    return {
        "split": "heldout",
        "system": {},
        "topics": [good, bad],
        "S11": {"good": _check("S11"), "bad": _check("S11")},
        "S14": [],
        "S15": {"id": "S15", "passed": True, "failures": [], "details": {"cases": []}},
        "planted": planted,
        "requests": [{"purpose": "label"}, {"purpose": "overview"}],
        "summary": {
            "structural": {
                "by_check": {"S1": {"passed": 2}, "S13": {"passed": 2}},
                "S3_mean_silhouette_in_scope": {
                    "value": 0.15,
                    "low": 0.05,
                    "high": 0.25,
                    "numerator": 0.3,
                    "denominator": 2.0,
                    "topics": 2,
                    "seed": 7,
                    "resamples": 100,
                    "target": 0.2,
                    "verdict": "missed",
                },
            },
            "S11_passed": 2,
            "S11_compared": 2,
            "planted": {
                "P1": {
                    "cases": 2,
                    "applicable": 2,
                    "as_expected": 2,
                    "expected_caught": True,
                    "share_as_expected": 1.0,
                },
                "P7": {
                    "cases": 2,
                    "applicable": 0,
                    "as_expected": 0,
                    "expected_caught": True,
                    "share_as_expected": None,
                },
            },
        },
    }


def test_s12_is_read_from_the_per_topic_records() -> None:
    result = _result()
    assert "S12" not in result["summary"]["structural"]["by_check"]
    s = s12_summary(result)
    assert s["passed"] == 1 and s["failed"] == {"bad": ["1 llm_calls rows added"]}
    text = render(result)
    assert (
        "- S12 re-run (read from the per-topic `s12` records, not from the summary): "
        "passed 1, failed 1 of 2 built; reused the current landscape 1; "
        "failing: bad: 1 llm_calls rows added"
    ) in text
    rows = {
        line.split(" | ")[0]: line
        for line in text.splitlines()
        if line.startswith("| ") and " | in_scope | " in line
    }
    assert "| pass | none |" in rows["| good"]
    assert "| FAIL | S12 |" in rows["| bad"]
    assert (
        "| Re-run makes 0 calls, no new version | S12 passed 1, failed 1 of 2 built | missed |"
        in (text)
    )


def test_a_type_with_no_applicable_case_is_reported_as_not_exercised() -> None:
    text = render(_result())
    (p7,) = [line for line in text.splitlines() if line.startswith("| P7 |")]
    assert "**not exercised on these topics** (every theme has a plain label)" in p7
    assert "| - | - |" in p7
    (p1,) = [line for line in text.splitlines() if line.startswith("| P1 |")]
    assert "not exercised" not in p1
    assert "Behaviour shown only by application unit tests is not counted here." in text


def test_fallback_usage_counts_come_from_the_stored_documents() -> None:
    result = _result()
    f = fallback_usage(result)
    assert f["label_source"] == {"fallback": 4}
    assert f["fallback_basis"] == {"concepts": 2, "top_paper_title": 2}
    assert f["overview_source"] == {"template": 2}
    assert f["b0_requests"] == 8 and f["coverage_requests"] == 8
    assert f["events"] == {"label/unusable": 4, "overview/unusable": 4}
    text = render(result)
    assert "all 8 B0 requests were refused" in text
    assert "real model-written labels and overviews were not evaluated" in text
    assert "| good | 2 | 3 | 4 | 0.500 | 1 |" in text


def test_a_model_written_label_drops_the_all_fallback_statement() -> None:
    result = _result()
    result["topics"][0]["dto"]["themes"][0]["label_source"] = "llm"
    text = render(result)
    assert "real model-written labels and overviews were not evaluated" not in text
    assert "Not every shown label is a fallback" in text


def test_a_mean_is_shown_without_a_count_fraction() -> None:
    text = render(_result())
    assert "S3 mean silhouette (in scope): 0.150 [0.050, 0.250] (mean of 2 topics, seed 7" in text
    assert "0/2" not in text
    assert "in-scope topics at or above 0.20: 1 of 2" in text


def test_without_p2_s18_and_s4_say_what_they_were_met_on() -> None:
    result = _result()
    structural = result["summary"]["structural"]
    structural["S18_verdict"] = "met"
    structural["by_check"]["S4"] = {"passed": 2}
    text = render(result)
    assert (
        "- S18 shown model text is plain: met, on fallback labels and template overviews only"
        in (text)
    )
    assert "- S4 citation validity: by check {'passed': 2}, on template overviews only" in text


def test_held_out_s14_names_its_topics_and_says_it_is_additional() -> None:
    result = _result()
    result["topics"][0]["prepared"] = {"slug": "good-slug"}
    result["S14"] = [
        {"case": "good-slug: fatal on label", "passed": True},
        {"case": "good-slug: fatal on overview", "passed": True},
    ]
    result["summary"].update(S14_passed=2, S14_cases=2)
    text = render(result)
    assert "S14 transactionality on this split's topics good (good-slug): 2 of 2" in text
    assert "those cases are in the development scoring result, not in this file" in text


def test_the_section_8_worst_case_takes_every_logged_request_of_the_topic() -> None:
    result = _result()
    topic = result["topics"][0]
    topic["prepared"] = {"slug": "good-slug"}
    topic["requests"] = 2
    topic["landscape_worst_inr"] = 8 * (1.0 + 2.0) * 90.0  # B0: label 1.0, overview 2.0 USD
    result["requests"] = [
        {"fixture_key": "good-slug", "purpose": "label", "worst_case_usd": 1.0},
        {"fixture_key": "good-slug", "purpose": "overview", "worst_case_usd": 2.0},
        {"fixture_key": "other", "purpose": "label", "worst_case_usd": 9.0},
        {"fixture_key": "good-slug", "purpose": "label_retry", "worst_case_usd": 1.5},
    ]
    assert worst_case_logged(result, topic) == pytest.approx(8 * (1.5 + 2.0) * 90.0)
    assert worst_case_logged(result, result["topics"][1]) is None  # no slug recorded
