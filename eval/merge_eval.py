"""Phase 5 scorer: merge decisions, the threshold sweep and `t*` rule, test figures, intervals.

Implements `docs/EVALUATION_PROTOCOL_PHASE_5.md` sections 3, 4.7, 4.8, 5, 6, 8 and 10. The merger
is reached only through the resolver contract (section 2.1):

    resolve(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Resolution]

with one `Resolution(key, stage, similarity)` per item, in order (`similarity` is the cosine to
the concept joined, for the `embedding` stage only: contract C5). A pair is merged when both keys
are not None and are equal. The evaluator never imports the implementation; the caller passes it
in (`eval/merge_run.py` binds the real one).

The primary mode is topic-batch (protocol P5-D9, decided before any data was seen). It is the
single switch `PRIMARY_MODE`; the sweep and the primary figure use it, and both modes are always
computed.
"""

from __future__ import annotations

import random
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.concept_pairs import Item, Pair, Unit, label_key  # noqa: E402
from eval.insight_metrics import BOOTSTRAP_RESAMPLES, Estimate, pooled  # noqa: E402

SEED = 20261113
GRID: tuple[float, ...] = tuple(round(0.70 + 0.01 * i, 2) for i in range(30))  # 0.70 .. 0.99
PLAN_THRESHOLD = 0.86
TARGET_PRECISION = 0.90
SHUFFLE_SEEDS = (1, 2, 3, 4, 5)
STAGES = ("exact", "alias", "embedding", "new", "dropped")

Mode = Literal["pairwise", "topic_batch"]
MODES: tuple[Mode, ...] = ("pairwise", "topic_batch")
PRIMARY_MODE: Mode | None = "topic_batch"  # P5-D9, decided 2026-11-13 before any data was seen
CONCENTRATION_TOPICS = 5  # section 4.8: share of merged pairs from the 5 topics with the most
NEAR_THRESHOLD = 0.02  # section 8.1: embedding merges within this distance of t*


class Resolution(Protocol):
    @property
    def key(self) -> str | None: ...

    @property
    def stage(self) -> str: ...

    @property
    def similarity(self) -> float | None: ...


Resolver = Callable[..., Sequence[Resolution]]


class PendingDecision(RuntimeError):
    """A choice the protocol leaves to the owner has not been made yet."""


class ContractError(RuntimeError):
    """The resolver broke the contract (wrong length, unknown stage, nondeterminism)."""


def primary_mode(mode: Mode | None = None) -> Mode:
    chosen = mode if mode is not None else PRIMARY_MODE
    if chosen is None:
        raise PendingDecision(
            "the primary mode (pairwise or topic_batch) is the owner's decision (P5-D9) and "
            "has not been recorded"
        )
    return chosen


# ------------------------------------------------------------------------ decisions


@dataclass(frozen=True)
class Outcome:
    gold: str
    tags: tuple[str, ...]
    merged: bool
    stage: str | None = None  # pairwise only: the stage of the item that joined the other
    keys: tuple[str, str] = ("", "")  # the two label keys (for the unseen-pair figures)


@dataclass
class UnitResult:
    unit_id: str
    tags: tuple[str, ...]
    outcomes: list[Outcome] = field(default_factory=list)
    variant_outcomes: list[bool] = field(default_factory=list)  # trivial-pair recall
    asymmetric: int = 0  # pairwise: decisions that change when the order is swapped
    # Topic-batch only. A merged node is two or more items with one concept key; its figures
    # are computed only when the unit has a gold pair for every two items in the node.
    node_sizes: list[int] = field(default_factory=list)
    node_pure: list[bool] = field(default_factory=list)
    label_precisions: list[float] = field(default_factory=list)


