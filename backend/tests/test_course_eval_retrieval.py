"""Checks RC1 to RC5 against the retrieval candidates recorded in the verification log
(protocol D-5, D-6 C2 and C4), read through the declared accessor of contract C17 (f)
(protocol D-10): `candidates`, `reference_candidates`, `moved_to` and `discarded_passage_id`,
with passage candidates as integer ids and abstract sentences as
`abstract:<paper id>:<start>:<end>` (offsets into `papers.abstract`, split by `split_v1`).
Each check passes on consistent records and fails on a planted breach; RC4 is "not measured"."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from eval import course_checks as C
from eval import course_rules as R
from eval.course_checks import CourseBundle
from eval.course_snapshot import PassageFact

from tests.course_eval_world import (
    ABSTRACT_B,
    PAPER_A,
    PAPER_B,
    PAPER_REF,
    PASSAGE,
    QUOTE,
    SLUG,
    good_world,
)

INTRO = f"{SLUG}/intro"
KEPT = "A retriever finds passages that match a question."
MOVED = "Dense retrievers map questions to vectors."
MOVED_ABSTRACT = "Hybrid ranking beats keyword search."
DROPPED = "Alan Turing proposed it in 1950."
COPIED = "Keyword search counts shared words it is fast, really."
COPY_SOURCE = "Note that a retriever finds passages that match a question in practice."


def abstract_id(paper: str, abstract: str, index: int) -> str:
    start, end = R.split_v1(abstract)[index]
    return f"abstract:{paper}:{start}:{end}"


ABS_A = abstract_id(PAPER_A, "We map questions to vectors.", 0)
ABS_B1 = abstract_id(PAPER_B, ABSTRACT_B, 0)
ABS_B2 = abstract_id(PAPER_B, ABSTRACT_B, 1)  # "Hybrid ranking beats keyword search on ..."


def _entry(original: str, rule: str, outcome: str, block: str, **fields: Any) -> dict[str, Any]:
    return {
        "lesson_key": INTRO,
        "block_id": block,
        "original": original,
        "rule": rule,
        "outcome": outcome,
        "candidates": None,
        "reference_candidates": None,
        "moved_to": None,
        "discarded_passage_id": None,
        **fields,
    }


def world() -> CourseBundle:
    bundle, _ = good_world()
    bundle.lessons[INTRO]["blocks"].append(
        {
            "id": "b13",
            "layer": "core",
            "label": "research",
            "kind": "research",
            "sentences": [MOVED],
            "paper_id": PAPER_A,
            "quote": MOVED,
            "short_name": None,
            "abstract": False,
            "passage_id": 10,
            "source_id": 1,
            "abstract_sha256": None,
            "char_start": 0,
            "char_end": len(MOVED),
        }
    )
    bundle.log += [
        _entry(KEPT, "support_consulted", "kept", "b1", reference_candidates=[20]),
        _entry(
            MOVED,
            "research_in_teaching",
            "moved",
            "b1",
            candidates=[10, 11, 30, ABS_B2, ABS_A],
            moved_to="b13",
        ),
        _entry(
            MOVED_ABSTRACT,
            "research_in_teaching",
            "moved",
            "b5",
            candidates=[ABS_B2, 10, 11, 30, ABS_A],
            moved_to="b4",
        ),
        _entry(
            DROPPED,
            "research_in_teaching",
            "dropped",
            "b1",
            candidates=[11, 30, 10, ABS_A, ABS_B1],
        ),
        _entry(
            COPIED,
            "copied_wording",
            "dropped",
            "b1",
            reference_candidates=[20],
            candidates=[30, 10, 11, ABS_A, ABS_B1],
        ),
    ]
    return bundle


def _fails(check: Callable[[CourseBundle], C.CheckResult], bundle: CourseBundle) -> list[str]:
    result = check(bundle)
    assert result.measured
    assert not result.passed, f"{result.id} should fail"
    return result.failures


def _named(bundle: CourseBundle, original: str) -> dict[str, Any]:
    return next(e for e in bundle.log if e.get("original") == original)


def _block(bundle: CourseBundle, block_id: str) -> dict[str, Any]:
    return next(b for b in bundle.lessons[INTRO]["blocks"] if b["id"] == block_id)


def test_declared_accessor_reads_the_c17_fields() -> None:
    bundle, facts = good_world()
    assert bundle.candidates is C.recorded_candidates
    got = C.recorded_candidates(
        {
            "candidates": [10, ABS_B2, "abstract:9999.99999:0:3", "p10", True],
            "reference_candidates": [20],
            "moved_to": "b3",
            "discarded_passage_id": 20,
        },
        facts,
    )
    assert got.present == frozenset(C.RETRIEVAL_FIELDS)
    assert got.course is not None and got.reference is not None
    passage, sentence, unknown_paper, other, boolean = got.course
    assert (passage.passage_id, passage.paper_id, passage.text) == (10, PAPER_A, PASSAGE)
    start, end = R.split_v1(ABSTRACT_B)[1]
    assert (sentence.paper_id, sentence.span, sentence.text) == (PAPER_B, (start, end), ABSTRACT_B)
    assert unknown_paper.text is None and other.text is None and boolean.text is None
    assert got.moved_to == "b3" and got.discarded_passage_id == 20
    empty = C.recorded_candidates({}, facts)
    assert empty.present == frozenset() and empty.course is None and empty.reference is None
    bad = C.recorded_candidates({"candidates": 5, "discarded_passage_id": "20"}, facts)
    assert bad.problems == (
        "`discarded_passage_id` is not an integer",
        "`candidates` is not a list",
    )


def test_rc4_is_not_measured_and_the_others_are() -> None:
    results = {r.id: r for r in C.run_document_checks(good_world()[0])}
    assert results["RC4"].verdict == "not measured"
    assert results["RC4"].notes == [C.RC4_NOT_MEASURED]
    for check in ("RC1", "RC2", "RC3", "RC5"):
        assert results[check].verdict == "pass", results[check].failures
    assert all(results[f"CS{i}"].verdict == "pass" for i in (*range(1, 12), 18))


def test_every_rc_check_passes_on_consistent_records() -> None:
    bundle = world()
    for check in C.RETRIEVAL_CHECKS:
        result = check(bundle)
        assert result.verdict == ("not measured" if result.id == "RC4" else "pass"), (
            result.id,
            result.failures,
        )
    assert C.rc3_moves(bundle).counts == {"moved": 2, "dropped": 1}
    assert C.rc1_count(bundle).counts["consulting_entries"] == 5


def test_rc1_course_count_is_exact() -> None:
    """n = 3 stored passages of the course papers + 1 + 2 split_v1 abstract sentences = 6, so
    every course-paper list has exactly 5 ids (formerly a lower bound)."""
    bundle = world()
    passages, sentences = C.course_scope(bundle, INTRO)
    assert passages == {10, 11, 30} and len(sentences) == 3
    _named(bundle, MOVED)["candidates"] = [10, 11, 30, ABS_B2]
    assert any("expected min(5, n) = 5" in f for f in _fails(C.rc1_count, bundle))


def test_rc1_library_lesson_scope_is_its_own_cited_papers() -> None:
    bundle = world()
    entry = _entry(
        "Retrieval came of age in 2020.", "research_in_teaching", "dropped", "l1", candidates=[]
    )
    entry["lesson_key"] = "library/retrieval"
    bundle.log.append(entry)
    assert C.rc1_count(bundle).passed  # cites nothing: n = 0, an empty list
    entry["candidates"] = [10]
    failures = _fails(C.rc1_count, bundle)
    assert any("expected min(5, n) = 0" in f for f in failures)
    assert any("not of a course paper of library/retrieval" in f for f in failures)


def test_rc1_count_identity_and_field_breaches() -> None:
    cases: list[tuple[str, dict[str, Any], str]] = [
        (KEPT, {"reference_candidates": [20, 20]}, "repeated"),
        (KEPT, {"reference_candidates": []}, "expected min(5, n) = 1"),
        (KEPT, {"reference_candidates": [10]}, "not of a counted reference"),
        (KEPT, {"reference_candidates": [999]}, "not a stored passage"),
        (KEPT, {"reference_candidates": None}, "`reference_candidates` is not recorded"),
        (KEPT, {"candidates": [10]}, "`candidates` is recorded, but the rule does not use it"),
        (KEPT, {"discarded_passage_id": 20}, "`discarded_passage_id` is recorded"),
        (MOVED, {"candidates": None}, "`candidates` is not recorded"),
        (MOVED, {"moved_to": None}, "`moved_to` is not recorded"),
        (MOVED, {"candidates": [10, 11, 30, ABS_B2, 20]}, "not of a course paper"),
        (MOVED, {"candidates": [10, 11, 30, ABS_B2, 999]}, "cannot be resolved"),
        (MOVED, {"candidates": [10, 11, 30, ABS_B2, "p7"]}, "cannot be resolved"),
        (
            MOVED,
            {"candidates": [10, 11, 30, ABS_B2, f"abstract:{PAPER_B}:0:5"]},
            "not a split_v1 sentence",
        ),
        (
            MOVED,
            {"candidates": [10, 11, 30, ABS_B2, f"abstract:{PAPER_REF}:0:9"]},
            "not a split_v1 sentence",
        ),
        (MOVED, {"candidates": "10"}, "`candidates` is not a list"),
        (DROPPED, {"moved_to": "b13"}, "`moved_to` is recorded"),
        (COPIED, {"reference_candidates": None}, "`reference_candidates` is not recorded"),
        (COPIED, {"candidates": None}, "`candidates` is not recorded"),
        ("See https://example.org.", {"candidates": [10]}, "`candidates` is recorded"),
    ]
    for original, fields, expected in cases:
        bundle = world()
        _named(bundle, original).update(fields)
        failures = _fails(C.rc1_count, bundle)
        assert any(expected in f for f in failures), (fields, failures)


def test_rc1_code_line_records_nothing() -> None:
    bundle = world()
    code = _entry("for q in arXiv_results:", "research_in_teaching", "dropped", "b6")
    bundle.log.append(code)
    assert C.rc1_count(bundle).passed
    code["candidates"] = [10, 11, 30, ABS_B2, ABS_A]
    assert any("`candidates` is recorded" in f for f in _fails(C.rc1_count, bundle))
    # A block that is no longer shown and records nothing: cannot be told, noted.
    bundle = world()
    bundle.log.append(_entry("gone", "research_in_teaching", "dropped", "zz"))
    result = C.rc1_count(bundle)
    assert result.passed and any("cannot be told" in n for n in result.notes)


def test_rc1_reference_count_follows_the_allow_listed_passages() -> None:
    bundle = world()
    for i in range(21, 27):  # six more allow-listed passages: seven in all, so five expected
        bundle.facts.passages[i] = PassageFact(i, 2, i - 20, f"Reference passage number {i}.")
    assert any("expected min(5, n) = 5" in f for f in _fails(C.rc1_count, bundle))
    _named(bundle, KEPT)["reference_candidates"] = [20, 21, 22, 23, 24]
    _named(bundle, COPIED)["reference_candidates"] = [20, 21, 22, 23, 24]
    assert C.rc1_count(bundle).passed


def test_rc2_copied_wording_breaches() -> None:
    bundle = world()
    bundle.facts.passages[21] = PassageFact(21, 2, 1, COPY_SOURCE)
    _named(bundle, KEPT)["reference_candidates"] = [21]
    assert any("shares" in f and "21" in f for f in _fails(C.rc2_copied_wording, bundle))
    bundle = world()
    _named(bundle, COPIED)["candidates"] = [10, 11]
    assert any("shares no 8-word run" in f for f in _fails(C.rc2_copied_wording, bundle))


def test_rc2_abstract_candidate_text_is_the_whole_abstract() -> None:
    """C17 (f): for copied wording an abstract candidate's text is the whole stored abstract,
    so a run that crosses the recorded sentence's boundary still counts."""
    bundle = world()
    crossing = "We study ranking hybrid ranking beats keyword search on most queries."
    bundle.log.append(
        _entry(
            crossing,
            "copied_wording",
            "dropped",
            "b1",
            reference_candidates=[20],
            candidates=[ABS_B1, 10, 11, 30, ABS_A],
        )
    )
    assert C.rc2_copied_wording(bundle).passed


