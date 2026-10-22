"""Foundation slots: reserve the top ranks for papers with *corroborated* evidence of being
foundational, and leave them empty when that evidence is not there.

The ranker measures how much a paper is about a topic, not how important it is, so a paper
that introduced a method but is mostly about something else (DeepSeekMath and GRPO) can sink.
Instead of inflating its score, this module recognises such papers from evidence. Three kinds
are used, none of which needs a topic-specific rule:

- **origin claim**: the earliest paper in the pool to mention the topic says it introduces or
  proposes it, and precedes the next mention by at least `origin_min_lead_months`.
- **in-pool attribution**: at least `attribution_min_papers` *other* papers in the pool credit
  the paper by its method name (the part of the title before a colon, for example
  "DeepSeekMath") in a sentence that also names the topic.
- **citations**: high citations per year and old enough (the `seminal` rule). Only available
  once citation data has been fetched.

One kind of evidence makes a paper a `candidate`. A paper is `confirmed`, and only then takes a
slot, when two different kinds agree. An acronym or an early mention is never enough. When no
paper is confirmed (a research field has no single origin; a pool has no citation data) the
slots stay empty and ranking is exactly what it was without this feature.

Dependency rule: no application imports beyond `app.ranking.*`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

from app.ranking.config import RankingConfig
from app.ranking.models import Candidate

_DAYS_PER_MONTH = 30.44
ORIGIN, ATTRIBUTION, CITATIONS = "origin", "attribution", "citations"
CONFIRMED, CANDIDATE = "confirmed", "candidate"

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_SUBJECT = re.compile(r"\b(we|our|this (?:paper|work|study)|here)\b", re.IGNORECASE)
_CLAIM_VERB = re.compile(
    r"\b(?:introduc(?:e|es|ed|ing)|propos(?:e|es|ed|ing)|present(?:s|ed|ing)?|"
    r"develop(?:s|ed|ing)?|devis(?:e|es|ed|ing)|coin(?:s|ed)?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Assessment:
    """What is known about one paper's claim to be foundational."""

    index: int
    evidence: tuple[str, ...]  # kinds of evidence found: origin, attribution, citations
    reasons: tuple[str, ...]  # one readable line per kind

    @property
    def status(self) -> str:
        return CONFIRMED if len(self.evidence) >= 2 else CANDIDATE


@dataclass(frozen=True)
class Foundation:
    index: int  # position in the candidate list
    reason: str


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def topic_pattern(variants: Sequence[str]) -> re.Pattern[str] | None:
    phrases = sorted({" ".join(v.split()) for v in variants if v.strip()}, key=len, reverse=True)
    if not phrases:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(p) for p in phrases) + r")(?!\w)", re.I)


def _text(candidate: Candidate) -> str:
    return f"{candidate.title}. {candidate.abstract}"


def claims_introduction(text: str, topic: re.Pattern[str]) -> str | None:
    """The sentence in which the paper says it introduces something named after the topic."""
    for sentence in _SENTENCE_END.split(text):
        verb = _CLAIM_VERB.search(sentence)
        if verb and _SUBJECT.search(sentence) and topic.search(sentence, verb.end()):
            return " ".join(sentence.split())
    return None


def method_name(title: str) -> str | None:
    """The name a paper gives its method: the short head of "Name: subtitle" titles.

    Only distinctive names qualify (CamelCase, hyphenated, or all caps). A title-case word such
    as "Revisiting" is not a name, so it cannot collect false attributions.
    """
    if ":" not in title:
        return None
    head = " ".join(title.split(":", 1)[0].split())
    if not head or len(head.split()) > 2:
        return None
    distinctive = head.isupper() or any(ch.isupper() for ch in head[1:]) or "-" in head
    return head if distinctive else None


