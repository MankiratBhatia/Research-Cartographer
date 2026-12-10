"""Structural checks CS1 to CS11 and CS18 on the evaluator's synthetic course: every check
passes on the good course, and each planted breach fails the check that owns it."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from typing import Any

import pytest
from eval import course_checks as C
from eval import course_rules as R
from eval.course_checks import CourseBundle

from tests.course_eval_world import PAPER_A, PAPER_B, PAPER_REF, REF_PASSAGE, SLUG, good_world

INTRO = f"{SLUG}/intro"


def _block(bundle: CourseBundle, key: str, block_id: str) -> dict[str, Any]:
    return next(b for b in bundle.lessons[key]["blocks"] if b["id"] == block_id)


def test_every_check_passes_on_the_good_course() -> None:
    bundle, _ = good_world()
    results = C.run_document_checks(bundle)
    failed = {r.id: r.failures for r in results if r.verdict == "fail"}
    assert failed == {}
    cs = {f"CS{i}" for i in (*range(1, 12), 18)}
    rc = {f"RC{i}" for i in range(1, 6)}
    assert {r.id for r in results} == cs | rc
    assert {r.id for r in results if r.verdict == "pass"} == cs | rc - {"RC4"}
    assert {r.id for r in results if r.verdict == "not measured"} == {"RC4"}  # C17 (f)
    cs1 = next(r for r in results if r.id == "CS1")
    assert len(cs1.counts["gap_only_parts"]) == 11


def _fails(check: Callable[[CourseBundle], C.CheckResult], bundle: CourseBundle) -> list[str]:
    result = check(bundle)
    assert not result.passed, f"{result.id} should fail"
    return result.failures


def test_cs1_missing_part_and_wrong_gap() -> None:
    bundle, _ = good_world()
    bundle.course["outline"][11]["gap"] = None  # CP21 shape: no lesson, no Gap
    assert any("p12" in f for f in _fails(C.cs1_spine, bundle))
    bundle, _ = good_world()
    bundle.course["outline"].pop()
    _fails(C.cs1_spine, bundle)


def test_cs2_later_and_dangling_prerequisites() -> None:
    bundle, _ = good_world()
    bundle.course["lessons"][INTRO]["prerequisites"] = [f"{SLUG}/later"]
    assert any("not earlier" in f for f in _fails(C.cs2_order, bundle))
    bundle, _ = good_world()
    bundle.course["lessons"][INTRO]["prerequisites"] = ["no-such-concept"]
    assert any("dangles" in f for f in _fails(C.cs2_order, bundle))
    bundle, _ = good_world()
    bundle.course["lessons"][INTRO]["prerequisites"] = ["ranking"]  # library, file exists
    bundle.library_files.add("ranking")
    assert C.cs2_order(bundle).passed


def test_cs3_cycles() -> None:
    bundle, facts = good_world()
    facts.library_requires["retrieval"].add("ranking")
    assert any("library" in f for f in _fails(C.cs3_acyclic, bundle))
    bundle, _ = good_world()
    bundle.course["lessons"]["library/retrieval"]["prerequisites"] = ["library/retrieval"]
    _fails(C.cs3_acyclic, bundle)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            {"quote": "The retriever reached 41.6 exact match on the open benchmark."},
            "does not match",
        ),
        ({"char_start": 0}, "does not match"),
        ({"paper_id": "9999.99999"}, "unknown paper"),
        ({"passage_id": 999}, "unknown passage"),
        ({"source_id": 3}, "source_id"),
        ({"paper_id": PAPER_REF}, "belongs to"),
    ],
)
def test_cs4_span_breaches(change: dict[str, Any], expected: str) -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, "b3").update(change)
    assert any(expected in f for f in _fails(C.cs4_span, bundle))


def test_cs4_abstract_hash_normaliser_and_whitespace_variant() -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, "b4")["abstract_sha256"] = "0" * 64
    assert any("abstract_sha256" in f for f in _fails(C.cs4_span, bundle))
    bundle, facts = good_world()
    passage = facts.passages[10]
    facts.passages[10] = type(passage)(10, 1, 0, passage.text.replace(" ", "  ", 1))
    block = _block(bundle, INTRO, "b3")
    block["char_start"] += 1
    block["char_end"] += 1
    assert any("normaliser" in f for f in _fails(C.cs4_span, bundle))
    bundle, _ = good_world()  # CP7: whitespace-only difference is kept
    block = _block(bundle, INTRO, "b3")
    block["quote"] = block["quote"].replace(" ", "\n", 1)
    assert C.cs4_span(bundle).passed


@pytest.mark.parametrize(
    ("claim", "rule"),
    [
        ("The retriever reached 41.5 exact match in 3 runs.", "number"),
        ("The DenseNet-R retriever reached 41.5 exact match.", "name"),
        ("The retriever reached 41.5 exact match, better than before.", "comparative"),
    ],
)
def test_cs5_adds_nothing(claim: str, rule: str) -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, "b3")["sentences"] = [claim]
    assert any(f.split(": ", 1)[1].startswith(rule) for f in _fails(C.cs5_adds_nothing, bundle))


def test_cs5_short_name_must_be_in_the_metadata() -> None:
    bundle, _ = good_world()
    block = _block(bundle, INTRO, "b3")
    block["sentences"] = ["Open Retriever reached 41.5 exact match."]
    block["short_name"] = "Open Retriever"
    _fails(C.cs5_adds_nothing, bundle)  # not in the title or abstract: no allowance
    bundle, facts = good_world()
    paper = facts.papers[PAPER_A]
    facts.papers[PAPER_A] = type(paper)(
        PAPER_A, "Open Retriever", paper.abstract, 2020, "2026-11-14"
    )
    block = _block(bundle, INTRO, "b3")
    block["sentences"] = ["Open Retriever reached 41.5 exact match."]
    block["short_name"] = "Open Retriever"
    assert C.cs5_adds_nothing(bundle).passed


@pytest.mark.parametrize(
    "sentence",
    [
        "The idea became popular in 2020.",
        "See arXiv for details.",
        "It improves answers by 9%.",
        "It was proposed by Ada Lovelace.",
        "A common design is DenseNet-R.",
        "It is tested on OpenQA-Set.",
        "The paper Dense Retrieval for Open Questions explains it.",
    ],
)
def test_cs6_research_in_teaching(sentence: str) -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, "b1")["sentences"][0] = sentence
    _fails(C.cs6_no_research, bundle)


def test_cs6_library_lesson_uses_its_own_scope() -> None:
    bundle, _ = good_world()
    lesson = bundle.lessons["library/retrieval"]
    lesson["blocks"][0]["sentences"] = ["A common design is DenseNet-R."]
    assert C.cs6_no_research(bundle).passed  # topic papers are not a library lesson's scope
    lesson["blocks"][0]["sentences"] = ["Retrieval augmented generation reads first."]
    assert C.cs6_no_research(bundle).passed  # no topic exemption needed: no list matches


def test_cs7_computed_numbers() -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, "b7")["sentences"] = ["The cosine is 0.712."]
    assert any("neither" in f for f in _fails(C.cs7_computed, bundle))
    bundle, _ = good_world()
    _block(bundle, INTRO, "b7")["records"][0]["outputs"] = 0.71
    assert any("do not recompute" in f for f in _fails(C.cs7_computed, bundle))
    bundle, _ = good_world()
    _block(bundle, INTRO, "b7")["records"][0]["inputs"] = {"a": [0, 0], "b": [1, 1]}
    assert any("refused" in f for f in _fails(C.cs7_computed, bundle))
    bundle, _ = good_world()
    _block(bundle, INTRO, "b9")["query"] = "top 5 papers"
    _fails(C.cs7_computed, bundle)
    bundle, _ = good_world()
    _block(bundle, INTRO, "b8")["sentences"] = ["Try 45 words."]
    _fails(C.cs7_computed, bundle)


def test_cs7_recomputes_bm25_rankings() -> None:
    """C4 with C17 (g): BM25 over the lesson's stored course papers, top min(5, n)."""
    bundle, _ = good_world()
    result = C.cs7_computed(bundle)
    assert result.passed and result.counts["rankings_recomputed"] == 1
    _block(bundle, INTRO, "b9")["paper_ids"] = [PAPER_B, PAPER_A]
    assert any("ranking is" in f for f in _fails(C.cs7_computed, bundle))
    bundle, _ = good_world()
    _block(bundle, INTRO, "b9")["paper_ids"] = [PAPER_A]  # a written list never limits them
    assert any("ranking is" in f for f in _fails(C.cs7_computed, bundle))
    bundle, _ = good_world()
    _block(bundle, INTRO, "b9")["query"] = "hybrid ranking"
    assert any("ranking is" in f for f in _fails(C.cs7_computed, bundle))
    _block(bundle, INTRO, "b9")["paper_ids"] = [PAPER_B, PAPER_A]
    assert C.cs7_computed(bundle).passed