def _call(resolve: Resolver, items: Sequence[Item], threshold: float) -> list[Resolution]:
    result = list(resolve([(i.label, i.kind) for i in items], threshold=threshold))
    if len(result) != len(items):
        raise ContractError(f"resolver returned {len(result)} results for {len(items)} items")
    for r in result:
        if r.stage not in STAGES:
            raise ContractError(f"unknown stage {r.stage!r}")
        if r.stage != "embedding" and getattr(r, "similarity", None) is not None:
            raise ContractError(f"a similarity at stage {r.stage!r} (contract C5: embedding only)")
    return result


def _same(a: Resolution, b: Resolution) -> bool:
    return a.key is not None and a.key == b.key


def ordered(unit: Unit, pair: Pair) -> tuple[Item, Item]:
    """Pairwise mode's order (section 3): the item whose key sorts first comes first."""
    a, b = unit.items[pair.a], unit.items[pair.b]
    return (a, b) if a.key <= b.key else (b, a)


class _Memo:
    """Pairwise calls repeat across topics; the contract makes them deterministic."""

    def __init__(self, resolve: Resolver, threshold: float) -> None:
        self.resolve, self.threshold = resolve, threshold
        self.cache: dict[tuple[Item, Item], tuple[bool, str | None]] = {}

    def __call__(self, first: Item, second: Item) -> tuple[bool, str | None]:
        if (first, second) not in self.cache:
            r = _call(self.resolve, (first, second), self.threshold)
            merged = _same(r[0], r[1])
            self.cache[(first, second)] = (merged, str(r[1].stage) if merged else None)
        return self.cache[(first, second)]


def score_pairwise(
    resolve: Resolver, units: Sequence[Unit], threshold: float, *, check_symmetry: bool = False
) -> list[UnitResult]:
    memo = _Memo(resolve, threshold)
    results = []
    for unit in units:
        result = UnitResult(unit.unit_id, unit.tags)
        for pair in unit.pairs:
            first, second = ordered(unit, pair)
            merged, stage = memo(first, second)
            result.outcomes.append(
                Outcome(pair.gold, pair.tags, merged, stage, (first.key, second.key))
            )
            if check_symmetry and memo(second, first)[0] != merged:
                result.asymmetric += 1
        result.variant_outcomes = [memo(a, b)[0] for a, b in unit.variants]
        results.append(result)
    return results


def score_topic_batch(
    resolve: Resolver, units: Sequence[Unit], threshold: float, *, shuffle_seed: int | None = None
) -> list[UnitResult]:
    """All of a unit's items in one call, in the unit's order (or shuffled with one seeded
    generator across units, for the order-sensitivity diagnostic)."""
    rng = random.Random(shuffle_seed) if shuffle_seed is not None else None
    results = []
    for unit in units:
        order = list(range(len(unit.items)))
        if rng is not None:
            rng.shuffle(order)
        resolved = _call(resolve, [unit.items[i] for i in order], threshold) if order else []
        by_item = {index: resolved[position] for position, index in enumerate(order)}
        result = UnitResult(unit.unit_id, unit.tags)
        gold: dict[tuple[int, int], Pair] = {}
        for pair in unit.pairs:
            merged = _same(by_item[pair.a], by_item[pair.b])
            keys = (unit.items[pair.a].key, unit.items[pair.b].key)
            result.outcomes.append(Outcome(pair.gold, pair.tags, merged, None, keys))
            gold[(pair.a, pair.b)] = pair
        _nodes(result, by_item, gold)
        results.append(result)
    return results


def _nodes(
    result: UnitResult, by_item: dict[int, Resolution], gold: dict[tuple[int, int], Pair]
) -> None:
    """Section 3: merged nodes, their purity and per-label precision."""
    members: dict[str, list[int]] = {}
    for index in sorted(by_item):
        key = by_item[index].key
        if key is not None:
            members.setdefault(key, []).append(index)
    for node in (m for m in members.values() if len(m) > 1):
        same = dict.fromkeys(node, 0)
        complete = True
        for x, i in enumerate(node):
            for j in node[x + 1 :]:
                pair = gold.get((i, j))
                if pair is None:
                    complete = False
                elif pair.gold == "positive":
                    same[i] += 1
                    same[j] += 1
        result.node_sizes.append(len(node))
        if complete:
            result.node_pure.append(all(same[i] == len(node) - 1 for i in node))
            result.label_precisions.extend(same[i] / (len(node) - 1) for i in node)


