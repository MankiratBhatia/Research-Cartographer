"""Topic normalisation, alias expansion and arXiv query planning.

Deterministic and network-free: the same topic always yields the same queries
(snapshot-tested). Aliases come from `data/topic_aliases.yaml`.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.config import REPO_ROOT

DEFAULT_ALIASES_PATH: Path = REPO_ROOT / "data" / "topic_aliases.yaml"

SCOPE_CATEGORIES: tuple[str, ...] = ("cs.CL", "cs.LG", "cs.AI", "cs.CV")
_SCOPE_CLAUSE = "(" + " OR ".join(f"cat:{c}" for c in SCOPE_CATEGORIES) + ")"

RELEVANCE_MAX_RESULTS = 50
RECENT_MAX_RESULTS = 25

_WS = re.compile(r"\s+")
_TOKEN = re.compile(r"[a-z0-9]+")

# English function words that arXiv's search index does not store, so a term query on one
# (`all:for`) matches nothing and empties any AND query containing it. This is Lucene's
# default English stop set; "for", "in", "to" and "of" were confirmed against live arXiv.
# Only the broad keyword query drops them: slugs and quoted phrases keep every token.
STOP_WORDS: frozenset[str] = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "if", "in", "into",
        "is", "it", "no", "not", "of", "on", "or", "such", "that", "the", "their", "then",
        "there", "these", "they", "this", "to", "was", "will", "with",
    }
)  # fmt: skip


class TopicError(ValueError):
    """The topic string is unusable (empty after normalisation)."""


@dataclass(frozen=True)
class QuerySpec:
    """One arXiv API request: the query string plus its sort/size parameters."""

    query: str
    max_results: int = RELEVANCE_MAX_RESULTS
    sort_by: str = "relevance"
    sort_order: str = "descending"


def normalise_topic(topic: str) -> str:
    """Trim and collapse whitespace; keeps original casing for display."""
    cleaned = _WS.sub(" ", unicodedata.normalize("NFKC", topic)).strip()
    if not cleaned:
        raise TopicError("topic is empty")
    return cleaned


def slugify(topic: str) -> str:
    """Lowercase, hyphen-separated ASCII-ish slug (`"RAG: a survey"` -> `rag-a-survey`)."""
    tokens = _TOKEN.findall(normalise_topic(topic).casefold())
    if not tokens:
        raise TopicError(f"topic has no alphanumeric characters: {topic!r}")
    return "-".join(tokens)


@lru_cache(maxsize=4)
def _load_aliases(path: Path) -> dict[str, tuple[str, ...]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {
        _WS.sub(" ", str(key)).strip().casefold(): tuple(str(v) for v in values)
        for key, values in raw.items()
    }


def load_aliases(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    """Alias table: lowercase key -> full-phrase expansions (first is primary)."""
    return _load_aliases(path or DEFAULT_ALIASES_PATH)


@dataclass(frozen=True)
class ExpandedTopic:
    display: str
    slug: str  # canonical: every spelling that resolves to one alias entry shares it
    acronym: str | None  # alias key, when the topic is (or expands to) one
    phrases: tuple[str, ...]  # distinct full-text phrases, primary first


def expand_topic(topic: str, aliases: dict[str, tuple[str, ...]] | None = None) -> ExpandedTopic:
    """Resolve a topic against the alias table, in either direction.

    `"RAG"` and `"retrieval augmented generation"` both resolve to the `rag` entry, and so
    share the slug `rag`. Matching is exact (after whitespace/case folding), so
    `"RAG: a survey"` is a different topic with its own slug.
    """
    table = load_aliases() if aliases is None else aliases
    display = normalise_topic(topic)
    key = display.casefold()

    acronym: str | None = None
    expansions: tuple[str, ...] = ()
    if key in table:
        acronym, expansions = key, table[key]
    else:
        for alias_key, values in table.items():
            if key in (v.casefold() for v in values):
                acronym, expansions = alias_key, values
                break

    # An acronym key is itself a search term, not a phrase; phrases are full text.
    candidates = [*expansions, display] if acronym == key else [display, *expansions]
    seen: set[str] = set()
    phrases: list[str] = []
    for phrase in candidates:
        cleaned = _WS.sub(" ", phrase.replace('"', " ")).strip()
        marker = cleaned.casefold()
        if cleaned and marker not in seen:
            seen.add(marker)
            phrases.append(cleaned)
    # The slug is a topic's identity (cache key, DB row), so it comes from the alias key
    # when there is one: "RAG" and "retrieval augmented generation" are the same topic.
    slug = slugify(acronym) if acronym else slugify(display)
    return ExpandedTopic(display=display, slug=slug, acronym=acronym, phrases=tuple(phrases))


def _phrase_clause(phrases: tuple[str, ...]) -> str:
    clauses = [f'abs:"{p}"' for p in phrases]
    return clauses[0] if len(clauses) == 1 else "(" + " OR ".join(clauses) + ")"


def build_expansion_query(phrases: list[str] | tuple[str, ...]) -> QuerySpec:
    """Scoped phrase query for long forms learned from the corpus (see ingestion/acronyms)."""
    cleaned = tuple(_WS.sub(" ", p.replace('"', " ")).strip() for p in phrases)
    return QuerySpec(f"{_phrase_clause(cleaned)} AND {_SCOPE_CLAUSE}")


def build_queries(topic: str, aliases: dict[str, tuple[str, ...]] | None = None) -> list[QuerySpec]:
    """Plan the arXiv requests for a topic (IMPLEMENTATION_PLAN.md section 7.1).

    - Q1 precise: phrase(s) in the abstract.
    - Q2 scoped: Q1 restricted to core ML categories.
    - Q3 acronym: only when an acronym alias exists.
    - Q4 broad: the primary phrase's tokens ANDed, minus stop words (which arXiv never
      matches); skipped when no token is left.
    - Plus one submittedDate-descending pass over Q2 to guarantee recent coverage.

    Order is stable and relevance-first, so truncating the merged pool keeps the
    best matches.
    """
    expanded = expand_topic(topic, aliases)
    precise = _phrase_clause(expanded.phrases)
    scoped = f"{precise} AND {_SCOPE_CLAUSE}"

    specs: list[QuerySpec] = [QuerySpec(precise), QuerySpec(scoped)]
    if expanded.acronym:
        specs.append(QuerySpec(f'all:"{expanded.acronym}" AND {_SCOPE_CLAUSE}'))

    tokens = [t for t in _TOKEN.findall(expanded.phrases[0].casefold()) if t not in STOP_WORDS]
    broad = " AND ".join(f"all:{t}" for t in tokens)
    if broad and broad != precise:
        specs.append(QuerySpec(broad))

    specs.append(QuerySpec(scoped, max_results=RECENT_MAX_RESULTS, sort_by="submittedDate"))
    return specs