def test_rc2_counts_sentences_with_no_recorded_candidates() -> None:
    result = C.rc2_copied_wording(world())
    assert result.passed
    assert result.counts["checked"] == 1
    assert result.counts["not_checkable"] >= 1
    assert result.counts["copied_wording_drops"] == 1


def test_rc3_move_breaches() -> None:
    bundle = world()
    _named(bundle, MOVED)["candidates"] = []
    assert any("no recorded candidate yields" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _block(bundle, "b13")["passage_id"] = 11
    assert any("first passing span" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _block(bundle, "b13")["sentences"] = ["Something else entirely."]
    assert any("not a claim of block b13" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _named(bundle, MOVED)["moved_to"] = "b99"
    assert any("names no shown block" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _named(bundle, MOVED)["moved_to"] = "b1"
    assert any("is not a Research block" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    bundle.log.append(
        _entry(MOVED, "research_in_teaching", "dropped", "b1", candidates=[10, 11, 30])
    )
    assert any("dropped, but recorded candidate 10" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    bundle.log.append(_entry("for q in questions:", "research_in_teaching", "moved", "b6"))
    assert any("code line was moved" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _block(bundle, "b4")["paper_id"] = PAPER_A
    assert any("first passing span" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _block(bundle, "b4")["char_start"] = 0  # abstract offsets are now compared exactly
    assert any("first passing span" in f for f in _fails(C.rc3_moves, bundle))


def test_rc3_decimal_sentence_is_its_own_quote() -> None:
    """C17 (h): the passage sentence holding "41.5" is a whole-sentence span, so a Teaching
    sentence stating 41.5 moves under it (it could not under 5.2 as first written)."""
    bundle = world()
    claim = "The retriever reached 41.5 exact match."
    bundle.log.append(
        _entry(
            claim,
            "research_in_teaching",
            "moved",
            "b1",
            candidates=[10, 11, 30, ABS_B2, ABS_A],
            moved_to="b3",
        )
    )
    assert C.rc3_moves(bundle).passed
    start = PASSAGE.index(QUOTE)
    assert R.find_quote(claim, PASSAGE, R.ResearchLists(*(frozenset(),) * 4)) == (
        start,
        start + len(QUOTE),
    )


def test_rc3_abstract_candidate_stays_inside_its_sentence() -> None:
    bundle = world()
    _named(bundle, MOVED_ABSTRACT)["candidates"] = [ABS_B1, 10, 11, 30, ABS_A]
    # ABS_B1 ("We study ranking.") cannot hold the claim, and the search may not leave its
    # sentence for the next one; the first passing span is then passage 10's comparative
    # sentence, which block b4 does not show.
    assert any("expected candidate 10 [" in f for f in _fails(C.rc3_moves, bundle))


def test_rc3_moved_then_dropped_by_a_later_rule_is_noted() -> None:
    bundle = world()
    _block(bundle, "b13")["sentences"] = ["Something else entirely."]
    bundle.log.append(_entry(MOVED, "checker_not_stated", "dropped", "b13"))
    result = C.rc3_moves(bundle)
    assert result.passed and any("dropped by a later rule" in n for n in result.notes)


def test_rc3_dropped_code_line_needs_no_quote_search() -> None:
    bundle = world()
    bundle.log.append(_entry("for q in questions:", "research_in_teaching", "dropped", "b6"))
    assert C.rc3_moves(bundle).passed


def test_rc4_is_always_not_measured() -> None:
    result = C.rc4_referenced(world())
    assert result.verdict == "not measured" and not result.measured


def test_rc5_discarded_passage_breaches() -> None:
    def run(rule: str, **fields: Any) -> C.CheckResult:
        bundle = world()
        bundle.log.append(_entry(KEPT, rule, "relabelled", "b1", **fields))
        return C.rc5_discarded(bundle)

    assert run("not_retrieved", reference_candidates=[], discarded_passage_id=20).passed
    assert run("not_allow_listed", reference_candidates=[20], discarded_passage_id=10).passed
    assert any(
        "among the recorded" in f
        for f in run("not_retrieved", reference_candidates=[20], discarded_passage_id=20).failures
    )
    assert any(
        "not of an allow-listed" in f
        for f in run("not_retrieved", reference_candidates=[], discarded_passage_id=10).failures
    )
    assert any(
        "is of an allow-listed" in f
        for f in run("not_allow_listed", reference_candidates=[], discarded_passage_id=20).failures
    )
    assert any(
        "names no discarded" in f for f in run("not_retrieved", reference_candidates=[20]).failures
    )


def test_cs9_relabelled_sentence_needs_kept_entry_and_checked_standard() -> None:
    bundle = world()
    bundle.log.append(
        _entry(
            KEPT,
            "not_retrieved",
            "relabelled",
            "b1",
            reference_candidates=[20],
            discarded_passage_id=20,
        )
    )
    # shown standard but not checked in the synthetic world
    assert any("not shown as standard and checked" in f for f in C.cs9_labels(bundle).failures)
    _block(bundle, "b1")["sentence_support"][0]["support_checked"] = True
    assert not any("not_retrieved" in f for f in C.cs9_labels(bundle).failures)
    bundle.log = [e for e in bundle.log if e.get("rule") != "support_consulted"]
    failures = C.cs9_labels(bundle).failures
    assert any("no `kept` entry (C2: both" in f for f in failures)
    assert any("checked standard sentence has no `kept` entry" in f for f in failures)


def test_cs9_kept_entries_exactly_one() -> None:
    bundle = world()
    _block(bundle, "b1")["sentence_support"][0]["support_checked"] = True
    assert not any("kept" in f for f in C.cs9_labels(bundle).failures)
    bundle.log.append(
        copy.deepcopy(next(e for e in bundle.log if e.get("rule") == "support_consulted"))
    )
    assert any("2 `kept` entries" in f for f in C.cs9_labels(bundle).failures)
    bundle = world()
    bundle.log.append(
        _entry(
            "Not a shown sentence.",
            "support_consulted",
            "kept",
            "b1",
            reference_candidates=[20],
        )
    )
    assert any("not shown as standard" in f for f in C.cs9_labels(bundle).failures)


def test_reference_paper_is_allow_listed_in_the_world() -> None:
    assert PAPER_REF in good_world()[1].allow_listed_papers
