"""Checks RC1 to RC5 against the retrieval candidates recorded in the verification log
(protocol D-5, D-6 C2 and C4). `contract_v1` names no field for them, so the declared accessor
reports every RC check as "not measured"; here a test-only accessor reads candidates from a
`_test_candidates` key the evaluator's own synthetic log carries, to show that each check
passes on consistent records and fails on a planted breach."""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from typing import Any

from eval import course_checks as C
from eval.course_checks import Candidate, CourseBundle, LoggedRetrieval, passage_candidate
from eval.course_snapshot import Facts, PassageFact

from tests.course_eval_world import (
    ABSTRACT_QUOTE,
    PAPER_A,
    PAPER_B,
    PAPER_REF,
    SLUG,
    good_world,
)

INTRO = f"{SLUG}/intro"
KEPT = "A retriever finds passages that match a question."
# Contract 5.4 takes, for each start, the shortest span meeting 5.2's end rule, and "41." ends
# with a full stop: a passage sentence holding a decimal can never be the quote from its own
# start. The moved sentence here is therefore the passage's first, number-free sentence.
MOVED = "Dense retrievers map questions to vectors."
MOVED_ABSTRACT = "Hybrid ranking beats keyword search."
DROPPED = "Alan Turing proposed it in 1950."
COPIED = "Keyword search counts shared words it is fast, really."
ABSTRACT_CANDIDATE = ("abstract:2002.00002:1", ABSTRACT_QUOTE, PAPER_B, None)
COPY_SOURCE = "Note that a retriever finds passages that match a question in practice."


def accessor_for_tests(entry: Mapping[str, Any], facts: Facts) -> LoggedRetrieval:
    """Test only: ints are stored passage ids; tuples are already-resolved candidates."""
    spec = entry.get("_test_candidates", {})

    def resolve(ids: list[Any] | None) -> tuple[Candidate, ...] | None:
        if ids is None:
            return None
        return tuple(
            passage_candidate(i, facts) if isinstance(i, int) else Candidate(*i) for i in ids
        )

    return LoggedRetrieval(
        resolve(spec.get("reference")), resolve(spec.get("course")), spec.get("discarded")
    )


def _entry(original: str, rule: str, outcome: str, block: str, **spec: Any) -> dict[str, Any]:
    return {
        "lesson_key": INTRO,
        "block_id": block,
        "original": original,
        "rule": rule,
        "outcome": outcome,
        "_test_candidates": spec,
    }


def world() -> CourseBundle:
    bundle, _ = good_world()
    bundle.candidates = accessor_for_tests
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
        _entry(KEPT, "support_consulted", "kept", "b1", reference=[20]),
        _entry(MOVED, "research_in_teaching", "moved", "b1", course=[10, 11, 30]),
        _entry(
            MOVED_ABSTRACT,
            "research_in_teaching",
            "moved",
            "b5",
            course=[ABSTRACT_CANDIDATE, 10, 11, 30],
        ),
        _entry(DROPPED, "research_in_teaching", "dropped", "b1", course=[11, 30, 10]),
        _entry(COPIED, "copied_wording", "dropped", "b1", reference=[20], course=[30, 10, 11]),
    ]
    return bundle


def _last(bundle: CourseBundle) -> dict[str, Any]:
    return bundle.log[-1]


def _fails(check: Callable[[CourseBundle], C.CheckResult], bundle: CourseBundle) -> list[str]:
    result = check(bundle)
    assert result.measured
    assert not result.passed, f"{result.id} should fail"
    return result.failures


def _spec(bundle: CourseBundle, original: str) -> dict[str, Any]:
    entry = next(e for e in bundle.log if e.get("original") == original)
    spec: dict[str, Any] = entry["_test_candidates"]
    return spec


