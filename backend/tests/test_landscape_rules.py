"""The evaluator's own Phase 6 rules (`eval/landscape_rules.py`, protocol sections 4 and 9)."""

from __future__ import annotations

import numpy as np
import pytest
from eval import landscape_rules as rules


def test_tokens_fold_case_normalise_and_split_on_non_alphanumerics() -> None:
    assert rules.tokens("Retrieval-Augmented ＧＥＮ/QA, 2024!") == [
        "retrieval",
        "augmented",
        "gen",
        "qa",
        "2024",
    ]


def test_content_words_drop_numbers_and_the_stoplist() -> None:
    assert rules.content_words("The 3 models of retrieval via BM25 vs dense") == [
        "models",
        "retrieval",
        "bm25",
        "dense",
    ]


@pytest.mark.parametrize(
    ("word", "inside"),
    [
        ("retrieval", True),
        ("retrievals", True),  # a final s removed from the word
        ("process", True),  # vocabulary has "processes": es removed from that side
        ("processes", True),
        ("model", True),  # vocabulary has "models"
        ("modelling", False),  # no stemming beyond s / es
        ("retriever", False),  # no synonyms
    ],
)
def test_in_vocabulary_allows_only_case_and_final_s_or_es(word: str, inside: bool) -> None:
    vocab = rules.Vocabulary.of(["Dense Retrieval", "Gaussian processes", "Language models"])
    assert vocab.contains(word) is inside


def test_violations_list_offending_words_once_in_order() -> None:
    vocab = rules.Vocabulary.of(["dense retrieval"])
    assert rules.violations("Dense Retrieval for Zebras and zebras, and Yaks", vocab) == [
        "zebras",
        "yaks",
    ]
    assert not rules.violates("DENSE retrievals", vocab)


def test_markers_valid_invalid_and_malformed() -> None:
    text = (
        "A [arXiv:2005.11401] B [arXiv:9999.99999] C [arXiv:2005.11401v2] "
        "D [arXiv:2005.11401, 2101.00001] E [2005.11401] F (arXiv 2005.11401) "
        "G arXiv:2005.11401 H [arXiv:hep-th/9901001] I [ArXiv: 2005.11401]"
    )
    found = rules.markers(text, {"2005.11401", "hep-th/9901001"})
    assert found.valid == ("2005.11401", "hep-th/9901001")
    assert found.invalid == ("9999.99999",)
    assert found.malformed == (
        "[arXiv:2005.11401v2]",
        "[arXiv:2005.11401, 2101.00001]",
        "[ArXiv: 2005.11401]",
    )
    assert found.total == 6


def test_sentence_ok_needs_a_valid_and_no_bad_marker() -> None:
    allowed = {"2005.11401"}
    assert rules.sentence_ok("Fine [arXiv:2005.11401].", allowed)
    assert not rules.sentence_ok("No marker.", allowed)
    assert not rules.sentence_ok("Mixed [arXiv:2005.11401] [arXiv:9999.99999].", allowed)
    assert not rules.sentence_ok("Mixed [arXiv:2005.11401] [arXiv:2005.11401v1].", allowed)


def test_splitter_drops_headings_and_bullets_and_respects_abbreviations() -> None:
    md = (
        "# Overview\n\n"
        "Methods differ, e.g. Dense ones win [arXiv:1]. Smith et al. Show gains. "
        "Scores rose 3.5 points! [arXiv:2] Next comes this?\n"
        "- A bullet sentence. 2024 was busy.\n\n"
        "## Second\n"
        "Last block (see Fig. 2) ends here."
    )
    split = rules.split_sentences(md)
    assert split.headings == ("# Overview", "## Second")
    assert split.sentences == (
        "Methods differ, e.g. Dense ones win [arXiv:1].",
        "Smith et al. Show gains.",
        "Scores rose 3.5 points!",
        "[arXiv:2] Next comes this?",
        "A bullet sentence.",
        "2024 was busy.",
        "Last block (see Fig. 2) ends here.",
    )


def test_splitter_keeps_a_marker_or_bracket_straight_after_the_stop() -> None:
    split = rules.split_sentences("One.[arXiv:1] Two.) Three. lower case stays.")
    assert split.sentences == ("One.[arXiv:1]", "Two.)", "Three. lower case stays.")


def test_silhouette_matches_a_hand_computation() -> None:
    # Two tight pairs on orthogonal axes: a = 0 inside a pair, b = 1 to the other pair.
    vectors = np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0], [0.0, 1.0]])
    assert rules.silhouette(vectors, [1, 1, 2, 2]) == pytest.approx(1.0)
    # Point 0 alone scores 0; the others: a=0.5,b=... computed by hand below.
    v = np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    samples = rules.silhouette_samples(v, [1, 2, 2])
    assert samples[0] == 0.0  # a singleton scores 0
    # point 1: a = d(1,2) = 1, b = d(1,0) = 0 -> (0 - 1) / 1 = -1; point 2: a = 1, b = 1 -> 0
    assert samples[1] == pytest.approx(-1.0)
    assert samples[2] == pytest.approx(0.0)
    with pytest.raises(ValueError):
        rules.silhouette(v, [1, 1, 1])


def test_chosen_k_is_the_smallest_within_the_tie_tolerance() -> None:
    assert rules.chosen_k({3: 0.2, 4: 0.3, 5: 0.3 + 1e-12}) == 4
    assert rules.chosen_k({3: 0.2, 4: 0.3, 5: 0.31}) == 5
    # Only cuts leaving at least 3 themes after the merge compete; if none does, all do.
    assert rules.chosen_k({3: 0.5, 4: 0.3, 5: 0.31}, {3: 1, 4: 3, 5: 2}) == 4
    assert rules.chosen_k({3: 0.5, 4: 0.3}, {3: 1, 4: 2}) == 3


def test_bootstrap_is_seeded_and_topic_level() -> None:
    parts = [(1.0, 10.0), (0.0, 10.0), (3.0, 10.0), (2.0, 5.0)]
    a, b = rules.pooled_rate(parts), rules.pooled_rate(parts)
    assert a == b and a.seed == 20261115 and a.resamples == 10_000
    assert a.value == pytest.approx(6 / 35)
    assert a.low is not None and a.high is not None and a.low <= a.value <= a.high
    assert rules.pooled_rate([(0.0, 0.0)]).value is None
    mean = rules.mean_interval([0.1, 0.3, 0.2])
    assert mean.value == pytest.approx(0.2) and mean.topics == 3


def test_verdicts_follow_section_12() -> None:
    low = rules.Interval(0.05, 0.02, 0.09, 1, 20, 12)
    point = rules.Interval(0.08, 0.02, 0.2, 1, 12, 12)
    miss = rules.Interval(0.2, 0.1, 0.3, 1, 5, 12)
    assert rules.verdict_upper(low, 0.10) == "met (with confidence)"
    assert rules.verdict_upper(point, 0.10) == "met (point estimate only)"
    assert rules.verdict_upper(miss, 0.10) == "missed"
    assert rules.verdict_lower(rules.Interval(0.3, 0.25, 0.35, 0, 0, 12), 0.2).startswith(
        "met (with"
    )
    assert rules.verdict_lower(rules.Interval(0.21, 0.1, 0.3, 0, 0, 12), 0.2).startswith(
        "met (point"
    )
    assert rules.verdict_lower(rules.Interval(0.1, 0.0, 0.2, 0, 0, 12), 0.2) == "missed"
    assert rules.verdict_upper(rules.Interval(None, None, None, 0, 0, 0), 0.1) == "not measured"
