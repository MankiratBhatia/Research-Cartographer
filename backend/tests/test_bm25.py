from __future__ import annotations

import numpy as np
import pytest

from app.ml.bm25 import BM25, tokenize


# ==================================================================== tokenize
def test_tokenize_lowercases_and_splits_on_non_alphanumerics():
    assert tokenize("LoRA: Low-Rank, (2021)!") == ["lora", "low-rank", "low", "rank", "2021"]


def test_hyphenated_terms_are_kept_joined_and_split():
    assert tokenize("retrieval-augmented") == ["retrieval-augmented", "retrieval", "augmented"]


def test_stopwords_are_dropped_including_inside_hyphenated_terms():
    assert tokenize("the use of a model") == ["model"]
    assert tokenize("state-of-the-art") == ["state-of-the-art", "state", "art"]


def test_tokenize_handles_unicode_and_empty_input():
    assert tokenize("Ünïcode ＦＵＬＬ") == ["ünïcode", "full"]
    assert tokenize("") == [] and tokenize("  ... --- ") == []


# ======================================================================= BM25
DOCS = [
    "Dense passage retrieval for open-domain question answering",
    "Proximal policy optimization algorithms",
    "Group relative policy optimization improves reasoning",
    "A survey of retrieval-augmented generation",
]


def test_exact_term_match_outranks_non_match():
    scores = BM25(DOCS).scores(["proximal"])
    assert scores.argmax() == 1
    assert scores[0] == scores[2] == scores[3] == 0.0


def test_scores_have_one_entry_per_document_and_are_deterministic():
    bm25 = BM25(DOCS)
    first = bm25.scores(["retrieval", "policy optimization"])
    assert first.shape == (len(DOCS),)
    assert np.array_equal(first, bm25.scores(["retrieval", "policy optimization"]))


def test_a_term_in_most_documents_never_scores_negative():
    # "grpo" is in 5 of 6 documents: classic Robertson IDF would be negative.
    docs = ["grpo method"] * 5 + ["unrelated words only"]
    bm25 = BM25(docs)
    assert bm25.idf("grpo") > 0.0
    scores = bm25.scores(["grpo"])
    assert (scores >= 0.0).all()
    assert scores[0] > scores[5] == 0.0  # matching the common term still helps, never hurts


def test_rarer_terms_weigh_more_than_common_ones():
    bm25 = BM25(["grpo common", "grpo common", "grpo common", "grpo rare"])
    assert bm25.idf("rare") > bm25.idf("common") > 0.0


def test_repeated_term_has_diminishing_returns():
    bm25 = BM25(["x filler", "x x filler", "x x x x x x x x filler", "no match here"])
    s = bm25.scores(["x"])
    assert s[0] < s[1] < s[2]
    assert (s[1] - s[0]) > (s[2] - s[1]) / 6  # later repeats add less than earlier ones


def test_longer_documents_are_discounted():
    bm25 = BM25(["needle", "needle " + "padding " * 30, "other"])
    s = bm25.scores(["needle"])
    assert s[0] > s[1] > 0.0


def test_repeated_query_words_across_aliases_are_not_double_counted():
    bm25 = BM25(DOCS)
    once = bm25.scores(["policy optimization"])
    again = bm25.scores(["policy optimization", "policy optimization", "optimization"])
    assert np.array_equal(once, again)


def test_hyphen_spelling_matches_either_form():
    bm25 = BM25(DOCS)
    assert bm25.scores(["retrieval augmented"])[3] > 0.0
    assert bm25.scores(["retrieval-augmented"])[3] > bm25.scores(["retrieval augmented"])[3]


def test_empty_corpus_empty_query_and_unknown_terms_give_zeros():
    assert BM25([]).scores(["anything"]).shape == (0,)
    assert not BM25(DOCS).scores([]).any()
    assert not BM25(DOCS).scores(["zzzz"]).any()
    assert not BM25(["", "the of"]).scores(["the"]).any()  # all-stopword text has no tokens


def test_invalid_parameters_are_rejected():
    with pytest.raises(ValueError):
        BM25(DOCS, b=1.5)
    with pytest.raises(ValueError):
        BM25(DOCS, k1=-1)
