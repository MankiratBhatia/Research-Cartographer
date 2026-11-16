"""The shared text rules of the landscape modules: plain text and number tokens."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import app.landscape.text as text_module
from app.landscape.text import PLAIN_PUNCTUATION, is_plain_text, number_tokens


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Dense Passage Retrieval",
        "pre-training & fine-tuning (both), 50% + more; yes: 'ok'!?",
        'A "quoted" term',
        "it\u2019s \u201cquoted\u201d \u2013 and \u2014 dashed",
        "Na\u00efve \u03b1-divergence \u4e2d\u6587 \u0939",
        "encoder/decoder 2.5 GPT-4 \u0663",
        "example.com is only text",
    ],
)
def test_plain_text_is_accepted(text: str):
    assert is_plain_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "<b>bold</b>",
        "a < b",
        "a > b",
        "`code`",
        "**bold**",
        "snake_case",
        "# heading",
        "a | b",
        "back\\slash",
        "[link](x)",
        "{braces}",
        "x = y",
        "user@example.com",
        "$x$",
        "x^2",
        "~approx",
        "line\nbreak",
        "tab\there",
        "nbsp\u00a0here",
        "zero\u200bwidth",
        "rtl\u202eoverride",
        "bell\x07",
        "x \u2264 y",
        "emoji \U0001f600",
        "combining e\u0301",
        "hangul\u3164filler",
        "\u115f\u1160\uffa0",
        "http://example.com",
        "see HTTPS://EXAMPLE.COM/x",
        "ftp://host",
        "www.example.com",
        "WWW.Example.com",
    ],
)
def test_text_that_is_not_plain_is_rejected(text: str):
    assert not is_plain_text(text)


def test_the_allowed_punctuation_is_the_documented_list():
    assert PLAIN_PUNCTUATION == ".,;:'\"()-/&%+!?\u2018\u2019\u201c\u201d\u2013\u2014"
    assert all(is_plain_text(char) for char in PLAIN_PUNCTUATION)
    for char in "<>`*_#|\\[]{}=@$^~":
        assert not is_plain_text(char)


def test_number_tokens():
    assert number_tokens("From 2019 to 2025, 7 papers.") == ["2019", "2025", "7"]
    assert number_tokens("A 2.5 ratio, 1,000 items and 45%.") == ["2.5", "1,000", "45"]
    assert number_tokens("GPT-4 and 3D and [arXiv:2401.00001]") == ["4", "3", "2401.00001"]
    assert number_tokens("2019-2024") == ["2019", "2024"]
    assert number_tokens("no digits") == []


def test_the_module_is_pure():
    tree = ast.parse(Path(text_module.__file__).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "re", "unicodedata"}
