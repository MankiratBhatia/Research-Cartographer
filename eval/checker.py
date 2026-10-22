"""An independent, rule-based relevance checker.

Labels written by one model are only as trustworthy as an independent check on them. This
checker is that check when no person can do it: it reads the same title and abstract, shares no
judgement with the labeller, and uses fixed, readable text rules that work for any topic. It
answers one coarse question, **is the paper about the topic at all?**, which is the line the
ranking metrics care about most (a paper graded core or applied counts as relevant).

It does NOT say whether a paper is core or applied, and it assigns no subtopic. Those finer
labels stay machine-made and are reported as such.

Rules (all topic-agnostic; the topic supplies only its own names):

    relevant      the topic is named in the title, OR the abstract says the paper introduces or
                  proposes something named after it, OR the topic is mentioned at least
                  `min_mentions` times
    not-relevant  otherwise, and also when the topic's acronym is clearly used for a different
                  thing ("RAG (region adjacency graph)")

`min_mentions` defaults by topic kind (a broad field is named less often than a method) and can
be set in the topic profile.

Dependency rule: may import `app.ranking.foundations` (text matching) and `eval.rubric`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.ranking.foundations import claims_introduction, topic_pattern
from eval.rubric import KINDS

RELEVANT, NOT_RELEVANT = "relevant", "not-relevant"
RELEVANT_ROLES = ("core", "applied")
DEFAULT_MIN_MENTIONS = {"method": 4, "family": 3, "field": 2}
CHECKER_NAME = "rule-based checker v1"
MAX_ACRONYM_LENGTH = 8


def coarse(role: str) -> str:
    """The relevant / not-relevant reading of a rubric role (core and applied are relevant)."""
    return RELEVANT if role in RELEVANT_ROLES else NOT_RELEVANT


def default_min_mentions(kind: str) -> int:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    return DEFAULT_MIN_MENTIONS[kind]


@dataclass(frozen=True)
class CheckResult:
    label: str
    note: str
    signals: dict[str, object] = field(default_factory=dict)


def _initials(words: Sequence[str]) -> str:
    return "".join(w[0] for w in words if w)


class RuleChecker:
    def __init__(self, phrases: Sequence[str], *, min_mentions: int) -> None:
        cleaned = [" ".join(p.split()) for p in phrases if p and p.strip()]
        if not cleaned:
            raise ValueError("the checker needs at least one name for the topic")
        if min_mentions < 1:
            raise ValueError("min_mentions must be >= 1")
        self.min_mentions = min_mentions
        self._phrases = cleaned
        self._pattern = topic_pattern(cleaned)
        self._acronyms = [p for p in cleaned if " " not in p and len(p) <= MAX_ACRONYM_LENGTH]
        self._long_forms = [p for p in cleaned if " " in p or p not in self._acronyms]

    def _collision(self, text: str) -> str | None:
        """An expansion given for the topic's acronym that is not a form of the topic's names.

        A spelling variant of a known name ("Retrieval Augment Generation") is not a collision:
        an expansion counts as different only if fewer than half of its words (compared by
        their first five letters) occur in the topic's own long forms.
        """
        known = {re.sub(r"\W+", " ", p.casefold()).strip() for p in self._long_forms}
        known_stems = {w[:5] for name in known for w in name.split()}
        for acronym in self._acronyms:
            for match in re.finditer(rf"\(\s*{re.escape(acronym)}\s*\)", text, re.IGNORECASE):
                words = re.findall(r"[A-Za-z][\w'-]*", text[: match.start()])[-(len(acronym) + 3) :]
                for size in range(len(acronym), len(acronym) + 3):
                    window = words[-size:]
                    if len(window) != size or _initials(window).casefold() != acronym.casefold():
                        continue
                    stems = {w.casefold()[:5] for w in window}
                    if len(stems & known_stems) / len(stems) < 0.5:
                        return " ".join(window)
        return None

    def check(self, title: str, abstract: str) -> CheckResult:
        text = f"{title}. {abstract}"
        assert self._pattern is not None
        mentions = len(self._pattern.findall(text))
        in_title = self._pattern.search(title) is not None
        claim = claims_introduction(text, self._pattern)
        collision = self._collision(text)
        long_form_named = any(
            re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text, re.IGNORECASE)
            for p in self._long_forms
        )
        signals: dict[str, object] = {
            "mentions": mentions,
            "in_title": in_title,
            "claims_introduction": claim is not None,
            "acronym_collision": collision,
        }
        if collision and not long_form_named:
            return CheckResult(
                NOT_RELEVANT, f"the acronym stands for something else here ({collision!r})", signals
            )
        if in_title:
            return CheckResult(RELEVANT, "the topic is named in the title", signals)
        if claim is not None:
            return CheckResult(
                RELEVANT, "the abstract says it introduces something named after the topic", signals
            )
        if mentions >= self.min_mentions:
            return CheckResult(RELEVANT, f"the topic is mentioned {mentions} times", signals)
        return CheckResult(
            NOT_RELEVANT,
            f"only {mentions} mention(s), none in the title, no claim to introduce it",
            signals,
        )
