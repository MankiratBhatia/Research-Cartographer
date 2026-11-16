"""Theme labels: one boxed LLM call over the label fact sheet, validated, with a fallback.

Plan section 12.2; the rules are the application's declared rules of
`docs/EVALUATION_PROTOCOL_PHASE_6.md` (section 3), and the vocabulary test is the protocol's
section 4 rule copied exactly, so the application never accepts a label the evaluation
would flag.

At most two logical calls (`label`, then `label_retry`); transport retries inside a call
are the client's. The flow:

- Structural validity is decided in `parse`, so the ledger records `invalid_output`: the
  reply is a `LabelReply`; every cluster of the sheet appears exactly once and no other;
  each title is non-empty, at most 6 words (whitespace-separated) and 60 characters; each
  description is non-empty, at most 2 sentences and 200 characters; each title and
  description, as shown, satisfies the plain-text rule of `app.landscape.text` (no
  markup, no link). Any fault makes the whole reply unusable.
- On a usable reply, each theme's title and description are checked against that
  cluster's vocabulary (`ClusterFacts.vocabulary()`). A theme that passes keeps its label.
- One retry is made if the first reply was unusable (`UnusableReply`) or any theme failed.
  Its user message is the same sheet plus a feedback block naming, per cluster, what was
  wrong. A theme still unlabelled after it takes the fallback.
- `TransportExhausted` or `BudgetExhausted`: no further call; unlabelled themes take the
  fallback; the event is recorded. Anything else (a fatal provider error, a stopped job, a
  fixture error, cancellation) propagates.
- `distinguishes_from` is kept only when `distinguishes_from_cluster` names another
  cluster of the sheet, the clause is at most 200 characters, satisfies the plain-text
  rule and every content word is in the union of the two clusters' vocabularies. Otherwise
  that field alone is dropped; it never triggers a retry.

Shown text: a kept title, description or clause is the reply's text with whitespace runs
collapsed to one space and the ends stripped (nothing else changes); coverage records the
reply's text exactly.

Fallback (never empty, plain text, nothing reworded). Only rendered concept labels and
member titles that satisfy the plain-text rule are used; the others are skipped whole, never
cleaned. Title = the first 2 such concept labels joined by " & " (one if only one),
description = up to 5 of them joined by ", ", basis `concepts`. With no such concept: title
= the first 6 words of the best-ranked member title that is plain text and not the
`(untitled)` placeholder, description = that whole title, basis `top_paper_title`. With no
such title either: title = "Theme <rank>", description = "A group of <n> papers.", basis
`theme_number`. A fallback has no `distinguishes_from`.

Dependency rule: may import `app.landscape.*` and `app.llm.*`; never storage.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import structlog
from pydantic import ValidationError

from app.landscape.dto import FallbackBasis, LabelSource
from app.landscape.factsheet import UNTITLED, ClusterFacts, LabelSheet
from app.landscape.replies import LabelReply, ThemeLabel, fault_places
from app.landscape.text import is_plain_text, strip_fence
from app.llm.client import Completion
from app.llm.prompts.registry import Prompt
from app.llm.schema import provider_schema
from app.llm.types import (
    BudgetExhausted,
    Effort,
    LLMRequest,
    TransportExhausted,
    UnusableReply,
)

PURPOSE_LABEL = "label"
PURPOSE_LABEL_RETRY = "label_retry"
MAX_LOGICAL_CALLS = 2
SECTION = "label"

MAX_TITLE_WORDS = 6
MAX_TITLE_CHARS = 60
MAX_DESCRIPTION_SENTENCES = 2
MAX_DESCRIPTION_CHARS = 200
MAX_CLAUSE_CHARS = 200
FALLBACK_TITLE_CONCEPTS = 2
FALLBACK_DESCRIPTION_CONCEPTS = 5
FALLBACK_TITLE_WORDS = 6

# Protocol section 4, verbatim and in its order: the only words that are always allowed.
STOPLIST: tuple[str, ...] = (
    "a", "an", "the", "and", "or", "of", "for", "in", "on", "to", "with", "via", "by",
    "from", "as", "at", "into", "over", "under", "between", "across", "through", "without",
    "vs", "versus",
)  # fmt: skip
_STOP = frozenset(STOPLIST)

# A sentence ends at a run of `.`, `!` or `?` followed by whitespace or the end. Stricter
# than a full splitter on purpose ("e.g. x" counts two): a reply it rejects is retried.
_SENTENCE_END = re.compile(r"[.!?]+(?:\s+|\Z)")

EventKind = Literal["unusable", "transport", "budget"]

# Quotes no reply text; the rule is `app.landscape.text.is_plain_text`.
_NOT_PLAIN = (
    "is not plain text (only letters, digits, spaces and . , ; : ' \" ( ) - / & % + ! ? "
    "are allowed, and no link)"
)

log = structlog.get_logger(__name__)


# ----------------------------------------------------------------------------- tokens
def tokens(text: str) -> list[str]:
    """NFKC, case fold, split on every character that is not a letter or digit."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    found: list[str] = []
    current: list[str] = []
    for char in folded:
        if char.isalpha() or char.isdigit():
            current.append(char)
        elif current:
            found.append("".join(current))
            current = []
    if current:
        found.append("".join(current))
    return found


