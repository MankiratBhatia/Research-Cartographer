"""Automatic metrics for an evaluation run (protocol sections 6 and 12).

Pure functions over per-topic records (`TopicRecord`), so they are tested on synthetic data and
applied unchanged to a real run (`eval/run_report.py` builds the records from a run's recordings
and database). Every metric here is a **diagnostic**: none measures correctness.

Intervals are a topic-level (cluster) bootstrap: claims and papers within a topic are not
independent, so whole topics are resampled. A ratio metric is pooled over the resampled topics
(sum of numerators over sum of denominators).

Papers count toward the per-paper metrics (failure, repair, groundedness, drops) in the topic
that first sent them to the model (`source == "new"`); a paper another topic had already
extracted is served from the run's cache and counted there, so no paper counts twice.
"""

from __future__ import annotations

import re
import statistics
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.extraction.verifier import find_phrase, normalise  # noqa: E402

BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261103
FREE_TEXT_FIELDS = ("problem", "method_summary", "novelty_claim", "contributions", "limitations")
OUT_OF_SCOPE_KINDS = ("out_of_scope", "nonsense")

# Evaluation cues for the datasets role (protocol sections 6 and 9), fixed before any SciREX or
# run output is seen. Matched as whole words on normalised text; "*" matches a word's ending.
EVALUATION_CUES: tuple[str, ...] = (
    "evaluate*",
    "evaluation*",
    "experiment* on",
    "experiment* with",
    "result* on",
    "test* on",
    "tested on",
    "benchmark*",
    "achiev*",
    "outperform*",
    "state of the art",
    "accuracy on",
    "score* on",
    "performance on",
    "trained on",
    "train* on",
    "fine tun* on",
)

STOP_WORDS = frozenset(
    (
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "then",
        "than",
        "that",
        "this",
        "these",
        "those",
        "to",
        "of",
        "in",
        "on",
        "at",
        "by",
        "for",
        "with",
        "from",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "it",
        "its",
        "we",
        "our",
        "us",
        "they",
        "their",
        "them",
        "which",
        "who",
        "whom",
        "whose",
        "what",
        "when",
        "where",
        "why",
        "how",
        "not",
        "no",
        "can",
        "could",
        "may",
        "might",
        "will",
        "would",
        "shall",
        "should",
        "do",
        "does",
        "did",
        "has",
        "have",
        "had",
        "also",
        "both",
        "each",
        "such",
        "into",
        "over",
        "under",
        "more",
        "most",
        "less",
        "least",
        "very",
        "via",
        "per",
        "using",
        "use",
        "used",
        "based",
        "new",
        "one",
        "two",
        "three",
    )
)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_SUFFIXES = ("ing", "ed", "es", "s", "ly")


# ------------------------------------------------------------------------- records


@dataclass(frozen=True)
class ShownClaim:
    field: str  # base field name, e.g. "contributions"
    text: str
    quotes: tuple[str, ...]  # the stored (raw paper) quotes of this claim


@dataclass(frozen=True)
class PaperRecord:
    paper_id: str
    title: str
    abstract: str
    source: str  # new | cached | transport_failed | skipped_budget
    status: str | None  # ok | unusable | failed, when an insight exists
    returned: int = 0  # claims in the accepted model output (0 when failed or not sent)
    kept: int = 0
    returned_by_field: dict[str, int] = field(default_factory=dict)
    dropped_by_field: dict[str, int] = field(default_factory=dict)
    repaired: bool = False  # needed a second logical call
    shown: tuple[ShownClaim, ...] = ()  # only for `ok` insights

    @property
    def sent(self) -> bool:
        """Sent to the model by this topic (transport failures were sent, too)."""
        return self.source in ("new", "transport_failed")


@dataclass(frozen=True)
class TopicRecord:
    topic_id: str
    kind: str  # seed, or an edge kind
    category: str | None
    expected: str | None
    error: str | None  # the error type when the topic's run failed
    papers: tuple[PaperRecord, ...] = ()  # selected papers, in rank order
    pool_ids: tuple[str, ...] = ()
    seed_paper_id: str | None = None
    query_variants: tuple[str, ...] = ()
    cost_known_inr: float = 0.0
    cost_unknown_worst_inr: float = 0.0
    requests: int = 0
    rerun_requests: int | None = None
    ingest_seconds: float | None = None
    rank_seconds: float | None = None
    extract_seconds: float | None = None
    total_seconds: float | None = None

    @property
    def completed(self) -> bool:
        return self.error is None


