"""The overview: one cited LLM call over the overview fact sheet, validated, with a template.

Plan section 12.3; the rules are the application's declared rules of
`docs/EVALUATION_PROTOCOL_PHASE_6.md` (section 3).

Calls. One logical call (`overview`). Only an UNUSABLE reply (invalid output, truncated,
refused) gets one retry (`overview_retry`), with a one-line feedback block after the sheet.
A usable reply is never retried: it is validated, stripped, and then shown or replaced by
the template. `TransportExhausted` / `BudgetExhausted`: no further call, the template, an
event. Anything else (a fatal provider error, a stopped job, a fixture error, cancellation)
propagates. Structural validity, decided in `parse`: the reply is an `OverviewReply` and
`overview_md` has at most 6,000 characters (an empty one is usable and gives the template).

Markers. A bracket is `[` + text without brackets + `]`. One whose text contains "arxiv"
(any case) is a marker candidate; it is a well-formed marker only if its text is exactly
`arXiv:ID` with an unversioned arXiv id, and then it is valid when ID is in the sheet's
allowed ids and invalid otherwise. Any other candidate (versioned id, two ids, a space,
another case) is malformed. Text outside brackets is never a marker.

Sentences (the application's splitter). Newlines are normalised to `\\n`. Blocks are
separated by blank lines. A line that is a Markdown heading (up to 3 spaces, 1 to 6 `#`,
then a space or the end) is a block and a sentence of its own, and is never kept. A line
starting with a list bullet (`-`, `*`, `+`, or 1 to 3 digits and `.` or `)`, then
whitespace) starts a new block, and the bullet itself is removed. Within a block a sentence
ends at `.`, `!` or `?` followed by whitespace and then an upper-case letter, a digit, `[`,
`"` or `'`, or at the end of the block. Markers (well-formed or malformed) at the start of a
piece belong to the sentence before it in the same block. A sentence's text is its exact
span, with the surrounding whitespace stripped; empty pieces are dropped. No abbreviation is
special-cased: a mis-split piece without a marker is simply stripped.

Status. `kept`: at least one valid marker and no invalid or malformed one (and not a
heading). `stripped_invalid`: any invalid marker, or a malformed marker beside a valid one.
`stripped_uncited`: everything else (no marker, malformed only, or a heading whose markers
are all valid). The reply is shown when there is at least one sentence and stripped / total
<= 0.20 (exactly 20% is kept); otherwise the template is used. Shown text: the kept
sentences, exact, in order; within a block joined by one space; blocks with no kept
sentence dropped; blocks joined by one blank line. Nothing is added.

Template (only the sheet's own facts; every sentence `kept` under these rules, checked):

    This landscape of <topic> covers <n> selected papers published from <y0> to <y1>
    [arXiv:<best-ranked key paper>].

    Theme <rank>, <title>, groups <count> papers such as [arXiv:<its best representative>].
    ... one sentence per theme, in rank order.

A sentence whose free text (topic or theme title) is empty, mentions "arxiv" in any case, or
would split the sentence or leave it not kept uses the guarded form without it: "This
landscape covers ..." / "Theme 2 groups 7 papers such as [arXiv:X].". The year phrase is
"published in <y>" for one year and left out when no paper is dated; with no key paper the
first allowed id is cited.

Dependency rule: may import `app.landscape.*` and `app.llm.*`; never storage.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import structlog
from pydantic import ValidationError

from app.landscape.dto import OverviewSource
from app.landscape.factsheet import OverviewSheet
from app.landscape.replies import OverviewReply
from app.landscape.text import ARXIV_ID, strip_fence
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

PURPOSE_OVERVIEW = "overview"
PURPOSE_OVERVIEW_RETRY = "overview_retry"
MAX_LOGICAL_CALLS = 2
SECTION = "overview"
MAX_OVERVIEW_CHARS = 6000
# Stripped / total above this gives the template; compared as integers (stripped * 5 > total).
STRIP_LIMIT_NUMERATOR, STRIP_LIMIT_DENOMINATOR = 1, 5

Status = Literal["kept", "stripped_invalid", "stripped_uncited"]
EventKind = Literal["unusable", "transport", "budget"]

_BRACKET = re.compile(r"\[([^\[\]]*)\]")
_LEADING_BRACKET = re.compile(r"\s*\[([^\[\]]*)\]")
_MARKER_BODY = re.compile(r"arXiv:(?P<id>.+)")
_HEADING = re.compile(r"[ ]{0,3}#{1,6}(?:[ \t]|$)")
_BULLET = re.compile(r"\s*(?:[-*+]|\d{1,3}[.)])\s+")
_END = re.compile(r"[.!?]\s+")

log = structlog.get_logger(__name__)


# --------------------------------------------------------------------------- sentences
@dataclass(frozen=True)
class Sentence:
    block: int  # index of the block (paragraph) it belongs to
    text: str  # exact, surrounding whitespace stripped
    markers: tuple[str, ...]  # ids of the well-formed markers, valid or not, in order
    status: Status
    heading: bool = False

    def record(self) -> dict[str, Any]:
        return {"text": self.text, "markers": list(self.markers), "status": self.status}


def _blocks(markdown: str) -> list[tuple[str, bool]]:
    """(text, is_heading) per block, by the rules in the module docstring."""
    found: list[tuple[str, bool]] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            found.append(("\n".join(current), False))
            current.clear()

    for line in markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip():
            flush()
        elif _HEADING.match(line):
            flush()
            found.append((line, True))
        elif bullet := _BULLET.match(line):
            flush()
            current.append(line[bullet.end() :])
        else:
            current.append(line)
    flush()
    return found


def _is_candidate(body: str) -> bool:
    return "arxiv" in body.casefold()


def _split(block: str) -> list[str]:
    """The sentences of one block (rules in the module docstring)."""
    cuts = [0]
    for end in _END.finditer(block):
        following = block[end.end()] if end.end() < len(block) else ""
        if following and (following.isupper() or following.isdigit() or following in "[\"'"):
            cuts.append(end.start() + 1)
    cuts.append(len(block))
    spans = [[cuts[i], cuts[i + 1]] for i in range(len(cuts) - 1)]
    for i in range(1, len(spans)):
        start = spans[i][0]
        while (lead := _LEADING_BRACKET.match(block, start)) and _is_candidate(lead.group(1)):
            start = lead.end()
        if start != spans[i][0]:
            spans[i - 1][1] = start
            spans[i][0] = start
    pieces = [block[start:end].strip() for start, end in spans]
    return [piece for piece in pieces if piece]


def classify(text: str, allowed: frozenset[str], *, heading: bool = False) -> Sentence:
    ids: list[str] = []
    valid = invalid = malformed = 0
    for bracket in _BRACKET.finditer(text):
        body = bracket.group(1)
        if not _is_candidate(body):
            continue
        marker = _MARKER_BODY.fullmatch(body)
        if marker and ARXIV_ID.fullmatch(marker.group("id")):
            ids.append(marker.group("id"))
            if marker.group("id") in allowed:
                valid += 1
            else:
                invalid += 1
        else:
            malformed += 1
    status: Status
    if invalid or (malformed and valid):
        status = "stripped_invalid"
    elif valid and not heading:
        status = "kept"
    else:
        status = "stripped_uncited"
    return Sentence(0, text, tuple(ids), status, heading)


def analyse(markdown: str, allowed: Sequence[str]) -> list[Sentence]:
    """Every sentence of `markdown` with its markers and status."""
    allowed_set = frozenset(allowed)
    sentences: list[Sentence] = []
    for index, (block, heading) in enumerate(_blocks(markdown)):
        pieces = [block.strip()] if heading else _split(block)
        for piece in pieces:
            judged = classify(piece, allowed_set, heading=heading)
            sentences.append(
                Sentence(index, judged.text, judged.markers, judged.status, judged.heading)
            )
    return sentences


def over_limit(sentences: Sequence[Sentence]) -> bool:
    """True when the reply cannot be shown: no sentence, or more than 20% stripped."""
    stripped = sum(1 for s in sentences if s.status != "kept")
    return not sentences or stripped * STRIP_LIMIT_DENOMINATOR > len(sentences) * (
        STRIP_LIMIT_NUMERATOR
    )


def compose(sentences: Sequence[Sentence]) -> str:
    """The kept sentences, exact and in order, as paragraphs."""
    paragraphs: dict[int, list[str]] = {}
    for sentence in sentences:
        if sentence.status == "kept":
            paragraphs.setdefault(sentence.block, []).append(sentence.text)
    return "\n\n".join(" ".join(texts) for _, texts in sorted(paragraphs.items()))


def reply_record(purpose: str, sentences: Sequence[Sentence]) -> dict[str, Any]:
    return {
        "purpose": purpose,
        "sentences": [s.record() for s in sentences],
        "total": len(sentences),
        "stripped_invalid": sum(1 for s in sentences if s.status == "stripped_invalid"),
        "stripped_uncited": sum(1 for s in sentences if s.status == "stripped_uncited"),
    }


def make_parser() -> Callable[[str], OverviewReply]:
    def parse(text: str) -> OverviewReply:
        try:
            reply = OverviewReply.model_validate_json(strip_fence(text))
        except ValidationError as exc:
            places = sorted({".".join(map(str, e["loc"])) or "(top level)" for e in exc.errors()})
            raise ValueError(
                "the reply is not a JSON object of the required shape (problems at: "
                + ", ".join(places[:10])
                + ")"
            ) from None
        if len(reply.overview_md) > MAX_OVERVIEW_CHARS:
            raise ValueError(
                f"overview_md has {len(reply.overview_md)} characters "
                f"(at most {MAX_OVERVIEW_CHARS})"
            )
        return reply

    return parse


# ---------------------------------------------------------------------------- template
def _papers(n: int) -> str:
    return f"{n} paper" if n == 1 else f"{n} papers"


def _unsafe(free_text: str) -> bool:
    """Free text the template never shows: empty, or mentioning arXiv in any form (it could
    read as a citation, even where it is not a marker)."""
    return not free_text or "arxiv" in free_text.casefold()


def _single_kept(sentence: str, allowed: frozenset[str]) -> bool:
    found = analyse(sentence, sorted(allowed))
    return len(found) == 1 and found[0].status == "kept" and found[0].text == sentence


def template_overview(sheet: OverviewSheet) -> str:
    """The deterministic overview (module docstring); every sentence is `kept`."""
    if not sheet.allowed_ids:
        raise ValueError("the overview sheet lists no paper to cite")
    allowed = frozenset(sheet.allowed_ids)
    lead = sheet.key_paper_ids[0] if sheet.key_paper_ids else sheet.allowed_ids[0]
    if sheet.year_min is None or sheet.year_max is None:
        years = ""
    elif sheet.year_min == sheet.year_max:
        years = f" published in {sheet.year_min}"
    else:
        years = f" published from {sheet.year_min} to {sheet.year_max}"
    tail = f"covers {sheet.papers_selected} selected papers{years} [arXiv:{lead}]."
    if sheet.papers_selected == 1:
        tail = f"covers 1 selected paper{years} [arXiv:{lead}]."
    first = f"This landscape of {sheet.topic} {tail}"
    if _unsafe(sheet.topic) or not _single_kept(first, allowed):
        first = f"This landscape {tail}"

    lines = []
    for theme in sheet.themes:
        cite = theme.representative_ids[0] if theme.representative_ids else lead
        rest = f"groups {_papers(theme.paper_count)} such as [arXiv:{cite}]."
        sentence = f"Theme {theme.rank}, {theme.title}, {rest}"
        if _unsafe(theme.title) or not _single_kept(sentence, allowed):
            sentence = f"Theme {theme.rank} {rest}"
        lines.append(sentence)

    markdown = first + ("\n\n" + " ".join(lines) if lines else "")
    checked = analyse(markdown, sheet.allowed_ids)
    if len(checked) != 1 + len(lines) or any(s.status != "kept" for s in checked):
        raise AssertionError("the template overview is not fully kept by its own rules")
    if compose(checked) != markdown:
        raise AssertionError("the template overview does not survive composition unchanged")
    return markdown


# ----------------------------------------------------------------------------- results
@dataclass(frozen=True)
class OverviewOutcome:
    overview_md: str
    overview_source: OverviewSource
    coverage: dict[str, Any]  # `coverage["overview"]`, as `dto.py` specifies
    events: tuple[dict[str, str], ...]
    logical_calls: int
    cost_usd: float  # known cost of the answered requests


class Completer(Protocol):
    """The part of `LLMClient` the narrator needs."""

    async def complete_json(
        self, request: LLMRequest, parse: Callable[[str], OverviewReply]
    ) -> Completion[OverviewReply]: ...


class Narrator:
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
        self._schema = provider_schema(OverviewReply)

    async def narrate(self, sheet: OverviewSheet, *, fixture_key: str) -> OverviewOutcome:
        """The overview for `sheet`. Raises only what must stop the stage."""
        template = template_overview(sheet)  # built first: a bad sheet fails before any call
        parse = make_parser()
        events: list[dict[str, str]] = []
        replies: list[dict[str, Any]] = []
        cost = 0.0
        calls = 0
        shown: tuple[str, OverviewSource] | None = None

        user = sheet.text
        for purpose in (PURPOSE_OVERVIEW, PURPOSE_OVERVIEW_RETRY):
            calls += 1
            try:
                completion = await self._client.complete_json(
                    self._request(purpose, user, fixture_key), parse
                )
            except UnusableReply as bad:
                cost += bad.cost_usd
                events.append(_event("unusable"))
                log.info("overview_reply_unusable", purpose=purpose, status=bad.status,
                         detail=bad.detail[:500])  # fmt: skip
                user = f"{sheet.text}\n{_feedback(bad)}\n"
                continue
            except TransportExhausted:
                events.append(_event("transport"))
                log.info("overview_call_stopped", purpose=purpose, kind="transport")
                break
            except BudgetExhausted:
                events.append(_event("budget"))
                log.info("overview_call_stopped", purpose=purpose, kind="budget")
                break
            cost += completion.cost_usd
            sentences = analyse(completion.value.overview_md, sheet.allowed_ids)
            for sentence in sentences:
                if sentence.status != "kept":
                    log.info("overview_sentence_stripped", purpose=purpose,
                             status=sentence.status, markers=list(sentence.markers),
                             length=len(sentence.text))  # fmt: skip
            replies.append(reply_record(purpose, sentences))
            if not over_limit(sentences):
                source: OverviewSource = "llm" if purpose == PURPOSE_OVERVIEW else "llm_retry"
                shown = (compose(sentences), source)
            else:
                log.info("overview_template", purpose=purpose, total=len(sentences))
            break  # a usable reply is never retried
        assert calls <= MAX_LOGICAL_CALLS

        overview_md, overview_source = shown if shown is not None else (template, "template")
        coverage = {
            "allowed_ids": list(sheet.allowed_ids),
            "replies": replies,
            "template": overview_source == "template",
        }
        return OverviewOutcome(overview_md, overview_source, coverage, tuple(events), calls, cost)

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


def _feedback(bad: UnusableReply) -> str:
    """One line after the sheet on the retry; it quotes no reply text."""
    if bad.status == "truncated":
        reason = "it was cut off before it ended; reply again, more briefly."
    elif bad.status == "refused":
        reason = "it was a refusal; the task is only to summarise the fact sheet above."
    else:
        reason = f"it could not be used ({bad.detail[:300]}); reply with the JSON object only."
    return f"FEEDBACK ON YOUR PREVIOUS REPLY: {reason}"
