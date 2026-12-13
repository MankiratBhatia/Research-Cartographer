"""The evaluator's own rules for courses (docs/EVALUATION_PROTOCOL_COURSES.md, section 4;
`docs/PHASE_8_LEARNING_A4_CONTRACT.md`, `contract_v1`, sections 3, 5 and 6 with clarifications
C1 to C17).

Written from the protocol and contract text only. Nothing here imports or copies application
code (protocol section 14): no `app.learn`, no course stage. Where the text leaves a choice open,
the reading taken is stated beside the rule ("Reading:"); a disagreement with the application is
a finding to list, never a reason to edit either side (protocol section 4, CD10).

Contents:
- normalisation: whitespace (4), the storage normaliser (4, contract 5.1), copied-wording words;
- number tokens, percentages, years;
- quotes: match, length, whole-sentence boundaries with C17 (h)'s decimal end rule, display
  (contract 5.2), locating a quote (C17 (e));
- abstract sentences, `split_v1` (C17 (f));
- computed rankings: the declared document, tokeniser, BM25, cosine and RRF (C4, C17 (g));
- "adds nothing" for Research claims (5.3): numbers, name tokens, comparatives, short names;
- research markers in Teaching (5.4), with the lists passed in;
- copied wording (5.5);
- plain text for sentences, inert text and code lines (5.6);
- fixed sentences (5.7), metadata templates and the licence table (3.4);
- the compute catalogue `compute_v1` (section 6, C8);
- cycle detection (depth-first search, self-loops are cycles) and a deterministic topological
  order;
- the canonical form and the course version hash (5.9).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

# ---------------------------------------------------------------- closed sets (contract 3.1)

SPINE: tuple[tuple[str, str], ...] = (
    ("p01", "Introduction and prerequisites"),
    ("p02", "Concepts and terminology"),
    ("p03", "Why it exists"),
    ("p04", "How it works, step by step"),
    ("p05", "Every important component"),
    ("p06", "Architecture and workflows"),
    ("p07", "Worked demonstrations"),
    ("p08", "Approaches and techniques"),
    ("p09", "Advantages, disadvantages and limitations"),
    ("p10", "Papers and the field's history"),
    ("p11", "Comparisons"),
    ("p12", "Open questions"),
    ("p13", "Applications"),
    ("p14", "Further reading and advanced path"),
)
SPINE_IDS: tuple[str, ...] = tuple(part for part, _ in SPINE)
LAYERS: tuple[str, ...] = ("core", "deeper", "under_the_hood")
LABELS: frozenset[str] = frozenset(
    {"teaching", "research", "metadata", "example", "computed", "gap", "about"}
)
# Block kind -> the labels it may carry (contract 3.1's table).
KIND_LABELS: Mapping[str, frozenset[str]] = {
    "prose": frozenset({"teaching", "about"}),
    "steps": frozenset({"teaching"}),
    "comparison": frozenset({"teaching"}),
    "diagram": frozenset({"teaching"}),
    "widget": frozenset({"example"}),
    "example": frozenset({"example"}),
    "computed": frozenset({"computed"}),
    "research": frozenset({"research"}),
    "metadata": frozenset({"metadata"}),
    "check": frozenset({"teaching"}),
    "misconception": frozenset({"teaching"}),
    "code": frozenset({"teaching"}),
    "gap": frozenset({"gap"}),
}
WIDGETS: frozenset[str] = frozenset(
    {
        "cosine-playground",
        "bm25-explorer",
        "chunk-splitter",
        "rank-fusion",
        "hybrid-walkthrough",
        "rerank-demo",
        "metrics-calculator",
    }
)
COMPUTED_RULES: frozenset[str] = frozenset({"bm25", "cosine", "rrf"})
SUPPORT_VERDICTS: frozenset[str] = frozenset(
    {"supports", "does_not_support", "contradicts", "no_relevant_passage"}
)
LOG_RULES: frozenset[str] = frozenset(
    {
        "span",
        "quote_length",
        "quote_boundary",
        "quote_cap",
        "unknown_paper",
        "unknown_passage",
        "number",
        "name",
        "comparative",
        "research_in_teaching",
        "copied_wording",
        "plain_text",
        "computed_value",
        "uncomputed_number",
        "checker_not_supported",
        "checker_contradicted",
        "checker_not_stated",
        "unknown_prerequisite",
        "not_allow_listed",
        "support_consulted",  # C2
        "prerequisite_cycle",  # C3
        "not_retrieved",  # C4
    }
)
LOG_OUTCOMES: frozenset[str] = frozenset({"dropped", "moved", "relabelled", "replaced", "kept"})
# Entries that are never a dropped written unit (D-6 "Counting").
NON_UNIT_RULES: frozenset[str] = frozenset({"prerequisite_cycle", "not_retrieved"})

# ---------------------------------------------------------------- constants (contract 10)

QUOTE_CAP_CHARS = 450
QUOTES_PER_PAPER_LESSON = 3
QUOTES_PER_PAPER_COURSE = 12
STANDARD_SHARE_CAP = 0.30
MANY_DROPPED = 0.20
COPIED_RUN = 8
RETRIEVAL_TOP = 5
RRF_K = 60
BM25_K1, BM25_B = 1.5, 0.75
MIN_NAME_CHARS = 3
MIN_TITLE_WORDS = 3
COMPUTE_CATALOGUE = "compute_v1"

# ---------------------------------------------------------------- fixed sentences (5.7)

PART_GAP = "This part of the course has no lesson yet."
POINT_GAP = "No stored source supports this point, so the lesson does not state it."
UNWRITTEN = "This lesson has not been written yet. It is written only in Generation Mode."

# ------------------------------------------------------------------- normalisation (4, 5.1)

_WS = re.compile(r"\s+")


def ws(text: str) -> str:
    """Whitespace-normalised text: every run of Unicode whitespace becomes one space, ends
    stripped; nothing else changes."""
    return _WS.sub(" ", text).strip()


def storage_normalise(text: str) -> str:
    """The storage normaliser (protocol 4, contract 5.1): NFKC; whitespace runs collapsed; Cc
    and Cf characters removed; no truncation, no replacement.

    Reading: applied in the order the text lists the steps (NFKC, then each whitespace run to
    one space, then remaining Cc/Cf characters removed), with no end stripping (the text does
    not say "stripped" here, unlike the whitespace rule). CS4 only asks whether a stored
    passage is a fixed point of this function."""
    text = unicodedata.normalize("NFKC", text)
    text = _WS.sub(" ", text)
    return "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf"))


def copy_words(text: str) -> list[str]:
    """Words for copied wording (5.1): NFKC, lower-cased, maximal runs of letters and digits."""
    folded = unicodedata.normalize("NFKC", text).lower()
    return re.findall(r"[^\W_]+", folded)


# ------------------------------------------------------------------ numbers (protocol 4)

NUMBER_TOKEN = re.compile(r"\d+(?:[.,]\d+)*")


def number_tokens(text: str) -> list[str]:
    """Maximal runs of digits with `.` or `,` allowed between digits (the Phase 6 rule)."""
    return NUMBER_TOKEN.findall(text)


def number_key(token: str) -> str:
    """Contract 5.3: number tokens compare as strings after removing `,` between digits."""
    return re.sub(r"(?<=\d),(?=\d)", "", token)


def decimals(token: str) -> int:
    """Decimal places shown by a number token (after the last `.`; `,` is a separator)."""
    key = number_key(token)
    return len(key.rsplit(".", 1)[1]) if "." in key else 0


def token_value(token: str) -> float | None:
    key = number_key(token)
    if key.count(".") > 1:
        return None  # "1.2.3" is a token but not a number
    try:
        return float(key)
    except ValueError:
        return None


def _numbers_with_end(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0), m.start(), m.end()) for m in NUMBER_TOKEN.finditer(text)]


def percentages(text: str) -> list[str]:
    """A number token followed by `%` (immediately) or the word "percent" (after whitespace,
    any case). Reading: "followed by" is literal, so "9 %" is not a percentage token."""
    found: list[str] = []
    for token, _, end in _numbers_with_end(text):
        rest = text[end:]
        if rest.startswith("%") or re.match(r"\s+percent(?![^\W_])", rest, re.IGNORECASE):
            found.append(token)
    return found


def years(text: str) -> list[str]:
    """A standalone four-digit token from 1900 to 2099: a whole number token of four digits."""
    return [t for t in number_tokens(text) if re.fullmatch(r"\d{4}", t) and 1900 <= int(t) <= 2099]


# ------------------------------------------------------------------------ words (5.3)


def claim_words(text: str) -> list[tuple[str, int, int]]:
    """Contract 5.3's words: maximal runs of letters, digits, `-` and `'` that start and end
    with a letter or digit ("GPT-4" is one word). `_` is not part of a word."""
    words: list[tuple[str, int, int]] = []
    for match in re.finditer(r"[^\W_](?:(?:[^\W_]|['-])*[^\W_])?", text):
        words.append((match.group(0), match.start(), match.end()))
    return words


def whole_word_spans(phrase: str, text: str, *, ignore_case: bool = False) -> list[tuple[int, int]]:
    """Occurrences of `phrase` not preceded or followed by a letter or digit."""
    if not phrase:
        return []
    flags = re.IGNORECASE if ignore_case else 0
    pattern = re.compile(r"(?<![^\W_])" + re.escape(phrase) + r"(?![^\W_])", flags)
    return [(m.start(), m.end()) for m in pattern.finditer(text)]


def has_whole_word(phrase: str, text: str, *, ignore_case: bool = False) -> bool:
    return bool(whole_word_spans(phrase, text, ignore_case=ignore_case))


# ------------------------------------------------------------------------ quotes (5.2)


@dataclass(frozen=True)
class QuoteVerdict:
    ok: bool
    reasons: tuple[str, ...]  # contract rule ids: span, quote_length, quote_boundary, plain_text


_START_BEFORE = re.compile(r"[.?!:;][\"')\]]?\s+$")
_END = re.compile(r"[.?!][\"')\]]?$")


def quote_matches(quote: str, text: str, start: int, end: int) -> bool:
    """Protocol 4's quote match against stored text: offsets inside the text, and the
    whitespace-normalised quote equals the whitespace-normalised slice."""
    if not (0 <= start < end <= len(text)):
        return False
    return ws(quote) == ws(text[start:end])


def boundary_ok(text: str, start: int, end: int) -> bool:
    """Whole sentences (5.2, with C17 (h)'s decimal end rule). Start: offset 0, or the text
    before it ends with `.?!:;`, an optional closing `"')]`, then whitespace. End: `end` is
    the end of the text, or the quote (slice, whitespace-normalised) ends with `.?!` and an
    optional closing mark **and** the next character, `text[end]`, is whitespace (C17 (h):
    "reached 41." inside "reached 41.5 exact match." is not an end).

    Reading of (h): "the next character" is the character at `char_end` itself, so a slice
    that carries trailing whitespace ("41. " before "5") is judged by what follows it, never by
    its own last character."""
    if not (0 <= start < end <= len(text)):
        return False
    start_ok = start == 0 or bool(_START_BEFORE.search(text[:start]))
    end_ok = end == len(text) or (bool(_END.search(ws(text[start:end]))) and text[end].isspace())
    return start_ok and end_ok


def display_quote(stored: str) -> str:
    """The declared display rule (5.2): the whitespace-normalised stored quote, nothing else.

    Reading (used by CS4, CS8, CS9 and the 5.4 move search alike): the plain-text rule for
    quotes (5.6) applies to the **shown** quote, this function's output. A stored quote that
    differs from its passage only in whitespace (a line break or tab) is kept (protocol CP7),
    so the rule cannot apply to the raw stored string."""
    return ws(stored)


def check_quote(quote: str, text: str, start: int, end: int) -> QuoteVerdict:
    reasons: list[str] = []
    if not quote_matches(quote, text, start, end):
        reasons.append("span")
    if len(ws(quote)) > QUOTE_CAP_CHARS:
        reasons.append("quote_length")
    if not boundary_ok(text, start, end):
        reasons.append("quote_boundary")
    if inert_text_problems(display_quote(quote)):
        reasons.append("plain_text")
    return QuoteVerdict(not reasons, tuple(reasons))


# --------------------------------------------------------------- plain text (5.6)

_SENTENCE_FORBIDDEN_CHARS = set("<>`[]{}|\\")
_LINK_MARKERS = ("://", "www.", "javascript:")
_TAG_START = re.compile(r"<[A-Za-z/!]")


def _has_control(text: str, *, allow: str = "") -> bool:
    for ch in text:
        if ch in allow:
            continue
        if unicodedata.category(ch) in ("Cc", "Zl", "Zp"):
            return True
    return False


def sentence_problems(text: str) -> list[str]:
    """The sentence plain-text rule (5.6) for every shown string other than quotes, titles,
    passage text and code lines. Returns the clauses that failed (empty = passes)."""
    problems: list[str] = []
    if _has_control(text):
        problems.append("control character or line break")
    bad = sorted({ch for ch in text if ch in _SENTENCE_FORBIDDEN_CHARS})
    if bad:
        problems.append("forbidden characters " + "".join(bad))
    lowered = text.lower()
    if any(marker in lowered for marker in _LINK_MARKERS):
        problems.append("link")
    if any(mark in text for mark in ("**", "__", "~~")):
        problems.append("emphasis markup")
    if text[:1] in ("#", "-", "*", "+", ">") or re.match(r"\d+\. ", text):
        problems.append("list or heading start")
    return problems


def inert_text_problems(text: str) -> list[str]:
    """Quotes, paper titles and passage text (5.6): no control character other than a space, no
    `<` followed by a letter, `/` or `!`, no `://`, `www.`, `javascript:` or backtick.

    Reading: unlike the sentence rule, the text says no "any case" here, so the link markers are
    matched as written (case-sensitive)."""
    problems: list[str] = []
    if _has_control(text):
        problems.append("control character")
    if _TAG_START.search(text):
        problems.append("markup")
    if any(marker in text for marker in _LINK_MARKERS) or "`" in text:
        problems.append("link or backtick")
    return problems


def code_line_problems(line: str) -> list[str]:
    """Code lines (5.6): printable ASCII only; no `://`, `www.`, `javascript:` or backtick; no
    `<` followed by a letter, `/` or `!`. Reading: the link markers any case, as for sentences
    (the code rule lists the sentence markers)."""
    problems: list[str] = []
    if any(not (0x20 <= ord(ch) <= 0x7E) for ch in line):
        problems.append("non-printable or non-ASCII")
    lowered = line.lower()
    if any(marker in lowered for marker in _LINK_MARKERS) or "`" in line:
        problems.append("link or backtick")
    if _TAG_START.search(line):
        problems.append("markup")
    return problems


# --------------------------------------------------------- research markers in Teaching (5.4)

# Contract 5.4 item 1, exactly as written (no added lookarounds, so nothing is narrowed: CD10).
ARXIV_ID = re.compile(r"\d{4}\.\d{4,5}(v\d+)?")
UNITS: tuple[str, ...] = (
    "pp",
    "points",
    "x",
    "×",
    "ms",
    "s",
    "seconds",
    "minutes",
    "hours",
    "KB",
    "MB",
    "GB",
    "TB",
    "tokens",
    "parameters",
    "params",
    "FLOPs",
)
# Reading: metric words written in lower case in the contract match any case; the ones written
# with capitals (acronyms, nDCG) match as written, so "map" or "em" in prose is not a metric.
METRIC_WORDS: tuple[str, ...] = (
    "accuracy",
    "F1",
    "EM",
    "BLEU",
    "ROUGE",
    "recall",
    "precision",
    "MRR",
    "nDCG",
    "MAP",
    "AUC",
    "perplexity",
    "score",
)


def _is_metric_word(word: str) -> bool:
    for metric in METRIC_WORDS:
        if metric.islower():
            if word.lower() == metric:
                return True
        elif word == metric:
            return True
    return False


@dataclass(frozen=True)
class ResearchLists:
    """The name lists of 5.4 for one verification scope (a topic lesson or a library lesson).

    `authors`: names exactly as in `authors.name`; `methods`: insight `method_name`s and deep
    method fields; `datasets`: insight `datasets[]` and deep dataset fields; `titles`: course
    paper titles; `short_names`: short names declared by the scope's Research blocks; `exempt`:
    the topic's own name and alias expansions (empty for a library lesson)."""

    authors: frozenset[str] = frozenset()
    methods: frozenset[str] = frozenset()
    datasets: frozenset[str] = frozenset()
    titles: frozenset[str] = frozenset()
    short_names: frozenset[str] = frozenset()
    exempt: frozenset[str] = frozenset()

    def method_and_benchmark_phrases(self) -> list[str]:
        exempt = {e.lower() for e in self.exempt}
        return sorted(
            p
            for p in self.methods | self.datasets
            if len(p) >= MIN_NAME_CHARS and p.lower() not in exempt
        )