def test_declared_accessor_reports_not_measured() -> None:
    bundle, _ = good_world()
    results = {r.id: r for r in C.run_document_checks(bundle)}
    for check in ("RC1", "RC2", "RC3", "RC4", "RC5"):
        assert results[check].verdict == "not measured"
        assert results[check].notes == [C.C17_CANDIDATES]
        assert results[check].as_dict()["verdict"] == "not measured"
    assert all(results[f"CS{i}"].verdict == "pass" for i in (*range(1, 12), 18))


def test_pending_accessor_raises_the_c17_message() -> None:
    bundle, facts = good_world()
    try:
        C.pending_candidates({}, facts)
    except C.NotMeasurable as exc:
        assert str(exc) == C.C17_CANDIDATES
    else:  # pragma: no cover
        raise AssertionError("the declared accessor must raise until C17")
    assert bundle.candidates is C.pending_candidates


def test_every_rc_check_passes_on_consistent_records() -> None:
    bundle = world()
    for check in C.RETRIEVAL_CHECKS:
        result = check(bundle)
        assert result.verdict == "pass", (result.id, result.failures)
    assert C.rc3_moves(bundle).counts == {"moved": 2, "dropped": 1}


def test_rc1_count_and_identity_breaches() -> None:
    cases: list[tuple[str, dict[str, Any], str]] = [
        (KEPT, {"reference": [20, 20]}, "repeated"),
        (KEPT, {"reference": []}, "expected min(5, n) = 1"),
        (KEPT, {"reference": [10]}, "not of an allow-listed source"),
        (KEPT, {"reference": [999]}, "not a stored passage"),
        (KEPT, {}, "lists no reference candidates"),
        (MOVED, {}, "lists no course-paper candidates"),
        (MOVED, {"course": [10]}, "at least 3 expected"),
        (MOVED, {"course": [10, 11, 30, 20]}, "not of a course paper"),
        (MOVED, {"course": [10, 11, 30, 999]}, "cannot be resolved"),
        (
            MOVED,
            {
                "course": [
                    10,
                    11,
                    30,
                    ABSTRACT_CANDIDATE,
                    ("x", "t", PAPER_B, None),
                    ("y", "u", PAPER_B, None),
                ]
            },
            "more than 5",
        ),
        (COPIED, {}, "lists no candidates"),
    ]
    for original, spec, expected in cases:
        bundle = world()
        target = _spec(bundle, original)
        target.clear()
        target.update(spec)
        failures = _fails(C.rc1_count, bundle)
        assert any(expected in f for f in failures), (spec, failures)


def test_rc1_reference_count_follows_the_allow_listed_passages() -> None:
    bundle = world()
    for i in range(21, 27):  # six more allow-listed passages: seven in all, so five expected
        bundle.facts.passages[i] = PassageFact(i, 2, i - 20, f"Reference passage number {i}.")
    assert any("expected min(5, n) = 5" in f for f in _fails(C.rc1_count, bundle))
    _spec(bundle, KEPT)["reference"] = [20, 21, 22, 23, 24]
    _spec(bundle, COPIED)["reference"] = [20, 21, 22, 23, 24]
    assert C.rc1_count(bundle).passed


def test_rc2_copied_wording_breaches() -> None:
    bundle = world()
    bundle.facts.passages[21] = PassageFact(21, 2, 1, COPY_SOURCE)
    _spec(bundle, KEPT)["reference"] = [21]
    assert any("shares" in f and "21" in f for f in _fails(C.rc2_copied_wording, bundle))
    bundle = world()
    _spec(bundle, COPIED)["course"] = [10, 11]
    _spec(bundle, COPIED)["reference"] = [20]
    assert any("shares no 8-word run" in f for f in _fails(C.rc2_copied_wording, bundle))


def test_rc2_counts_sentences_with_no_recorded_candidates() -> None:
    result = C.rc2_copied_wording(world())
    assert result.passed
    assert result.counts["checked"] == 1
    assert result.counts["not_checkable"] >= 1


def _block(bundle: CourseBundle, block_id: str) -> dict[str, Any]:
    return next(b for b in bundle.lessons[INTRO]["blocks"] if b["id"] == block_id)