def content_words(text: str) -> list[str]:
    """Tokens that are neither purely numeric nor in the stoplist, in order, repeats kept."""
    return [t for t in tokens(text) if not t.isdigit() and t not in _STOP]


def vocabulary_tokens(texts: Iterable[str]) -> frozenset[str]:
    return frozenset(t for text in texts for t in tokens(text))


def in_vocabulary(word: str, vocabulary: frozenset[str]) -> bool:
    """Equal to a vocabulary token, or equal to one after removing a final `s` or `es`
    from either side (one side at a time). Nothing more lenient."""
    if word in vocabulary:
        return True
    if word.endswith("es") and word[:-2] in vocabulary:
        return True
    if word.endswith("s") and word[:-1] in vocabulary:
        return True
    return word + "s" in vocabulary or word + "es" in vocabulary


def violations(text: str, vocabulary: frozenset[str]) -> list[str]:
    """The content words of `text` not in `vocabulary`: distinct, in order of appearance."""
    offending: list[str] = []
    for word in content_words(text):
        if not in_vocabulary(word, vocabulary) and word not in offending:
            offending.append(word)
    return offending


def cluster_vocabulary(facts: ClusterFacts) -> frozenset[str]:
    vocabulary = facts.vocabulary()
    return vocabulary_tokens([*vocabulary["concepts"], *vocabulary["titles"]])


# --------------------------------------------------------------------------- structure
def count_sentences(text: str) -> int:
    return sum(1 for piece in _SENTENCE_END.split(text.strip()) if piece.strip())


def structural_faults(reply: LabelReply, ranks: Sequence[int]) -> list[str]:
    """Why a parsed reply cannot be used, as messages that quote no reply text."""
    faults: list[str] = []
    expected = set(ranks)
    seen: dict[int, int] = {}
    for theme in reply.themes:
        seen[theme.cluster] = seen.get(theme.cluster, 0) + 1
    missing = [r for r in ranks if r not in seen]
    if missing:
        faults.append("missing cluster(s): " + ", ".join(map(str, missing)))
    for number in sorted(seen):
        if number not in expected:
            faults.append(f"cluster {number} is not in the fact sheet")
        elif seen[number] > 1:
            faults.append(f"cluster {number} appears {seen[number]} times")
    for theme in reply.themes:
        if theme.cluster not in expected:
            continue
        n = theme.cluster
        words = len(theme.title.split())
        if words == 0:
            faults.append(f"cluster {n}: the title is empty")
        elif words > MAX_TITLE_WORDS:
            faults.append(f"cluster {n}: the title has {words} words (at most {MAX_TITLE_WORDS})")
        if len(theme.title) > MAX_TITLE_CHARS:
            faults.append(
                f"cluster {n}: the title has {len(theme.title)} characters "
                f"(at most {MAX_TITLE_CHARS})"
            )
        if not is_plain_text(_shown(theme.title)):
            faults.append(f"cluster {n}: the title {_NOT_PLAIN}")
        if not is_plain_text(_shown(theme.description)):
            faults.append(f"cluster {n}: the description {_NOT_PLAIN}")
        sentences = count_sentences(theme.description)
        if sentences == 0:
            faults.append(f"cluster {n}: the description is empty")
        elif sentences > MAX_DESCRIPTION_SENTENCES:
            faults.append(
                f"cluster {n}: the description has {sentences} sentences "
                f"(at most {MAX_DESCRIPTION_SENTENCES})"
            )
        if len(theme.description) > MAX_DESCRIPTION_CHARS:
            faults.append(
                f"cluster {n}: the description has {len(theme.description)} characters "
                f"(at most {MAX_DESCRIPTION_CHARS})"
            )
    return faults


