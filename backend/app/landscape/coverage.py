"""The coverage statement (plan section 12.6): the trust surface shown under every landscape.

Input is plain values the pipeline reads from the job's checkpoints and the database (the
definitions are the protocol's, section 17, first row): `queries` (the search checkpoint's
queries), `papers_found` (unique papers found), `papers_ranked` (the ranked pool),
`papers_selected` (rank-checkpoint entries), `papers_usable` (contract C3), the extraction
statuses of the selected papers (`missing` = no insight or the row is gone), the year range
over the dated selected papers, the generation time and the models and prompt versions.

`build_coverage` returns the `statement` and `numbers` keys of `LandscapeDTO.coverage`.

The statement prints ONLY values that are `numbers` fields: nothing derived (no total of
failures, no percentage, no undated count), integers in plain digits with no thousands
separator, the date as `YYYY-MM-DD`. Apart from those, the only digits in it come from the
model names and prompt versions. Shape (plan 12.6), clauses joined by "; ":

    Searched arXiv with 4 queries; found 128 unique papers; ranked all 128; selected the top
    40 papers and extracted usable insights from 37 (1 unusable, 2 failed); publication years
    span 2017–2026. Generated 2026-09-18 with claude-haiku-5-5 / extract_v3 /
    bge-small-en-v1.5; theme labels and overview by claude-haiku-5-5 / label_v1 / overview_v1.
    This map reflects arXiv only and excludes work published elsewhere.

The provenance clause names the landscape model and prompts only for text the model wrote
(`label_sources` and `overview_source`, from the assembled themes and overview; a fallback
or template is never credited to a model, deviation log 2026-11-23). With every label and
the overview model-written it reads as above; otherwise, for example: "theme labels by M /
label_v1, some replaced by deterministic fallbacks; overview by M / overview_v1", or
"theme labels and overview are deterministic fallbacks; no model-written text is shown".
The clause adds no number.

Wording rules: "query"/"queries" and "paper"/"papers" by count; "ranked all N" only when
N = papers found and N > 1, else "ranked N"; the parenthesis lists the non-zero counts of
`unusable`, `failed` and `missing` ("not extracted") in that order, or reads "(no
extraction failures)" when all are zero; the year clause is "publication years span
Y0–Y1" (en dash), "every dated paper was published in Y" for one year, or "no selected
paper has a publication date" when none is dated. `generated_on` is the UTC date of
`generated_at` (a naive datetime is taken as UTC).

Consistency checked (definitional, so a mismatch is a caller bug): every count >= 0; the
four extraction counts sum to `papers_selected`; `papers_usable` = `ok`; the years are both
None or both set with `year_min <= year_max`; every model and prompt string is non-empty.

Dependency rule: pure; the standard library only. No session, settings, clock or network.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

# The `LabelSource` / `OverviewSource` values of `app.landscape.dto` (this module stays pure).
_MODEL_SOURCES = frozenset({"llm", "llm_retry"})

CLOSING = "This map reflects arXiv only and excludes work published elsewhere."


@dataclass(frozen=True)
class ExtractionCounts:
    ok: int
    unusable: int
    failed: int
    missing: int


@dataclass(frozen=True)
class CoverageFacts:
    queries: int
    papers_found: int
    papers_ranked: int
    papers_selected: int
    papers_usable: int
    extraction: ExtractionCounts
    year_min: int | None
    year_max: int | None
    generated_at: datetime
    extraction_model: str
    extraction_prompt_version: str
    embedding_model: str
    landscape_model: str
    label_prompt_version: str
    overview_prompt_version: str


def build_coverage(
    facts: CoverageFacts,
    *,
    label_sources: tuple[str, ...] | list[str],
    overview_source: str,
) -> dict[str, Any]:
    """`{"statement": ..., "numbers": ...}` for `LandscapeDTO.coverage`. `label_sources`
    holds every theme's `label_source`. Both are required: a provenance rule has no default
    that credits the model."""
    numbers = coverage_numbers(facts)
    statement = coverage_statement(
        facts, label_sources=label_sources, overview_source=overview_source
    )
    return {"statement": statement, "numbers": numbers}


def coverage_numbers(facts: CoverageFacts) -> dict[str, Any]:
    _check(facts)
    e = facts.extraction
    return {
        "queries": facts.queries,
        "papers_found": facts.papers_found,
        "papers_ranked": facts.papers_ranked,
        "papers_selected": facts.papers_selected,
        "papers_usable": facts.papers_usable,
        "extraction": {
            "ok": e.ok,
            "unusable": e.unusable,
            "failed": e.failed,
            "missing": e.missing,
        },
        "year_min": facts.year_min,
        "year_max": facts.year_max,
        "generated_on": generated_on(facts.generated_at),
        "extraction_model": facts.extraction_model,
        "extraction_prompt_version": facts.extraction_prompt_version,
        "embedding_model": facts.embedding_model,
        "landscape_model": facts.landscape_model,
        "label_prompt_version": facts.label_prompt_version,
        "overview_prompt_version": facts.overview_prompt_version,
    }


def coverage_statement(
    facts: CoverageFacts,
    *,
    label_sources: tuple[str, ...] | list[str],
    overview_source: str,
) -> str:
    _check(facts)
    e = facts.extraction
    found, ranked = facts.papers_found, facts.papers_ranked
    clauses = [
        f"Searched arXiv with {facts.queries} {_plural(facts.queries, 'query', 'queries')}",
        f"found {found} unique {_plural(found, 'paper', 'papers')}",
        f"ranked all {ranked}" if ranked == found and ranked > 1 else f"ranked {ranked}",
        f"selected the top {facts.papers_selected} "
        f"{_plural(facts.papers_selected, 'paper', 'papers')} and extracted usable insights "
        f"from {facts.papers_usable} {_failures(e)}",
        _years(facts.year_min, facts.year_max),
    ]
    provenance = (
        f"Generated {generated_on(facts.generated_at)} with {facts.extraction_model} / "
        f"{facts.extraction_prompt_version} / {facts.embedding_model}; "
        f"{_written_by(facts, label_sources, overview_source)}."
    )
    return "; ".join(clauses) + ". " + provenance + " " + CLOSING


def _written_by(
    facts: CoverageFacts, label_sources: tuple[str, ...] | list[str], overview_source: str
) -> str:
    """Which shown text the landscape model wrote; no number (S10)."""
    if not label_sources:
        raise ValueError("label_sources is empty (a landscape has at least one theme)")
    model, labels_v, overview_v = (
        facts.landscape_model,
        facts.label_prompt_version,
        facts.overview_prompt_version,
    )
    by_model = [source in _MODEL_SOURCES for source in label_sources]
    overview_by_model = overview_source in _MODEL_SOURCES
    if all(by_model) and overview_by_model:
        return f"theme labels and overview by {model} / {labels_v} / {overview_v}"
    if not any(by_model) and not overview_by_model:
        return (
            "theme labels and overview are deterministic fallbacks; no model-written text is shown"
        )
    if all(by_model):
        labels = f"theme labels by {model} / {labels_v}"
    elif any(by_model):
        labels = f"theme labels by {model} / {labels_v}, some replaced by deterministic fallbacks"
    else:
        labels = "theme labels are deterministic fallbacks"
    overview = (
        f"overview by {model} / {overview_v}"
        if overview_by_model
        else "the overview is the deterministic template"
    )
    return f"{labels}; {overview}"


def generated_on(generated_at: datetime) -> str:
    """The UTC date, `YYYY-MM-DD`; a naive datetime is taken as UTC."""
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=UTC)
    return generated_at.astimezone(UTC).date().isoformat()


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _failures(e: ExtractionCounts) -> str:
    parts = []
    if e.unusable:
        parts.append(f"{e.unusable} unusable")
    if e.failed:
        parts.append(f"{e.failed} failed")
    if e.missing:
        parts.append(f"{e.missing} not extracted")
    return "(" + ", ".join(parts) + ")" if parts else "(no extraction failures)"


def _years(low: int | None, high: int | None) -> str:
    if low is None or high is None:
        return "no selected paper has a publication date"
    if low == high:
        return f"every dated paper was published in {low}"
    return f"publication years span {low}–{high}"


def _check(facts: CoverageFacts) -> None:
    e = facts.extraction
    counts = {
        "queries": facts.queries,
        "papers_found": facts.papers_found,
        "papers_ranked": facts.papers_ranked,
        "papers_selected": facts.papers_selected,
        "papers_usable": facts.papers_usable,
        "extraction.ok": e.ok,
        "extraction.unusable": e.unusable,
        "extraction.failed": e.failed,
        "extraction.missing": e.missing,
    }
    negative = [name for name, value in counts.items() if value < 0]
    if negative:
        raise ValueError(f"negative counts: {negative}")
    if e.ok + e.unusable + e.failed + e.missing != facts.papers_selected:
        raise ValueError("the extraction counts must sum to papers_selected")
    if facts.papers_usable != e.ok:
        raise ValueError("papers_usable must equal the ok extraction count (contract C3)")
    if (facts.year_min is None) != (facts.year_max is None):
        raise ValueError("year_min and year_max are both None or both set")
    if (
        facts.year_min is not None
        and facts.year_max is not None
        and facts.year_min > facts.year_max
    ):
        raise ValueError("year_min must not exceed year_max")
    texts = {
        "extraction_model": facts.extraction_model,
        "extraction_prompt_version": facts.extraction_prompt_version,
        "embedding_model": facts.embedding_model,
        "landscape_model": facts.landscape_model,
        "label_prompt_version": facts.label_prompt_version,
        "overview_prompt_version": facts.overview_prompt_version,
    }
    empty = [name for name, value in texts.items() if not value.strip()]
    if empty:
        raise ValueError(f"empty provenance fields: {empty}")
