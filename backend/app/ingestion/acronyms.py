"""Learn acronym expansions from the text of fetched papers (no table, no LLM).

Authors introduce an acronym by writing the long form next to it, e.g.
"Group Relative Policy Optimization (GRPO)". `find_definitions` extracts such pairs
with the Schwartz-Hearst algorithm (letters of the acronym must appear, in order, in
the long form, anchored on word starts). `mine_expansions` counts how many distinct
papers support each long form, so one-off or noisy matches are discarded.

Dependency rule: no application imports beyond ingestion models.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from app.ingestion.models import PaperDTO

MIN_SUPPORT = 3  # distinct papers that must agree on a long form
MAX_EXPANSIONS = 3
MAX_SHORT_LEN = 10

_PAREN = re.compile(r"\(([^()]{2,80})\)")
_SHORT_FORM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-.+]*$")
_EDGE_PUNCT = " \t,.;:\"'"


def looks_like_acronym(topic: str) -> bool:
    """A single short token containing a letter (`GRPO`, `lora`, `T5`)."""
    token = topic.strip()
    return (
        2 <= len(token) <= MAX_SHORT_LEN
        and bool(_SHORT_FORM.match(token))
        and any(c.isalpha() for c in token)
    )


def _is_valid_short(short: str) -> bool:
    return (
        2 <= len(short) <= MAX_SHORT_LEN
        and bool(_SHORT_FORM.match(short))
        and any(c.isalpha() for c in short)
        and any(c.isupper() for c in short)  # prose words in brackets are lowercase
    )


def _match_long_form(short: str, candidate: str) -> str | None:
    """Schwartz-Hearst: walk both strings backwards, matching acronym chars in order."""
    s_idx, l_idx = len(short) - 1, len(candidate) - 1
    while s_idx >= 0:
        char = short[s_idx].lower()
        if not char.isalnum():
            s_idx -= 1
            continue
        while l_idx >= 0 and (
            candidate[l_idx].lower() != char
            # the first acronym letter must start a word
            or (s_idx == 0 and l_idx > 0 and candidate[l_idx - 1].isalnum())
        ):
            l_idx -= 1
        if l_idx < 0:
            return None
        s_idx -= 1
        l_idx -= 1
    return candidate[candidate.rfind(" ", 0, l_idx + 1) + 1 :]


def _accept(short: str, long_words: list[str]) -> str | None:
    if not _is_valid_short(short):
        return None
    max_words = min(len(short) + 5, len(short) * 2)
    candidate = " ".join(long_words[-max_words:]).strip(_EDGE_PUNCT)
    long_form = _match_long_form(short, candidate)
    if not long_form:
        return None
    long_form = long_form.strip(_EDGE_PUNCT)
    words = long_form.split()
    # Chemical formulas and markup ("KTaO$_3$") are not expansions: need >= 2 plain words.
    if len(words) < 2 or not all(re.fullmatch(r"[A-Za-z][A-Za-z\-']*", w) for w in words):
        return None
    # A real expansion is longer than its acronym and does not contain it as a word.
    if (
        len(long_form) <= len(short)
        or not words
        or short.casefold() in (w.casefold() for w in words)
    ):
        return None
    return long_form


def find_definitions(text: str) -> list[tuple[str, str]]:
    """Return `(acronym, long form)` pairs found in `text`, in order of appearance.

    Handles both `Long Form (ACR)` and `ACR (Long Form)`.
    """
    found: list[tuple[str, str]] = []
    for match in _PAREN.finditer(text):
        inside = re.split(r"[;,]", match.group(1))[0].strip()
        before = text[: match.start()].split()
        if not inside or not before:
            continue
        if " " not in inside:  # "Long Form (ACR)"
            if (long_form := _accept(inside, before)) is not None:
                found.append((inside, long_form))
        else:  # "ACR (Long Form)"
            short = before[-1].strip(_EDGE_PUNCT)
            if (long_form := _accept(short, inside.split())) is not None:
                found.append((short, long_form))
    return found


def _norm(long_form: str) -> str:
    return " ".join(re.sub(r"[-\s]+", " ", long_form).casefold().split())


def mine_expansions(
    acronym: str,
    papers: Iterable[PaperDTO],
    min_support: int = MIN_SUPPORT,
    max_expansions: int = MAX_EXPANSIONS,
) -> list[tuple[str, int]]:
    """Long forms of `acronym` ranked by the number of distinct papers defining them.

    Variants differing only in case/hyphenation are merged; the most common surface
    form is returned. Forms backed by fewer than `min_support` papers are dropped.
    """
    target = acronym.casefold()
    support: Counter[str] = Counter()
    surface: dict[str, Counter[str]] = {}
    for paper in papers:
        seen: set[str] = set()
        for short, long_form in find_definitions(f"{paper.title}. {paper.abstract}"):
            key = _norm(long_form)
            if short.casefold() != target or key in seen:
                continue
            seen.add(key)
            support[key] += 1
            surface.setdefault(key, Counter())[long_form] += 1
    ranked = [(key, n) for key, n in support.most_common() if n >= min_support]
    return [(surface[key].most_common(1)[0][0], n) for key, n in ranked[:max_expansions]]
