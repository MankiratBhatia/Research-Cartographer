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
    # C17 (h): "41." is followed by "5", not whitespace, so it is no longer an end; the
    # sentence holding the decimal is its own quote (formerly a finding: D-10 resolves it).
    start = text.index("The model")
    assert R.find_quote("The model reached 41.5 on the set.", text, LISTS) == (start, len(text))


def test_decimal_end_rule() -> None:
    """C17 (h): a quote ending in `.?!` (optionally one closing character) also needs
    `char_end` to be the end of the text or the next character to be whitespace."""
    text = "The retriever reached 41.5 exact match. It was fast."
    decimal_end = text.index("41.") + 3
    assert not R.boundary_ok(text, 0, decimal_end)  # "reached 41." inside "41.5"
    sentence_end = text.index("match.") + len("match.")
    assert R.boundary_ok(text, 0, sentence_end)  # followed by a space
    assert R.boundary_ok(text, sentence_end + 1, len(text))  # end of the text
    assert R.check_quote(text[:decimal_end], text, 0, decimal_end).reasons == ("quote_boundary",)
    assert R.find_quote("The retriever reached 41.5 exact match.", text, LISTS) == (
        0,
        sentence_end,
    )
    # The one-closing-character case: `."` then whitespace is an end; `."` then a letter, or
    # `.` with the closing character left outside the quote, is not.
    quoted = 'He said "it reached 41.5." Then he left.'
    close = quoted.index('."') + 2
    assert R.boundary_ok(quoted, 0, close)
    assert not R.boundary_ok(quoted, 0, close - 1)  # next character is the closing quote
    glued = 'He said "done."Then he left.'
    assert not R.boundary_ok(glued, 0, glued.index('."') + 2)
    assert R.boundary_ok('He said "done."', 0, len('He said "done."'))  # end of the text
    # A slice ending in whitespace is judged by the character at char_end (the reading).
    assert not R.boundary_ok("Value 41. 5 more.", 0, len("Value 41. "))
    assert R.boundary_ok("Value 41.  Next.", 0, len("Value 41. "))


def test_split_v1() -> None:
    text = (
        "We study ranking (e.g. BM25 and SPLADE). Results by Smith et al. are good! "
        '"Quoted" works. A. Turing wrote Fig. 3 of it.  It scored 41.5 points? (Yes) it did. '
        "Then 2 more."
    )
    sentences = [text[s:e] for s, e in R.split_v1(text)]
    assert sentences == [
        "We study ranking (e.g. BM25 and SPLADE).",
        "Results by Smith et al. are good!",
        '"Quoted" works.',
        "A. Turing wrote Fig. 3 of it.",
        "It scored 41.5 points?",
        "(Yes) it did.",
        "Then 2 more.",
    ]
    assert R.split_v1("") == [] and R.split_v1("   ") == []
    assert R.split_v1("  Leading space. trailing lower. ") == [(2, 32)]
    assert R.split_v1("Done.) Next one.") == [(0, 6), (7, 16)]  # closing marks end it
    assert R.split_v1("See ref. 4 here and no. 5 there.") == [(0, 32)]


def test_locate_quote_prefers_a_whole_sentence_match() -> None:
    text = "Rank 41.5 then.  It reached 41.5 then.\nRank 41.5 then. Last."
    found = R.locate_quote("Rank  41.5\tthen.", text)
    assert found is not None and text[found[0] : found[1]] == "Rank 41.5 then."
    assert found[0] == 0
    inner = "reached 41.5 then."
    assert R.locate_quote(inner, text) == (text.index(inner), text.index(inner) + len(inner))
    assert R.locate_quote("Rank 41.5 then. It", text) == (0, 18 + 1)
    assert R.locate_quote("absent words", text) is None
    assert R.locate_quote("  ", text) is None
    # A non-whole-sentence first match is passed over for a later whole-sentence one.
    body = "x Alpha beta. Alpha beta. y"
    assert R.locate_quote("Alpha beta.", body) == (14, 25)


def test_ranking_document_tokeniser_and_bm25() -> None:
    from app.ml import bm25 as app_bm25

    assert R.BM25_STOPWORDS == app_bm25._STOPWORDS  # the declared list, copied (C17 (g))
    for text in ("Retrieval-Augmented Generation for the WIN", "ﬁne-tuned GPT-4 models", ""):
        assert R.bm25_tokens(text) == app_bm25.tokenize(text)
    assert R.ranking_document("  Dense Retrieval ", " We map. ") == "Dense Retrieval. We map."
    assert R.ranking_document("Dense Retrieval", "") == "Dense Retrieval. "
    papers = {
        "2002.00002": ("Hybrid ranking", "Keyword search counts words."),
        "2001.00001": ("Dense retrieval", "Dense vectors for retrieval."),
        "2003.00003": ("Unrelated", ""),
        "2000.00009": ("Unrelated too", ""),
    }
    ranking = R.computed_ranking("bm25", "dense retrieval", papers)
    assert ranking is not None and ranking[0] == "2001.00001"
    assert ranking[1:] == ["2000.00009", "2002.00002", "2003.00003"]  # zero scores: id order
    documents = [R.ranking_document(*papers[p]) for p in sorted(papers)]
    mine = R.bm25_ranking_scores("dense dense retrieval", documents)
    reference = app_bm25.BM25(documents).scores(["dense retrieval"])
    assert all(abs(a - b) < 1e-12 for a, b in zip(mine, reference, strict=True))
    assert R.computed_ranking("cosine", "dense", papers) is None  # needs an embedder


class _AxisEmbedder:
    """Query 'q' points along x; documents by their first letter."""

    def encode(self, texts: list[str], is_query: bool = False) -> list[list[float]]:
        if is_query:
            return [[1.0, 0.0]]
        return [[0.6, 0.8] if t.startswith("A") else [0.8, 0.6] for t in texts]


def test_cosine_and_rrf_rankings() -> None:
    papers = {
        "2001.00001": ("Apple dense", ""),
        "2002.00002": ("Banana dense", ""),
        "2003.00003": ("Cherry", ""),
    }
    cosine = R.computed_ranking("cosine", "dense", papers, _AxisEmbedder())
    assert cosine == ["2002.00002", "2003.00003", "2001.00001"]  # tie 0.8: smaller id first
    bm25 = R.computed_ranking("bm25", "dense", papers)
    assert bm25 == ["2001.00001", "2002.00002", "2003.00003"]
    rrf = R.computed_ranking("rrf", "dense", papers, _AxisEmbedder())
    # 2002: 1/62 + 1/61; 2001: 1/61 + 1/63; 2003: 1/63 + 1/62.
    assert rrf == ["2002.00002", "2001.00001", "2003.00003"]