# ---------------------------------------------------------------------- bootstrap


@dataclass(frozen=True)
class Estimate:
    value: float | None  # None when the denominator is 0
    low: float | None
    high: float | None
    numerator: float
    denominator: float
    topics: int


def pooled(parts: Sequence[tuple[float, float]], *, seed: int = BOOTSTRAP_SEED) -> Estimate:
    """sum(num) / sum(den) with a 95% percentile interval from a topic-level bootstrap."""
    num = np.array([p[0] for p in parts], dtype=float)
    den = np.array([p[1] for p in parts], dtype=float)
    total_den = float(den.sum())
    if not parts or total_den == 0:
        return Estimate(None, None, None, float(num.sum()), total_den, len(parts))
    value = float(num.sum()) / total_den
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(parts), size=(BOOTSTRAP_RESAMPLES, len(parts)))
    sums_den = den[picks].sum(axis=1)
    usable = sums_den > 0
    ratios = num[picks].sum(axis=1)[usable] / sums_den[usable]
    low, high = (float(np.quantile(ratios, 0.025)), float(np.quantile(ratios, 0.975)))
    return Estimate(value, low, high, float(num.sum()), total_den, len(parts))


# -------------------------------------------------------------------- diagnostics


def _stem(word: str) -> str:
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def content_words(text: str) -> set[str]:
    return {
        _stem(w)
        for w in normalise(text).text.split()
        if w not in STOP_WORDS and not w.isdigit() and len(w) > 2
    }


def adds_content(claim: ShownClaim) -> bool:
    """Whether the claim uses a content word none of its quotes contains (not an error rate:
    legitimate paraphrase also adds words)."""
    quoted: set[str] = (
        set().union(*(content_words(q) for q in claim.quotes)) if claim.quotes else set()
    )
    return bool(content_words(claim.text) - quoted)


def numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(text))


def number_mismatch(claim: ShownClaim) -> bool:
    quoted: set[str] = set().union(*(numbers(q) for q in claim.quotes)) if claim.quotes else set()
    return bool(numbers(claim.text) - quoted)


def _cue_pattern(cue: str) -> re.Pattern[str]:
    words = [re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w) for w in cue.split()]
    return re.compile(r"(?<!\S)" + r" ".join(words) + r"(?!\S)")


_CUES = tuple(_cue_pattern(cue) for cue in EVALUATION_CUES)


def has_evaluation_cue(quote: str) -> bool:
    text = normalise(quote).text
    return any(pattern.search(text) for pattern in _CUES)


def cue_parts(topics: Sequence[TopicRecord]) -> list[tuple[float, float]]:
    """Section 9's input from our topics: per in-scope topic with shown `datasets` items from
    new extractions, (items whose quotes carry an evaluation cue, all such items). The same
    items as the role-cue flag rate."""
    parts: list[tuple[float, float]] = []
    for t in topics:
        if t.kind in OUT_OF_SCOPE_KINDS:
            continue
        items = [
            c for p in t.papers if p.source == "new" for c in p.shown if c.field == "datasets"
        ]
        if items:
            cued = sum(any(has_evaluation_cue(q) for q in c.quotes) for c in items)
            parts.append((float(cued), float(len(items))))
    return parts


def lexical_drift(paper: PaperRecord, variants: Sequence[str]) -> bool:
    """True when the paper's title and abstract contain none of the topic's phrasings."""
    text = normalise(f"{paper.title} {paper.abstract}").text
    return not any(find_phrase(normalise(v).text, text) != -1 for v in variants if v.strip())


# -------------------------------------------------------------------- per topic


Part = tuple[float, float]


def _sent(t: TopicRecord) -> list[PaperRecord]:
    return [p for p in t.papers if p.sent]


def _new(t: TopicRecord) -> list[PaperRecord]:
    return [p for p in t.papers if p.source == "new"]


def _free_text(t: TopicRecord) -> list[ShownClaim]:
    return [
        c for p in t.papers if p.source == "new" for c in p.shown if c.field in FREE_TEXT_FIELDS
    ]


