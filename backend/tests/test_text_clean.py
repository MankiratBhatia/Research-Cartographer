from __future__ import annotations

import pytest

from app.ingestion.text_clean import normalise_abstract, title_key

SAMPLES = [
    "Plain abstract.",
    "  Line one\nline two\n\n   spaced   out  ",
    "We show $O(n^2)$ vs $\\mathcal{O}(n \\log n)$ and \\textbf{bold} stay intact.",
    "Unicode: naïve Bayes, 日本語, ﬁne-tuning with ligature, “smart quotes”.",
    '"A quoted abstract."',
    '""double wrapped""',
    "“Curly wrapped”",
    "",
]


def test_whitespace_collapsed():
    assert normalise_abstract("a\n b\t\tc  \r\n d ") == "a b c d"


def test_latex_preserved():
    text = "Bound of $O(n^2)$ and $\\alpha$-divergence."
    assert normalise_abstract(text) == text


def test_unicode_nfkc_applied_content_survives():
    out = normalise_abstract("ﬁne-tuning of naïve 日本語 models")
    assert out == "fine-tuning of naïve 日本語 models"


def test_surrounding_quotes_stripped_but_inner_kept():
    assert normalise_abstract('"He said "hi" to me"') == 'He said "hi" to me'
    assert normalise_abstract("It's fine") == "It's fine"


@pytest.mark.parametrize("sample", SAMPLES)
def test_idempotent(sample: str):
    once = normalise_abstract(sample)
    assert normalise_abstract(once) == once


def test_title_key():
    assert title_key("Retrieval-Augmented  Generation: A Survey!") == (
        "retrieval augmented generation a survey"
    )
