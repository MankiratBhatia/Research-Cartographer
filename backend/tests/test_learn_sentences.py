"""R3.2 step B0: splitting abstracts into sentences with exact offsets, and their roles."""

from __future__ import annotations

import pytest

from app.learn.sentences import (
    INDEX_VERSION,
    abstract_hash,
    index_abstract,
    sentence_role,
    split_sentences,
)
from app.storage.models import SentenceRole

ABSTRACT = (
    "Retrieval-augmented generation (RAG) is a framework that grounds answers in retrieved "
    "text.  We study it, e.g. on open-domain QA, following Lewis et al. in 2020. However, "
    "retrieval often fails on multi-hop questions! Our method improves exact match by 4.1 "
    "points (Fig. 2). Does it scale? J. Smith thinks so."
)


def test_offsets_reproduce_each_sentence_exactly() -> None:
    sentences = index_abstract(ABSTRACT)

    assert [s.idx for s in sentences] == list(range(len(sentences)))
    for s in sentences:
        assert ABSTRACT[s.char_start : s.char_end] == s.text
        assert s.text == s.text.strip() and s.text
    starts = [s.char_start for s in sentences]
    assert starts == sorted(starts)


def test_abbreviations_and_initials_do_not_end_a_sentence() -> None:
    texts = [s.text for s in index_abstract(ABSTRACT)]

    assert texts == [
        "Retrieval-augmented generation (RAG) is a framework that grounds answers in "
        "retrieved text.",
        "We study it, e.g. on open-domain QA, following Lewis et al. in 2020.",
        "However, retrieval often fails on multi-hop questions!",
        "Our method improves exact match by 4.1 points (Fig. 2).",
        "Does it scale?",
        "J. Smith thinks so.",
    ]


def test_a_lowercase_continuation_is_not_a_boundary() -> None:
    text = "Accuracy rose to 91.2 percent. it held."
    assert split_sentences(text) == [(0, len(text))]


def test_an_abstract_without_a_final_stop_keeps_its_last_sentence() -> None:
    text = "First sentence here. Second without a stop"
    assert [text[s:e] for s, e in split_sentences(text)] == [
        "First sentence here.",
        "Second without a stop",
    ]


def test_empty_and_blank_abstracts_have_no_sentences() -> None:
    assert index_abstract("") == []
    assert index_abstract("   \n ") == []


@pytest.mark.parametrize(
    ("text", "role"),
    [
        ("RAG is a technique that adds retrieved passages to the prompt.", "definition"),
        ("This setting is known as open-book question answering.", "definition"),
        ("However, dense retrievers struggle with rare entities.", "limitation"),
        ("Our model outperforms BM25 by 7.3 points of recall.", "result"),
        ("RAG emerged as a way to keep answers up to date.", "motivation"),
        ("We encode each passage with a shared transformer.", "mechanism"),
        ("Retrieval-augmented models help to ground answers in sources.", "motivation"),
        # Naming the topic is not a motivation: "augmented" alone does not count.
        ("We encode retrieval-augmented generation pipelines as graphs.", "mechanism"),
        ("We thank the reviewers.", "other"),
        # The order is fixed: a definition that also names a limitation is a definition.
        ("Reranking is a technique that remains costly.", "definition"),
        # A number without an outcome word is not a result.
        ("We collect 500 questions from 12 domains.", "other"),
    ],
)
def test_roles_follow_the_ordered_rules(text: str, role: str) -> None:
    assert sentence_role(text) is SentenceRole(role)


def test_hash_and_version_are_stable() -> None:
    assert abstract_hash("abc") == abstract_hash("abc") != abstract_hash("abd")
    assert len(abstract_hash("abc")) == 64
    assert INDEX_VERSION == "split_v1/roles_v1"