PER_TOPIC: dict[str, Callable[[TopicRecord], Part]] = {
    "extraction_failure_rate": lambda t: (
        sum(p.status == "failed" for p in _new(t)),
        len(_sent(t)),
    ),
    "incompleteness_rate": lambda t: (
        sum(
            p.status in ("failed", "unusable") or p.source in ("transport_failed", "skipped_budget")
            for p in t.papers
        ),
        len(t.papers),
    ),
    "budget_skip_rate": lambda t: (
        sum(p.source == "skipped_budget" for p in t.papers),
        len(t.papers),
    ),
    "groundedness": lambda t: (sum(p.kept for p in _new(t)), sum(p.returned for p in _new(t))),
    "repair_rate": lambda t: (sum(p.repaired for p in _new(t)), len(_sent(t))),
    "shown_claims_per_paper": lambda t: (sum(len(p.shown) for p in t.papers), len(t.papers)),
    "has_method_name": lambda t: (
        sum(any(c.field == "method_name" for c in p.shown) for p in t.papers),
        len(t.papers),
    ),
    "has_dataset": lambda t: (
        sum(any(c.field == "datasets" for c in p.shown) for p in t.papers),
        len(t.papers),
    ),
    "has_task": lambda t: (
        sum(any(c.field == "tasks" for c in p.shown) for p in t.papers),
        len(t.papers),
    ),
    "empty_or_unusable": lambda t: (
        sum(p.status != "ok" or not p.shown for p in t.papers),
        len(t.papers),
    ),
    "lexical_drift": lambda t: (
        sum(lexical_drift(p, t.query_variants) for p in t.papers) if t.query_variants else 0,
        len(t.papers) if t.query_variants else 0,
    ),
    "content_word_excess": lambda t: (
        sum(adds_content(c) for c in _free_text(t)),
        len(_free_text(t)),
    ),
    "number_mismatch": lambda t: (
        sum(number_mismatch(c) for c in _free_text(t)),
        len(_free_text(t)),
    ),
    "role_cue_flag_rate": lambda t: (
        sum(
            not any(has_evaluation_cue(q) for q in c.quotes)
            for p in t.papers
            if p.source == "new"
            for c in p.shown
            if c.field == "datasets"
        ),
        sum(1 for p in t.papers if p.source == "new" for c in p.shown if c.field == "datasets"),
    ),
}
# Which way is better, for finding the worst kind of topic.
HIGHER_IS_BETTER = {
    "groundedness": True,
    "shown_claims_per_paper": True,
    "has_method_name": True,
    "has_dataset": True,
    "has_task": True,
}


def drop_rates_by_field(topics: Sequence[TopicRecord]) -> dict[str, Estimate]:
    fields = sorted({f for t in topics for p in _new(t) for f in p.returned_by_field})
    return {
        f: pooled(
            [
                (
                    sum(p.dropped_by_field.get(f, 0) for p in _new(t)),
                    sum(p.returned_by_field.get(f, 0) for p in _new(t)),
                )
                for t in topics
            ]
        )
        for f in fields
    }


# ------------------------------------------------------------------- topic-level


def cost_range(t: TopicRecord) -> tuple[float, float]:
    """(known cost, known cost plus the worst case of unknown-cost requests), in INR."""
    return t.cost_known_inr, t.cost_known_inr + t.cost_unknown_worst_inr


def cold_cost_estimate(t: TopicRecord) -> float | None:
    """The upper cost scaled to what the topic would cost with no other topic's cache: papers
    served from the run's cache are priced at this topic's mean cost per paper sent."""
    sent = len(_sent(t))
    if sent == 0:
        return None
    cached = sum(p.source == "cached" for p in t.papers)
    return cost_range(t)[1] * (sent + cached) / sent


def known_item(t: TopicRecord) -> tuple[bool, int | None] | None:
    """(seed paper in the pool, its rank among the selected papers or None)."""
    if t.seed_paper_id is None:
        return None
    ranks = [i for i, p in enumerate(t.papers, start=1) if p.paper_id == t.seed_paper_id]
    return t.seed_paper_id in t.pool_ids, (ranks[0] if ranks else None)


def produced_map(t: TopicRecord) -> bool:
    """A complete map: the run finished and showed at least one claim."""
    return t.completed and any(p.shown for p in t.papers)


def quantile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    return float(np.quantile(np.array(values, dtype=float), q))


# ------------------------------------------------------------------------- report


@dataclass(frozen=True)
class MetricRow:
    name: str
    overall: Estimate
    by_kind: dict[str, Estimate]
    by_category: dict[str, Estimate]
    worst_kind: str | None