class _FirstLetterEmbedder:
    def encode(self, texts: list[str], is_query: bool = False) -> list[list[float]]:
        if is_query:
            return [[1.0, 0.0]]
        return [[0.9, 0.1] if t.startswith("H") else [0.1, 0.9] for t in texts]


def test_cs7_cosine_needs_the_embedder() -> None:
    bundle, _ = good_world()
    block = _block(bundle, INTRO, "b9")
    block["rule"] = "cosine"
    without = C.cs7_computed(bundle)
    assert without.passed and without.counts["rankings_not_recomputed"] == 1
    assert any("no embedder" in n for n in without.notes)
    # TITLE_B starts with "H": the embedder puts PAPER_B first.
    assert any(
        "ranking is" in f for f in C.cs7_computed(bundle, embedder=_FirstLetterEmbedder()).failures
    )
    block["paper_ids"] = [PAPER_B, PAPER_A]
    assert C.cs7_computed(bundle, embedder=_FirstLetterEmbedder()).passed
    block["paper_ids"] = [PAPER_B, PAPER_REF]  # outside the course papers
    assert any("not min(5, n)" in f for f in _fails(C.cs7_computed, bundle))


@pytest.mark.parametrize(
    ("block_id", "field", "value"),
    [
        ("b1", "sentences", ["Use **bold** here.", "Fine."]),
        ("b9", "query", "see https://x.org"),
        ("b8", "inputs", {"label": "<script>"}),
        ("b3", "quote", "The retriever <b>reached</b>."),
        ("b6", "lines", ["x = `rm`"]),
    ],
)
def test_cs8_plain_text(block_id: str, field: str, value: Any) -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, block_id)[field] = value
    _fails(C.cs8_plain_text, bundle)