def make_parser(ranks: Sequence[int]) -> Callable[[str], LabelReply]:
    """`parse` for the client: a usable `LabelReply` or a `ValueError` naming the faults."""

    def parse(text: str) -> LabelReply:
        try:
            reply = LabelReply.model_validate_json(strip_fence(text))
        except ValidationError as exc:
            raise ValueError(
                "the reply is not a JSON object of the required shape (problems at: "
                + fault_places(exc, LabelReply)
                + ")"
            ) from None
        faults = structural_faults(reply, ranks)
        if faults:
            raise ValueError("; ".join(faults))
        return reply

    return parse


# ----------------------------------------------------------------------------- results
@dataclass(frozen=True)
class ThemeLabelResult:
    rank: int
    title: str
    description: str
    distinguishes_from: str | None
    distinguishes_from_rank: int | None
    label_source: LabelSource
    fallback_basis: FallbackBasis | None


@dataclass(frozen=True)
class LabelOutcome:
    themes: tuple[ThemeLabelResult, ...]  # by rank
    coverage: dict[str, Any]  # `coverage["labels"]`, as `dto.py` specifies
    events: tuple[dict[str, str], ...]  # `{"section": "label", "kind": ...}`, in order
    logical_calls: int  # calls started (each may have sent up to 4 requests)
    cost_usd: float  # known cost of the answered requests


@dataclass(frozen=True)
class _Judged:
    """One reply entry checked against its cluster."""

    entry: ThemeLabel
    title_violations: list[str]
    description_violations: list[str]
    clause_violations: list[str]
    clause_rank: int | None  # set when the clause is kept

    @property
    def passes(self) -> bool:
        return not self.title_violations and not self.description_violations

    def record(self) -> dict[str, Any]:
        return {
            "title": self.entry.title,
            "description": self.entry.description,
            "distinguishes_from": self.entry.distinguishes_from,
            "distinguishes_from_cluster": self.entry.distinguishes_from_cluster,
            "title_violations": list(self.title_violations),
            "description_violations": list(self.description_violations),
            "distinguishes_from_violations": list(self.clause_violations),
        }


def _shown(text: str) -> str:
    return " ".join(text.split())


def fallback_label(facts: ClusterFacts) -> ThemeLabelResult:
    """The deterministic label (module docstring): from the top concepts, else from a
    member title, else the theme's number. Always non-empty plain text."""
    concepts = [c for c in facts.concept_labels if c.strip() and is_plain_text(c)]
    # Members are listed in rank order.
    titles = [
        t for t in facts.vocabulary_titles if t.strip() and t != UNTITLED and is_plain_text(t)
    ]
    if concepts:
        title = " & ".join(concepts[:FALLBACK_TITLE_CONCEPTS])
        description = ", ".join(concepts[:FALLBACK_DESCRIPTION_CONCEPTS])
        basis: FallbackBasis = "concepts"
    elif titles:
        title = " ".join(titles[0].split()[:FALLBACK_TITLE_WORDS])
        description = titles[0]
        basis = "top_paper_title"
    else:
        title = f"Theme {facts.rank}"
        description = f"A group of {len(facts.paper_ids)} papers."
        basis = "theme_number"
    assert title.strip() and is_plain_text(title) and is_plain_text(description)
    return ThemeLabelResult(facts.rank, title, description, None, None, "fallback", basis)