@dataclass(frozen=True)
class Marker:
    item: int  # 5.4 item number, 1..9
    text: str


def _unit_markers(text: str) -> list[Marker]:
    found: list[Marker] = []
    for token, _, end in _numbers_with_end(text):
        rest = text[end:]
        attached = re.match(r"[KMBT](?![^\W_])", rest)
        if attached:
            found.append(Marker(4, token + attached.group(0)))
            continue
        for unit in UNITS:
            pattern = r" ?" + re.escape(unit) + ("" if unit == "×" else r"(?![^\W_])")
            if re.match(pattern, rest):
                found.append(Marker(4, f"{token} {unit}"))
                break
    return found


def _metric_markers(text: str) -> list[Marker]:
    found = [Marker(5, m.group(0)) for m in re.finditer(r"top-\d+|@\d+", text)]
    words = [w for w, _, _ in _metric_tokens(text)]
    for i, word in enumerate(words):
        if NUMBER_TOKEN.fullmatch(word):
            window = words[max(0, i - 2) : i] + words[i + 1 : i + 3]
            hit = next((w for w in window if _is_metric_word(w)), None)
            if hit:
                found.append(Marker(5, f"{word} ~ {hit}"))
    return found


def _metric_tokens(text: str) -> list[tuple[str, int, int]]:
    """Words for "within two words": number tokens are single words; other words as in 5.3."""
    pattern = re.compile(r"\d+(?:[.,]\d+)*(?![^\W_])|[^\W_](?:(?:[^\W_]|['-])*[^\W_])?")
    return [(m.group(0), m.start(), m.end()) for m in pattern.finditer(text)]