def test_cs2_a_stored_library_row_without_a_file_is_not_available() -> None:
    """C12: a library lesson is available only with an outline entry or a lesson file; a
    stored row (here `library/retrieval`'s own) does not count once its file is gone."""
    bundle, _ = good_world()
    bundle.course["lessons"][INTRO]["prerequisites"] = ["ranking"]
    bundle.facts.lessons[("library/ranking", 1)] = bundle.facts.lessons[("library/retrieval", 1)]
    assert any("dangles" in f for f in _fails(C.cs2_order, bundle))


def test_quotes_are_held_to_the_plain_text_rule_as_displayed() -> None:
    """One reading for CS4 and CS8 (and the reference quote of CS9): the rule applies to the
    shown, whitespace-normalised quote, so a stored line break between words passes (CP7)."""
    bundle, _ = good_world()
    block = _block(bundle, INTRO, "b3")
    block["quote"] = block["quote"].replace(" reached ", " reached\n")
    assert C.cs4_span(bundle).passed
    assert C.cs8_plain_text(bundle).passed
    block["quote"] = block["quote"].replace("reached", "<b>reached")
    _fails(C.cs8_plain_text, bundle)


@pytest.mark.parametrize("missing", ["verdict", "method"])
def test_cs9_support_record_without_verdict_or_method_fails(missing: str) -> None:
    bundle, _ = good_world()
    record: dict[str, Any] = {"passage_id": 20, "method": "model_check", "verdict": "supports"}
    del record[missing]
    _block(bundle, INTRO, "b1")["sentence_support"][0] = {
        "support": "referenced",
        "support_checked": True,
        "support_records": [record],
    }
    bundle.lessons[INTRO]["footer"].update({"teaching_referenced": 1, "teaching_standard": 5})
    assert any(missing in f for f in _fails(C.cs9_labels, bundle))


@pytest.mark.parametrize(
    ("field", "expected"), [("licence", "no recorded licence"), ("version_label", "no pinned")]
)
def test_cs9_allow_listed_source_needs_licence_and_revision(field: str, expected: str) -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, "b1")["sentence_support"][0] = {
        "support": "referenced",
        "support_checked": True,
        "support_records": [{"passage_id": 20, "method": "model_check", "verdict": "supports"}],
    }
    bundle.lessons[INTRO]["footer"].update({"teaching_referenced": 1, "teaching_standard": 5})
    assert C.cs9_labels(bundle).passed
    source = bundle.facts.sources[2]
    if field == "licence":
        bundle.facts.sources[2] = dataclasses.replace(source, licence=" ")
    else:
        bundle.facts.sources[2] = dataclasses.replace(source, version_label=" ")
    assert any(expected in f for f in _fails(C.cs9_labels, bundle))


def test_cs9_label_and_support_integrity() -> None:
    bundle, _ = good_world()
    _block(bundle, INTRO, "b1")["label"] = "advert"  # CP23: a label outside the closed set
    _fails(C.cs9_labels, bundle)
    bundle, _ = good_world()
    support = _block(bundle, INTRO, "b1")["sentence_support"][0]
    support.update(
        {
            "support": "referenced",
            "support_checked": True,
            "support_records": [{"passage_id": 30, "method": "model_check", "verdict": "supports"}],
        }
    )
    assert any("allow-listed" in f for f in _fails(C.cs9_labels, bundle))  # CP24
    bundle, _ = good_world()
    support = _block(bundle, INTRO, "b1")["sentence_support"][0]
    support["support_records"] = [
        {"passage_id": 20, "method": "model_check", "verdict": "supports"}
    ]
    assert any("D-4" in f for f in _fails(C.cs9_labels, bundle))
    bundle, _ = good_world()
    _block(bundle, INTRO, "b10")["sentences"][0] = "Published in 2019 (arXiv)."
    _fails(C.cs9_labels, bundle)
    bundle, _ = good_world()
    bundle.lessons[INTRO]["footer"]["quotes"] = 3
    _fails(C.cs9_labels, bundle)


