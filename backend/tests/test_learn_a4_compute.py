"""The compute catalogue `compute_v1` (contract section 6) and the span rules (5.1, 5.2),
against hand-computed values, including A1's worked tables
(`docs/PHASE_8_LEARNING_COURSE_ARCHITECTURE.md` sections 7.4, 7.5 and 7.9)."""

from __future__ import annotations

import math

import pytest

from app.learn import compute, spans
from app.learn.compute import ComputeError, evaluate, round_outputs
from app.ml.bm25 import BM25

QUESTION = [0.9, 0.1, 0.3]
PAGE_A = [0.8, 0.2, 0.4]
PAGE_B = [0.1, 0.9, 0.2]
PAGE_C = [0.6, 0.1, 0.7]


def test_a1_cosine_table() -> None:
    """A1 section 7.4: dot products 0.86, 0.76, 0.24; lengths 0.954, 0.917, 0.927; cosine
    similarities 0.984, 0.859, 0.271."""
    assert round(compute.dot(QUESTION, PAGE_A), 2) == 0.86
    assert round(compute.dot(QUESTION, PAGE_C), 2) == 0.76
    assert round(compute.dot(QUESTION, PAGE_B), 2) == 0.24
    assert round(compute.norm(QUESTION), 3) == 0.954
    assert round(compute.norm(PAGE_A), 3) == 0.917
    assert round(compute.norm(PAGE_C), 3) == 0.927
    assert round(compute.norm(PAGE_B), 3) == 0.927
    assert round(compute.cosine(QUESTION, PAGE_A), 3) == 0.984
    assert round(compute.cosine(QUESTION, PAGE_C), 3) == 0.859
    assert round(compute.cosine(QUESTION, PAGE_B), 3) == 0.271
    # by hand: 0.86 / (sqrt(0.91) * sqrt(0.84))
    assert compute.cosine(QUESTION, PAGE_A) == pytest.approx(0.86 / math.sqrt(0.91 * 0.84))


def test_dot_norm_and_cosine_by_hand() -> None:
    assert compute.dot([1, 2, 3], [4, 5, 6]) == 32
    assert compute.norm([3, 4]) == 5
    assert compute.cosine([1, 0], [0, 1]) == 0
    assert compute.cosine([2, 0], [5, 0]) == 1  # length is ignored
    with pytest.raises(ComputeError):
        compute.cosine([0, 0], [1, 0])
    with pytest.raises(ComputeError):
        compute.dot([1, 2], [1])


def test_a1_seven_chunks() -> None:
    """A1 section 7.5: 1,000 words, size 200, overlap 50 -> 7 chunks."""
    out = compute.chunk_spans(1000, 200, 50)
    assert out == {
        "spans": [
            [0, 200],
            [150, 350],
            [300, 500],
            [450, 650],
            [600, 800],
            [750, 950],
            [900, 1000],
        ],
        "count": 7,
    }
    assert compute.chunk_spans(200, 200, 0) == {"spans": [[0, 200]], "count": 1}
    assert compute.chunk_spans(250, 100, 0)["spans"] == [[0, 100], [100, 200], [200, 250]]
    with pytest.raises(ComputeError):
        compute.chunk_spans(100, 50, 50)


def test_a1_lesson_5_1_metrics() -> None:
    """A1 section 7.9: ranks d7, d2, d9, d4, d1; relevant {d2, d4, d8}."""
    ranking = ["d7", "d2", "d9", "d4", "d1"]
    relevant = ["d2", "d4", "d8"]
    assert compute.recall_at_k(ranking, relevant, 1) == 0.0
    assert round(compute.recall_at_k(ranking, relevant, 3), 2) == 0.33
    assert round(compute.recall_at_k(ranking, relevant, 5), 2) == 0.67
    assert compute.reciprocal_rank(ranking, relevant) == 0.5
    assert compute.precision_at_k(ranking, relevant, 5) == pytest.approx(2 / 5)
    # nDCG@5 by hand: relevant at ranks 2 and 4; ideal has 3 relevant in the first 3 places.
    dcg = 1 / math.log2(3) + 1 / math.log2(5)
    idcg = 1 / math.log2(2) + 1 / math.log2(3) + 1 / math.log2(4)
    assert compute.ndcg_at_k(ranking, relevant, 5) == pytest.approx(dcg / idcg)
    assert compute.reciprocal_rank(ranking, ["x"]) == 0.0
    assert compute.ndcg_at_k(ranking, [], 5) == 0.0
    with pytest.raises(ComputeError):
        compute.recall_at_k(ranking, [], 3)
    with pytest.raises(ComputeError):
        compute.precision_at_k(ranking, relevant, 0)


