"""Small text rules shared by the landscape modules.

The plain-text rule (`is_plain_text`). A shown string that comes from a model or from paper
text (a theme title, description or `distinguishes_from` clause, an overview sentence) may
hold only: letters (`str.isalpha`, any script), decimal digits (Unicode Nd), the space
character, and the punctuation of `PLAIN_PUNCTUATION`: `. , ; : ' " ( ) - / & % + ! ?`, the
curly quotes and the en and em dash. Nothing else: no `<`, `>`, backtick, `*`, `_`, `#`,
`|`, backslash, `[`, `]`, `{`, `}`, `=`, `@`, `$`, `^`, `~`, no control or format character
and no other whitespace (no line break, no tab). The invisible Hangul filler letters
(U+115F, U+1160, U+3164, U+FFA0) are rejected although they are letters. A string containing
`://` or `www.` (any case) is not plain either. The rule is deliberately narrow: a string it
rejects is replaced by a fallback or dropped, never repaired. A caller that allows more (the
overview's `[arXiv:ID]` markers) removes exactly that before asking.

Known limits, accepted: the rule is about characters, not meaning. A bare domain or a
scheme without `://` (`example.com/x`, `mailto:x`) is plain text, and look-alike letters of
other scripts pass. So a client must show these strings as text and never linkify them.

Number tokens (`number_tokens`): maximal runs of decimal digits, with `.` or `,` allowed
between digits (`2020`, `2.5`, `1,000`, the `4` of `GPT-4`), as written.

Dependency rule: pure; standard library only (never `app.llm`).
"""

from __future__ import annotations

import re
import unicodedata

# An unversioned arXiv id: new style (`2005.11401`) or old style (`hep-th/9901001`,
# `math.AG/0501001`). Used with `fullmatch`.
ARXIV_ID = re.compile(r"\d{4}\.\d{4,5}|[a-z][a-z\-]*(\.[A-Z]{2})?/\d{7}")

PLAIN_PUNCTUATION = ".,;:'\"()-/&%+!?\u2018\u2019\u201c\u201d\u2013\u2014"
_PLAIN = frozenset(PLAIN_PUNCTUATION + " ")
_INVISIBLE_LETTERS = frozenset("\u115f\u1160\u3164\uffa0")
_LINK = re.compile(r"://|www\.", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def is_plain_text(text: str) -> bool:
    """True when `text` satisfies the plain-text rule of the module docstring."""
    if _LINK.search(text):
        return False
    return all(
        char in _PLAIN
        or (char.isalpha() and char not in _INVISIBLE_LETTERS)
        or unicodedata.category(char) == "Nd"
        for char in text
    )


def number_tokens(text: str) -> list[str]:
    """The number tokens of `text`, in order, as written (module docstring)."""
    return _NUMBER.findall(text)


_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\n?(?P<body>.*?)\n?[ \t]*```\s*\Z", re.DOTALL)


def strip_fence(text: str) -> str:
    """The body of a reply wrapped in one markdown code fence; any other text unchanged."""
    fenced = _FENCE.match(text)
    return fenced.group("body") if fenced else text