def _author_markers(text: str, authors: Iterable[str]) -> list[Marker]:
    found: list[Marker] = []
    names = sorted({a for a in authors if a.strip()})
    lasts = sorted({a.split()[-1] for a in names})
    # Speed only, same output: every pattern below holds its name literally and is matched
    # case-sensitively on the raw text, so a name that is not a substring of `text` cannot
    # match. Filtering keeps the sorted order, so markers come out in the same order.
    # Pinned against the unfiltered version by tests/test_course_eval_author_markers.py.
    names = [name for name in names if name in text]
    lasts = [last for last in lasts if last in text]
    for name in names:
        if has_whole_word(name, text):
            found.append(Marker(6, name))
    for last in lasts:
        if re.search(r"(?<![^\W_])" + re.escape(last) + r"\s+et\s+al\.", text):
            found.append(Marker(6, f"{last} et al."))
    for first in lasts:
        for second in lasts:
            pattern = (
                r"(?<![^\W_])" + re.escape(first) + r"\s+and\s+" + re.escape(second) + r"(?![^\W_])"
            )
            if re.search(pattern, text):
                found.append(Marker(6, f"{first} and {second}"))
    return found


def research_markers(text: str, lists: ResearchLists, *, code_line: bool = False) -> list[Marker]:
    """Every research marker of 5.4 in a Teaching sentence (or, with `code_line`, the rules 1, 2
    and 6 to 8 that apply to code lines). Empty means the sentence carries no research."""
    found: list[Marker] = []
    if re.search("arxiv", text, re.IGNORECASE):
        found.append(Marker(1, "arXiv"))
    found.extend(Marker(1, m.group(0)) for m in ARXIV_ID.finditer(text))
    found.extend(Marker(2, y) for y in years(text))
    if not code_line:
        found.extend(Marker(3, p + "%") for p in percentages(text))
        found.extend(_unit_markers(text))
        found.extend(_metric_markers(text))
    found.extend(_author_markers(text, lists.authors))
    exempt = {e.lower() for e in lists.exempt}
    for item, phrases in ((7, lists.methods), (8, lists.datasets)):
        for phrase in sorted(phrases):
            if len(phrase) < MIN_NAME_CHARS or phrase.lower() in exempt:
                continue
            if has_whole_word(phrase, text, ignore_case=True):
                found.append(Marker(item, phrase))
    if not code_line:
        for title in sorted(lists.titles):
            long_enough = len(title.split()) >= MIN_TITLE_WORDS and len(title) >= MIN_NAME_CHARS
            if long_enough and has_whole_word(title, text, ignore_case=True):
                found.append(Marker(9, title))
        for short in sorted(lists.short_names):
            if len(short) >= MIN_NAME_CHARS and has_whole_word(short, text, ignore_case=True):
                found.append(Marker(9, short))
    return found


