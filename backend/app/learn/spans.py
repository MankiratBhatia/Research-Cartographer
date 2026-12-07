"""Normalisation, quote matching and sentence boundaries (`contract_v1` sections 5.1 and 5.2).

- **Whitespace-normalised** (`normalise_ws`): every run of Unicode whitespace (the characters
  `str.isspace` accepts) becomes one space and the ends are stripped. Nothing else changes.
- **Words** (`words`, for copied wording): NFKC, lower-cased, then maximal runs of letters and
  digits (characters `str.isalnum` accepts).
- **Number tokens** (`number_tokens`): maximal runs of decimal digits with `.` or `,` allowed
  between digits (protocol section 4, the Phase 6 rule), as written; `number_key` removes the
  `,` between digits for comparison.
- **Quote match** (`quote_matches`): the whitespace-normalised quote equals the
  whitespace-normalised `text[char_start:char_end]`, with `0 <= char_start < char_end <=
  len(text)`. Which passage a quote may come from is the caller's rule.
- **Whole sentences** (`starts_sentence`, `ends_sentence`): `char_start` is 0, or the text before
  it ends with `.`, `?`, `!`, `:` or `;`, optionally followed by a closing `"`, `'`, `)` or `]`,
  then whitespace. The quote ends with `.`, `?` or `!`, optionally followed by one closing
  character, or `char_end` is the end of the text.
- **Length**: at most `QUOTE_MAX_CHARS` characters after whitespace normalisation.
- **Span search** (`candidate_spans`, contract 5.4): start positions that meet the start rule, in
  order; for each, the shortest span that meets the end rule. No sentence splitter is used.

Deep extraction (A4.5) shares these rules, so this module imports only the standard library.

Dependency rule: standard library only.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

QUOTE_MAX_CHARS = 450

_WS = re.compile(r"\s+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Text before a quote's start: sentence punctuation, an optional closing character, whitespace.
_START_BEFORE = re.compile(r"[.?!:;][\"')\]]?\s+\Z")
_END = re.compile(r"[.?!][\"')\]]?\Z")
_SENTENCE_END = frozenset(".?!")


def normalise_ws(text: str) -> str:
    """Every run of whitespace becomes one space; the ends are stripped."""
    return _WS.sub(" ", text).strip()


def words(text: str) -> list[str]:
    """NFKC, lower-cased, maximal runs of letters and digits (contract 5.1)."""
    folded = unicodedata.normalize("NFKC", text).lower()
    out: list[str] = []
    current: list[str] = []
    for char in folded:
        if char.isalnum():
            current.append(char)
        elif current:
            out.append("".join(current))
            current = []
    if current:
        out.append("".join(current))
    return out


def number_tokens(text: str) -> list[str]:
    """The number tokens of `text`, in order, as written."""
    return _NUMBER.findall(text)


def number_key(token: str) -> str:
    """A number token for comparison: the `,` between digits removed (contract 5.3)."""
    return token.replace(",", "")


def quote_matches(quote: str, text: str, char_start: int, char_end: int) -> bool:
    """The whitespace-normalised quote equals the whitespace-normalised span of `text`."""
    if not 0 <= char_start < char_end <= len(text):
        return False
    return normalise_ws(quote) == normalise_ws(text[char_start:char_end])


def quote_length_ok(quote: str) -> bool:
    return len(normalise_ws(quote)) <= QUOTE_MAX_CHARS


def starts_sentence(text: str, char_start: int) -> bool:
    """The start rule of contract 5.2."""
    return char_start == 0 or bool(_START_BEFORE.search(text[:char_start]))


def ends_sentence(text: str, char_start: int, char_end: int) -> bool:
    """The end rule of contract 5.2, read on the whitespace-normalised quote."""
    return char_end == len(text) or bool(_END.search(normalise_ws(text[char_start:char_end])))


def is_whole_sentences(text: str, char_start: int, char_end: int) -> bool:
    return starts_sentence(text, char_start) and ends_sentence(text, char_start, char_end)


def candidate_spans(text: str, lo: int = 0, hi: int | None = None) -> Iterator[tuple[int, int]]:
    """Spans of `text` that meet the whole-sentence rule, in the order contract 5.4 tries them.

    Start positions in `[lo, hi)` that meet the start rule, in increasing order; for each, the
    shortest span ending at or before `hi` that meets the end rule (the first `.`, `?` or `!`
    after the start, else the end of the text when `hi` is the end). The start and end rules
    are always read on the whole `text`, so a window (an abstract sentence) never invents a
    boundary.
    """
    end_of_window = len(text) if hi is None else hi
    for start in range(lo, end_of_window):
        if not starts_sentence(text, start):
            continue
        end = None
        for i in range(start, end_of_window):
            if text[i] in _SENTENCE_END:
                end = i + 1
                break
        if end is None and end_of_window == len(text) and end_of_window > start:
            end = end_of_window
        if end is not None and ends_sentence(text, start, end):
            yield start, end
