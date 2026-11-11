"""The automatic evaluation metrics (protocol sections 6 and 12), on synthetic topics."""

from __future__ import annotations

from typing import Any

import pytest
from eval.insight_metrics import (
    PER_TOPIC,
    PaperRecord,
    ShownClaim,
    TopicRecord,
    adds_content,
    cold_cost_estimate,
    cost_range,
    cue_parts,
    drop_rates_by_field,
    has_evaluation_cue,
    judge,
    known_item,
    lexical_drift,
    metric_rows,
    number_mismatch,
    pooled,
    produced_map,
)


def paper(pid: str = "p", **overrides: Any) -> PaperRecord:
    values: dict[str, Any] = {
        "paper_id": pid,
        "title": "Sparse retrieval",
        "abstract": "We evaluate sparse retrieval on Natural Questions.",
        "source": "new",
        "status": "ok",
        "returned": 4,
        "kept": 4,
        "shown": (
            ShownClaim(
                "datasets",
                "Natural Questions",
                ("We evaluate sparse retrieval on Natural Questions",),
            ),
        ),
    }
    values.update(overrides)
    return PaperRecord(**values)


def topic(tid: str = "t", **overrides: Any) -> TopicRecord:
    values: dict[str, Any] = {
        "topic_id": tid,
        "kind": "seed",
        "category": "cs.CL",
        "expected": None,
        "error": None,
        "papers": (paper(),),
    }
    values.update(overrides)
    return TopicRecord(**values)


# ----------------------------------------------------------------------- bootstrap


def test_pooled_is_the_ratio_of_sums_with_an_interval_around_it():
    e = pooled([(9, 10), (1, 10), (5, 10)])
    assert e.value == pytest.approx(0.5) and e.topics == 3
    assert e.low is not None and e.high is not None
    assert e.low < 0.5 < e.high  # the topics disagree, so the interval is wide
    assert pooled([(9, 10), (1, 10), (5, 10)]) == e  # fixed seed: reproducible


def test_resampling_whole_topics_widens_the_interval_when_topics_differ():
    agree = pooled([(5, 10)] * 6)
    disagree = pooled([(10, 10), (0, 10)] * 3)
    assert agree.value == disagree.value == pytest.approx(0.5)
    assert agree.low == agree.high == pytest.approx(0.5)
    assert disagree.high - disagree.low > 0.3  # type: ignore[operator]


def test_pooled_with_no_denominator_is_not_a_number():
    assert pooled([]).value is None
    assert pooled([(0, 0), (0, 0)]).value is None


# ---------------------------------------------------------------- what counts where


def test_per_paper_metrics_count_each_paper_once_where_it_was_sent():
    t = topic(
        papers=(
            paper("a", status="failed", returned=0, kept=0, shown=()),
            paper("b", repaired=True),
            paper("c", source="cached", returned=5, kept=1),  # extracted by another topic
            paper("d", source="transport_failed", status=None, returned=0, kept=0, shown=()),
            paper("e", source="skipped_budget", status=None, returned=0, kept=0, shown=()),
        )
    )
    assert PER_TOPIC["extraction_failure_rate"](t) == (1, 3)  # sent: a, b, d
    assert PER_TOPIC["repair_rate"](t) == (1, 3)
    assert PER_TOPIC["incompleteness_rate"](t) == (3, 5)  # a, d, e
    assert PER_TOPIC["budget_skip_rate"](t) == (1, 5)
    assert PER_TOPIC["groundedness"](t) == (4, 4)  # only b was new and answered


def test_groundedness_and_drop_rates_use_returned_and_kept_claims():
    t = topic(
        papers=(
            paper(
                returned=10,
                kept=7,
                returned_by_field={"contributions": 4, "datasets": 6},
                dropped_by_field={"contributions": 2, "datasets": 1},
            ),
        )
    )
    assert PER_TOPIC["groundedness"](t) == (7, 10)
    rates = drop_rates_by_field([t])
    assert rates["contributions"].value == pytest.approx(0.5)
    assert rates["datasets"].value == pytest.approx(1 / 6)


