from __future__ import annotations

import pytest

from app.core.topic import (
    QuerySpec,
    TopicError,
    build_queries,
    expand_topic,
    load_aliases,
    slugify,
)

ALIASES = {"rag": ("retrieval augmented generation", "retrieval-augmented generation")}
SCOPE = "(cat:cs.CL OR cat:cs.LG OR cat:cs.AI OR cat:cs.CV)"
PRECISE = (
    '(abs:"retrieval augmented generation" OR abs:"retrieval-augmented generation" OR abs:"RAG")'
)


def test_rag_queries_snapshot():
    specs = build_queries("RAG", ALIASES)
    assert specs == [
        QuerySpec(PRECISE),
        QuerySpec(f"{PRECISE} AND {SCOPE}"),
        QuerySpec(f'all:"rag" AND {SCOPE}'),
        QuerySpec("all:retrieval AND all:augmented AND all:generation"),
        QuerySpec(f"{PRECISE} AND {SCOPE}", max_results=25, sort_by="submittedDate"),
    ]
    assert 3 <= len({s.query for s in specs}) <= 4


def test_deterministic():
    assert build_queries("RAG", ALIASES) == build_queries("RAG", ALIASES)


def test_topic_without_alias_has_no_acronym_query():
    specs = build_queries("graph  transformers", {})
    queries = [s.query for s in specs]
    assert queries[0] == 'abs:"graph transformers"'
    assert not any(q.startswith('all:"') for q in queries)
    assert "all:graph AND all:transformers" in queries


def test_alias_resolves_from_expansion_direction():
    expanded = expand_topic("Retrieval Augmented Generation", ALIASES)
    assert expanded.acronym == "rag"
    assert expanded.phrases[0] == "Retrieval Augmented Generation"
    assert "retrieval-augmented generation" in expanded.phrases


@pytest.mark.parametrize(
    "spelling",
    ["RAG", "rag", "  Rag ", "retrieval augmented generation", "Retrieval-Augmented Generation"],
)
def test_alias_spellings_share_one_canonical_slug(spelling: str):
    assert expand_topic(spelling, ALIASES).slug == "rag"


def test_slug_falls_back_to_the_typed_text_without_an_alias():
    assert expand_topic("Graph  Transformers", ALIASES).slug == "graph-transformers"
    assert expand_topic("RAG: a survey", ALIASES).slug == "rag-a-survey"  # exact match only


def test_distinct_alias_entries_keep_distinct_slugs():
    table = {**ALIASES, "dpo": ("direct preference optimization",)}
    assert expand_topic("direct preference optimization", table).slug == "dpo"
    assert expand_topic("rag", table).slug != expand_topic("dpo", table).slug


def test_real_alias_file_is_unambiguous_and_every_spelling_maps_to_its_key_slug():
    aliases = load_aliases()
    owners: dict[str, set[str]] = {}
    for key, phrases in aliases.items():
        for spelling in (key, *phrases):
            owners.setdefault(spelling.casefold(), set()).add(key)
    assert {s: o for s, o in owners.items() if len(o) > 1} == {}  # no spelling in two entries

    for key, phrases in aliases.items():
        for spelling in (key, *phrases):
            assert expand_topic(spelling).slug == slugify(key), spelling
    assert expand_topic("retrieval augmented generation").slug == "rag"


def test_quotes_in_topic_cannot_break_query():
    specs = build_queries('say "hello"', {})
    assert specs[0].query == 'abs:"say hello"'


def test_slugify():
    assert slugify("  RAG: a Survey! ") == "rag-a-survey"


@pytest.mark.parametrize("bad", ["", "   ", "\n"])
def test_empty_topic_rejected(bad: str):
    with pytest.raises(TopicError):
        slugify(bad)
    with pytest.raises(TopicError):
        build_queries(bad, {})


def test_symbol_only_topic_rejected():
    with pytest.raises(TopicError):
        slugify("!!!")


def test_curated_alias_file_loads_and_is_sizeable():
    aliases = load_aliases()
    assert len(aliases) >= 50
    assert aliases["rag"][0] == "retrieval augmented generation"
    assert all(values for values in aliases.values())
