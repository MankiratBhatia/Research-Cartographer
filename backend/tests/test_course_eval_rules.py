"""The course evaluator's own rules (protocol section 4; contract_v1 sections 5 and 6), against
hand-worked values. Synthetic strings only; no application code is involved."""

from __future__ import annotations

import math

import pytest
from eval import course_rules as R


def test_whitespace_and_storage_normalisers() -> None:
    assert R.ws("  a\n\tb   c ") == "a b c"
    assert R.ws("Café  x") == "Café x"  # no other change
    assert R.storage_normalise("ﬁne text​ here") == "fine text here"
    stored = "Already normal text."
    assert R.storage_normalise(stored) == stored


def test_number_tokens_percentages_and_years() -> None:
    assert R.number_tokens("1,234.5 and 7 and 3.2.1") == ["1,234.5", "7", "3.2.1"]
    assert R.number_key("1,234") == "1234"
    assert R.percentages("up 9% or 12 percent, not 3 %") == ["9", "12"]
    assert R.years("in 2020, not 1850 or 20201 or 2020.5") == ["2020"]
    assert R.decimals("0.707") == 3 and R.decimals("12") == 0
    assert R.within_half_unit("0.707", 0.70710678)
    assert not R.within_half_unit("0.708", 0.70710678)


def test_quote_match_boundaries_and_display() -> None:
    text = "First sentence here. Second one (with a note). Third."
    start = text.index("Second")
    end = text.index("Third") - 1
    assert R.quote_matches("Second one  (with a\nnote).", text, start, end)
    assert R.boundary_ok(text, start, end)
    assert not R.boundary_ok(text, start + 1, end)  # not a sentence start
    assert not R.quote_matches("Second one.", text, start, end)
    assert not R.quote_matches("x", text, -1, 3)
    assert R.boundary_ok(text, 0, 5) is False
    assert R.boundary_ok("No full stop at the end", 0, 23)  # end of the passage
    assert R.display_quote(" a\n b ") == "a b"
    verdict = R.check_quote("x" * 500, "x" * 500, 0, 500)
    assert "quote_length" in verdict.reasons


def test_plain_text_rules() -> None:
    assert R.sentence_problems("A plain sentence, with commas.") == []
    for bad in (
        "Use **bold**.",
        "A [link].",
        "See https://x.org.",
        "Try WWW.example.",
        "Line\nbreak.",
        "# Heading",
        "- item",
        "12. Numbered",
        "a | b",
    ):
        assert R.sentence_problems(bad), bad
    assert R.inert_text_problems("A quote with $x^2$ and (parentheses).") == []
    assert R.inert_text_problems("Has <b>markup</b>.")
    assert R.inert_text_problems("Line\nbreak")
    assert R.code_line_problems("    hits = search(q)") == []
    assert R.code_line_problems("print(`x`)")
    assert R.code_line_problems("café = 1")


LISTS = R.ResearchLists(
    authors=frozenset({"Ada Lovelace", "Alan Turing"}),
    methods=frozenset({"DenseNet-R", "RAG", "DP"}),
    datasets=frozenset({"OpenQA-Set"}),
    titles=frozenset({"Dense Retrieval for Open Questions", "Two Words"}),
    short_names=frozenset({"DRQ"}),
    exempt=frozenset({"rag", "retrieval augmented generation"}),
)


@pytest.mark.parametrize(
    ("text", "item"),
    [
        ("It is described on arXiv.", 1),
        ("See 2005.11401v2 for it.", 1),
        ("It became popular in 2020.", 2),
        ("Answers improve by 9%.", 3),
        ("It runs in 40 ms per query.", 4),
        ("A 7B model is used.", 4),
        ("It reads the top-20 passages.", 5),
        ("It reaches 0.82 F1 on the task.", 5),
        ("Recall at 10 is used.", 5),
        ("This was shown by Ada Lovelace.", 6),
        ("As Lovelace et al. showed.", 6),
        ("As Lovelace and Turing showed.", 6),
        ("A common design is densenet-r here.", 7),
        ("Tested on OpenQA-Set only.", 8),
        ("The paper Dense Retrieval for Open Questions says so.", 9),
        ("The DRQ approach is popular.", 9),
    ],
)
def test_research_markers_fire(text: str, item: int) -> None:
    assert item in {m.item for m in R.research_markers(text, LISTS)}


