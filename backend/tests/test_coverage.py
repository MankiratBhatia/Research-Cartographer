"""The coverage statement (plan section 12.6, A52): every printed number is a field."""

from __future__ import annotations

import ast
import dataclasses
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from app.landscape.coverage import (
    CLOSING,
    CoverageFacts,
    ExtractionCounts,
    build_coverage,
    coverage_numbers,
    coverage_statement,
)

NUMBER_KEYS = {
    "queries",
    "papers_found",
    "papers_ranked",
    "papers_selected",
    "papers_usable",
    "extraction",
    "year_min",
    "year_max",
    "generated_on",
    "extraction_model",
    "extraction_prompt_version",
    "embedding_model",
    "landscape_model",
    "label_prompt_version",
    "overview_prompt_version",
}
TEXT_KEYS = (
    "extraction_model",
    "extraction_prompt_version",
    "embedding_model",
    "landscape_model",
    "label_prompt_version",
    "overview_prompt_version",
)


def facts(**changes: Any) -> CoverageFacts:
    base = CoverageFacts(
        queries=4,
        papers_found=128,
        papers_ranked=128,
        papers_selected=40,
        papers_usable=37,
        extraction=ExtractionCounts(ok=37, unusable=1, failed=2, missing=0),
        year_min=2017,
        year_max=2026,
        generated_at=datetime(2026, 9, 18, 12, 30, tzinfo=UTC),
        extraction_model="claude-haiku-5-5",
        extraction_prompt_version="extract_v3",
        embedding_model="bge-small-en-v1.5",
        landscape_model="claude-haiku-5-5",
        label_prompt_version="label_v1",
        overview_prompt_version="overview_v1",
    )
    return dataclasses.replace(base, **changes)


def printed_numbers(statement: str, numbers: dict[str, Any]) -> list[str]:
    """Numbers in the statement once model names and prompt versions are removed."""
    text = statement
    for key in TEXT_KEYS:
        text = text.replace(numbers[key], " ")
    text = text.replace(numbers["generated_on"], " DATE ")
    return re.findall(r"\d+", text)


def field_values(numbers: dict[str, Any]) -> set[str]:
    values = [numbers[k] for k in ("queries", "papers_found", "papers_ranked")]
    values += [numbers[k] for k in ("papers_selected", "papers_usable", "year_min", "year_max")]
    values += list(numbers["extraction"].values())
    return {str(v) for v in values if v is not None}


def test_the_plan_example() -> None:
    coverage = build_coverage(facts())
    assert coverage["statement"] == (
        "Searched arXiv with 4 queries; found 128 unique papers; ranked all 128; selected the "
        "top 40 papers and extracted usable insights from 37 (1 unusable, 2 failed); "
        "publication years span 2017–2026. Generated 2026-09-18 with claude-haiku-5-5 / "
        "extract_v3 / bge-small-en-v1.5; theme labels and overview by claude-haiku-5-5 / "
        "label_v1 / overview_v1. This map reflects arXiv only and excludes work published "
        "elsewhere."
    )


def test_numbers_have_exactly_the_contract_keys() -> None:
    numbers = coverage_numbers(facts())
    assert set(numbers) == NUMBER_KEYS
    assert numbers["extraction"] == {"ok": 37, "unusable": 1, "failed": 2, "missing": 0}
    assert numbers["generated_on"] == "2026-09-18"
    assert (numbers["year_min"], numbers["year_max"]) == (2017, 2026)
    assert numbers["queries"] == 4 and numbers["papers_usable"] == 37


VARIANTS: list[dict[str, Any]] = [
    {},
    {"extraction": ExtractionCounts(ok=37, unusable=0, failed=0, missing=3)},
    {
        "papers_usable": 40,
        "extraction": ExtractionCounts(ok=40, unusable=0, failed=0, missing=0),
    },
    {"year_min": None, "year_max": None},
    {"year_min": 2024, "year_max": 2024},
    {"queries": 1, "papers_found": 1, "papers_ranked": 1, "papers_selected": 1},
    {"papers_found": 150, "papers_ranked": 128},
    {"generated_at": datetime(2026, 9, 18, 23, 30, tzinfo=timezone(timedelta(hours=-5)))},
]