def test_cs9_referenced_sentence_on_an_allow_listed_passage_passes() -> None:
    bundle, _ = good_world()
    support = _block(bundle, INTRO, "b1")["sentence_support"][0]
    support.update(
        {
            "support": "referenced",
            "support_checked": True,
            "support_records": [
                {
                    "passage_id": 20,
                    "method": "model_check",
                    "verdict": "supports",
                    "reference_quote": REF_PASSAGE,
                    "char_start": 0,
                    "char_end": len(REF_PASSAGE),
                }
            ],
        }
    )
    footer = bundle.lessons[INTRO]["footer"]
    footer.update({"teaching_referenced": 1, "teaching_standard": 5})
    assert C.cs9_labels(bundle).passed


def test_cs10_share_state_and_triggers() -> None:
    bundle, _ = good_world()
    for block_id in ("b1", "b2", "b5"):
        for support in _block(bundle, INTRO, block_id)["sentence_support"]:
            support["support_checked"] = True
    result = C.cs10_share_and_cap(bundle)
    assert not result.passed  # now checked, all standard: share 0.0 and standard_share
    lesson = bundle.lessons[INTRO]
    lesson.update(
        {
            "support_state": "checked",
            "needs_review": True,
            "needs_review_reasons": ["standard_share"],
        }
    )
    lesson["footer"]["referenced_share"] = 0.0
    bundle.course["lessons"][INTRO].update(
        {
            "support_state": "checked",
            "needs_review": True,
            "needs_review_reasons": ["standard_share"],
        }
    )
    assert C.cs10_share_and_cap(bundle).passed


def test_cs10_check_questions_are_not_counted_c1() -> None:
    bundle, _ = good_world()
    for block_id in ("b1", "b2", "b5"):
        for i, support in enumerate(_block(bundle, INTRO, block_id)["sentence_support"]):
            excluded = block_id in ("b2", "b5") and i == 0
            support["support_checked"] = not excluded
    lesson = bundle.lessons[INTRO]
    needs, reasons, state, share = C.expected_review(bundle, INTRO)
    assert state == "checked" and share == 0.0 and reasons == ["standard_share"] and needs
    del lesson


def test_cs10_many_dropped_and_no_core_teaching() -> None:
    bundle, _ = good_world()
    bundle.log.extend(
        {
            "lesson_key": INTRO,
            "rule": "research_in_teaching",
            "outcome": "dropped",
            "original": str(i),
        }
        for i in range(5)
    )
    assert "many_dropped" in C.expected_review(bundle, INTRO)[1]
    bundle, _ = good_world()
    bundle.log.extend(
        {
            "lesson_key": INTRO,
            "rule": "prerequisite_cycle",
            "outcome": "dropped",
            "original": "a -> b",
        }
        for _ in range(9)
    )
    assert "many_dropped" not in C.expected_review(bundle, INTRO)[1]
    bundle, _ = good_world()
    for block in bundle.lessons[INTRO]["blocks"]:
        if block["label"] == "teaching":
            block["layer"] = "deeper"
    assert "no_core_teaching" in C.expected_review(bundle, INTRO)[1]


def test_cs11_provenance() -> None:
    bundle, _ = good_world()
    bundle.lessons[INTRO]["writer"] = "claude-haiku-5-5"
    failures = _fails(C.cs11_provenance, bundle)
    assert any("no answered lesson request" in f for f in failures)
    bundle, _ = good_world()
    bundle.lessons[INTRO]["review"] = 5
    _fails(C.cs11_provenance, bundle)  # a badge with no review record (CP30's shape)
    bundle, _ = good_world()
    bundle.course["coverage"].update({"checker": "development session"})
    _fails(C.cs11_provenance, bundle)


def test_cs18_unwritten() -> None:
    bundle, _ = good_world()
    bundle.lessons[f"{SLUG}/later"]["blocks"][0]["sentences"] = ["Coming soon."]
    _fails(C.cs18_unwritten, bundle)
    bundle, _ = good_world()
    _block(bundle, INTRO, "b1")["sentences"][0] = R.UNWRITTEN
    _fails(C.cs18_unwritten, bundle)
