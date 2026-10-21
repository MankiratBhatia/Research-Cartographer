"""Per-topic profiles: the facts about a topic that labelling and evaluation need.

A profile says what *kind* of topic it is (a named method, a family of methods, or a research
field), lists the subtopic tags a person approved, and records **foundational papers**
(Axis B, research importance) together with who confirmed them and why.

A foundational entry is `proposed` until a person confirms it. Only `confirmed` entries enter
the gold file, and each records `confirmed_by`:

    human              a person confirmed it from a source they name (independent evidence)
    abstract-evidence  confirmed only by signals in the pool's own abstracts; the ranker uses
                       the same signals, so judging it with them is circular

Dependency rule: no application imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from eval.checker import default_min_mentions
from eval.pools import EVAL_DIR, EvalDataError
from eval.rubric import KINDS

PROFILES_DIR = EVAL_DIR / "topics"
STATUSES = ("proposed", "confirmed")
CONFIRMERS = ("human", "abstract-evidence")


@dataclass(frozen=True)
class FoundationalEntry:
    id: str
    status: str
    source: str
    confirmed_by: str = ""

    @property
    def independent(self) -> bool:
        return self.status == "confirmed" and self.confirmed_by == "human"


@dataclass(frozen=True)
class TopicProfile:
    slug: str
    topic: str
    kind: str
    subtopic_vocab: list[str]
    aliases: list[str] = field(default_factory=list)
    foundational: list[FoundationalEntry] = field(default_factory=list)
    checker_min_mentions: int | None = None  # overrides the checker's default for this kind

    def phrases(self) -> list[str]:
        """Every name the topic goes by: its own name first, then its aliases, without repeats."""
        seen: set[str] = set()
        out = []
        for phrase in [self.topic, *self.aliases]:
            cleaned = " ".join(phrase.split())
            if cleaned and cleaned.casefold() not in seen:
                seen.add(cleaned.casefold())
                out.append(cleaned)
        return out

    def min_mentions(self) -> int:
        return self.checker_min_mentions or default_min_mentions(self.kind)

    def confirmed(self) -> list[FoundationalEntry]:
        return [e for e in self.foundational if e.status == "confirmed"]

    def proposed(self) -> list[FoundationalEntry]:
        return [e for e in self.foundational if e.status == "proposed"]


def load_profile(path: Path) -> TopicProfile:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvalDataError(f"cannot read topic profile {path}: {exc}") from exc
    if not isinstance(raw, dict) or "topic" not in raw:
        raise EvalDataError(f"{path}: expected a mapping with a `topic`")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise EvalDataError(f"{path}: kind must be one of {KINDS}")
    vocab = [str(t).strip() for t in raw.get("subtopic_vocab") or []]
    if not vocab or len(set(vocab)) != len(vocab) or "" in vocab:
        raise EvalDataError(f"{path}: subtopic_vocab must be a non-empty list of unique tags")

    entries: list[FoundationalEntry] = []
    for item in raw.get("foundational") or []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise EvalDataError(f"{path}: each foundational entry needs a quoted string `id`")
        status, source = item.get("status", "proposed"), str(item.get("source", "")).strip()
        by = str(item.get("confirmed_by", "")).strip()
        if status not in STATUSES:
            raise EvalDataError(f"{path}: status of {item['id']} must be one of {STATUSES}")
        if not source:
            raise EvalDataError(f"{path}: foundational {item['id']} must record its source")
        if status == "confirmed" and by not in CONFIRMERS:
            raise EvalDataError(
                f"{path}: confirmed {item['id']} needs confirmed_by in {CONFIRMERS}"
            )
        if status == "proposed" and by:
            raise EvalDataError(f"{path}: proposed {item['id']} must not name a confirmer yet")
        entries.append(FoundationalEntry(item["id"], status, source, by))
    checker = raw.get("checker") or {}
    min_mentions = checker.get("min_mentions") if isinstance(checker, dict) else None
    if not isinstance(checker, dict) or (
        min_mentions is not None and (not isinstance(min_mentions, int) or min_mentions < 1)
    ):
        raise EvalDataError(f"{path}: checker.min_mentions must be a whole number >= 1")
    return TopicProfile(
        slug=path.stem,
        topic=str(raw["topic"]),
        kind=kind,
        subtopic_vocab=vocab,
        aliases=[str(a) for a in raw.get("aliases") or []],
        foundational=entries,
        checker_min_mentions=min_mentions,
    )