# ------------------------------------------------------------ "adds nothing" (5.3)

COMPARATIVES: tuple[str, ...] = (
    "outperform",
    "outperforms",
    "outperformed",
    "outperforming",
    "beat",
    "beats",
    "beating",
    "surpass",
    "surpasses",
    "surpassed",
    "surpassing",
    "exceed",
    "exceeds",
    "exceeded",
    "exceeding",
    "better",
    "worse",
    "higher",
    "lower",
    "more",
    "less",
    "fewer",
    "faster",
    "slower",
    "improve",
    "improves",
    "improved",
    "improvement",
    "improvements",
    "reduce",
    "reduces",
    "reduced",
    "increase",
    "increases",
    "increased",
    "than",
)


def comparatives(text: str) -> list[str]:
    """The comparative words of 5.3, as whole words, any case."""
    return [w for w, _, _ in claim_words(text) if w.lower() in COMPARATIVES]


def name_tokens(claim: str, lists: ResearchLists) -> list[tuple[str, int, int]]:
    """Name tokens of a claim sentence (5.3): words with a capital letter that are not the
    sentence's first word; acronyms (two or more capital letters, or letters mixed with
    digits), wherever they are; phrases on the method, benchmark or author lists (matched as in
    5.4: whole phrase, any case, at least 3 characters; authors as written)."""
    tokens: list[tuple[str, int, int]] = []
    words = claim_words(claim)
    for i, (word, start, end) in enumerate(words):
        capitals = sum(1 for ch in word if ch.isupper())
        has_letter = any(ch.isalpha() for ch in word)
        has_digit = any(ch.isdigit() for ch in word)
        acronym = capitals >= 2 or (has_letter and has_digit)
        if acronym or (i > 0 and capitals >= 1):
            tokens.append((word, start, end))
    for phrase in lists.method_and_benchmark_phrases():
        tokens.extend(
            (claim[s:e], s, e) for s, e in whole_word_spans(phrase, claim, ignore_case=True)
        )
    for author in sorted(a for a in lists.authors if a.strip()):
        tokens.extend((claim[s:e], s, e) for s, e in whole_word_spans(author, claim))
    return tokens


def short_name_allowed(short_name: str | None, title: str, abstract: str) -> bool:
    """5.3: the short name is allowed only if it occurs as a whole word, case-sensitive, in the
    cited paper's title or abstract."""
    if not short_name:
        return False
    return has_whole_word(short_name, title) or has_whole_word(short_name, abstract)


@dataclass(frozen=True)
class ClaimVerdict:
    ok: bool
    failures: tuple[tuple[str, str], ...]  # (rule id, detail)


