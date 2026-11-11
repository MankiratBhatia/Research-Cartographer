"""Turn a validated model output into grounded content: keep what the paper supports,
drop the rest (plan section 10.4, decisions D1 and B4-B5).

A claim is kept only with at least one quote the verifier locates in the title or
abstract. Short name-like claims (techniques, datasets, tasks, builds_on) must also
appear in the text themselves; a metric's value must appear in one of its accepted
quotes; `method_name` needs no quote but must appear in the text. Free-text claims
(problem, method_summary, contributions, limitations, novelty_claim) are checked only for
a real quote: whether the quote supports them is measured by the gold evaluation, not
assumed here. Nothing is ever rewritten or filled in; a dropped claim is simply absent.

Counting: every single-value field the model filled and every list item is one claim;
`paper_type` and `confidence` are not claims. Spans are numbered by the kept list
(`contributions[0]` is the first kept contribution); `dropped_fields` uses the model's
own numbering (`contributions[2]` is the third one it returned).

Dependency rule: may import only `app.extraction.*`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.extraction.schemas import Claim, ExtractionOutput, Metric, PaperTypeName
from app.extraction.verifier import Source, SpanMatch, find_phrase, locate_quote, normalise

UNUSABLE_DROP_SHARE = 0.5  # more than this share of claims dropped -> unusable


@dataclass(frozen=True)
class GroundedSpan:
    field: str  # e.g. contributions[0], numbered within the kept list
    quote: str  # the raw text of the paper, not the model's copy of it
    source: Source
    char_start: int
    char_end: int
    match_score: float


@dataclass(frozen=True)
class GroundedMetric:
    name: str
    value: str
    dataset: str | None


@dataclass(frozen=True)
class GroundedInsight:
    paper_type: PaperTypeName
    confidence: float
    claims_returned: int
    claims_dropped: int
    problem: str | None = None
    method_name: str | None = None
    method_summary: str | None = None
    contributions: tuple[str, ...] = ()
    techniques: tuple[str, ...] = ()
    tasks: tuple[str, ...] = ()
    datasets: tuple[str, ...] = ()
    metrics: tuple[GroundedMetric, ...] = ()
    limitations: tuple[str, ...] = ()
    builds_on: tuple[str, ...] = ()
    novelty_claim: str | None = None
    spans: tuple[GroundedSpan, ...] = ()
    dropped_fields: tuple[str, ...] = ()

    @property
    def verified(self) -> bool:
        """At least one claim, and nothing at all dropped (a nulled dataset included)."""
        return self.claims_returned > 0 and not self.dropped_fields

    @property
    def usable(self) -> bool:
        """False when nothing was claimed or more than half of the claims were dropped."""
        if self.claims_returned == 0:
            return False
        return self.claims_dropped <= UNUSABLE_DROP_SHARE * self.claims_returned


@dataclass
class _Paper:
    title: str
    abstract: str
    norm_title: str = field(init=False)
    norm_abstract: str = field(init=False)

    def __post_init__(self) -> None:
        self.norm_title = normalise(self.title).text
        self.norm_abstract = normalise(self.abstract).text

    def mentions(self, phrase: str) -> bool:
        needle = normalise(phrase).text
        return find_phrase(needle, self.norm_abstract) != -1 or (
            find_phrase(needle, self.norm_title) != -1
        )

    def locate(self, quotes: Sequence[str]) -> list[SpanMatch]:
        """Accepted quotes, each place in the paper once."""
        found: dict[tuple[str, int, int], SpanMatch] = {}
        for quote in quotes:
            match = locate_quote(quote, title=self.title, abstract=self.abstract)
            if match is not None:
                found.setdefault((match.source, match.char_start, match.char_end), match)
        return list(found.values())

    def locate_name(self, phrase: str) -> SpanMatch | None:
        """Where a name occurs verbatim (after normalisation), as a span; abstract first."""
        needle = normalise(phrase).text
        sources: tuple[tuple[Source, str], ...] = (
            ("abstract", self.abstract),
            ("title", self.title),
        )
        for source, raw in sources:
            norm = normalise(raw)
            index = find_phrase(needle, norm.text)
            if index != -1:
                start, end = norm.raw_span(index, index + len(needle))
                return SpanMatch(source, start, end, raw[start:end], 1.0)
        return None


class _Collector:
    def __init__(self) -> None:
        self.returned = 0
        self.dropped = 0
        self.spans: list[GroundedSpan] = []
        self.dropped_fields: list[str] = []

    def keep(self, name: str, matches: Sequence[SpanMatch]) -> None:
        self.returned += 1
        self.spans.extend(
            GroundedSpan(name, m.text, m.source, m.char_start, m.char_end, m.score) for m in matches
        )

    def drop(self, name: str) -> None:
        self.returned += 1
        self.dropped += 1
        self.dropped_fields.append(name)


def ground(output: ExtractionOutput, *, title: str, abstract: str) -> GroundedInsight:
    paper, out = _Paper(title, abstract), _Collector()

    def single(name: str, claim: Claim | None) -> str | None:
        if claim is None:
            return None
        matches = paper.locate(claim.evidence)
        if not matches:
            out.drop(name)
            return None
        out.keep(name, matches)
        return claim.text

    def items(name: str, claims: Sequence[Claim], *, must_mention: bool) -> tuple[str, ...]:
        kept: list[str] = []
        for index, claim in enumerate(claims):
            matches = paper.locate(claim.evidence)
            if not matches or (must_mention and not paper.mentions(claim.text)):
                out.drop(f"{name}[{index}]")
                continue
            out.keep(f"{name}[{len(kept)}]", matches)
            kept.append(claim.text)
        return tuple(kept)

    def metrics(metrics_out: Sequence[Metric]) -> tuple[GroundedMetric, ...]:
        kept: list[GroundedMetric] = []
        for index, metric in enumerate(metrics_out):
            value = normalise(metric.value).text
            matches = [
                m
                for m in paper.locate(metric.evidence)
                if find_phrase(value, normalise(m.text).text) != -1
            ]
            if not matches:
                out.drop(f"metrics[{index}]")
                continue
            dataset = metric.dataset
            if dataset is not None and not paper.mentions(dataset):
                out.dropped_fields.append(f"metrics[{index}].dataset")  # nulled, not a claim
                dataset = None
            out.keep(f"metrics[{len(kept)}]", matches)
            kept.append(GroundedMetric(metric.name, metric.value, dataset))
        return tuple(kept)

    def method_name(name: str | None) -> str | None:
        if name is None:
            return None
        located = paper.locate_name(name)
        if located is None:
            out.drop("method_name")
            return None
        out.keep("method_name", [located])
        return name

    # Evaluated in field order, so spans and dropped_fields follow the schema's order.
    problem = single("problem", output.problem)
    name = method_name(output.method_name)
    method_summary = single("method_summary", output.method_summary)
    contributions = items("contributions", output.contributions, must_mention=False)
    techniques = items("techniques", output.techniques, must_mention=True)
    tasks = items("tasks", output.tasks, must_mention=True)
    datasets = items("datasets", output.datasets, must_mention=True)
    kept_metrics = metrics(output.metrics)
    limitations = items("limitations", output.limitations, must_mention=False)
    builds_on = items("builds_on", output.builds_on, must_mention=True)
    novelty_claim = single("novelty_claim", output.novelty_claim)
    return GroundedInsight(
        paper_type=output.paper_type,
        confidence=output.confidence,
        claims_returned=out.returned,
        claims_dropped=out.dropped,
        problem=problem,
        method_name=name,
        method_summary=method_summary,
        contributions=contributions,
        techniques=techniques,
        tasks=tasks,
        datasets=datasets,
        metrics=kept_metrics,
        limitations=limitations,
        builds_on=builds_on,
        novelty_claim=novelty_claim,
        spans=tuple(out.spans),
        dropped_fields=tuple(out.dropped_fields),
    )
