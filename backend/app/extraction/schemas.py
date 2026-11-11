"""The extraction output the model must return, validated by Pydantic (plan section 10.3).

Each claim carries its own evidence quotes instead of pointing into one shared evidence
list by field name, so a quote cannot be attached to the wrong item. Every field is
required: the model says "nothing" with `null` or `[]`, never by omission.

Size limits live here rather than in the provider's JSON schema, which cannot express
them; a breach is a validation error, which the extractor answers with one repair call.
Quote length (5-25 words) is not checked here: an out-of-range quote is rejected by the
verifier, which drops its claim without spending a request.

Dependency rule: no application imports.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_CLAIM_CHARS = 120
MAX_QUOTES_PER_CLAIM = 3
MAX_CONTRIBUTIONS = 4
MAX_TECHNIQUES = 8
MAX_OTHER_ITEMS = 8  # tasks, datasets, metrics, limitations, builds_on

# Must equal `app.storage.models.PaperType` (a test pins them; extraction may not import it).
PaperTypeName = Literal["method", "survey", "benchmark", "analysis", "application", "position"]

ClaimText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CLAIM_CHARS)
]
Quote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Quotes = Annotated[list[Quote], Field(max_length=MAX_QUOTES_PER_CLAIM)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Claim(_Strict):
    text: ClaimText
    evidence: Quotes


class Metric(_Strict):
    name: ClaimText
    value: ClaimText
    dataset: ClaimText | None
    evidence: Quotes


class ExtractionOutput(_Strict):
    problem: Claim | None
    method_name: ClaimText | None
    method_summary: Claim | None
    contributions: Annotated[list[Claim], Field(max_length=MAX_CONTRIBUTIONS)]
    techniques: Annotated[list[Claim], Field(max_length=MAX_TECHNIQUES)]
    tasks: Annotated[list[Claim], Field(max_length=MAX_OTHER_ITEMS)]
    datasets: Annotated[list[Claim], Field(max_length=MAX_OTHER_ITEMS)]
    metrics: Annotated[list[Metric], Field(max_length=MAX_OTHER_ITEMS)]
    limitations: Annotated[list[Claim], Field(max_length=MAX_OTHER_ITEMS)]
    builds_on: Annotated[list[Claim], Field(max_length=MAX_OTHER_ITEMS)]
    paper_type: PaperTypeName
    novelty_claim: Claim | None
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