def score(
    resolve: Resolver, units: Sequence[Unit], threshold: float, mode: Mode
) -> list[UnitResult]:
    if mode == "pairwise":
        return score_pairwise(resolve, units, threshold)
    return score_topic_batch(resolve, units, threshold)


# -------------------------------------------------------------------------- figures


Part = tuple[float, float]


def _parts(
    results: Sequence[UnitResult],
    numerator: Callable[[Outcome], bool],
    denominator: Callable[[Outcome], bool],
) -> list[Part]:
    return [
        (
            float(sum(numerator(o) and denominator(o) for o in r.outcomes)),
            float(sum(denominator(o) for o in r.outcomes)),
        )
        for r in results
    ]


def _pos(o: Outcome) -> bool:
    return o.gold == "positive"


def _neg(o: Outcome) -> bool:
    return o.gold == "negative"


def _hier(o: Outcome) -> bool:
    return "hierarchical" in o.tags


def _variant(o: Outcome) -> bool:
    return "variant" in o.tags


def _merged(o: Outcome) -> bool:
    return o.merged


def precision(results: Sequence[UnitResult], *, seed: int = SEED) -> Estimate:
    return pooled(_parts(results, _pos, _merged), seed=seed)


def recall(results: Sequence[UnitResult], *, seed: int = SEED) -> Estimate:
    return pooled(_parts(results, _merged, _pos), seed=seed)


def false_merge_rate(
    results: Sequence[UnitResult],
    *,
    where: Callable[[Outcome], bool] = _neg,
    seed: int = SEED,
) -> Estimate:
    return pooled(_parts(results, _merged, lambda o: _neg(o) and where(o)), seed=seed)


def precision_without_hierarchical(results: Sequence[UnitResult], *, seed: int = SEED) -> Estimate:
    return pooled(_parts(results, _pos, lambda o: o.merged and not _hier(o)), seed=seed)


def macro_precision(results: Sequence[UnitResult], *, seed: int = SEED) -> Estimate:
    """Mean of per-unit precision over units with at least one merge, with a unit bootstrap."""
    values = []
    merged_total = positive_total = 0.0
    for num, den in _parts(results, _pos, _merged):
        if den:
            values.append(num / den)
            merged_total, positive_total = merged_total + den, positive_total + num
    if not values:
        return Estimate(None, None, None, positive_total, merged_total, 0)
    array = np.array(values)
    rng = np.random.default_rng(seed)
    means = array[rng.integers(0, len(array), size=(BOOTSTRAP_RESAMPLES, len(array)))].mean(axis=1)
    return Estimate(
        float(array.mean()),
        float(np.quantile(means, 0.025)),
        float(np.quantile(means, 0.975)),
        positive_total,
        merged_total,
        len(values),
    )


def trivial_pair_recall(results: Sequence[UnitResult], *, seed: int = SEED) -> Estimate:
    parts = [(float(sum(r.variant_outcomes)), float(len(r.variant_outcomes))) for r in results]
    return pooled(parts, seed=seed)


def by_stage(results: Sequence[UnitResult], *, seed: int = SEED) -> dict[str, Estimate]:
    """Pairwise: each stage's merges and their precision (the estimate's denominator is the
    number of merges the stage made)."""

    def made_by(stage: str) -> Callable[[Outcome], bool]:
        return lambda o: o.stage == stage

    stages = sorted({o.stage for r in results for o in r.outcomes if o.stage})
    return {stage: pooled(_parts(results, _pos, made_by(stage)), seed=seed) for stage in stages}


