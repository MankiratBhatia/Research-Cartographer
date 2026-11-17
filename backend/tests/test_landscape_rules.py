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


# --------------------------------------------- plain text, sentence status, fallback (2026-11-16)


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("Dense retrieval (RAG) - 3.5% faster & cheaper; why? yes!", True),
        ("“Quoted” ‘words’ – dash — dash: a/b + c", True),
        ("Arabic-Indic digits ١٢", True),  # Unicode Nd
        ("Superscript ²", False),  # a digit, but not Nd
        ("**bold**", False),
        ("<b>tag</b>", False),
        ("line\nbreak", False),
        ("tab\there", False),
        ("see http://x", False),
        ("visit WWW.example", False),
        ("example.com/x and mailto:x", True),  # accepted limit: no `://` and no `www.`
        ("fillerㅤletter", False),  # invisible Hangul filler, although isalpha
        ("ᅟᅠﾠ", False),
        ("`code`", False),
        ("#heading", False),
    ],
)
def test_plain_text_rule(text: str, plain: bool) -> None:
    assert rules.plain_text(text) is plain


ID = "2005.11401"
ALLOWED = {ID}


@pytest.mark.parametrize(
    ("sentence", "status"),
    [
        (f"Dense retrieval works [arXiv:{ID}].", "kept"),
        (f"(Dense retrieval works [arXiv:{ID}]).", "kept"),
        (f"“Dense” retrieval works [arXiv:{ID}].", "kept"),
        (f"Dense retrieval works [arXiv:{ID}] [arXiv:9999.99999].", "stripped_invalid"),
        (f"Mixed [arXiv:9999.99999] **bold** [arXiv:{ID}].", "stripped_invalid"),
        ("No marker at all.", "stripped_uncited"),
        (f"Malformed only [arXiv:{ID}v2].", "stripped_uncited"),
        (f"# Heading [arXiv:{ID}]", "stripped_uncited"),
        # (a) a malformed marker beside a valid one (was stripped_invalid before 2026-11-16)
        (f"Twice [arXiv:{ID}] [arXiv:{ID}v2].", "stripped_unsafe"),
        # (b) a marker that does not stand alone
        (f"Link text [arXiv:{ID}](javascript:x).", "stripped_unsafe"),
        (f"An image ![arXiv:{ID}](//host/p.png).", "stripped_unsafe"),
        (f"A label [arXiv:{ID}]: x.", "stripped_unsafe"),
        (f"Joined [arXiv:{ID}][arXiv:{ID}].", "stripped_unsafe"),
        # (c) the residue
        (f"Reference [1] [arXiv:{ID}].", "stripped_unsafe"),
        (f"Also on arXiv [arXiv:{ID}].", "stripped_unsafe"),
        (f"Also 2101.00001 here [arXiv:{ID}].", "stripped_unsafe"),
        (f"Markup **here** [arXiv:{ID}].", "stripped_unsafe"),
        (f"A link https://x.org [arXiv:{ID}].", "stripped_unsafe"),
        (f"A line\nbreak [arXiv:{ID}].", "stripped_unsafe"),
        # (d) the start
        (f"- Bullet form [arXiv:{ID}].", "stripped_unsafe"),
        (f"1. List item [arXiv:{ID}].", "stripped_unsafe"),
        (f"2) List item [arXiv:{ID}].", "stripped_unsafe"),
        (f"[arXiv:{ID}] starts the sentence.", "stripped_unsafe"),
    ],
)
def test_sentence_status_follows_the_contract_order(sentence: str, status: str) -> None:
    assert rules.sentence_status(sentence, ALLOWED, frozenset()) == status


def test_an_id_shape_needs_no_digit_around_it_and_numbers_must_be_in_the_sheet() -> None:
    # "12345.678901" holds no 4.4-5 run free of neighbouring digits: not id-shaped.
    sentence = f"Scale 12345.678901 [arXiv:{ID}]."
    assert rules.sentence_status(sentence, ALLOWED, frozenset()) == "stripped_unsafe"
    assert rules.unsafe_reasons(sentence, ALLOWED, frozenset()) == [
        "number not in the fact sheet: 12345.678901"
    ]
    assert rules.sentence_status(sentence, ALLOWED, {"12345.678901"}) == "kept"
    assert rules.number_tokens("1,000 and 3.5 and 2024.") == ["1,000", "3.5", "2024"]


