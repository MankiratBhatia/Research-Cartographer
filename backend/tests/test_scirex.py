"""SciREX loading, matching, scoring and the role-rule correction, on synthetic documents in
the release's documented format. Offline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from eval.insight_metrics import ShownClaim
from eval.scirex import (
    Document,
    GoldEntity,
    Mention,
    ScirexFormatError,
    ScoredDoc,
    correct_datasets_precision,
    judge_item,
    locate_abstract,
    occurrences,
    overlaps,
    rogan_gladen,
    score_field,
    select_documents,
    to_document,
)
from eval.scirex_run import extract_documents, load_scored, shown_from
from eval.topic_runner import EvalSafetyError, SpendLedger

from tests.test_run_report import QuotingModel
from tests.test_topic_runner import settings

TITLE = "Bidirectional Attention Flow for Machine Comprehension".split()  # noqa: SIM905
ABSTRACT = (  # noqa: SIM905
    "We introduce BiDAF , a network for question answering . We evaluate BiDAF on SQuAD and "
    "report F1 . It also outperforms baselines on CNN / DailyMail , and we pretrain on "
    "Wikipedia text with a large corpus of documents for many steps ."
).split()
BODY = "In the body we discuss SQuAD and ImageNet in detail .".split()  # noqa: SIM905


def raw(**overrides: Any) -> dict[str, Any]:
    words = ["document", ":", *TITLE, *ABSTRACT, "section", ":", *BODY]
    a, b = 2 + len(TITLE), 2 + len(TITLE) + len(ABSTRACT)

    def at(word: str, start: int = 0) -> list[int]:
        index = words.index(word, start)
        return [index, index + 1]

    doc: dict[str, Any] = {
        "doc_id": "d1",
        "words": words,
        "sentences": [[0, a], [a, b], [b, len(words)]],
        "sections": [[0, b], [b, len(words)]],
        "coref": {
            "BiDAF": [at("BiDAF"), at("BiDAF", words.index("BiDAF") + 1)],
            "SQuAD": [at("SQuAD"), at("SQuAD", b)],  # one mention in the abstract, one in the body
            "F1": [at("F1")],
            "question answering": [[words.index("question"), words.index("question") + 2]],
            "ImageNet": [at("ImageNet")],  # salient, but mentioned only in the body
            "Wikipedia": [at("Wikipedia")],  # mentioned, but not in a result tuple
        },
        "n_ary_relations": [
            {"Method": "BiDAF", "Material": "SQuAD", "Metric": "F1", "Task": "question answering"},
            {
                "Method": "BiDAF",
                "Material": "ImageNet",
                "Metric": "F1",
                "Task": "question answering",
            },
        ],
        "ner": [],
    }
    doc.update(overrides)
    return doc


# ---------------------------------------------------------------------- loading


def test_a_document_keeps_salient_entities_mentioned_in_the_abstract_only():
    doc = to_document(raw())
    assert doc is not None
    assert doc.title == " ".join(TITLE) and doc.abstract == " ".join(ABSTRACT)
    names = {(e.name, e.type) for e in doc.gold}
    assert names == {
        ("BiDAF", "Method"),
        ("SQuAD", "Material"),
        ("F1", "Metric"),
        ("question answering", "Task"),
    }  # ImageNet only in the body; Wikipedia not in a result tuple
    for entity in doc.gold:
        for m in entity.mentions:
            assert doc.abstract[m.start : m.end] == entity.name


def test_documents_whose_abstract_cannot_be_located_are_dropped():
    words = raw()["words"]
    assert locate_abstract(raw()) is not None
    one_sentence = raw(sentences=[[0, len(words)]])
    assert to_document(one_sentence) is None
    long_title = raw(sentences=[[0, 30], [30, len(words)]])
    assert locate_abstract(long_title) is None
    tiny = raw(sections=[[0, 2 + len(TITLE) + 5], [2 + len(TITLE) + 5, len(words)]])
    assert locate_abstract(tiny) is None
    unmarked = raw(words=["Published", "as", *raw()["words"][2:]])
    assert locate_abstract(unmarked) is None  # the release's marker is required


def test_a_document_without_the_documented_fields_is_refused():
    broken = raw()
    del broken["coref"]
    with pytest.raises(ScirexFormatError, match="coref"):
        to_document(broken)


def test_the_sample_excludes_documents_without_gold_and_is_reproducible():
    with_gold = [
        Document(f"d{i}", "t", "a", (GoldEntity("x", "Task", (Mention(0, 1),)),)) for i in range(30)
    ]
    without = [Document(f"e{i}", "t", "a", ()) for i in range(10)]
    calibration, heldout = select_documents([*with_gold, *without], seed=3, size=15)
    assert len(calibration) == 10 and len(heldout) == 5
    assert all(d.gold for d in [*calibration, *heldout])
    assert select_documents([*with_gold, *without], seed=3, size=15) == (calibration, heldout)


# --------------------------------------------------------------------- matching


DOC = to_document(raw())
assert DOC is not None


def test_occurrences_are_whole_words_and_map_to_raw_spans():
    spans = occurrences("BiDAF", DOC.abstract)
    assert len(spans) == 2 and all(DOC.abstract[s:e] == "BiDAF" for s, e in spans)
    assert occurrences("DAF", DOC.abstract) == []


def test_overlap_levels():
    mention = Mention(10, 22)  # e.g. "ImageNet - 1K"
    assert overlaps((10, 22), mention, "strict")
    assert not overlaps((10, 18), mention, "strict")
    assert overlaps((10, 18), mention, "primary")  # 8 shared of the shorter 8
    assert not overlaps((20, 40), mention, "primary")  # 2 shared of the shorter 12
    assert overlaps((20, 40), mention, "lenient")
    assert not overlaps((30, 40), mention, "lenient")


def test_items_are_correct_wrong_type_or_unmatched():
    assert judge_item("SQuAD", "datasets", DOC, "primary") == "correct"
    assert judge_item("BiDAF", "datasets", DOC, "primary") == "wrong_type"  # a Method
    assert judge_item("Wikipedia", "datasets", DOC, "primary") == "unmatched"  # not salient


def test_scoring_counts_duplicates_for_precision_and_entities_once_for_recall():
    scored = ScoredDoc(
        DOC,
        (
            ShownClaim("datasets", "SQuAD", ()),
            ShownClaim("datasets", "SQuAD", ()),  # the same entity twice
            ShownClaim("datasets", "Wikipedia", ()),
            ShownClaim("metrics", "F1: 85.0", ()),
            ShownClaim("method_name", "BiDAF", ()),
        ),
    )
    datasets = score_field([scored], "datasets", "primary")
    assert datasets.precision.value == pytest.approx(2 / 3)
    assert datasets.recall.value == 1.0 and datasets.unmatched == 1
    assert score_field([scored], "metrics", "primary").precision.value == 1.0
    method = score_field([scored], "method_name", "primary")
    assert (method.precision.value, method.recall.value) == (1.0, 1.0)
    tasks = score_field([scored], "tasks", "primary")
    assert tasks.precision.value is None and tasks.recall.value == 0.0  # gold task never found


# ------------------------------------------------------------------- correction


def test_rogan_gladen_arithmetic():
    assert rogan_gladen(0.8, 0.95, 0.95) == pytest.approx((0.8 + 0.95 - 1) / 0.9)
    assert rogan_gladen(0.5, 0.5, 0.5) is None  # the rule carries no information


def calibration_docs(count: int, *, misses: int = 3, offset: int = 0) -> list[ScoredDoc]:
    """Each document: one salient dataset quoted with a cue, one non-salient dataset quoted
    without one; `misses` documents swap the cues, so Se = Sp = 1 - misses / count."""
    docs = []
    for i in range(offset, offset + count):
        cue_quote, plain_quote = f"We evaluate on Alpha{i} data", f"Beta{i} was collected earlier"
        if i - offset < misses:
            cue_quote, plain_quote = (
                f"Alpha{i} was collected earlier",
                f"We evaluate on Beta{i} data",
            )
        abstract = f"{cue_quote} . {plain_quote} ."
        start = abstract.index(f"Alpha{i}")
        gold = (GoldEntity(f"Alpha{i}", "Material", (Mention(start, start + len(f"Alpha{i}")),)),)
        shown = (
            ShownClaim("datasets", f"Alpha{i}", (cue_quote,)),
            ShownClaim("datasets", f"Beta{i}", (plain_quote,)),
        )
        docs.append(ScoredDoc(Document(f"d{i}", "t", abstract, gold), shown))
    return docs


def test_a_good_rule_with_enough_items_is_reported_as_provisional():
    result = correct_datasets_precision(
        calibration_docs(60), calibration_docs(20, misses=1, offset=100), [(8, 10)] * 5
    )
    assert result.reported and result.reasons == () and result.level == "provisional"
    assert (result.positives, result.negatives) == (60, 60)
    assert result.se == pytest.approx(0.95) and result.sp == pytest.approx(0.95)
    assert result.estimate == pytest.approx((0.8 + 0.95 - 1) / 0.9)
    assert result.interval is not None and 0 <= result.interval[0] <= result.interval[1] <= 1


def test_too_few_items_or_a_weak_rule_is_never_reported():
    few = correct_datasets_precision(
        calibration_docs(20), calibration_docs(10, offset=100), [(8, 10)] * 5
    )
    assert not few.reported and few.estimate is None
    assert any("too few" in r for r in few.reasons)

    weak = correct_datasets_precision(
        calibration_docs(60, misses=20), calibration_docs(20, misses=7, offset=100), [(8, 10)] * 5
    )
    assert not weak.reported and any("Youden" in r for r in weak.reasons)


def test_a_held_out_check_that_disagrees_blocks_the_estimate():
    result = correct_datasets_precision(
        calibration_docs(60), calibration_docs(20, misses=10, offset=100), [(8, 10)] * 5
    )
    assert not result.reported and any("held-out" in r for r in result.reasons)


# -------------------------------------------------------------------- extraction


async def test_extracting_documents_records_results_spend_and_replies(tmp_path: Path):
    root = tmp_path / "eval"
    docs = [DOC, Document("d2", "Another Title", " ".join(ABSTRACT[:40]), DOC.gold)]
    summary = await extract_documents(
        docs[:1], docs[1:], run_id="scirex", settings=settings(), provider=QuotingModel(), root=root
    )
    assert summary["delivered"] == 2 and summary["requests"] == 2 and summary["error"] is None

    scored = load_scored("scirex", docs, root=root)
    assert [s.doc.doc_id for s in scored] == ["d1", "d2"]
    assert all(s.shown and all(c.quotes for c in s.shown) for s in scored)
    (entry,) = SpendLedger(root / "spend.json").entries()
    assert entry["stage"] == "scirex" and entry["known_inr"] > 0 and entry["unknown_requests"] == 0
    assert list((root / "runs" / "scirex" / "replies").rglob("*.json"))


async def test_extraction_refuses_to_start_without_budget_or_rate(tmp_path: Path):
    root = tmp_path / "eval"
    spend = SpendLedger(root / "spend.json", cap_inr=1.0)
    spend.add(
        {
            "run_id": "x",
            "topic_id": "x",
            "stage": "extract",
            "job_id": "j",
            "known_inr": 1.0,
            "unknown_worst_inr": 0.0,
            "unknown_requests": 0,
            "recorded_at": "t",
        }
    )
    with pytest.raises(EvalSafetyError, match="no budget left"):
        await extract_documents(
            [DOC],
            [],
            run_id="s1",
            settings=settings(),
            provider=QuotingModel(),
            root=root,
            cap_inr=1.0,
        )
    with pytest.raises(EvalSafetyError, match="USD_TO_INR"):
        await extract_documents(
            [DOC],
            [],
            run_id="s2",
            settings=settings(usd_to_inr=None),
            provider=QuotingModel(),
            root=root,
        )


def test_unusable_insights_show_nothing():
    from app.extraction.grounding import GroundedInsight

    empty = GroundedInsight(
        paper_type="method", confidence=0.5, claims_returned=0, claims_dropped=0
    )
    assert shown_from(empty) == ()
    # Over half dropped: unusable, so even the claim that survived is not shown.
    mostly_dropped = GroundedInsight(
        paper_type="method",
        confidence=0.5,
        claims_returned=3,
        claims_dropped=2,
        problem="A kept claim",
        dropped_fields=("contributions[0]", "contributions[1]"),
    )
    assert not mostly_dropped.usable and shown_from(mostly_dropped) == ()
    usable = GroundedInsight(
        paper_type="method", confidence=0.5, claims_returned=1, claims_dropped=0, problem="Kept"
    )
    assert [c.text for c in shown_from(usable)] == ["Kept"]