class Completer(Protocol):
    """The part of `LLMClient` the labeller needs."""

    async def complete_json(
        self, request: LLMRequest, parse: Callable[[str], LabelReply]
    ) -> Completion[LabelReply]: ...


@dataclass
class _Call:
    reply: LabelReply | None = None
    unusable: UnusableReply | None = None
    stopped: bool = False  # transport or budget: no further call


class Labeller:
    def __init__(
        self,
        client: Completer,
        prompt: Prompt,
        *,
        model: str,
        effort: Effort,
        max_tokens: int,
    ) -> None:
        self._client = client
        self._prompt = prompt
        self._model = model
        self._effort: Effort = effort
        self._max_tokens = max_tokens
        self._schema = provider_schema(LabelReply)

    async def label(self, sheet: LabelSheet, *, fixture_key: str) -> LabelOutcome:
        """Label every cluster of `sheet`. Raises only what must stop the stage."""
        if not sheet.clusters:
            raise ValueError("the label sheet has no clusters")
        facts = {c.rank: c for c in sheet.clusters}
        ranks = [c.rank for c in sheet.clusters]
        vocabularies = {r: cluster_vocabulary(facts[r]) for r in ranks}
        parse = make_parser(ranks)
        events: list[dict[str, str]] = []
        cost = 0.0
        calls = 0

        async def call(purpose: str, user: str) -> _Call:
            nonlocal cost, calls
            calls += 1
            request = self._request(purpose, user, fixture_key)
            try:
                completion = await self._client.complete_json(request, parse)
            except UnusableReply as bad:
                cost += bad.cost_usd
                events.append(_event("unusable"))
                log.info("label_reply_unusable", purpose=purpose, status=bad.status,
                         detail=bad.detail[:500])  # fmt: skip
                return _Call(unusable=bad)
            except TransportExhausted:
                events.append(_event("transport"))
                log.info("label_call_stopped", purpose=purpose, kind="transport")
                return _Call(stopped=True)
            except BudgetExhausted:
                events.append(_event("budget"))
                log.info("label_call_stopped", purpose=purpose, kind="budget")
                return _Call(stopped=True)
            cost += completion.cost_usd
            return _Call(reply=completion.value)

        labels: dict[int, ThemeLabelResult] = {}
        first = await call(PURPOSE_LABEL, sheet.text)
        raw = self._judge(first.reply, ranks, vocabularies, "label") if first.reply else None
        if raw is not None:
            for rank in ranks:
                if raw[rank].passes:
                    labels[rank] = _from_reply(raw[rank], "llm")

        retry: dict[int, _Judged] | None = None
        retried = False
        failing = [r for r in ranks if r not in labels]
        if failing and not first.stopped:
            retried = True
            feedback = _feedback(first.unusable, raw, failing)
            second = await call(PURPOSE_LABEL_RETRY, f"{sheet.text}\n{feedback}")
            if second.reply is not None:
                retry = self._judge(second.reply, ranks, vocabularies, "label_retry")
                for rank in failing:
                    if retry[rank].passes:
                        labels[rank] = _from_reply(retry[rank], "llm_retry")
        assert calls <= MAX_LOGICAL_CALLS

        for rank in ranks:
            if rank not in labels:
                labels[rank] = fallback_label(facts[rank])
                log.info("label_fallback", cluster=rank, basis=labels[rank].fallback_basis)

        themes = tuple(labels[r] for r in ranks)
        coverage = {
            "stoplist": list(STOPLIST),
            "retried": retried,
            "themes": [
                {
                    "rank": t.rank,
                    "vocabulary": facts[t.rank].vocabulary(),
                    "raw": raw[t.rank].record() if raw is not None else None,
                    "retry": retry[t.rank].record() if retry is not None else None,
                    "label_source": t.label_source,
                    "fallback_basis": t.fallback_basis,
                    "distinguishes_from": t.distinguishes_from,
                    "distinguishes_from_rank": t.distinguishes_from_rank,
                }
                for t in themes
            ],
        }
        return LabelOutcome(themes, coverage, tuple(events), calls, cost)

    def _judge(
        self,
        reply: LabelReply,
        ranks: Sequence[int],
        vocabularies: dict[int, frozenset[str]],
        purpose: str,
    ) -> dict[int, _Judged]:
        """Check each entry of a structurally valid reply against its cluster."""
        judged: dict[int, _Judged] = {}
        for entry in reply.themes:
            rank = entry.cluster
            vocabulary = vocabularies[rank]
            title_v = violations(entry.title, vocabulary)
            description_v = violations(entry.description, vocabulary)
            clause_v: list[str] = []
            clause_rank: int | None = None
            clause = entry.distinguishes_from
            other = entry.distinguishes_from_cluster
            if clause is not None and clause.strip():
                if other is None or other == rank or other not in vocabularies:
                    log.info("label_clause_dropped", purpose=purpose, cluster=rank,
                             reason="cluster")  # fmt: skip
                else:
                    clause_v = violations(clause, vocabulary | vocabularies[other])
                    if len(clause) > MAX_CLAUSE_CHARS:
                        log.info("label_clause_dropped", purpose=purpose, cluster=rank,
                                 reason="length")  # fmt: skip
                    elif not is_plain_text(_shown(clause)):
                        log.info("label_clause_dropped", purpose=purpose, cluster=rank,
                                 reason="unsafe")  # fmt: skip
                    elif clause_v:
                        log.info("label_clause_dropped", purpose=purpose, cluster=rank,
                                 reason="vocabulary", words=clause_v)  # fmt: skip
                    else:
                        clause_rank = other
            for field, words in (("title", title_v), ("description", description_v)):
                if words:
                    log.info("label_violation", purpose=purpose, cluster=rank, field=field,
                             words=words)  # fmt: skip
            judged[rank] = _Judged(entry, title_v, description_v, clause_v, clause_rank)
        assert sorted(judged) == sorted(ranks)  # `parse` guaranteed every cluster once
        return judged

    def _request(self, purpose: str, user: str, fixture_key: str) -> LLMRequest:
        return LLMRequest(
            purpose=purpose,
            prompt_version=self._prompt.version,
            model=self._model,
            system=self._prompt.text,
            user=user,
            schema=self._schema,
            max_tokens=self._max_tokens,
            effort=self._effort,
            paper_id=None,
            fixture_key=fixture_key,
        )