@pytest.mark.parametrize("changes", VARIANTS)
def test_every_printed_number_is_a_numbers_field(changes: dict[str, Any]) -> None:
    if changes.get("papers_selected") == 1:
        changes = {
            **changes,
            "papers_usable": 1,
            "extraction": ExtractionCounts(ok=1, unusable=0, failed=0, missing=0),
        }
    coverage = build_coverage(facts(**changes))
    numbers = coverage["numbers"]
    assert numbers["generated_on"] in coverage["statement"]
    printed = printed_numbers(coverage["statement"], numbers)
    assert printed, coverage["statement"]
    assert set(printed) <= field_values(numbers), (printed, coverage["statement"])
    assert coverage["statement"].endswith(CLOSING)


def test_zero_failures_print_no_zero() -> None:
    statement = coverage_statement(
        facts(papers_usable=40, extraction=ExtractionCounts(ok=40, unusable=0, failed=0, missing=0))
    )
    assert "from 40 (no extraction failures);" in statement
    assert " 0 " not in statement


def test_only_non_zero_outcomes_are_listed() -> None:
    statement = coverage_statement(
        facts(extraction=ExtractionCounts(ok=37, unusable=0, failed=0, missing=3))
    )
    assert "from 37 (3 not extracted);" in statement
    assert "unusable" not in statement and "failed" not in statement


def test_no_dated_paper_prints_no_span() -> None:
    coverage = build_coverage(facts(year_min=None, year_max=None))
    assert "no selected paper has a publication date." in coverage["statement"]
    assert "span" not in coverage["statement"]
    assert coverage["numbers"]["year_min"] is None and coverage["numbers"]["year_max"] is None


def test_a_single_year() -> None:
    statement = coverage_statement(facts(year_min=2024, year_max=2024))
    assert "every dated paper was published in 2024." in statement
    assert "2024–2024" not in statement


def test_singular_forms() -> None:
    statement = coverage_statement(
        facts(
            queries=1,
            papers_found=1,
            papers_ranked=1,
            papers_selected=1,
            papers_usable=1,
            extraction=ExtractionCounts(ok=1, unusable=0, failed=0, missing=0),
        )
    )
    assert statement.startswith(
        "Searched arXiv with 1 query; found 1 unique paper; ranked 1; selected the top 1 paper "
    )


def test_ranked_all_only_when_every_found_paper_was_ranked() -> None:
    assert "; ranked all 128;" in coverage_statement(facts())
    statement = coverage_statement(facts(papers_found=150, papers_ranked=128))
    assert "found 150 unique papers; ranked 128;" in statement


def test_generated_on_is_the_utc_date() -> None:
    late_evening_west = datetime(2026, 9, 18, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert coverage_numbers(facts(generated_at=late_evening_west))["generated_on"] == "2026-09-19"
    naive = datetime(2026, 9, 18, 23, 30)
    assert coverage_numbers(facts(generated_at=naive))["generated_on"] == "2026-09-18"


def test_same_inputs_give_identical_output() -> None:
    assert build_coverage(facts()) == build_coverage(facts())


@pytest.mark.parametrize(
    "changes",
    [
        {"queries": -1},
        {"extraction": ExtractionCounts(ok=37, unusable=1, failed=1, missing=0)},  # sums to 39
        {"papers_usable": 36},
        {"year_min": 2020, "year_max": None},
        {"year_min": 2026, "year_max": 2020},
        {"landscape_model": " "},
    ],
)
def test_inconsistent_facts_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        build_coverage(facts(**changes))


def test_the_module_is_pure() -> None:
    path = Path(__file__).resolve().parents[1] / "app" / "landscape" / "coverage.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    modules |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert modules <= {"__future__", "dataclasses", "datetime", "typing"}