@pytest.mark.parametrize(
    "text",
    [
        "There are three problems with this design.",  # CP15: plain counts
        "Two reasons explain the choice.",
        "We judge the retriever by recall at k.",  # metric name without a number
        "RAG combines a retriever and a generator.",  # topic name exempt
        "Retrieval augmented generation reads before it writes.",
        "A DP table is short.",  # names under 3 characters ignored
        "Two Words are fine here.",  # titles under 3 words are not item 9
        "The map shows 3 regions.",  # lower-case map is not the MAP metric
    ],
)
def test_research_markers_do_not_fire(text: str) -> None:
    assert R.research_markers(text, LISTS) == []


def test_code_lines_use_rules_1_2_and_6_to_8_only() -> None:
    assert R.research_markers("top_k = 20  # 9% faster", LISTS, code_line=True) == []
    assert {m.item for m in R.research_markers("year = 2020", LISTS, code_line=True)} == {2}


def test_adds_nothing() -> None:
    quote = "The DenseNet-R retriever reached 41.5 exact match, higher than BM25."
    assert R.adds_nothing("The retriever reached 41.5 exact match.", quote, LISTS).ok
    fails = R.adds_nothing("The retriever reached 42 exact match.", quote, LISTS).failures
    assert ("number", "42") in fails
    fails = R.adds_nothing("It beats ColBERT here.", quote, LISTS).failures
    assert ("name", "ColBERT") in fails
    assert R.adds_nothing("It scores 1,000 points.", "It scores 1000 points.", LISTS).ok
    fails = R.adds_nothing("It outperforms the baseline.", "It matches the baseline.", LISTS)
    assert ("comparative", "outperforms") in fails.failures
    reversal = R.adds_nothing(
        "It did not outperform the baseline.", "It outperformed the baseline.", LISTS
    )
    assert reversal.ok  # CP27: both carry a comparative; not caught by code


def test_short_names_c6() -> None:
    quote = "Our ranker reaches 41.5."
    claim = "The Passage Ranker reaches 41.5."
    assert not R.adds_nothing(claim, quote, LISTS).ok
    assert R.adds_nothing(claim, quote, LISTS, short_name="Passage Ranker").ok
    assert R.short_name_allowed("Passage Ranker", "Passage Ranker for QA", "")
    assert not R.short_name_allowed("Passage Ranker", "passage ranker for qa", "")


def test_copied_wording() -> None:
    passage = "the quick brown fox jumps over the lazy dog every single day"
    assert R.shared_run("Yes, the quick brown fox jumps over the lazy dog!", passage)
    assert R.shared_run("the quick brown fox jumps over the cat", passage) is None


def test_metadata_templates_and_licences() -> None:
    assert R.licence_name("https://creativecommons.org/licenses/by/4.0/") == "CC BY 4.0"
    assert R.licence_name("http://creativecommons.org/licenses/by-sa/4.0/") == "CC BY-SA 4.0"
    assert R.licence_name(R.ARXIV_LICENCE_URL) == "arXiv non-exclusive licence"
    assert R.licence_name("https://example.org/other") == "unknown"
    assert R.licence_name(None) == "unknown"
    assert R.published_sentence(2020) == "Published in 2020 (arXiv)."
    assert R.cited_sentence(12, "2026-11-20") == "Cited by 12 works (OpenAlex, 2026-11-20)."


def test_compute_catalogue_hand_values() -> None:
    assert R.compute("dot", {"a": [1, 2, 3], "b": [4, 5, 6]}) == 32
    assert R.compute("norm", {"a": [3, 4]}) == 5
    assert R.compute("cosine", {"a": [1, 0], "b": [1, 1]}) == pytest.approx(1 / math.sqrt(2))
    scores = R.compute("bm25", {"query": ["c", "c"], "documents": [["a", "b"], ["b", "c", "c"]]})
    assert scores[0] == 0
    assert scores[1] == pytest.approx(math.log(2) * 2 * 2.5 / 3.725)
    fused = R.compute("rrf", {"lists": [["b", "a"], ["a", "b"]]})
    assert [i for i, _ in fused] == ["a", "b"]  # equal scores: ids ascending
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62)
    rank = {"ranking": ["x", "a", "y"], "relevant": ["a", "b"], "k": 3}
    assert R.compute("recall_at_k", rank) == 0.5
    assert R.compute("precision_at_k", rank) == pytest.approx(1 / 3)
    assert R.compute("reciprocal_rank", rank) == 0.5
    assert R.compute("ndcg_at_k", rank) == pytest.approx(
        (1 / math.log2(3)) / (1 + 1 / math.log2(3))
    )
    assert R.compute("ndcg_at_k", {**rank, "relevant": []}) == 0
    assert R.compute("chunk_spans", {"n": 100, "size": 30, "overlap": 10}) == {
        "spans": [[0, 30], [20, 50], [40, 70], [60, 90], [80, 100]],
        "count": 5,
    }
    assert sum(R.compute("softmax", {"x": [1, 2, 3]})) == pytest.approx(1)
    weights = R.compute("attention_weights", {"q": [1, 0], "K": [[1, 0], [0, 1]]})
    expected = math.exp(1 / math.sqrt(2)) / (math.exp(1 / math.sqrt(2)) + 1)
    assert weights[0] == pytest.approx(expected)