def origin_evidence(
    candidates: Sequence[Candidate], variants: Sequence[str], min_lead_months: float
) -> tuple[int, str] | None:
    """`(index, reason)` of the paper that claims to introduce the topic and clearly came first.

    Only the earliest paper to mention the topic can qualify, and it must lead the next mention
    by `min_lead_months`. This is evidence of origin, not proof of it: on its own it only makes
    a candidate.
    """
    topic = topic_pattern(variants)
    if topic is None:
        return None
    mentions: list[tuple[datetime, int]] = []
    for i, c in enumerate(candidates):
        if c.published_at is not None and topic.search(_text(c)):
            mentions.append((_utc(c.published_at), i))
    if len(mentions) < 2:
        return None
    mentions.sort()
    (first_at, first), (next_at, _) = mentions[0], mentions[1]
    lead_months = (next_at - first_at).total_seconds() / 86400 / _DAYS_PER_MONTH
    if lead_months <= 0 or lead_months < min_lead_months - 1e-6:
        return None
    sentence = claims_introduction(_text(candidates[first]), topic)
    if sentence is None:
        return None
    return first, f'origin claim: "{sentence}" ({lead_months:.0f} months before the next mention)'


def attribution_evidence(
    candidates: Sequence[Candidate], variants: Sequence[str], min_papers: int
) -> dict[int, str]:
    """Papers that at least `min_papers` other papers credit by method name alongside the topic."""
    topic = topic_pattern(variants)
    if topic is None:
        return {}
    found: dict[int, str] = {}
    for i, c in enumerate(candidates):
        name = method_name(c.title)
        if name is None:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
        citing = [
            j
            for j, other in enumerate(candidates)
            if j != i
            and any(
                pattern.search(s) and topic.search(s) for s in _SENTENCE_END.split(_text(other))
            )
        ]
        if len(citing) >= min_papers:
            found[i] = f'attribution: {len(citing)} other papers in the pool credit "{name}"'
    return found


def citation_evidence(
    known_influence: np.ndarray,
    ages: np.ndarray,
    threshold: float | None,
    config: RankingConfig,
) -> dict[int, str]:
    """Papers whose measured influence clears the seminal threshold (needs citation data)."""
    if threshold is None:
        return {}
    return {
        i: f"citations: top {config.seminal_top_fraction:.0%} by citations per year, "
        f"{ages[i]:.1f} years old"
        for i in range(len(known_influence))
        if not np.isnan(known_influence[i])
        and not np.isnan(ages[i])
        and known_influence[i] >= threshold
        and ages[i] >= config.seminal_min_age_years
    }


def assess_foundations(
    candidates: Sequence[Candidate],
    variants: Sequence[str],
    *,
    known_influence: np.ndarray,
    ages: np.ndarray,
    threshold: float | None,
    config: RankingConfig,
) -> list[Assessment]:
    """Every paper with at least one kind of evidence, best-supported first."""
    kinds: dict[int, dict[str, str]] = {}
    origin = origin_evidence(candidates, variants, config.origin_min_lead_months)
    if origin is not None:
        kinds.setdefault(origin[0], {})[ORIGIN] = origin[1]
    for i, reason in attribution_evidence(
        candidates, variants, config.attribution_min_papers
    ).items():
        kinds.setdefault(i, {})[ATTRIBUTION] = reason
    for i, reason in citation_evidence(known_influence, ages, threshold, config).items():
        kinds.setdefault(i, {})[CITATIONS] = reason

    def when(i: int) -> datetime:
        published = candidates[i].published_at
        return _utc(published) if published else datetime.max.replace(tzinfo=UTC)

    order = sorted(kinds, key=lambda i: (-len(kinds[i]), when(i), i))
    return [Assessment(i, tuple(kinds[i]), tuple(kinds[i].values())) for i in order]


def find_foundations(
    candidates: Sequence[Candidate],
    variants: Sequence[str],
    *,
    known_influence: np.ndarray,
    ages: np.ndarray,
    threshold: float | None,
    config: RankingConfig,
) -> list[Foundation]:
    """The confirmed foundations, up to `config.foundation_slots`; empty if none is confirmed."""
    if config.foundation_slots <= 0:
        return []
    assessed = assess_foundations(
        candidates,
        variants,
        known_influence=known_influence,
        ages=ages,
        threshold=threshold,
        config=config,
    )
    return [
        Foundation(a.index, "confirmed by " + " + ".join(a.evidence) + ": " + " | ".join(a.reasons))
        for a in assessed
        if a.status == CONFIRMED
    ][: config.foundation_slots]