def adds_nothing(
    claim: str,
    quote: str,
    lists: ResearchLists,
    *,
    short_name: str | None = None,
) -> ClaimVerdict:
    """Contract 5.3 (with C6) for one claim sentence against its quote. `short_name` should be
    passed only when `short_name_allowed` holds for the cited paper."""
    failures: list[tuple[str, str]] = []
    quote_numbers = {number_key(t) for t in number_tokens(quote)}
    for token in number_tokens(claim):
        if number_key(token) not in quote_numbers:
            failures.append(("number", token))
    covered: list[tuple[int, int]] = (
        whole_word_spans(short_name, claim) if short_name else []
    )  # C6: inside an occurrence of the whole short name
    for token, start, end in name_tokens(claim, lists):
        if has_whole_word(token, quote):
            continue
        if short_name and token == short_name:
            continue
        if any(s <= start and end <= e for s, e in covered):
            continue
        failures.append(("name", token))
    if comparatives(claim) and not comparatives(quote):
        failures.append(("comparative", ",".join(comparatives(claim))))
    return ClaimVerdict(not failures, tuple(dict.fromkeys(failures)))


# ------------------------------------------------------------------- copied wording (5.5)


def shared_run(sentence: str, passage: str, run: int = COPIED_RUN) -> tuple[str, ...] | None:
    """The first run of `run` consecutive words (5.1's word rule) the sentence shares with the
    passage, or None."""
    words = copy_words(sentence)
    if len(words) < run:
        return None
    other = copy_words(passage)
    grams = {tuple(other[i : i + run]) for i in range(len(other) - run + 1)}
    for i in range(len(words) - run + 1):
        gram = tuple(words[i : i + run])
        if gram in grams:
            return gram
    return None


# --------------------------------------------------------- metadata (contract 3.4, C13)

LICENCES: tuple[tuple[str, str], ...] = (
    ("/licenses/by/4.0/", "CC BY 4.0"),
    ("/by-sa/4.0/", "CC BY-SA 4.0"),
    ("/by-nc-sa/4.0/", "CC BY-NC-SA 4.0"),
    ("/by-nc-nd/4.0/", "CC BY-NC-ND 4.0"),
    ("/publicdomain/zero/1.0/", "CC0 1.0"),
)
ARXIV_LICENCE_URL = "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"


def licence_name(url: str | None) -> str:
    """Contract 3.4's fixed table; the URL itself is never shown."""
    if url is None:
        return "unknown"
    if url == ARXIV_LICENCE_URL:
        return "arXiv non-exclusive licence"
    for suffix, name in LICENCES:
        if url.endswith(suffix):
            return name
    return "unknown"


def published_sentence(year: int) -> str:
    return f"Published in {year} (arXiv)."


def cited_sentence(count: int, date: str) -> str:
    return f"Cited by {count} works (OpenAlex, {date})."


def licence_sentence(name: str) -> str:
    return f"Licence: {name}."


# ------------------------------------------------------------- compute catalogue (6, C8)


class Refused(ValueError):
    """C8: a record the catalogue refuses (missing key, wrong shape, unequal lengths, a zero
    vector in `cosine`, an empty relevant set in `recall_at_k`, k < 1 in `precision_at_k`)."""


def _vector(inputs: Mapping[str, Any], key: str) -> list[float]:
    value = inputs.get(key)
    if not isinstance(value, list) or not value:
        raise Refused(f"{key}: not a non-empty list")
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value):
        raise Refused(f"{key}: not numbers")
    return [float(x) for x in value]


def _pair(inputs: Mapping[str, Any]) -> tuple[list[float], list[float]]:
    a, b = _vector(inputs, "a"), _vector(inputs, "b")
    if len(a) != len(b):
        raise Refused("unequal lengths")
    return a, b


def _int(inputs: Mapping[str, Any], key: str) -> int:
    value = inputs.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise Refused(f"{key}: not an integer")
    return value


def _ids(inputs: Mapping[str, Any], key: str) -> list[str]:
    value = inputs.get(key)
    if not isinstance(value, list):
        raise Refused(f"{key}: not a list")
    return [str(x) for x in value]


def c_dot(inputs: Mapping[str, Any]) -> float:
    a, b = _pair(inputs)
    return sum(x * y for x, y in zip(a, b, strict=True))


def c_norm(inputs: Mapping[str, Any]) -> float:
    return math.sqrt(sum(x * x for x in _vector(inputs, "a")))


def c_cosine(inputs: Mapping[str, Any]) -> float:
    a, b = _pair(inputs)
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        raise Refused("zero vector")
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)


def c_bm25(inputs: Mapping[str, Any]) -> list[float]:
    query = inputs.get("query")
    documents = inputs.get("documents")
    if not isinstance(query, list) or not isinstance(documents, list) or not documents:
        raise Refused("query and documents must be lists")
    if not all(isinstance(d, list) for d in documents):
        raise Refused("documents must be token lists")
    k1 = float(inputs.get("k1", BM25_K1))
    b = float(inputs.get("b", BM25_B))
    docs = [[str(t) for t in d] for d in documents]
    terms = list(dict.fromkeys(str(t) for t in query))  # a repeated query token counts once
    n_docs = len(docs)
    avgdl = sum(len(d) for d in docs) / n_docs
    scores: list[float] = []
    for doc in docs:
        score = 0.0
        for term in terms:
            n_t = sum(1 for d in docs if term in d)
            idf = math.log(1 + (n_docs - n_t + 0.5) / (n_t + 0.5))
            f = doc.count(term)
            if f == 0:
                continue
            denom = f + k1 * (1 - b + b * len(doc) / avgdl) if avgdl > 0 else f + k1
            score += idf * f * (k1 + 1) / denom
        scores.append(score)
    return scores


def c_rrf(inputs: Mapping[str, Any]) -> list[tuple[str, float]]:
    lists = inputs.get("lists")
    if not isinstance(lists, list) or not all(isinstance(x, list) for x in lists):
        raise Refused("lists must be ranked lists")
    k = float(inputs.get("k", RRF_K))
    scores: dict[str, float] = {}
    for ranked in lists:
        for rank, item in enumerate(ranked, start=1):
            key = str(item)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def _ranking_relevant(inputs: Mapping[str, Any]) -> tuple[list[str], set[str]]:
    return _ids(inputs, "ranking"), set(_ids(inputs, "relevant"))