@pytest.mark.parametrize(
    ("function", "inputs"),
    [
        ("cosine", {"a": [0, 0], "b": [1, 1]}),
        ("cosine", {"a": [1], "b": [1, 2]}),
        ("recall_at_k", {"ranking": ["a"], "relevant": [], "k": 1}),
        ("precision_at_k", {"ranking": ["a"], "relevant": ["a"], "k": 0}),
        ("dot", {"a": [1]}),
        ("chunk_spans", {"n": 10, "size": 5, "overlap": 5}),
        ("median", {"x": [1]}),
    ],
)
def test_compute_refusals(function: str, inputs: dict[str, object]) -> None:
    with pytest.raises(R.Refused):
        R.compute(function, inputs)


def test_inputs_as_numbers_c7() -> None:
    inputs = {"label": "d7 sample", "a": [0.5, 2]}
    assert R.number_is_input("7", inputs)
    assert R.number_is_input("0.5", inputs)
    assert R.number_is_input("2", inputs)
    assert not R.number_is_input("3", inputs)


def test_cycles_and_topological_order() -> None:
    assert R.find_cycle({"a": ["a"]}) == ["a", "a"]
    assert R.find_cycle({"a": ["b"], "b": ["a"]}) is not None
    assert R.find_cycle({"a": ["b"], "b": ["c"], "c": ["a"]}) is not None
    assert R.find_cycle({"a": ["b"], "b": ["c"], "c": []}) is None
    assert R.topological_order({"b": ["a"], "c": ["a"], "a": []}) == ["a", "b", "c"]
    with pytest.raises(ValueError):
        R.topological_order({"a": ["a"]})


def test_canonical_form_strips_volatile_fields() -> None:
    course = {"topic": "t", "version_hash": "x", "built_at": "now", "lessons": {}}
    lessons = {
        "t/a": {"key": "t/a", "review": 7, "footer": {"review_state": "reviewed", "quotes": 1}}
    }
    same = {
        "t/a": {
            "key": "t/a",
            "review": None,
            "footer": {"review_state": "not_reviewed", "quotes": 1},
        }
    }
    assert R.version_hash(course, lessons) == R.version_hash({**course, "version_hash": "y"}, same)
    assert R.version_hash(course, lessons) != R.version_hash(course, {"t/a": {"key": "t/b"}})
    text = R.canonical_bytes({"b": 1, "a": "é"}, {}).decode()
    assert text == '{"course":{"a":"é","b":1},"lessons":{}}'


def test_arxiv_id_pattern_is_contract_5_4_as_written() -> None:
    """No lookarounds are added: the pattern also matches inside a longer digit run (CD10)."""
    assert R.ARXIV_ID.pattern == r"\d{4}\.\d{4,5}(v\d+)?"
    assert R.ARXIV_ID.search("see 2301.12345v2 here")
    assert R.ARXIV_ID.search("id 12301.123456")
    assert not R.ARXIV_ID.search("2301.123")


def test_find_quote_takes_the_shortest_span_per_start() -> None:
    text = "Dense retrievers map questions to vectors. The model reached 41.5 on the set."
    assert R.find_quote("Dense retrievers map questions to vectors.", text, LISTS) == (0, 42)
    # The shortest end from the second start is "The model reached 41." (5.2's end rule), which
    # fails 5.3 for 41.5, so no quote exists from that start (finding, contract as written).
    assert R.find_quote("The model reached 41.5 on the set.", text, LISTS) is None