def test_rc3_move_breaches() -> None:
    bundle = world()
    # 5.3 is a code check (C5): any number-free first sentence would pass for this claim, so
    # the breach is a move with no recorded candidate at all.
    _spec(bundle, MOVED)["course"] = []
    assert any("no recorded candidate yields" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _block(bundle, "b13")["passage_id"] = 11
    assert any("first passing span" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _block(bundle, "b13")["sentences"] = ["Something else entirely."]
    assert any("not shown as a Research claim" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    bundle.log.append(_entry(MOVED, "research_in_teaching", "dropped", "b1", course=[10]))
    assert any("dropped, but recorded candidate 10" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    bundle.log.append(
        _entry("for q in questions:", "research_in_teaching", "moved", "b6", course=[10])
    )
    assert any("code line was moved" in f for f in _fails(C.rc3_moves, bundle))
    bundle = world()
    _block(bundle, "b4")["paper_id"] = "2001.00001"
    assert any("first passing span" in f for f in _fails(C.rc3_moves, bundle))


def test_rc3_dropped_code_line_needs_no_quote_search() -> None:
    bundle = world()
    bundle.log.append(
        _entry("for q in questions:", "research_in_teaching", "dropped", "b6", course=[10])
    )
    assert C.rc3_moves(bundle).passed


def _referenced(bundle: CourseBundle, passage: int) -> None:
    block = _block(bundle, "b1")
    block["sentence_support"][0] = {
        "support": "referenced",
        "support_checked": True,
        "support_records": [
            {"passage_id": passage, "verdict": "supports", "method": "model_check"}
        ],
    }
    bundle.log = [e for e in bundle.log if e.get("rule") != "support_consulted"]


def test_rc4_referenced_passage_among_candidates() -> None:
    bundle = world()
    _referenced(bundle, 20)
    bundle.log.append(
        _entry(KEPT, "not_allow_listed", "relabelled", "b1", reference=[20], discarded=10)
    )
    result = C.rc4_referenced(bundle)
    assert result.passed and result.counts["checked"] == 1
    bundle.facts.passages[21] = PassageFact(21, 2, 1, "Another reference passage.")
    _referenced(bundle, 21)
    assert any("not among the recorded" in f for f in _fails(C.rc4_referenced, bundle))


def test_rc4_notes_referenced_sentences_without_candidates() -> None:
    bundle = world()
    _referenced(bundle, 20)
    result = C.rc4_referenced(bundle)
    assert result.passed and result.counts["not_logged"] == 1


def test_rc5_discarded_passage_breaches() -> None:
    def run(rule: str, **spec: Any) -> C.CheckResult:
        bundle = world()
        bundle.log.append(_entry(KEPT, rule, "relabelled", "b1", **spec))
        return C.rc5_discarded(bundle)

    assert run("not_retrieved", reference=[], discarded=20).passed
    assert run("not_allow_listed", reference=[20], discarded=10).passed
    assert any(
        "among the recorded" in f
        for f in run("not_retrieved", reference=[20], discarded=20).failures
    )
    assert any(
        "not of an allow-listed" in f
        for f in run("not_retrieved", reference=[], discarded=10).failures
    )
    assert any(
        "is of an allow-listed" in f
        for f in run("not_allow_listed", reference=[], discarded=20).failures
    )
    assert any("names no discarded" in f for f in run("not_retrieved", reference=[20]).failures)


def test_cs9_relabelled_sentence_needs_kept_entry_and_checked_standard() -> None:
    bundle = world()
    bundle.log.append(
        _entry(KEPT, "not_retrieved", "relabelled", "b1", reference=[20], discarded=20)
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
        _entry("Not a shown sentence.", "support_consulted", "kept", "b1", reference=[20])
    )
    assert any("not shown as standard" in f for f in C.cs9_labels(bundle).failures)


def test_reference_paper_is_allow_listed_in_the_world() -> None:
    assert PAPER_REF in good_world()[1].allow_listed_papers