def c_recall_at_k(inputs: Mapping[str, Any]) -> float:
    ranking, relevant = _ranking_relevant(inputs)
    k = _int(inputs, "k")
    if not relevant:
        raise Refused("empty relevant set")
    return len(relevant & set(ranking[: max(k, 0)])) / len(relevant)


def c_precision_at_k(inputs: Mapping[str, Any]) -> float:
    ranking, relevant = _ranking_relevant(inputs)
    k = _int(inputs, "k")
    if k < 1:
        raise Refused("k < 1")
    return len(relevant & set(ranking[:k])) / k


def c_reciprocal_rank(inputs: Mapping[str, Any]) -> float:
    ranking, relevant = _ranking_relevant(inputs)
    for rank, item in enumerate(ranking, start=1):
        if item in relevant:
            return 1.0 / rank
    return 0.0


def c_ndcg_at_k(inputs: Mapping[str, Any]) -> float:
    ranking, relevant = _ranking_relevant(inputs)
    k = _int(inputs, "k")
    if not relevant or k < 1:
        return 0.0
    dcg = sum(1.0 / math.log2(i + 1) for i, item in enumerate(ranking[:k], 1) if item in relevant)
    if dcg == 0:
        return 0.0
    ideal = min(k, len(relevant))
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal + 1))
    return dcg / idcg


def c_chunk_spans(inputs: Mapping[str, Any]) -> dict[str, Any]:
    n, size, overlap = _int(inputs, "n"), _int(inputs, "size"), _int(inputs, "overlap")
    if not (0 <= overlap < size) or n < 0:
        raise Refused("needs 0 <= overlap < size and n >= 0")
    spans: list[list[int]] = []
    start = 0
    while True:
        end = min(start + size, n)
        spans.append([start, end])
        if end >= n:
            break
        start += size - overlap
    return {"spans": spans, "count": len(spans)}


def c_softmax(inputs: Mapping[str, Any]) -> list[float]:
    x = _vector(inputs, "x")
    top = max(x)
    exps = [math.exp(v - top) for v in x]
    total = sum(exps)
    return [e / total for e in exps]


def c_attention_weights(inputs: Mapping[str, Any]) -> list[float]:
    q = _vector(inputs, "q")
    keys = inputs.get("K")
    if not isinstance(keys, list) or not keys:
        raise Refused("K must be a non-empty list of vectors")
    rows = [_vector({"r": row}, "r") for row in keys]
    if any(len(row) != len(q) for row in rows):
        raise Refused("unequal dimensions")
    d = len(q)
    logits = [sum(a * b for a, b in zip(q, row, strict=True)) / math.sqrt(d) for row in rows]
    return c_softmax({"x": logits})


CATALOGUE: Mapping[str, Any] = {
    "dot": c_dot,
    "norm": c_norm,
    "cosine": c_cosine,
    "bm25": c_bm25,
    "rrf": c_rrf,
    "recall_at_k": c_recall_at_k,
    "precision_at_k": c_precision_at_k,
    "reciprocal_rank": c_reciprocal_rank,
    "ndcg_at_k": c_ndcg_at_k,
    "chunk_spans": c_chunk_spans,
    "softmax": c_softmax,
    "attention_weights": c_attention_weights,
}


def compute(function: str, inputs: Mapping[str, Any]) -> Any:
    """Run one catalogue function; raises `Refused` for an unknown function or a refused
    record."""
    if function not in CATALOGUE:
        raise Refused(f"unknown function {function!r}")
    return CATALOGUE[function](inputs)


def flat_numbers(value: Any) -> list[float]:
    """Every number inside a value, in traversal order (strings are not numbers)."""
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [float(value)]
    if isinstance(value, Mapping):
        return [n for key in sorted(value, key=str) for n in flat_numbers(value[key])]
    if isinstance(value, (list, tuple)):
        return [n for item in value for n in flat_numbers(item)]
    return []