def test_bm25_by_hand_and_against_the_app_implementation() -> None:
    assert compute.bm25(["rare"], [["rare", "word"], ["common", "word"]]) == pytest.approx(
        [math.log(2), 0.0]
    )
    # Hand computation: N = 2, avgdl = 2, idf = ln 2 for both terms.
    # doc0 ("a" twice, length 3): ln2 * 2 * 2.5 / (2 + 1.5 * (0.25 + 0.75 * 1.5))
    # doc1 ("b" once, length 1): ln2 * 1 * 2.5 / (1 + 1.5 * (0.25 + 0.75 * 0.5))
    scores = compute.bm25(["a", "b", "a"], [["a", "a", "c"], ["b"]])
    assert scores[0] == pytest.approx(math.log(2) * 5 / 4.0625)
    assert scores[1] == pytest.approx(math.log(2) * 2.5 / 1.9375)
    # The same formula as app.ml.bm25 on texts whose tokens are the words themselves.
    docs = [["dense", "passage", "retrieval"], ["sparse", "retrieval", "retrieval", "index"]]
    app = BM25([" ".join(d) for d in docs]).scores(["retrieval index"])
    assert compute.bm25(["retrieval", "index"], docs) == pytest.approx(list(app))
    assert compute.bm25(["x"], []) == []


def test_rrf_scores_and_ties() -> None:
    out = compute.rrf([["a", "b"], ["b", "c"]])
    assert [r["id"] for r in out] == ["b", "a", "c"]
    assert out[0]["score"] == pytest.approx(1 / 62 + 1 / 61)
    # equal scores: id ascending, whatever the list order
    assert [r["id"] for r in compute.rrf([["y"], ["x"]])] == ["x", "y"]
    assert [r["id"] for r in compute.rrf([["x"], ["y"]], k=1)] == ["x", "y"]


def test_softmax_and_attention() -> None:
    assert compute.softmax([0.0, math.log(3)]) == pytest.approx([0.25, 0.75])
    weights = compute.attention_weights([1.0, 0.0], [[1.0, 0.0], [0.0, 1.0]])
    e = math.exp(1 / math.sqrt(2))
    assert weights == pytest.approx([e / (e + 1), 1 / (e + 1)])
    with pytest.raises(ComputeError):
        compute.attention_weights([1.0, 0.0], [[1.0]])


def test_evaluate_dispatches_and_refuses_bad_records() -> None:
    assert evaluate("cosine", {"a": QUESTION, "b": PAGE_A}) == compute.cosine(QUESTION, PAGE_A)
    assert evaluate("chunk_spans", {"n": 1000, "size": 200, "overlap": 50})["count"] == 7
    assert evaluate("rrf", {"lists": [["a"], ["a", "b"]], "k": 60})[0]["id"] == "a"
    assert evaluate("bm25", {"query": ["a"], "documents": [["a"]], "k1": 1.2, "b": 0.5}) == [
        pytest.approx(math.log(1 + 0.5 / 1.5) * 2.2 / 2.2)
    ]
    for bad in (
        ("cosine", {"a": QUESTION}),
        ("cosine", {"a": QUESTION, "b": PAGE_A, "c": [1]}),
        ("norm", {"a": [True]}),
        ("recall_at_k", {"ranking": ["a"], "relevant": ["a"], "k": -1}),
        ("chunk_spans", {"n": 10, "size": 0, "overlap": 0}),
        ("median", {"x": [1]}),
    ):
        with pytest.raises(ComputeError):
            evaluate(*bad)


def test_round_outputs_rounds_floats_only() -> None:
    out = round_outputs({"spans": [[0, 200]], "count": 7, "score": 0.98374}, 3)
    assert out == {"spans": [[0, 200]], "count": 7, "score": 0.984}
    assert round_outputs([{"id": "a", "score": 0.016393}], 4) == [{"id": "a", "score": 0.0164}]