def node_purity_rate(results: Sequence[UnitResult], *, seed: int = SEED) -> Estimate:
    """Pure merged nodes ÷ merged nodes, pooled over topics (topic-batch)."""
    parts = [(float(sum(r.node_pure)), float(len(r.node_pure))) for r in results]
    return pooled(parts, seed=seed)


def per_label_precision(results: Sequence[UnitResult], *, seed: int = SEED) -> Estimate:
    """Mean over merged keys of the share of their node in their own gold cluster (B-cubed
    precision over merged keys only), pooled over topics (topic-batch)."""
    parts = [(float(sum(r.label_precisions)), float(len(r.label_precisions))) for r in results]
    return pooled(parts, seed=seed)


@dataclass(frozen=True)
class Concentration:
    """Section 4.8, diagnostic: how far the pooled figure rests on a few topics."""

    merged_pairs: int
    top_topics_share: float | None  # share of merged pairs from the top `CONCENTRATION_TOPICS`
    top_topics: tuple[str, ...]
    largest_node: int


def concentration(results: Sequence[UnitResult]) -> Concentration:
    counts = sorted(
        ((sum(o.merged for o in r.outcomes), r.unit_id) for r in results), key=lambda c: -c[0]
    )
    total = sum(c for c, _ in counts)
    top = counts[:CONCENTRATION_TOPICS]
    return Concentration(
        total,
        sum(c for c, _ in top) / total if total else None,
        tuple(u for c, u in top if c),
        max((s for r in results for s in r.node_sizes), default=0),
    )


def unseen_only(results: Sequence[UnitResult], development_keys: set[str]) -> list[UnitResult]:
    """Section 4.8: test pairs with at least one label key that occurs in no development topic
    (the leakage check of P5-D13)."""
    return only(
        results, lambda o: o.keys[0] not in development_keys or o.keys[1] not in development_keys
    )


def development_keys(units: Sequence[Unit]) -> set[str]:
    return {item.key for unit in units for item in unit.items}


def subgroup(results: Sequence[UnitResult], tag: str) -> list[UnitResult]:
    return [r for r in results if tag in r.tags]


def _cross_kind(o: Outcome) -> bool:
    return "cross_kind" in o.tags


def only(results: Sequence[UnitResult], keep: Callable[[Outcome], bool]) -> list[UnitResult]:
    """The same units restricted to some pairs (units keep their place for the bootstrap)."""
    return [
        UnitResult(
            r.unit_id,
            r.tags,
            [o for o in r.outcomes if keep(o)],
            r.variant_outcomes,
            r.asymmetric,
            r.node_sizes,
            r.node_pure,
            r.label_precisions,
        )
        for r in results
    ]


@dataclass(frozen=True)
class BaseRate:
    units: int
    pairs: int
    positives: int
    negatives: int
    hierarchical: int
    cross_kind: int


def base_rate(results: Sequence[UnitResult]) -> BaseRate:
    outcomes = [o for r in results for o in r.outcomes]
    return BaseRate(
        len(results),
        len(outcomes),
        sum(map(_pos, outcomes)),
        sum(map(_neg, outcomes)),
        sum(map(_hier, outcomes)),
        sum("cross_kind" in o.tags for o in outcomes),
    )


# ---------------------------------------------------------------- sweep and t* (4.7)


@dataclass(frozen=True)
class SweepPoint:
    threshold: float
    precision: Estimate
    recall: Estimate


def sweep(
    resolve: Resolver,
    units: Sequence[Unit],
    *,
    mode: Mode | None = None,
    grid: Sequence[float] = GRID,
    seed: int = SEED,
) -> list[SweepPoint]:
    """Development precision and recall at every grid threshold, in the primary mode."""
    chosen = primary_mode(mode)
    points = []
    for threshold in grid:
        results = score(resolve, units, threshold, chosen)
        points.append(
            SweepPoint(threshold, precision(results, seed=seed), recall(results, seed=seed))
        )
    return points


@dataclass(frozen=True)
class Selection:
    threshold: float
    qualified: bool  # False: no grid threshold qualified; the target was missed on development
    lower_bounds: dict[float, float | None]