def flat_strings(value: Any, *, keys: bool = True) -> list[str]:
    """Every string (and, with `keys`, every mapping key) inside a value, at any depth (C4)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        out: list[str] = []
        for key, item in value.items():
            if keys:
                out.append(str(key))
            out.extend(flat_strings(item, keys=keys))
        return out
    if isinstance(value, (list, tuple)):
        return [s for item in value for s in flat_strings(item, keys=keys)]
    return []


def within_half_unit(token: str, value: float) -> bool:
    """CS7: a shown number reproduces `value` within half a unit of its last decimal shown."""
    shown = token_value(token)
    if shown is None:
        return False
    tolerance: float = 0.5 * 10.0 ** (-decimals(token)) + 1e-12
    return bool(abs(shown - value) <= tolerance)


def input_number_keys(inputs: Any) -> set[str]:
    """Number tokens a caption may show as inputs: every numeric input (written as Python
    writes it, and as an integer when it is whole) and every number token inside a string
    input (C7)."""
    keys: set[str] = set()
    for number in flat_numbers(inputs):
        keys.add(number_key(repr(number)))
        if number.is_integer():
            keys.add(str(int(number)))
        keys.add(number_key(f"{number:g}"))
    for text in flat_strings(inputs, keys=False):
        keys.update(number_key(t) for t in number_tokens(text))
    return keys


def number_is_input(token: str, inputs: Any) -> bool:
    if number_key(token) in input_number_keys(inputs):
        return True
    shown = token_value(token)
    return shown is not None and any(shown == n for n in flat_numbers(inputs))


# ------------------------------------------------------------ graphs (CS3, C3, C14)


def find_cycle(edges: Mapping[str, Iterable[str]]) -> list[str] | None:
    """A cycle of the directed graph `node -> successors` as a node list (first == last), or
    None. Depth-first search; a self-loop is a cycle. Deterministic (sorted visiting order)."""
    graph: dict[str, list[str]] = {node: sorted(set(succ)) for node, succ in edges.items()}
    for succ in list(graph.values()):
        for node in succ:
            graph.setdefault(node, [])
    white, grey, black = 0, 1, 2
    colour = dict.fromkeys(graph, white)
    for root in sorted(graph):
        if colour[root] != white:
            continue
        stack: list[tuple[str, int]] = [(root, 0)]
        path: list[str] = [root]
        colour[root] = grey
        while stack:
            node, index = stack[-1]
            successors = graph[node]
            if index < len(successors):
                stack[-1] = (node, index + 1)
                nxt = successors[index]
                if colour[nxt] == grey:
                    return path[path.index(nxt) :] + [nxt]
                if colour[nxt] == white:
                    colour[nxt] = grey
                    stack.append((nxt, 0))
                    path.append(nxt)
            else:
                colour[node] = black
                stack.pop()
                path.pop()
    return None


def topological_order(requires: Mapping[str, Iterable[str]]) -> list[str]:
    """Prerequisites first, ties by name (contract C14: "the library's topological order, ties
    by slug"). Raises ValueError on a cycle."""
    if find_cycle(requires) is not None:
        raise ValueError("cyclic")
    nodes = set(requires) | {r for rs in requires.values() for r in rs}
    pending = {n: set(requires.get(n, ())) for n in nodes}
    order: list[str] = []
    while pending:
        ready = sorted(n for n, reqs in pending.items() if not reqs)
        first = ready[0]
        order.append(first)
        del pending[first]
        for reqs in pending.values():
            reqs.discard(first)
    return order


# ------------------------------------------------------------ canonical form (5.9)

VOLATILE_KEYS: frozenset[str] = frozenset(
    {
        "version_hash",
        "built_at",
        "job_id",
        "seconds",
        "timings",
        "review",
        "review_state",
        # Reading: the contract removes "the database row ids of courses, lessons,
        # lesson_claims and claim_support" without naming their keys; these are the names the
        # evaluator removes. Block `id`s, paper ids and passage ids stay (content references).
        "course_id",
        "lesson_id",
        "claim_id",
        "support_id",
    }
)


def strip_volatile(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: strip_volatile(v) for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [strip_volatile(v) for v in value]
    return value


def canonical_bytes(course: Mapping[str, Any], lessons: Mapping[str, Any]) -> bytes:
    obj = strip_volatile({"course": course, "lessons": lessons})
    text = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return text.encode("utf-8")


def version_hash(course: Mapping[str, Any], lessons: Mapping[str, Any]) -> str:
    """The course version hash (protocol 4, contract 5.9)."""
    return hashlib.sha256(canonical_bytes(course, lessons)).hexdigest()


def json_sha256(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# -------------------------------------------------------------- small helpers


@dataclass
class Findings:
    """Failures of one check, with free-form diagnostics."""

    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def fail(self, message: str) -> None:
        self.failures.append(message)


def find_quote(
    sentence: str, text: str, lists: ResearchLists, *, within: tuple[int, int] | None = None
) -> tuple[int, int] | None:
    """Contract 5.4's search for a quote for a Teaching sentence in one candidate: start
    positions that meet 5.2's start rule, in order; for each, the shortest span that meets the
    end rule (with C17 (h)'s decimal end rule); the first span for which the sentence, as a
    claim, passes 5.2 (match, length, whole sentences, plain text) and 5.3 is the quote. No
    sentence splitter.

    `within`: an abstract-sentence candidate (C17 (f)). Its spans lie inside its sentence
    `[start, end)`, while the boundary rules read the whole abstract (`text`): "the end of the
    text" is the end of the abstract."""
    low, high = within if within is not None else (0, len(text))
    starts = [0] + [m.end() for m in re.finditer(r"[.?!:;][\"')\]]?\s+", text)]
    for start in sorted(set(starts)):
        if start < low or start >= high:
            continue
        for end in range(start + 1, high + 1):
            if not boundary_ok(text, start, end):
                continue
            span = text[start:end]
            if check_quote(span, text, start, end).ok and adds_nothing(sentence, span, lists).ok:
                return start, end
            break  # only the shortest span per start
    return None


def locate_quote(quote: str, text: str) -> tuple[int, int] | None:
    """C17 (e), "Locating a quote": the whitespace-normalised quote is searched in the
    whitespace-normalised stored text, and each match is mapped back to stored offsets; the
    first match that meets 5.2's whole-sentence rule (with (h)) is preferred, else the first
    match. None when the quote is not found (the stage then gives offsets 0 and 0)."""
    needle = ws(quote)
    if not needle:
        return None
    chars: list[str] = []
    origin: list[int] = []  # stored offset of each normalised character
    for i, match in enumerate(re.finditer(r"\S+", text)):
        if i:
            chars.append(" ")
            origin.append(match.start() - 1)
        chars.extend(match.group(0))
        origin.extend(range(match.start(), match.end()))
    haystack = "".join(chars)
    found: list[tuple[int, int]] = []
    at = haystack.find(needle)
    while at != -1:
        found.append((origin[at], origin[at + len(needle) - 1] + 1))
        at = haystack.find(needle, at + 1)
    if not found:
        return None
    return next((s for s in found if boundary_ok(text, *s)), found[0])


# ------------------------------------------------- abstract sentences (C17 (f), split_v1)

SPLIT_ABBREVIATIONS: frozenset[str] = frozenset(
    {
        "e.g.",
        "i.e.",
        "al.",
        "vs.",
        "cf.",
        "fig.",
        "figs.",
        "eq.",
        "eqs.",
        "sec.",
        "no.",
        "etc.",
        "approx.",
        "resp.",
        "ref.",
        "refs.",
        "inc.",
        "ltd.",
    }
)
_SPLIT_BOUNDARY = re.compile(r"[.?!][\"')\]]*(\s+)")


def _abbreviation_before(text: str, dot: int) -> bool:
    """split_v1: the word before a `.` is the run of non-whitespace characters ending with it,
    leading opening brackets and quotes stripped; it blocks a boundary when it is a listed
    abbreviation (lower case) or a single letter followed by `.`."""
    start = dot
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    word = text[start : dot + 1].lstrip("\"'([")
    return word.lower() in SPLIT_ABBREVIATIONS or (len(word) == 2 and word[0].isalpha())


def split_v1(text: str) -> list[tuple[int, int]]:
    """C17 (f)'s abstract sentence split, as `(start, end)` offsets into `text` of each trimmed,
    non-empty sentence. A boundary is `.`, `?` or `!`, then closing marks, then whitespace,
    then (optionally an opening `"'([`) a capital letter or a digit; a sentence ends after the
    closing marks and the next starts after the whitespace.

    Readings: "any closing" marks is zero or more of them; "a capital letter" is a character
    for which `str.isupper()` holds and "a digit" one for which `str.isdigit()` holds; "a
    single letter" is one character for which `str.isalpha()` holds."""
    spans: list[tuple[int, int]] = []
    begin = 0
    for match in _SPLIT_BOUNDARY.finditer(text):
        after = match.end()
        if after < len(text) and text[after] in "\"'([":
            after += 1
        if after >= len(text) or not (text[after].isupper() or text[after].isdigit()):
            continue
        if text[match.start()] == "." and _abbreviation_before(text, match.start()):
            continue
        spans.append((begin, match.start(1)))
        begin = match.end(1)
    spans.append((begin, len(text)))
    out: list[tuple[int, int]] = []
    for start, end in spans:
        piece = text[start:end]
        stripped = piece.strip()
        if not stripped:
            continue
        lead = len(piece) - len(piece.lstrip())
        out.append((start + lead, start + lead + len(stripped)))
    return out


# --------------------------------------------- computed rankings (C4, C17 (g))

# A copy of `backend/app/ml/bm25.py`'s `_STOPWORDS` (C17 (g) declares that list; the file is a
# Phase 3 module outside protocol section 14's closed set). Pinned equal by a test, so the
# evaluator's tokeniser is its own code with the declared data.
_STOPWORD_TEXT = (
    "a about above after again against all also an and any are as at based be because been "
    "before being below between both but by can could did do does doing down during each few "
    "for from further had has have having he her here hers him his how i if in into is it its "
    "itself just me more most my no nor not of off on once only or other our ours out over own "
    "same she should so some such than that the their theirs them then there these they this "
    "those through to too under until up use used using very via was we were what when where "
    "which while who whom why will with would you your yours"
)
BM25_STOPWORDS: frozenset[str] = frozenset(_STOPWORD_TEXT.split())
_BM25_TOKEN = re.compile(r"[^\W_]+(?:-[^\W_]+)*")


def bm25_tokens(text: str) -> list[str]:
    """C17 (g)'s tokeniser: NFKC, case-folded; tokens are maximal runs of letters and digits
    joined by single hyphens; a hyphenated token is kept whole and as its parts; stop words
    removed."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    tokens: list[str] = []
    for match in _BM25_TOKEN.findall(folded):
        parts = match.split("-")
        pieces = [match, *parts] if len(parts) > 1 else [match]
        tokens.extend(p for p in pieces if p not in BM25_STOPWORDS)
    return tokens


def ranking_document(title: str, abstract: str) -> str:
    """C17 (g): exactly `<title stripped>. <abstract stripped>`; with no stored abstract,
    `<title stripped>. ` (the trailing space kept)."""
    return f"{title.strip()}. {abstract.strip()}"


def bm25_ranking_scores(query: str, documents: Sequence[str]) -> list[float]:
    """Section 6's BM25 (k1 1.5, b 0.75, idf ln(1 + (N - n + 0.5)/(n + 0.5))) over `documents`
    alone, with the query's tokens taken as a set (first-appearance order, for a fixed
    summation order)."""
    bags = [Counter(bm25_tokens(d)) for d in documents]
    n_docs = len(bags)
    if not n_docs:
        return []
    lengths = [sum(b.values()) for b in bags]
    avgdl = sum(lengths) / n_docs
    df: Counter[str] = Counter()
    for bag in bags:
        df.update(bag.keys())
    scores = [0.0] * n_docs
    for term in dict.fromkeys(bm25_tokens(query)):
        n_t = df.get(term, 0)
        if not n_t:
            continue
        idf = math.log(1.0 + (n_docs - n_t + 0.5) / (n_t + 0.5))
        for i, bag in enumerate(bags):
            f = bag.get(term, 0)
            if f:
                norm = 1.0 - BM25_B + BM25_B * (lengths[i] / avgdl)
                scores[i] += idf * f * (BM25_K1 + 1.0) / (f + BM25_K1 * norm)
    return scores


def _ranked(ids: Sequence[str], scores: Sequence[float]) -> list[str]:
    """Score descending; every tie to the smaller paper id compared as strings (C17 (g))."""
    return [i for _, i in sorted(zip(scores, ids, strict=True), key=lambda p: (-p[0], p[1]))]


class RankingEmbedder(Protocol):
    def encode(self, texts: Sequence[str], is_query: bool = False) -> Any: ...


def computed_ranking(
    rule: str,
    query: str,
    papers: Mapping[str, tuple[str, str]],
    embedder: RankingEmbedder | None = None,
) -> list[str] | None:
    """C4 with C17 (g): the full ranking of `papers` (paper id -> (title, abstract), the
    lesson's stored course papers) for `rule`. `bm25` needs no embedder; `cosine` ranks by the
    dot product of `encode([query], is_query=True)` with each `encode([document])`; `rrf`
    fuses the two full rankings with `1/(60 + rank)`, ranks from 1. None when the rule needs an
    embedder and none is given. Reading: each list ranks every ranked paper (a zero score
    included) and the fusion reads the two full lists; the block shows the top 5."""
    ids = sorted(papers)
    documents = [ranking_document(*papers[i]) for i in ids]
    if rule == "bm25":
        return _ranked(ids, bm25_ranking_scores(query, documents))
    if embedder is None or rule not in ("cosine", "rrf"):
        return None
    q = [float(x) for x in list(embedder.encode([query], is_query=True)[0])]
    cosine: list[float] = []
    for document in documents:
        d = [float(x) for x in list(embedder.encode([document])[0])]
        cosine.append(math.fsum(a * b for a, b in zip(q, d, strict=True)))
    by_cosine = _ranked(ids, cosine)
    if rule == "cosine":
        return by_cosine
    by_bm25 = _ranked(ids, bm25_ranking_scores(query, documents))
    fused = {
        i: 1.0 / (RRF_K + by_bm25.index(i) + 1) + 1.0 / (RRF_K + by_cosine.index(i) + 1)
        for i in ids
    }
    return _ranked(ids, [fused[i] for i in ids])
