"""Phase 5 scorer (protocol sections 3, 4.7, 4.8, 5, 6, 8, 10) against a stub of the resolver
contract. The stub is not the application's merger; it only behaves as the contract says."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import eval.merge_eval as merge_eval
import pytest
from eval.concept_pairs import Item, Pair, Unit, cross_kind_traps
from eval.insight_metrics import Estimate
from eval.merge_eval import (
    GRID,
    ContractError,
    PendingDecision,
    SweepPoint,
    acronym_report,
    concentration,
    development_keys,
    embedding_cross_kind_merges,
    macro_precision,
    node_purity_rate,
    per_label_precision,
    precision,
    primary_mode,
    recall,
    resolve_topics,
    scico_test_report,
    scirex_report,
    score_pairwise,
    score_topic_batch,
    select_threshold,
    shift_indicators,
    sweep,
    unseen_only,
)


@dataclass(frozen=True)
class Res:
    key: str | None
    stage: str
    similarity: float | None = None


def norm(label: str) -> str:
    key = " ".join(label.casefold().replace("-", " ").split())
    return key[:-1] if key.endswith("s") else key


class Stub:
    """exact (normalised label, global over kinds) -> alias -> embedding (a similarity table,
    same kind only unless `kind_scoped` is False) -> new; an empty label is dropped."""

    def __init__(
        self,
        similarity: dict[frozenset[str], float] | None = None,
        aliases: dict[str, str] | None = None,
        kind_scoped: bool = True,
    ) -> None:
        self.similarity = similarity or {}
        self.aliases = aliases or {}
        self.kind_scoped = kind_scoped
        self.calls = 0

    def sim(self, a: str, b: str) -> float:
        return self.similarity.get(frozenset((a, b)), 0.0)

    def __call__(self, items: Sequence[tuple[str, str]], *, threshold: float) -> list[Res]:
        self.calls += 1
        concepts: dict[str, str] = {}
        out: list[Res] = []
        for label, kind in items:
            key = norm(label)
            if not key:
                out.append(Res(None, "dropped"))
            elif key in concepts:
                out.append(Res(key, "exact"))
            elif key in self.aliases:
                target = self.aliases[key]
                concepts.setdefault(target, kind)
                out.append(Res(target, "alias"))
            else:
                candidates = [
                    (self.sim(key, c), c)
                    for c, k in sorted(concepts.items())
                    if k == kind or not self.kind_scoped
                ]
                best = max(candidates, default=None)
                if best is not None and best[0] >= threshold:
                    out.append(Res(best[1], "embedding", best[0]))
                else:
                    concepts[key] = kind
                    out.append(Res(key, "new"))
        return out


def unit_of(labels: Sequence[str], pairs: Sequence[tuple[int, int, str, tuple[str, ...]]], **kw):
    items = tuple(Item(label, "method", label.casefold()) for label in labels)
    return Unit(
        kw.get("unit_id", "u"),
        items,
        tuple(Pair(a, b, gold, tags) for a, b, gold, tags in pairs),  # type: ignore[arg-type]
        kw.get("tags", ()),
        kw.get("variants", ()),
    )


# --------------------------------------------------------------------- decisions


def test_pairwise_counts_precision_and_recall_through_the_contract():
    stub = Stub({frozenset(("dense retrieval", "dense retriever")): 0.9})
    unit = unit_of(
        ["Dense retrieval", "dense retrievals", "dense retriever", "BM25"],
        [
            (0, 1, "positive", ()),  # exact after the stub's normaliser
            (0, 2, "negative", ("hierarchical",)),  # embedding merge, wrong
            (0, 3, "negative", ()),
            (1, 3, "positive", ()),  # missed
        ],
    )
    results = score_pairwise(stub, [unit], 0.86)
    assert [o.merged for o in results[0].outcomes] == [True, True, False, False]
    assert [o.stage for o in results[0].outcomes][:2] == ["exact", "embedding"]
    assert precision(results).value == 0.5 and recall(results).value == 0.5
    assert score_pairwise(stub, [unit], 0.95)[0].outcomes[1].merged is False


def test_pairwise_puts_the_lower_key_first_and_memoises_repeated_pairs():
    seen: list[tuple[str, ...]] = []

    def resolve(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Res]:
        seen.append(tuple(label for label, _ in items))
        return [Res("k", "new"), Res("k", "exact")]

    unit = unit_of(["b", "a"], [(0, 1, "positive", ())])
    score_pairwise(resolve, [unit, unit], 0.9)
    assert seen == [("a", "b")]


def test_a_dropped_item_is_never_merged():
    unit = unit_of(["---", " "], [(0, 1, "negative", ())])
    stub = Stub()
    assert score_pairwise(stub, [unit], 0.5)[0].outcomes[0].merged is False


def test_topic_batch_includes_chaining_that_pairwise_does_not():
    # b and c are dissimilar, but each is close to a: in one batch both join a's concept.
    stub = Stub({frozenset(("a", "b")): 0.9, frozenset(("a", "c")): 0.9})
    unit = unit_of(["a", "b", "c"], [(1, 2, "negative", ())])
    assert score_topic_batch(stub, [unit], 0.86)[0].outcomes[0].merged is True
    assert score_pairwise(stub, [unit], 0.86)[0].outcomes[0].merged is False


def test_the_contract_is_enforced():
    unit = unit_of(["a", "b"], [(0, 1, "positive", ())])
    with pytest.raises(ContractError, match="2 items"):
        score_pairwise(lambda items, *, threshold: [Res("a", "new")], [unit], 0.9)
    with pytest.raises(ContractError, match="unknown stage"):
        score_pairwise(
            lambda items, *, threshold: [Res("a", "new"), Res("a", "fuzzy")], [unit], 0.9
        )


def test_order_asymmetry_is_counted():
    def lopsided(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Res]:
        merged = items[0][0] == "a"
        return [Res("x", "new"), Res("x" if merged else "y", "embedding" if merged else "new")]

    unit = unit_of(["a", "b"], [(0, 1, "positive", ())])
    assert score_pairwise(lopsided, [unit], 0.9, check_symmetry=True)[0].asymmetric == 1


# ------------------------------------------------------------------- intervals


def test_estimates_are_seeded_and_topic_level():
    stub = Stub({frozenset(("a", "b")): 0.9})
    units = [
        unit_of(["a", "b", "c"], [(0, 1, "positive", ()), (0, 2, "negative", ())], unit_id=str(i))
        for i in range(5)
    ] + [unit_of(["a", "b"], [(0, 1, "negative", ())], unit_id="bad")]
    results = score_pairwise(stub, units, 0.86)
    first, again = precision(results), precision(results)
    assert first == again and first.topics == 6
    assert first.value == pytest.approx(5 / 6)
    assert first.low is not None and first.high is not None and first.low < first.value
    macro = macro_precision(results)
    assert macro.value == pytest.approx(5 / 6) and macro.topics == 6


# ----------------------------------------------------------------- threshold rule


def point(t: float, low: float | None) -> SweepPoint:
    estimate = Estimate(None if low is None else low + 0.02, low, None, 0, 0, 1)
    return SweepPoint(t, estimate, estimate)


def test_t_star_is_the_smallest_threshold_whose_whole_tail_qualifies():
    points = [point(0.80, 0.85), point(0.81, 0.91), point(0.82, 0.89), point(0.83, 0.92),
              point(0.84, 0.95)]  # fmt: skip
    selection = select_threshold(points)
    assert selection.threshold == 0.83 and selection.qualified  # 0.81 qualifies, 0.82 does not


def test_without_a_qualifying_threshold_the_highest_lower_bound_wins_ties_to_the_larger():
    points = [point(0.80, 0.70), point(0.81, 0.88), point(0.82, 0.88), point(0.83, None)]
    selection = select_threshold(points)
    assert selection.threshold == 0.82 and not selection.qualified
    assert selection.lower_bounds[0.83] is None


def test_the_grid_is_fixed():
    assert GRID[0] == 0.70 and GRID[-1] == 0.99 and len(GRID) == 30 and 0.86 in GRID


def test_the_primary_mode_is_topic_batch_and_is_never_guessed(monkeypatch: pytest.MonkeyPatch):
    assert merge_eval.PRIMARY_MODE == "topic_batch"  # P5-D9
    assert primary_mode() == "topic_batch"
    monkeypatch.setattr(merge_eval, "PRIMARY_MODE", None)
    with pytest.raises(PendingDecision):
        primary_mode()
    with pytest.raises(PendingDecision):
        sweep(Stub(), [], grid=(0.9,))
    monkeypatch.setattr(merge_eval, "PRIMARY_MODE", "topic_batch")
    assert primary_mode() == "topic_batch"
    assert primary_mode("pairwise") == "pairwise"


def test_the_sweep_scores_every_grid_threshold_in_the_chosen_mode():
    stub = Stub({frozenset(("a", "b")): 0.9, frozenset(("a", "c")): 0.8})
    unit = unit_of(["a", "b", "c"], [(0, 1, "positive", ()), (0, 2, "negative", ())])
    points = sweep(stub, [unit], mode="pairwise", grid=(0.75, 0.85))
    assert [p.precision.value for p in points] == [0.5, 1.0]
    assert [p.recall.value for p in points] == [1.0, 1.0]


# ------------------------------------------------------------------ reports


def test_the_scico_test_report_has_every_figure_of_section_4_8():
    stub = Stub({frozenset(("a", "b")): 0.9})
    unit = unit_of(
        ["a", "b", "c"],
        [(0, 1, "positive", ()), (0, 2, "negative", ("hierarchical",))],
        tags=("hard_20",),
        variants=((Item("A", "method", "a"), Item("a", "method", "a")),),
    )
    report = scico_test_report(stub, [unit], t_star=0.88, seen_keys=set(), mode="topic_batch")
    names = {(f.name, f.mode, f.threshold) for f in report.figures}
    for mode in ("pairwise", "topic_batch"):
        for name in (
            "merge_precision",
            "merge_recall",
            "hierarchical_false_merge_rate",
            "false_merge_rate",
            "precision_without_hierarchical",
            "macro_precision",
        ):
            assert (name, mode, 0.88) in names
        assert ("merge_precision", mode, 0.86) in names
    assert ("trivial_pair_recall", "pairwise", 0.88) in names
    assert not any(f.name.startswith("cross_kind") for f in report.figures)  # untyped data
    assert report.figures[0].mode == "topic_batch"  # the primary mode comes first
    assert len(report.shuffle_precisions) == 5 and report.asymmetric_pairs == 0
    assert report.base_rate.pairs == 2 and report.base_rate.hierarchical == 1
    assert report.hard_20[0].estimate.value == 1.0
    assert set(report.stages) == {"embedding"}


def test_scirex_report_keeps_variant_pairs_out_of_the_primary_rate():
    stub = Stub({frozenset(("imagenet 64x64", "imagenet 128x128")): 0.95})
    unit = unit_of(
        ["ImageNet 64x64", "ImageNet 128x128", "BERT"],
        [(0, 1, "negative", ("variant",)), (0, 2, "negative", ()), (1, 2, "negative", ())],
    )
    report = scirex_report(stub, [unit], t_star=0.9)
    assert report.false_merge_rate.value == 0.0 and report.false_merge_rate.denominator == 2
    assert report.variant_merge_rate.value == 1.0


def test_acronym_recall_with_and_without_conflicting_pairs():
    stub = Stub(aliases={"grpo": "group relative policy optimization"})
    unit = unit_of(
        ["GRPO", "Group Relative Policy Optimization", "RL", "Robot Learning"],
        [(0, 1, "positive", ()), (2, 3, "positive", ("conflicting",))],
    )
    report = acronym_report(stub, [unit], t_star=0.9)
    assert report.recall.value == 0.5 and report.recall_without_conflicting.value == 1.0
    assert report.stages == {"alias": 1}


def test_cross_kind_traps_catch_an_embedding_merge_across_kinds_only():
    items = (Item("SQuADNet", "method", "squadnet"), Item("SQuAD", "dataset", "squad"))
    traps = cross_kind_traps([Unit("d", items, ())])
    assert len(traps.pairs) == 1
    similar = {frozenset(("squad", "squadnet")): 0.97}
    assert embedding_cross_kind_merges(Stub(similar), traps, threshold=0.86) == []
    leaky = Stub(similar, kind_scoped=False)
    assert len(embedding_cross_kind_merges(leaky, traps, threshold=0.86)) == 1


def test_the_same_string_under_two_kinds_may_merge_exactly_by_design():
    traps = Unit(
        "t",
        (Item("BERT", "method", "bert"), Item("bert", "dataset", "bert")),
        (Pair(0, 1, "negative", ("cross_kind",)),),
    )
    assert embedding_cross_kind_merges(Stub(), traps, threshold=0.86) == []


def test_cross_kind_pairs_get_their_own_row_and_merge_only_exactly():
    items = (Item("CRF", "method", "crf"), Item("CRFs", "task", "crfs"), Item("NER", "task", "ner"))
    unit = Unit(
        "typed",
        items,
        (
            Pair(0, 1, "positive", ("cross_kind",)),  # exact after normalisation: merged
            Pair(0, 2, "negative", ("cross_kind",)),
        ),
    )
    stub = Stub({frozenset(("crf", "ner")): 0.99})  # close, but never compared across kinds
    report = scico_test_report(stub, [unit], t_star=0.9, seen_keys=set(), mode="pairwise")
    rows = {(f.name, f.mode): f.estimate for f in report.figures}
    assert rows[("cross_kind_precision", "pairwise")].value == 1.0
    assert rows[("cross_kind_recall", "topic_batch")].value == 1.0


# --------------------------------------------- node figures, concentration, unseen pairs


def three_clusters() -> Unit:
    # gold clusters: {a, b}, {c}, {d, e}; the stub puts a, b, c in one node and d, e in another
    items = tuple(Item(x, "method", x) for x in "abcde")
    gold = {frozenset("ab"), frozenset("de")}
    pairs = tuple(
        Pair(i, j, "positive" if frozenset((items[i].key, items[j].key)) in gold else "negative")
        for i in range(5)
        for j in range(i + 1, 5)
    )
    return Unit("t", items, pairs)


def test_node_purity_and_per_label_precision_count_nodes_and_labels_once():
    stub = Stub({frozenset("ab"): 0.9, frozenset("ac"): 0.9, frozenset("de"): 0.9})
    results = score_topic_batch(stub, [three_clusters()], 0.86)
    assert results[0].node_sizes == [3, 2]
    assert node_purity_rate(results).value == 0.5
    # a and b: 1 of 2 others in their cluster; c: 0 of 2; d and e: 1 of 1
    assert per_label_precision(results).value == pytest.approx((0.5 + 0.5 + 0 + 1 + 1) / 5)
    assert precision(results).value == pytest.approx(2 / 4)  # (a,b), (d,e) of 4 merged pairs


def test_node_figures_skip_nodes_without_complete_gold():
    unit = unit_of(["a", "b", "c"], [(0, 1, "positive", ())])  # acronym-style: no (0,2), (1,2)
    stub = Stub({frozenset("ab"): 0.9, frozenset("ac"): 0.9})
    result = score_topic_batch(stub, [unit], 0.86)[0]
    assert result.node_sizes == [3] and result.node_pure == [] and result.label_precisions == []


def test_concentration_names_the_topics_carrying_the_merges():
    stub = Stub({frozenset("ab"): 0.9, frozenset("ac"): 0.9, frozenset("de"): 0.9})
    units = [three_clusters()] + [
        unit_of(["a", "b"], [(0, 1, "positive", ())], unit_id=f"small{i}") for i in range(6)
    ]
    figure = concentration(score_topic_batch(stub, units, 0.86))
    assert figure.merged_pairs == 4 + 6 and figure.largest_node == 3
    assert figure.top_topics[0] == "t" and figure.top_topics_share == pytest.approx(8 / 10)


def test_unseen_pairs_keep_only_pairs_with_a_key_unseen_in_development():
    stub = Stub({frozenset("ab"): 0.9})
    unit = unit_of(["a", "b", "z"], [(0, 1, "positive", ()), (0, 2, "negative", ())])
    seen = development_keys([unit_of(["a", "b"], [])])
    unseen = unseen_only(score_topic_batch(stub, [unit], 0.86), seen)
    assert [o.keys for o in unseen[0].outcomes] == [("a", "z")]
    joined = Stub({frozenset("ab"): 0.9, frozenset("az"): 0.9})  # z joins a: a wrong merge
    report = scico_test_report(joined, [unit], t_star=0.86, seen_keys=seen)
    assert report.unseen_base_rate.pairs == 1
    assert report.unseen[0].name == "merge_precision" and report.unseen[0].estimate.value == 0.0


# ------------------------------------------------------------ shift indicators (8.1)


def test_shift_indicators_profile_stages_similarities_and_nodes():
    stub = Stub({frozenset(("dense retrieval", "dense retriever")): 0.87})
    topics = [
        [
            ("Dense retrieval", "technique"),
            ("dense retrievals", "technique"),
            ("dense retriever", "technique"),
            ("SQuAD", "dataset"),
        ]
    ]
    indicators = shift_indicators(resolve_topics(stub, topics, 0.86), t_star=0.86)
    assert indicators.items == 4 and indicators.embedding_merges == 1
    assert indicators.stage_shares["new"] == 0.5 and indicators.stage_shares["exact"] == 0.25
    assert indicators.near_threshold_share == 1.0  # 0.87 is within 0.02 of 0.86
    assert indicators.node_sizes == {3: 1} and indicators.largest_node == 3
    assert indicators.in_merged_node_by_kind == {"dataset": 0.0, "technique": 1.0}


def test_an_embedding_merge_without_a_similarity_breaks_contract_c5():
    def no_similarity(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Res]:
        return [Res("k", "new"), Res("k", "embedding")]

    with pytest.raises(ContractError, match="C5"):
        shift_indicators(resolve_topics(no_similarity, [[("a", "m"), ("b", "m")]], 0.9), t_star=0.9)
    with pytest.raises(ContractError, match="C5"):
        resolve_topics(lambda items, *, threshold: [Res("k", "new", 0.5)], [[("a", "m")]], 0.9)