def select_threshold(points: Sequence[SweepPoint], target: float = TARGET_PRECISION) -> Selection:
    """Section 4.7's rule: the smallest grid threshold such that it and every larger one have
    a development precision lower bound of at least `target`. If none qualifies, the threshold
    with the highest lower bound (ties: the larger). An undefined bound (no merges) never
    qualifies."""
    ordered_points = sorted(points, key=lambda p: p.threshold)
    lows = {p.threshold: p.precision.low for p in ordered_points}

    def qualifies(p: SweepPoint) -> bool:
        return p.precision.low is not None and p.precision.low >= target

    chosen: float | None = None
    for p in reversed(ordered_points):
        if not qualifies(p):
            break
        chosen = p.threshold
    if chosen is not None:
        return Selection(chosen, True, lows)
    best = max(
        ordered_points,
        key=lambda p: (p.precision.low if p.precision.low is not None else -1.0, p.threshold),
    )
    return Selection(best.threshold, False, lows)


# -------------------------------------------------------------- test figures (4.8)


@dataclass(frozen=True)
class Figure:
    name: str
    mode: str
    threshold: float
    estimate: Estimate


@dataclass(frozen=True)
class SciCoReport:
    primary_mode: Mode
    t_star: float
    figures: tuple[Figure, ...]
    shuffle_precisions: tuple[float | None, ...]
    stages: dict[str, Estimate]
    asymmetric_pairs: int
    base_rate: BaseRate
    hard_20: tuple[Figure, ...]
    concentration: Concentration
    unseen: tuple[Figure, ...]
    unseen_base_rate: BaseRate


def scico_test_report(
    resolve: Resolver,
    units: Sequence[Unit],
    *,
    t_star: float,
    seen_keys: set[str],
    mode: Mode | None = None,
    seed: int = SEED,
) -> SciCoReport:
    """Every figure of section 4.8, at `t*` (and the precision and recall at 0.86). Scored once:
    the caller runs this a single time on the frozen test pairs. `seen_keys` are the label keys
    of the development topics (`development_keys`)."""
    chosen = primary_mode(mode)
    pairwise = score_pairwise(resolve, units, t_star, check_symmetry=True)
    batch = score_topic_batch(resolve, units, t_star)
    by_mode = {"pairwise": pairwise, "topic_batch": batch}
    plan = {
        "pairwise": score_pairwise(resolve, units, PLAN_THRESHOLD),
        "topic_batch": score_topic_batch(resolve, units, PLAN_THRESHOLD),
    }
    figures: list[Figure] = []
    for mode_name in (chosen, *(m for m in MODES if m != chosen)):
        results = by_mode[mode_name]
        figures += [
            Figure("merge_precision", mode_name, t_star, precision(results, seed=seed)),
            Figure("merge_recall", mode_name, t_star, recall(results, seed=seed)),
            Figure(
                "hierarchical_false_merge_rate",
                mode_name,
                t_star,
                false_merge_rate(results, where=_hier, seed=seed),
            ),
            Figure("false_merge_rate", mode_name, t_star, false_merge_rate(results, seed=seed)),
            Figure(
                "precision_without_hierarchical",
                mode_name,
                t_star,
                precision_without_hierarchical(results, seed=seed),
            ),
            Figure("macro_precision", mode_name, t_star, macro_precision(results, seed=seed)),
            Figure(
                "merge_precision", mode_name, PLAN_THRESHOLD, precision(plan[mode_name], seed=seed)
            ),
            Figure("merge_recall", mode_name, PLAN_THRESHOLD, recall(plan[mode_name], seed=seed)),
        ]
        cross = only(results, _cross_kind)
        if base_rate(cross).pairs:  # only when the data carries mention types
            figures += [
                Figure("cross_kind_precision", mode_name, t_star, precision(cross, seed=seed)),
                Figure("cross_kind_recall", mode_name, t_star, recall(cross, seed=seed)),
            ]
    figures.append(
        Figure("trivial_pair_recall", "pairwise", t_star, trivial_pair_recall(pairwise, seed=seed))
    )
    shuffles = tuple(
        precision(score_topic_batch(resolve, units, t_star, shuffle_seed=s), seed=seed).value
        for s in SHUFFLE_SEEDS
    )
    figures += [
        Figure("node_purity_rate", "topic_batch", t_star, node_purity_rate(batch, seed=seed)),
        Figure("per_label_precision", "topic_batch", t_star, per_label_precision(batch, seed=seed)),
    ]
    hard = subgroup(by_mode[chosen], "hard_20")
    hard_figures = (
        Figure("merge_precision", chosen, t_star, precision(hard, seed=seed)),
        Figure("merge_recall", chosen, t_star, recall(hard, seed=seed)),
    )
    unseen = unseen_only(by_mode[chosen], seen_keys)
    unseen_figures = (
        Figure("merge_precision", chosen, t_star, precision(unseen, seed=seed)),
        Figure("merge_recall", chosen, t_star, recall(unseen, seed=seed)),
        Figure(
            "hierarchical_false_merge_rate",
            chosen,
            t_star,
            false_merge_rate(unseen, where=_hier, seed=seed),
        ),
    )
    return SciCoReport(
        chosen,
        t_star,
        tuple(figures),
        shuffles,
        by_stage(pairwise, seed=seed),
        sum(r.asymmetric for r in pairwise),
        base_rate(pairwise),
        hard_figures,
        concentration(batch),
        unseen_figures,
        base_rate(unseen),
    )


