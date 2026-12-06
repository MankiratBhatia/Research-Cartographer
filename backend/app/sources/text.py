"""The storage normaliser: the canonical form of every stored source and passage text.

Applied before offsets are computed, so a passage is always `sources.text[start:end]`:

- Unicode NFKC (the form the extraction verifier and `normalise_abstract` use);
- every whitespace run (newlines and tabs included) becomes one space, and the ends are
  stripped;
- control (Cc) and format (Cf) characters are removed.

Nothing is truncated and no other character is replaced: brackets, quotes and LaTeX stay as
they are, so "[12]" stays "[12]" and stored quotes keep matching the source. The Phase 6
`sanitise()` (`app/landscape/factsheet.py`) is a different step, applied only to a copy when a
prompt or a display string is built, never here (`docs/SOURCES_POLICY.md`, section 7).

Dependency rule: standard library only.
"""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")
_REMOVED_CATEGORIES = frozenset({"Cc", "Cf"})


def _once(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    # Whitespace first: `\n` and `\t` are Cc characters, and removing them before collapsing
    # would glue the words on either side together.
    text = _WHITESPACE.sub(" ", text)
    text = "".join(c for c in text if unicodedata.category(c) not in _REMOVED_CATEGORIES)
    return _WHITESPACE.sub(" ", text).strip()


def normalise_text(text: str) -> str:
    """The canonical stored form of `text`. Pure and idempotent.

    Removing a format character can leave a sequence that NFKC composes (a base letter and a
    combining mark that a zero-width joiner kept apart), so the steps repeat to a fixed point.
    """
    current = _once(text)
    for _ in range(4):
        again = _once(current)
        if again == current:
            return current
        current = again
    return current
