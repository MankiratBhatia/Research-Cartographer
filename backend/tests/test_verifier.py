from __future__ import annotations

import pytest

from app.extraction.verifier import (
    MAX_QUOTE_WORDS,
    MIN_QUOTE_WORDS,
    find_phrase,
    locate_quote,
    normalise,
)

TITLE = "SparseRAG: Retrieval-Augmented Generation with Sparse Passage Indexes"
ABSTRACT = (
    "We propose a retrieval augmented generator that improves open domain QA by 4 points "
    "on Natural Questions. It indexes passages with learned sparse vectors."
)


def locate(quote: str, title: str = TITLE, abstract: str = ABSTRACT):
    return locate_quote(quote, title=title, abstract=abstract)


# ------------------------------------------------------------------- normalise
def test_normalise_folds_case_punctuation_and_whitespace():
    assert normalise("  Hello,\n  World -- (again)!  ").text == "hello world again"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("state–of–the–art", "state of the art"),  # en dashes
        ("state-of-the-art", "state of the art"),
        ("ﬁne-tuning", "fine tuning"),  # fi ligature
        ("ＧＰＴ　model", "gpt model"),  # full-width letters and space
        ("re­trieval", "retrieval"),  # soft hyphen is invisible, not a break
        ("zero​shot", "zeroshot"),  # zero-width space likewise
        ("été", "été"),  # decomposed accents compose
        ("Straße", "strasse"),  # casefolding lengthens the text
    ],
)
def test_normalise_handles_tricky_unicode(raw: str, expected: str):
    assert normalise(raw).text == expected


def test_every_normalised_character_maps_back_to_its_raw_characters():
    raw = "Die Straße — ﬁne été!"
    norm = normalise(raw)
    assert len(norm.starts) == len(norm.ends) == len(norm.text)
    for i, char in enumerate(norm.text):
        if char != " ":
            assert char in normalise(raw[norm.starts[i] : norm.ends[i]]).text
    assert norm.starts == tuple(sorted(norm.starts))


def test_normalise_is_idempotent():
    once = normalise("Straße — ﬁne-tuning, été").text
    assert normalise(once).text == once


def test_find_phrase_respects_word_boundaries():
    text = normalise("the attention of the model").text
    assert find_phrase("attention of the", text) == 4
    assert find_phrase("tion of the", text) == -1
    assert find_phrase("", text) == -1


# ---------------------------------------------------------------- exact matches
def test_exact_quote_maps_to_raw_offsets():
    quote = "a retrieval augmented generator that improves open domain QA"
    match = locate(quote)
    assert match is not None and match.source == "abstract" and match.score == 1.0
    assert ABSTRACT[match.char_start : match.char_end] == match.text == quote


def test_case_whitespace_and_punctuation_differences_still_match_exactly():
    match = locate("A  Retrieval-Augmented generator, that improves open-domain qa")
    assert match is not None and match.score == 1.0
    # The stored quote is what the paper says, not the model's spelling of it.
    assert match.text == "a retrieval augmented generator that improves open domain QA"


def test_unicode_variants_map_back_to_the_raw_text():
    abstract = "Die Straße — a ﬁne-tuned model for été travel planning."
    match = locate("strasse - a fine-tuned model for été", abstract=abstract)
    assert match is not None and match.score == 1.0
    assert match.text == "Straße — a ﬁne-tuned model for été"
    assert abstract[match.char_start : match.char_end] == match.text


def test_title_quote_is_found_in_the_title_and_the_abstract_wins_a_tie():
    match = locate("retrieval augmented generation with sparse passage indexes")
    assert match is not None and match.source == "title"
    assert TITLE[match.char_start : match.char_end] == match.text

    both = "the sparse passage index we use here"
    match = locate(both, title=both, abstract=f"In short, {both}.")
    assert match is not None and match.source == "abstract"


def test_a_quote_straddling_title_and_abstract_is_rejected():
    assert locate("passage indexes we propose a retrieval augmented generator") is None


def test_a_quote_starting_mid_word_is_not_an_exact_match():
    abstract = "the attention of the model is what we study in this work"
    match = locate("tion of the model is what we study", abstract=abstract)
    assert match is None or match.text.startswith("attention")  # never half a word


@pytest.mark.parametrize(
    ("words", "accepted"),
    [
        (MIN_QUOTE_WORDS - 1, False),
        (MIN_QUOTE_WORDS, True),
        (MAX_QUOTE_WORDS, True),
        (MAX_QUOTE_WORDS + 1, False),
    ],
)
def test_quotes_must_be_five_to_twenty_five_words(words: int, accepted: bool):
    abstract = " ".join(f"word{i}" for i in range(40))
    quote = " ".join(f"word{i}" for i in range(words))
    assert (locate(quote, abstract=abstract) is not None) is accepted


# ---------------------------------------------------------------- fuzzy matches
def test_a_small_copying_slip_is_accepted_with_a_lower_score():
    match = locate("a retrieval augmentd generator that improves open domain QA")
    assert match is not None and 0.9 <= match.score < 1.0
    assert match.text == "a retrieval augmented generator that improves open domain QA"


def test_a_line_break_hyphenation_split_is_accepted():
    abstract = "we propose a re- trieval augmented generator for open domain QA"
    match = locate("a retrieval augmented generator for open domain QA", abstract=abstract)
    assert (
        match is not None and match.text == "a re- trieval augmented generator for open domain QA"
    )


@pytest.mark.parametrize(
    "quote",
    [
        # These score 91.4 and 98.6: the plain ratio would accept a changed meaning.
        "retrieval augmented generator that degrades open domain QA",
        "improves open domain QA by 9 points",
        "improves open domain QA by 40 points",
        "improves closed domain QA by 4 points",
    ],
)
def test_a_changed_word_or_number_is_rejected(quote: str):
    assert locate(quote) is None


def test_a_paraphrase_is_rejected():
    assert locate("our new generator boosts question answering accuracy considerably") is None


def test_a_quote_not_in_the_paper_is_rejected():
    assert locate("we train a convolutional network on imagenet images") is None