def test_yield_counts_only_shown_claims():
    shown = (
        ShownClaim("method_name", "SparseRAG", ("SparseRAG",)),
        ShownClaim("tasks", "question answering", ("open-domain question answering is hard",)),
    )
    t = topic(papers=(paper(shown=shown), paper("u", status="unusable", shown=())))
    assert PER_TOPIC["shown_claims_per_paper"](t) == (2, 2)
    assert PER_TOPIC["has_method_name"](t) == (1, 2)
    assert PER_TOPIC["has_dataset"](t) == (0, 2)
    assert PER_TOPIC["empty_or_unusable"](t) == (1, 2)


# --------------------------------------------------------------------- diagnostics


def test_content_word_excess_ignores_inflection_and_stop_words():
    quote = ("SparseRAG improves exact match while reducing retrieval latency",)
    assert not adds_content(
        ShownClaim("contributions", "Improved exact match and reduced latency", quote)
    )
    assert adds_content(
        ShownClaim("contributions", "Improved exact match on every benchmark", quote)
    )


def test_a_number_missing_from_the_quotes_is_flagged():
    quote = ("improves exact match by 2.1 points",)
    assert not number_mismatch(ShownClaim("contributions", "Exact match up 2.1 points", quote))
    assert number_mismatch(ShownClaim("contributions", "Exact match up 3.1 points", quote))


@pytest.mark.parametrize(
    ("quote", "cue"),
    [
        ("We evaluate our model on SQuAD and TriviaQA", True),
        ("Experiments on GLUE show consistent gains", True),
        ("It achieves 91.2 on ImageNet", True),
        ("New results on the MMLU benchmarks", True),
        ("SQuAD is a widely used reading comprehension dataset", False),
        ("Prior work collected the ImageNet images", False),
    ],
)
def test_evaluation_cues(quote: str, cue: bool):
    assert has_evaluation_cue(quote) is cue


def test_role_cue_flag_rate_counts_new_dataset_items_without_a_cue():
    items = (
        ShownClaim("datasets", "SQuAD", ("We evaluate our model on SQuAD and TriviaQA",)),
        ShownClaim("datasets", "ImageNet", ("Prior work collected the ImageNet images",)),
    )
    assert PER_TOPIC["role_cue_flag_rate"](topic(papers=(paper(shown=items),))) == (1, 2)


def test_lexical_drift_is_a_whole_phrase_check():
    p = paper(title="Dense passage retrieval", abstract="We study open-domain question answering.")
    assert not lexical_drift(p, ["dense passage retrieval"])
    assert lexical_drift(p, ["retrieval augmented generation", "RAG"])
    assert PER_TOPIC["lexical_drift"](topic(papers=(p,), query_variants=("RAG",))) == (1, 1)
    assert PER_TOPIC["lexical_drift"](topic(papers=(p,))) == (0, 0)  # no variants: not measured


# ----------------------------------------------------------------- topic-level


def test_cost_range_and_the_cold_estimate():
    t = topic(
        papers=(paper("a"), paper("b"), paper("c", source="cached")),
        cost_known_inr=2.0,
        cost_unknown_worst_inr=0.4,
    )
    assert cost_range(t) == (2.0, 2.4)
    assert cold_cost_estimate(t) == pytest.approx(2.4 * 3 / 2)  # the cached paper priced in
    assert cold_cost_estimate(topic(papers=(paper(source="cached"),))) is None


def test_known_item_and_confident_maps():
    t = topic(papers=(paper("x"), paper("seed")), pool_ids=("x", "seed"), seed_paper_id="seed")
    assert known_item(t) == (True, 2)
    assert known_item(topic(pool_ids=("x",), seed_paper_id="seed")) == (False, None)
    assert known_item(topic()) is None
    assert produced_map(t) and not produced_map(topic(error="ExtractError"))
    assert not produced_map(topic(papers=(paper(status="unusable", shown=()),)))