@dataclass(frozen=True)
class ScirexReport:
    false_merge_rate: Estimate  # variant pairs excluded
    variant_merge_rate: Estimate
    stages: dict[str, Estimate]  # the denominators are merges; every pair is negative
    base_rate: BaseRate


def scirex_report(
    resolve: Resolver, units: Sequence[Unit], *, t_star: float, seed: int = SEED
) -> ScirexReport:
    """Section 5: pairwise false-merge rate, document-level bootstrap, variants separate."""
    results = score_pairwise(resolve, units, t_star)
    return ScirexReport(
        false_merge_rate(results, where=lambda o: not _variant(o), seed=seed),
        false_merge_rate(results, where=_variant, seed=seed),
        by_stage(results, seed=seed),
        base_rate(results),
    )


@dataclass(frozen=True)
class AcronymReport:
    recall: Estimate
    recall_without_conflicting: Estimate
    stages: dict[str, int]


def acronym_report(
    resolve: Resolver, units: Sequence[Unit], *, t_star: float, seed: int = SEED
) -> AcronymReport:
    """Section 6: diagnostic recall on author-defined acronym pairs, pairwise only."""
    results = score_pairwise(resolve, units, t_star)
    stages = Counter(o.stage for r in results for o in r.outcomes if o.stage)
    clean = only(results, lambda o: "conflicting" not in o.tags)
    return AcronymReport(recall(results, seed=seed), recall(clean, seed=seed), dict(stages))


def embedding_cross_kind_merges(
    resolve: Resolver, traps: Unit, *, threshold: float
) -> list[tuple[Item, Item]]:
    """Section 8: cross-kind pairs merged at the embedding stage. Expected: none. Merges at
    the exact or alias stage are allowed by design (one concept per normalised label)."""
    memo = _Memo(resolve, threshold)
    found = []
    for pair in traps.pairs:
        first, second = ordered(traps, pair)
        merged, stage = memo(first, second)
        if merged and stage == "embedding":
            found.append((first, second))
    return found


# ------------------------------------------------------- shift indicators (8.1)


Batch = tuple[Sequence[tuple[str, str]], Sequence[Resolution]]