def _event(kind: EventKind) -> dict[str, str]:
    return {"section": SECTION, "kind": kind}


def _from_reply(judged: _Judged, source: LabelSource) -> ThemeLabelResult:
    entry = judged.entry
    kept = judged.clause_rank is not None and entry.distinguishes_from is not None
    clause = _shown(entry.distinguishes_from or "") if kept else None
    return ThemeLabelResult(
        rank=entry.cluster,
        title=_shown(entry.title),
        description=_shown(entry.description),
        distinguishes_from=clause if clause else None,
        distinguishes_from_rank=judged.clause_rank if clause else None,
        label_source=source,
        fallback_basis=None,
    )


def _feedback(
    unusable: UnusableReply | None, raw: dict[int, _Judged] | None, failing: Sequence[int]
) -> str:
    """The block after the sheet on the retry: what was wrong, quoting only bad words."""
    lines = ["FEEDBACK ON YOUR PREVIOUS REPLY:"]
    if unusable is not None:
        if unusable.status == "truncated":
            lines.append("- It was cut off before it ended. Reply again, more briefly.")
        elif unusable.status == "refused":
            lines.append(
                "- It was a refusal. The task is only to name the clusters of papers above."
            )
        else:
            lines.append(f"- It could not be used: {unusable.detail[:1500]}")
        lines.append("Reply again with an entry for every cluster.")
    else:
        assert raw is not None
        for rank in failing:
            judged = raw[rank]
            if judged.title_violations:
                lines.append(
                    f"- cluster {rank}: title words not in this cluster's lines: "
                    + ", ".join(judged.title_violations)
                )
            if judged.description_violations:
                lines.append(
                    f"- cluster {rank}: description words not in this cluster's lines: "
                    + ", ".join(judged.description_violations)
                )
        lines.append(
            "Reply again with an entry for every cluster; entries that were not named here "
            "were accepted and may be repeated unchanged."
        )
    return "\n".join(lines) + "\n"