SHEET = (
    "<<<BEGIN FACT SHEET>>>\n"
    "Papers selected: 40. Theme 1 (12 papers), years 2023 to 2,025.\n"
    f"[arXiv:{ID}] A title, 2024; [arXiv:2101.00001] Another; [arXiv:{ID}] again;"
    " [arXiv:2101.00002v2] versioned, [arXiv 2101.00003] malformed.\n"
    "<<<END FACT SHEET>>>"
)


def test_the_number_rule_is_reproduced_from_the_sheet() -> None:
    numbers = rules.sheet_numbers(SHEET, 40, {1: 12, 2: 9, 3: 19})
    # The sheet's own tokens (markers and malformed text included) plus the counts.
    assert {"40", "1", "12", "2023", "2,025", "2024", "2101.00001", "2", "9", "3", "19"} <= numbers
    assert "2025" not in numbers  # "2,025" is one token: membership is on the token
    assert rules.sentence_status(f"It spans 2023 to 2024 [arXiv:{ID}].", {ID}, numbers) == "kept"
    assert rules.sentence_status(f"Theme 3 has 19 papers [arXiv:{ID}].", {ID}, numbers) == "kept"
    assert (
        rules.sentence_status(f"It spans 2023 to 2026 [arXiv:{ID}].", {ID}, numbers)
        == "stripped_unsafe"
    )
    assert (
        rules.sentence_status(f"It has 2025 papers [arXiv:{ID}].", {ID}, numbers)
        == "stripped_unsafe"
    )


def test_sheet_ids_are_the_well_formed_markers_in_order_of_first_appearance() -> None:
    assert rules.sheet_ids(SHEET) == [ID, "2101.00001"]
    assert rules.sheet_ids("no markers") == []
    assert rules.sheet_delimited(SHEET) and not rules.sheet_delimited("Papers: 3.")


def test_shown_sentences_keep_every_character_inside_a_sentence() -> None:
    md = f"First one [arXiv:{ID}]. Second\nhalf [arXiv:{ID}].\n\nThird\tpart [arXiv:{ID}]."
    assert rules.shown_sentences(md) == [
        f"First one [arXiv:{ID}].",
        f"Second\nhalf [arXiv:{ID}].",
        f"Third\tpart [arXiv:{ID}].",
    ]
    # The ordinary split joins the lines and loses the break; the shown split keeps it.
    assert rules.split_sentences(md).sentences[1] == f"Second half [arXiv:{ID}]."
    assert rules.shown_sentences("# Heading\nBody [x].") == ["# Heading", "Body [x]."]
    assert rules.plain_faults("Body text.") == []
    assert rules.plain_faults("a\tb http://x") == ["'\\t'", "://"]


def test_fallback_skips_strings_that_are_not_plain_text() -> None:
    concepts = ["dense **retrieval**", "question answering", "rag", "bm25", "colbert", "dpr", "x"]
    got = rules.expected_fallback(2, concepts, ["T"], 3)
    assert got == rules.FallbackLabel(
        "concepts", "question answering & rag", "question answering, rag, bm25, colbert, dpr"
    )
    titles = ["(untitled)", "A <b>bold</b> title", "One two three four five six seven", "Later"]
    got = rules.expected_fallback(2, ["only **markup**"], titles, 4)
    assert got == rules.FallbackLabel(
        "top_paper_title", "One two three four five six", "One two three four five six seven"
    )
    got = rules.expected_fallback(5, [], ["(untitled)", "http://x"], 2)
    assert got == rules.FallbackLabel("theme_number", "Theme 5", "A group of 2 papers.")


def test_sanitise_follows_the_documented_order() -> None:
    assert rules.sanitise('A\t"b"\n[c]\u200b  <<d>>> ', 48) == "A 'b' (c) <d>"
    assert rules.sanitise("x" * 47 + " yz", 48) == "x" * 47  # cut, then stripped again
    assert rules.sanitise("é" * 60, 48) == "é" * 48  # code points, no ellipsis
    assert rules.rendered_concept("\u200b\n ") is None  # empty: dropped, never supplied
    assert rules.rendered_title("\u2060") == "(untitled)"
    assert rules.rendered_title("t" * 200) == "t" * 150