def resolve_topics(
    resolve: Resolver, topics: Sequence[Sequence[tuple[str, str]]], threshold: float
) -> list[Batch]:
    """Topic-batch resolutions of item lists (SciCo units' items, or a `test-1` topic's
    mentions from contract C4), kept for the indicators."""
    batches: list[Batch] = []
    for items in topics:
        resolved = _call(resolve, [Item(label, kind, "") for label, kind in items], threshold)
        batches.append((items, resolved))
    return batches


@dataclass(frozen=True)
class ShiftIndicators:
    """Section 8.1 (Diagnostic). No precision is derived from these."""

    items: int
    stage_shares: dict[str, float]
    embedding_merges: int
    similarity_quartiles: tuple[float, float, float] | None
    near_threshold_share: float | None  # embedding merges within NEAR_THRESHOLD of t*
    node_sizes: dict[int, int]  # merged-node size (distinct label keys) -> number of nodes
    largest_node: int
    in_merged_node_by_kind: dict[str, float]


def shift_indicators(batches: Sequence[Batch], *, t_star: float) -> ShiftIndicators:
    """Stage shares, similarity of embedding merges, merged-node sizes and the share of items in
    a merged node by kind. Items are counted as given (a mention list may repeat a label); node
    size counts distinct label keys, so it is comparable with SciCo, whose items are keys."""
    stages: Counter[str] = Counter()
    similarities: list[float] = []
    sizes: Counter[int] = Counter()
    by_kind: dict[str, list[bool]] = {}
    total = 0
    for items, resolved in batches:
        keys_in_node: dict[str, set[str]] = {}
        for (label, _), r in zip(items, resolved, strict=True):
            if r.key is not None:
                keys_in_node.setdefault(r.key, set()).add(label_key(label))
        for size in (len(k) for k in keys_in_node.values() if len(k) > 1):
            sizes[size] += 1
        for (_, kind), r in zip(items, resolved, strict=True):
            total += 1
            stages[r.stage] += 1
            merged = r.key is not None and len(keys_in_node[r.key]) > 1
            by_kind.setdefault(kind, []).append(merged)
            if r.stage == "embedding":
                similarity = getattr(r, "similarity", None)
                if similarity is None:
                    raise ContractError("an embedding merge without a similarity (contract C5)")
                similarities.append(float(similarity))
    quartiles = (
        tuple(float(q) for q in np.quantile(similarities, (0.25, 0.5, 0.75)))
        if similarities
        else None
    )
    near = (
        sum(abs(s - t_star) <= NEAR_THRESHOLD for s in similarities) / len(similarities)
        if similarities
        else None
    )
    return ShiftIndicators(
        total,
        {s: stages[s] / total for s in STAGES} if total else {},
        len(similarities),
        quartiles,  # type: ignore[arg-type]
        near,
        dict(sorted(sizes.items())),
        max(sizes, default=0),
        {k: sum(v) / len(v) for k, v in sorted(by_kind.items())},
    )


@dataclass(frozen=True)
class CrossKindEmbeddingMerge:
    batch: int
    label: str
    kind: str
    concept_key: str
    creator_kind: str | None  # None: the concept's creating item is not in the batch


def embedding_merges_across_kind(batches: Sequence[Batch]) -> list[CrossKindEmbeddingMerge]:
    """Section 8 on real graphs: items resolved at the `embedding` stage whose kind differs
    from the kind of the item that created the concept (its first item at stage `new` or
    `alias`). Expected: none. An embedding merge into a concept with no creating item in the
    batch cannot be checked and is reported with `creator_kind` None."""
    found: list[CrossKindEmbeddingMerge] = []
    for number, (items, resolved) in enumerate(batches):
        creator: dict[str, str] = {}
        for (label, kind), r in zip(items, resolved, strict=True):
            if r.key is None:
                continue
            if r.stage in ("new", "alias"):
                creator.setdefault(r.key, str(kind))
            elif r.stage == "embedding" and creator.get(r.key) != str(kind):
                found.append(
                    CrossKindEmbeddingMerge(number, label, str(kind), r.key, creator.get(r.key))
                )
    return found