def _worst(name: str, groups: dict[str, Estimate]) -> str | None:
    scored = {k: e.value for k, e in groups.items() if e.value is not None}
    if not scored:
        return None
    pick = max if not HIGHER_IS_BETTER.get(name, False) else min
    return pick(scored, key=lambda k: scored[k])


def metric_rows(topics: Sequence[TopicRecord]) -> list[MetricRow]:
    rows: list[MetricRow] = []
    kinds = sorted({t.kind for t in topics})
    categories = sorted({t.category for t in topics if t.category})
    for name, part in PER_TOPIC.items():
        by_kind = {k: pooled([part(t) for t in topics if t.kind == k]) for k in kinds}
        by_category = {c: pooled([part(t) for t in topics if t.category == c]) for c in categories}
        rows.append(
            MetricRow(
                name=name,
                overall=pooled([part(t) for t in topics]),
                by_kind=by_kind,
                by_category=by_category,
                worst_kind=_worst(name, by_kind),
            )
        )
    return rows


@dataclass(frozen=True)
class Judgement:
    target: str
    verdict: str  # met (with confidence) | met (point estimate only) | missed | not measured
    detail: str


def judge(topics: Sequence[TopicRecord]) -> list[Judgement]:
    """Protocol section 12, for the targets the automatic metrics can judge. `topics` must be
    the in-scope test topics."""
    rows = {r.name: r for r in metric_rows(topics)}
    out: list[Judgement] = []

    def ratio(target: str, metric: str, threshold: float, *, higher: bool) -> None:
        e = rows[metric].overall
        if e.value is None or e.low is None or e.high is None:
            out.append(Judgement(target, "not measured", "no data"))
            return
        bound = e.low if higher else e.high
        point_ok = e.value >= threshold if higher else e.value <= threshold
        sure = bound >= threshold if higher else bound <= threshold
        verdict = (
            "met (with confidence)"
            if sure
            else "met (point estimate only)"
            if point_ok
            else "missed"
        )
        out.append(
            Judgement(
                target,
                verdict,
                f"{e.value:.3f} (95% {e.low:.3f} to {e.high:.3f}), {e.topics} topics",
            )
        )

    ratio("groundedness >= 0.95", "groundedness", 0.95, higher=True)
    ratio("extraction failure rate <= 5%", "extraction_failure_rate", 0.05, higher=False)

    completed = [t for t in topics if t.completed]
    # Per topic: the higher of the upper cost and the cold estimate, so neither unknown costs
    # nor papers served from another topic's cache can make a topic look cheaper.
    costs = [max(cost_range(t)[1], cold_cost_estimate(t) or 0.0) for t in completed]
    if not costs:
        out.append(Judgement("cost <= INR 15 per topic", "not measured", "no completed topic"))
    else:
        median = statistics.median(costs)
        verdict = (
            "met (with confidence)"
            if max(costs) <= 15
            else "met (point estimate only)"
            if median <= 15
            else "missed"
        )
        out.append(
            Judgement(
                "cost <= INR 15 per topic",
                verdict,
                f"median INR {median:.2f}; highest INR {max(costs):.2f}; {len(costs)} topics",
            )
        )

    reruns = [t.rerun_requests for t in completed if t.rerun_requests is not None]
    if not reruns:
        out.append(Judgement("re-run makes 0 calls", "not measured", "no re-run recorded"))
    else:
        clean = all(r == 0 for r in reruns)
        out.append(
            Judgement(
                "re-run makes 0 calls",
                "met (with confidence)" if clean else "missed",
                f"{sum(r == 0 for r in reruns)} of {len(reruns)} topics sent 0 requests",
            )
        )

    seconds = [t.extract_seconds for t in completed if t.extract_seconds is not None]
    p50, p95 = quantile(seconds, 0.5), quantile(seconds, 0.95)
    if p50 is None or p95 is None:
        out.append(Judgement("<= 90 s for 40 papers (extraction)", "not measured", "no timings"))
    else:
        verdict = (
            "met (with confidence)"
            if p95 <= 90
            else "met (point estimate only)"
            if p50 <= 90
            else "missed"
        )
        out.append(
            Judgement(
                "<= 90 s for 40 papers (extraction)", verdict, f"p50 {p50:.1f} s, p95 {p95:.1f} s"
            )
        )
    return out
