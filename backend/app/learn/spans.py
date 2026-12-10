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
  character, and the character after `char_end` is whitespace (contract section 16, C17 (h):
  the decimal end rule, so "41." inside "41.5" is no end); or `char_end` is the end of the text.
- **Length**: at most `QUOTE_MAX_CHARS` characters after whitespace normalisation.
- **Span search** (`candidate_spans`, contract 5.4): start positions that meet the start rule, in
  order; for each, the shortest span that meets the end rule (with C17 (h), a `.` inside a
  decimal is passed over for the next end). No sentence splitter is used.
- **Locating a model's quote** (`locate_quote`, A4.5): a model names a quote, never offsets. The
  offsets are those of the first occurrence (in text order) of the whitespace-normalised quote
  in the whitespace-normalised text, mapped back to the stored text, so `quote_matches` holds
  for them; with `whole_sentences=True`, the first occurrence that also meets the whole-sentence
  rule. Nothing is matched loosely: case, punctuation and every other character must be equal.
- **Prompt copies** (`prompt_copy`, A4.5; contract policy row P-1): the copy of untrusted text
  (passages, titles, sentences) put in a model prompt, never shown or stored: every whitespace
  character becomes a space, other control and format characters (Unicode Cc, Cf) are removed,
  an opening or closing tag of one of the prompt's own data tags (`<passage`, `</passage`, ...,
  any case, spaces allowed after `<`) is defused with a space after `<`, a run of three or more
  `<` or `>` becomes one (no text can pose as a `<<<BEGIN ...>>>` marker), whitespace runs
  collapse and the ends are stripped; then the copy is cut at `cap` code points. Whitespace
  changes cannot hide a quote (matching is whitespace-normalised); a quote that spans a
  defused tag is not found in the stored text and is dropped.

Deep extraction (A4.5) shares these rules, so this module imports only the standard library.

Dependency rule: standard library only.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

QUOTE_MAX_CHARS = 450
# The rules of this module, as part of cache keys; v2: contract 16, C17 (h), the decimal end rule.
SPAN_RULES_VERSION = "spans_v2"

_WS = re.compile(r"\s+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# Text before a quote's start: sentence punctuation, an optional closing character, whitespace.
_START_BEFORE = re.compile(r"[.?!:;][\"')\]]?\s+\Z")
_END = re.compile(r"[.?!][\"')\]]?\Z")
_SENTENCE_END = frozenset(".?!")
_CLOSING = frozenset("\"')]")
_MARKER_RUNS = re.compile(r"<{3,}|>{3,}")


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
    """The end rule of contract 5.2, read on the whitespace-normalised quote, with the decimal
    end rule of contract section 16, C17 (h): the next character must be whitespace."""
    if char_end == len(text):
        return True
    return bool(_END.search(normalise_ws(text[char_start:char_end]))) and text[char_end].isspace()


def is_whole_sentences(text: str, char_start: int, char_end: int) -> bool:
    return starts_sentence(text, char_start) and ends_sentence(text, char_start, char_end)


def candidate_spans(text: str, lo: int = 0, hi: int | None = None) -> Iterator[tuple[int, int]]:
    """Spans of `text` that meet the whole-sentence rule, in the order contract 5.4 tries them.

    Start positions in `[lo, hi)` that meet the start rule, in increasing order; for each, the
    shortest span ending at or before `hi` that meets the end rule: after each `.`, `?` or `!`
    in turn, the span ending just after it, then just after one closing character, until one
    meets the end rule (C17 (h): a `.` inside a decimal is passed over); else the end of the
    text when `hi` is the end. The start and end rules are always read on the whole `text`, so
    a window (an abstract sentence) never invents a boundary.
    """
    end_of_window = len(text) if hi is None else hi
    for start in range(lo, end_of_window):
        if not starts_sentence(text, start):
            continue
        end = _shortest_end(text, start, end_of_window)
        if end is None and end_of_window == len(text) and end_of_window > start:
            end = end_of_window
        if end is not None:
            yield start, end


def _shortest_end(text: str, start: int, hi: int) -> int | None:
    for i in range(start, hi):
        if text[i] not in _SENTENCE_END:
            continue
        for end in (i + 1, i + 2):
            if end > hi or (end == i + 2 and text[i + 1] not in _CLOSING):
                break
            if ends_sentence(text, start, end):
                return end
    return None


def _normalised_with_map(text: str) -> tuple[str, list[int]]:
    """`normalise_ws(text)` and, per character of it, its index in `text`."""
    out: list[str] = []
    index: list[int] = []
    pending_space: int | None = None
    for i, char in enumerate(text):
        if char.isspace():
            if out and pending_space is None:
                pending_space = i
            continue
        if pending_space is not None:
            out.append(" ")
            index.append(pending_space)
            pending_space = None
        out.append(char)
        index.append(i)
    return "".join(out), index


def locate_quote(quote: str, text: str, *, whole_sentences: bool = False) -> tuple[int, int] | None:
    """`(char_start, char_end)` of `quote` in `text` (module docstring), or None."""
    wanted = normalise_ws(quote)
    if not wanted:
        return None
    flat, index = _normalised_with_map(text)
    at = flat.find(wanted)
    while at != -1:
        start = index[at]
        end = index[at + len(wanted) - 1] + 1
        if not whole_sentences or is_whole_sentences(text, start, end):
            return start, end
        at = flat.find(wanted, at + 1)
    return None


def prompt_copy(text: str | None, cap: int, *, tags: tuple[str, ...]) -> str:
    """The prompt copy of untrusted text (module docstring), at most `cap` code points."""
    if not text:
        return ""
    chars: list[str] = []
    for char in text:
        if char.isspace():
            chars.append(" ")
        elif unicodedata.category(char) not in ("Cc", "Cf"):
            chars.append(char)
    value = _MARKER_RUNS.sub(lambda m: m.group(0)[0], "".join(chars))
    if tags:
        names = "|".join(re.escape(t) for t in sorted(tags, key=len, reverse=True))
        value = re.sub(
            rf"<(\s*/?\s*)(?=(?:{names})\b)",
            lambda m: "< " + m.group(1).strip(),
            value,
            flags=re.IGNORECASE,
        )
    return normalise_ws(value)[:cap].rstrip()