# ------------------------------------------------------------------------------ spans
def test_whitespace_normalisation_and_words() -> None:
    assert spans.normalise_ws("  a\n\tb   c ") == "a b c"
    assert spans.words("GPT-4 uses ﬁne tuning, it's") == [
        "gpt",
        "4",
        "uses",
        "fine",
        "tuning",
        "it",
        "s",
    ]


def test_number_tokens() -> None:
    assert spans.number_tokens("1,000 words, 2.5 and GPT-4 in 2020.") == [
        "1,000",
        "2.5",
        "4",
        "2020",
    ]
    assert spans.number_key("58,880") == "58880"


def test_quote_match_length_and_boundaries() -> None:
    text = "First sentence here. Second one (with a note). Third: done!"
    start = text.index("Second")
    end = text.index("Third") - 1
    assert spans.quote_matches("Second one  (with a\nnote).", text, start, end)
    assert not spans.quote_matches("Second one (with a note)", text, start, end)
    assert not spans.quote_matches("x", text, 10, 5)
    assert spans.is_whole_sentences(text, start, end)
    assert spans.is_whole_sentences(text, 0, text.index(".") + 1)
    assert not spans.is_whole_sentences(text, start + 1, end)  # starts mid-word
    assert not spans.is_whole_sentences(text, start, end - 1)  # ends before the full stop
    third = text.index("done")
    assert spans.is_whole_sentences(text, third, len(text))  # after ':' and to the end
    assert spans.quote_length_ok("a" * 450)
    assert not spans.quote_length_ok("a" * 451)
    closing = 'He said "Stop." Then left.'
    assert spans.starts_sentence(closing, closing.index("Then"))


def test_candidate_spans_follow_the_declared_order() -> None:
    text = "One two. Three four? Five"
    assert list(spans.candidate_spans(text)) == [(0, 8), (9, 20), (21, 25)]
    # a window limits the starts and the end
    assert list(spans.candidate_spans(text, 9, 20)) == [(9, 20)]


def test_decimal_end_rule() -> None:
    """Contract 16, C17 (h): a quote's end must be followed by whitespace or end the text, so
    the `.` inside a decimal is no end and the 5.4 search passes over it."""
    text = "It reached 41.5 exact match. Then it stopped."
    first = text.index("exact match.") + len("exact match.")
    assert not spans.ends_sentence(text, 0, text.index("41.") + 3)
    assert not spans.is_whole_sentences(text, 0, text.index("41.") + 3)
    assert spans.is_whole_sentences(text, 0, first)
    assert list(spans.candidate_spans(text)) == [(0, first), (first + 1, len(text))]
    # a closing character after the stop: the span takes it when the stop alone is no end
    closed = "Scores rose (to 3.2.) Then fell."
    end = closed.index(")") + 1
    assert not spans.ends_sentence(closed, 0, end - 1)
    assert spans.ends_sentence(closed, 0, end)
    assert next(iter(spans.candidate_spans(closed))) == (0, end)
    # the end of the text needs no whitespace after it
    assert spans.ends_sentence("Version 2.0", 0, len("Version 2.0"))
    # a window: the rule reads the whole text, so a sentence cut at "41." is no end there
    assert list(spans.candidate_spans(text, 0, text.index("41.") + 3)) == []
    assert spans.SPAN_RULES_VERSION == "spans_v2"


def test_locate_quote_prefers_a_whole_sentence_match_past_a_decimal() -> None:
    """Contract 16, C17 (e), (h): the first occurrence that meets the whole-sentence rule wins."""
    text = "Scores: 41.5 here. Then 41. Done."
    first = text.index("41.")
    second = text.index("41.", first + 1)
    assert spans.locate_quote("41.", text) == (first, first + 3)
    assert spans.locate_quote("41.", text, whole_sentences=True) is None  # "Then 41." starts mid
    assert spans.locate_quote("Then 41.", text, whole_sentences=True) == (second - 5, second + 3)
    end = 'He said "done."'
    assert spans.ends_sentence(end, 0, len(end))  # a closing character at the end of the text


def test_verifier_version_names_the_c17_rules() -> None:
    from app.learn.verify import VERIFY_VERSION

    assert VERIFY_VERSION == "verify_v3"
