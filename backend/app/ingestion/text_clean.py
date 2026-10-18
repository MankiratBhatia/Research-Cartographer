"""Deterministic text normalisation for arXiv titles and abstracts.

The cleaned abstract is the *canonical* stored form: later phases compute evidence
offsets against it, so `normalise_abstract` must be pure and idempotent.

Dependency rule: no application imports.
"""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")
_NON_ALNUM = re.compile(r"[\W_]+")

# Opening/closing pairs stripped when they wrap the whole string.
_QUOTE_PAIRS: tuple[tuple[str, str], ...] = (('"', '"'), ("'", "'"), ("“", "”"))


def _collapse(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def normalise_abstract(text: str) -> str:
    """Return the canonical form of an abstract or title.

    NFKC-normalises, collapses all whitespace runs (including newlines) to one
    space, and strips quotes that wrap the entire string. LaTeX such as `$O(n^2)$`
    is deliberately left untouched because it carries meaning.

    Idempotent: `normalise_abstract(normalise_abstract(x)) == normalise_abstract(x)`.
    """
    cleaned = _collapse(unicodedata.normalize("NFKC", text))
    # Loop to a fixed point so nested wrapping quotes cannot break idempotence.
    changed = True
    while changed and len(cleaned) >= 2:
        changed = False
        for opening, closing in _QUOTE_PAIRS:
            if cleaned[0] == opening and cleaned[-1] == closing:
                cleaned = _collapse(cleaned[1:-1])
                changed = True
                break
    return cleaned


def normalise_title(text: str) -> str:
    """Canonical display form of a title (same rules as abstracts)."""
    return normalise_abstract(text)


def title_key(title: str) -> str:
    """Dedupe key: casefolded, alphanumeric tokens only, single-space separated."""
    folded = unicodedata.normalize("NFKC", title).casefold()
    return _collapse(_NON_ALNUM.sub(" ", folded))
