"""The labelling rubric: topic-relationship roles, evidence checks and uncertainty rules.

Every paper is judged on two separate axes. This module covers **Axis A, topic
relationship**: what the paper is about, relative to one topic. (Axis B, research
importance, is judged by independent evidence; see `app.ranking.foundations` and the
topic profile's `foundational` entries.)

Roles are the same for every topic. Only their wording changes with the topic's *kind*:

    method   a named method (GRPO, RAG, LoRA)
    family   a family of methods (parameter-efficient fine-tuning, mixture of experts)
    field    a research field (mechanistic interpretability)

The grade is a fixed function of the role, so nobody assigns a grade by feel.

A label must carry a verbatim quote from the paper's title or abstract. `verify_quote`
checks that the quote exists. That proves the evidence is real, NOT that the role is
right: whether a quote supports a role is checked by agreement between independent
passes (`cohens_kappa`) and by a human audit.

Dependency rule: no application imports.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

ROLES = ("core", "applied", "related", "mention", "off_topic")
ROLE_GRADE: dict[str, int] = {"core": 3, "applied": 2, "related": 1, "mention": 0, "off_topic": 0}
SUBTOPIC_ROLES = ("core", "applied")  # only these carry a subtopic tag
KINDS = ("method", "family", "field")
CONFIDENCES = ("high", "low")
MIN_QUOTE_WORDS = 4

_METHOD_ROLES = {
    "core": "Proposes, modifies, analyses or evaluates the method itself.",
    "applied": "Uses the method as a tool for another goal or domain.",
    "related": "Main subject is something else, but compares with or builds on the method.",
    "mention": "Names the method only in passing (background, a baseline).",
    "off_topic": "Unrelated, including a different meaning of the same acronym or name.",
}
_FIELD_ROLES = {
    "core": "Directly addresses a central question of the field: a new technique, an "
    "analysis, a benchmark or a survey.",
    "applied": "Applies the field's techniques to a different problem.",
    "related": "A neighbouring area that touches the field.",
    "mention": "Names the field only in passing.",
    "off_topic": "Unrelated, including a different meaning of the same term.",
}
_FAMILY_ROLES = {
    "core": "Proposes, modifies, analyses or evaluates a member method of the family, or "
    "the family as a whole.",
    **{
        k: v.replace("the method", "a member method")
        for k, v in _METHOD_ROLES.items()
        if k != "core"
    },
}


def role_definitions(kind: str) -> dict[str, str]:
    """The role wording for a topic kind."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    return {"method": _METHOD_ROLES, "family": _FAMILY_ROLES, "field": _FIELD_ROLES}[kind]


def grade_of(role: str) -> int:
    if role not in ROLE_GRADE:
        raise ValueError(f"role must be one of {ROLES}, got {role!r}")
    return ROLE_GRADE[role]


# --------------------------------------------------------------------- evidence quotes
def normalise(text: str) -> str:
    """Case, punctuation and spacing are ignored: quoting is verbatim modulo formatting."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[\W_]+", " ", folded).split())


@dataclass(frozen=True)
class QuoteCheck:
    ok: bool
    reason: str = ""


def verify_quote(quote: str, title: str, abstract: str) -> QuoteCheck:
    """Is `quote` really in the paper's title or abstract?

    Proves only that the evidence exists. It says nothing about whether it supports a role.
    """
    needle = normalise(quote)
    if len(needle.split()) < MIN_QUOTE_WORDS:
        return QuoteCheck(False, f"quote must have at least {MIN_QUOTE_WORDS} words")
    if needle in normalise(f"{title}. {abstract}"):
        return QuoteCheck(True)
    return QuoteCheck(False, "quote not found in the title or abstract")


# -------------------------------------------------------------------------- agreement
def cohens_kappa(first: Sequence[str], second: Sequence[str]) -> float | None:
    """Agreement between two labellers, corrected for chance. None when undefined.

    1.0 is perfect agreement and 0 is what chance alone would give. It is undefined when
    both labellers used a single identical category throughout.
    """
    if len(first) != len(second):
        raise ValueError("both passes must label the same papers")
    n = len(first)
    if n == 0:
        return None
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / n
    ca, cb = Counter(first), Counter(second)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    if expected >= 1.0:
        return None
    return (observed - expected) / (1.0 - expected)


# ------------------------------------------------------------------------ uncertainty
@dataclass(frozen=True)
class PassLabel:
    """One labelling pass for one paper."""

    role: str
    confidence: str
    subtopic: str | None = None
    alt_role: str | None = None  # the other role the abstract could support (needed if low)
    quote: str = ""


@dataclass(frozen=True)
class Triage:
    state: str  # "agreed" | "subtopic-differs" | "uncertain"
    reasons: tuple[str, ...]
    plausible_roles: tuple[str, ...]  # every role either pass considered plausible


def check_pass(label: PassLabel, vocab: Sequence[str]) -> list[str]:
    """Structural problems with one pass label (empty = valid). The quote is checked apart."""
    problems = []
    if label.role not in ROLES:
        problems.append(f"role {label.role!r} is not one of {ROLES}")
    if label.confidence not in CONFIDENCES:
        problems.append(f"confidence {label.confidence!r} is not one of {CONFIDENCES}")
    if label.alt_role is not None and label.alt_role not in ROLES:
        problems.append(f"alt_role {label.alt_role!r} is not one of {ROLES}")
    if label.alt_role is not None and label.alt_role == label.role:
        problems.append("alt_role must differ from role")
    if label.confidence == "low" and label.alt_role is None:
        problems.append("a low-confidence label must name the alternative role (alt_role)")
    if label.role in SUBTOPIC_ROLES:
        if label.subtopic is None:
            problems.append(f"a {label.role} paper needs a subtopic")
        elif vocab and label.subtopic not in vocab:
            problems.append(f"subtopic {label.subtopic!r} is not in the topic's subtopic list")
    elif label.subtopic is not None:
        problems.append(f"a {label.role} paper must not carry a subtopic")
    return problems


def triage(first: PassLabel, second: PassLabel) -> Triage:
    """Combine two independent passes without forcing a grade.

    A paper is `uncertain` when the passes disagree on the role or either pass is unsure.
    That is never resolved silently: it goes to a person, who may also answer "can't tell".
    """
    reasons: list[str] = []
    if first.role != second.role:
        reasons.append("roles differ")
    for number, label in ((1, first), (2, second)):
        if label.confidence == "low":
            reasons.append(f"pass {number} has low confidence")
    plausible = tuple(
        dict.fromkeys(
            r for r in (first.role, second.role, first.alt_role, second.alt_role) if r is not None
        )
    )
    if reasons:
        return Triage("uncertain", tuple(reasons), plausible)
    if first.role in SUBTOPIC_ROLES and first.subtopic != second.subtopic:
        return Triage("subtopic-differs", ("subtopics differ",), plausible)
    return Triage("agreed", (), plausible)


def grade_range(roles: Sequence[str]) -> tuple[int, int]:
    """Lowest and highest grade among the plausible roles."""
    grades = [grade_of(r) for r in roles]
    return min(grades), max(grades)
