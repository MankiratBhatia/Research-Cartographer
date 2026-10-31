"""Locate a quoted evidence string in a paper's title or abstract (plan section 10.5).

Matching runs on normalised text (NFKC, casefolded, punctuation and whitespace runs
collapsed to one space). Normalisation keeps a map from every normalised character back
to the raw characters it came from, so a match is reported as offsets into the raw stored
text, and the stored quote is that raw slice rather than the model's version of it.

A fuzzy match (plan: `partial_ratio >= 90`) must also pass two guards, because the ratio
alone accepts quotes whose meaning was changed: "improves" -> "degrades" scores 91.4 and
"4 points" -> "9 points" scores 98.6 against the same sentence.

- The quote and the matched text contain the same numbers, in the same order.
- Every quote word of four or more letters occurs in the matched text, ignoring spacing,
  with at most one character different.

Dependency rule: no application imports.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

MIN_QUOTE_WORDS = 5
MAX_QUOTE_WORDS = 25
FUZZY_MIN_SCORE = 90.0
_GUARDED_WORD_LETTERS = 4
_MAX_WORD_EDITS = 1

_NUMBER = re.compile(r"\d+")

Source = Literal["abstract", "title"]


@dataclass(frozen=True)
class NormalisedText:
    """Normalised text plus, per normalised character, the raw `[start, end)` it came from."""

    text: str
    starts: tuple[int, ...]
    ends: tuple[int, ...]

    def raw_span(self, start: int, end: int) -> tuple[int, int]:
        """Raw offsets covering normalised `text[start:end]` (which must be non-empty)."""
        return self.starts[start], self.ends[end - 1]


@dataclass(frozen=True)
class SpanMatch:
    source: Source
    char_start: int  # offsets into the raw title or abstract
    char_end: int
    text: str  # the raw slice: what the paper actually says
    score: float  # 1.0 for an exact match, otherwise the fuzzy ratio / 100


def _is_separator(char: str) -> bool:
    category = unicodedata.category(char)
    return char.isspace() or category[0] in ("P", "Z", "C")


def _segments(raw: str) -> list[tuple[int, int]]:
    """Split into base characters with their combining marks, so a decomposed accent
    normalises the same way as a precomposed one."""
    bounds: list[tuple[int, int]] = []
    for i, char in enumerate(raw):
        if bounds and unicodedata.combining(char):
            bounds[-1] = (bounds[-1][0], i + 1)
        else:
            bounds.append((i, i + 1))
    return bounds


def normalise(raw: str) -> NormalisedText:
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    pending_space: tuple[int, int] | None = None
    for start, end in _segments(raw):
        for char in unicodedata.normalize("NFKC", raw[start:end]).casefold():
            if unicodedata.category(char) == "Cf":  # soft hyphen, zero-width space: invisible
                continue
            if _is_separator(char):
                if chars and pending_space is None:
                    pending_space = (start, end)
                continue
            if pending_space is not None:
                chars.append(" ")
                starts.append(pending_space[0])
                ends.append(pending_space[1])
                pending_space = None
            chars.append(char)
            starts.append(start)
            ends.append(end)
    return NormalisedText("".join(chars), tuple(starts), tuple(ends))


def find_phrase(phrase: str, text: str) -> int:
    """Index of the first whole-word occurrence of `phrase` in `text` (both normalised),
    or -1. "tion of the" does not match inside "attention of the"."""
    if not phrase:
        return -1
    index = text.find(phrase)
    while index != -1:
        before_ok = index == 0 or text[index - 1] == " "
        after = index + len(phrase)
        if before_ok and (after == len(text) or text[after] == " "):
            return index
        index = text.find(phrase, index + 1)
    return -1


def locate_quote(quote: str, *, title: str, abstract: str) -> SpanMatch | None:
    """Where `quote` occurs in the paper, or None if it is not grounded there.

    The quote must be 5-25 words. Each source is searched on its own (a quote straddling
    title and abstract is not a quote); an exact match anywhere beats a fuzzy one, and on
    equal terms the abstract wins.
    """
    needle = normalise(quote).text
    if not MIN_QUOTE_WORDS <= len(needle.split()) <= MAX_QUOTE_WORDS:
        return None
    sources: tuple[tuple[Source, str], ...] = (("abstract", abstract), ("title", title))
    texts = [(name, raw, normalise(raw)) for name, raw in sources]

    for name, raw, norm in texts:
        index = find_phrase(needle, norm.text)
        if index != -1:
            return _span(name, raw, norm, index, index + len(needle), 1.0)

    best: SpanMatch | None = None
    for name, raw, norm in texts:
        match = _fuzzy(needle, name, raw, norm)
        if match is not None and (best is None or match.score > best.score):
            best = match
    return best


def _fuzzy(needle: str, name: Source, raw: str, norm: NormalisedText) -> SpanMatch | None:
    if len(needle) > len(norm.text):  # the quote cannot be inside a shorter text
        return None
    alignment = fuzz.partial_ratio_alignment(needle, norm.text, score_cutoff=FUZZY_MIN_SCORE)
    if alignment is None:
        return None
    start, end = _whole_words(norm.text, alignment.dest_start, alignment.dest_end)
    if start >= end:
        return None
    window = norm.text[start:end]
    if _NUMBER.findall(needle) != _NUMBER.findall(window):
        return None
    if not _words_present(needle, window):
        return None
    return _span(name, raw, norm, start, end, alignment.score / 100.0)


def _whole_words(text: str, start: int, end: int) -> tuple[int, int]:
    """Widen `[start, end)` to word boundaries and trim surrounding spaces."""
    while start > 0 and text[start - 1] != " ":
        start -= 1
    while end < len(text) and text[end] != " ":
        end += 1
    while start < end and text[start] == " ":
        start += 1
    while end > start and text[end - 1] == " ":
        end -= 1
    return start, end


def _words_present(needle: str, window: str) -> bool:
    joined = window.replace(" ", "")
    for word in needle.split():
        if sum(c.isalpha() for c in word) < _GUARDED_WORD_LETTERS:
            continue
        if word not in joined and not _occurs_with_one_edit(word, joined):
            return False
    return True


def _occurs_with_one_edit(word: str, text: str) -> bool:
    for length in (len(word) - 1, len(word), len(word) + 1):
        for i in range(len(text) - length + 1):
            if Levenshtein.distance(word, text[i : i + length], score_cutoff=_MAX_WORD_EDITS) <= (
                _MAX_WORD_EDITS
            ):
                return True
    return False


def _span(
    name: Source, raw: str, norm: NormalisedText, start: int, end: int, score: float
) -> SpanMatch:
    raw_start, raw_end = norm.raw_span(start, end)
    return SpanMatch(name, raw_start, raw_end, raw[raw_start:raw_end], score)