def test_the_worst_kind_respects_which_direction_is_better():
    good = topic("a", kind="seed", papers=(paper(returned=10, kept=10),))
    poor = topic("b", kind="broad", papers=(paper(returned=10, kept=5),))
    rows = {r.name: r for r in metric_rows([good, poor])}
    assert rows["groundedness"].worst_kind == "broad"  # lower groundedness is worse
    failing = topic(
        "c", kind="ambiguous", papers=(paper(status="failed", shown=(), kept=0, returned=0),)
    )
    rows = {r.name: r for r in metric_rows([good, failing])}
    assert rows["extraction_failure_rate"].worst_kind == "ambiguous"  # higher failure is worse


# --------------------------------------------------------------------- judgements


def verdicts(topics: list[TopicRecord]) -> dict[str, str]:
    return {j.target: j.verdict for j in judge(topics)}


def test_groundedness_verdicts_follow_the_interval():
    sure = [topic(str(i), papers=(paper(returned=100, kept=99),)) for i in range(5)]
    assert verdicts(sure)["groundedness >= 0.95"] == "met (with confidence)"
    mixed = [
        topic("a", papers=(paper(returned=100, kept=100),)),
        topic("b", papers=(paper(returned=100, kept=91),)),
    ]
    assert verdicts(mixed)["groundedness >= 0.95"] == "met (point estimate only)"
    low = [topic(str(i), papers=(paper(returned=100, kept=80),)) for i in range(3)]
    assert verdicts(low)["groundedness >= 0.95"] == "missed"


def test_cost_verdict_uses_the_worst_of_upper_and_cold_estimates():
    cheap = [topic(str(i), cost_known_inr=3.0) for i in range(3)]
    assert verdicts(cheap)["cost <= INR 15 per topic"] == "met (with confidence)"
    one_dear = [*cheap, topic("dear", cost_known_inr=12.0, cost_unknown_worst_inr=5.0)]
    assert verdicts(one_dear)["cost <= INR 15 per topic"] == "met (point estimate only)"
    cached_heavy = topic(
        "c",
        papers=(paper("a"), *(paper(str(i), source="cached") for i in range(9))),
        cost_known_inr=2.0,
    )
    detail = {j.target: j.detail for j in judge([cached_heavy])}["cost <= INR 15 per topic"]
    assert "20.00" in detail  # INR 2 for 1 sent paper -> INR 20 for 10 when cold


def test_rerun_and_latency_verdicts():
    clean = [topic(str(i), rerun_requests=0, extract_seconds=40.0) for i in range(4)]
    v = verdicts(clean)
    assert v["re-run makes 0 calls"] == "met (with confidence)"
    assert v["<= 90 s for 40 papers (extraction)"] == "met (with confidence)"
    leaky = [*clean, topic("x", rerun_requests=2, extract_seconds=200.0)]
    v = verdicts(leaky)
    assert v["re-run makes 0 calls"] == "missed"
    assert v["<= 90 s for 40 papers (extraction)"] == "met (point estimate only)"


def test_nothing_measured_is_never_reported_as_met():
    v = verdicts([topic(error="FatalProviderError", papers=())])
    assert set(v.values()) == {"not measured"}


def test_cue_parts_count_datasets_from_new_extractions_on_in_scope_topics():
    no_cue = ShownClaim("datasets", "ImageNet", ("We train our model on ImageNet images",))
    topics = [
        topic("a", papers=(paper(), paper("q", shown=(no_cue,)))),  # 1 of 2 cued
        topic("b", papers=(paper(source="cached"),)),  # cached only: no parts
        topic("c", kind="nonsense"),  # out of scope
    ]
    assert cue_parts(topics) == [(1.0, 2.0)]
