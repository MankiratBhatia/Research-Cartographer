"""Concept-merge regression suite (protocol section 8.2, P5-D7). NOT EVIDENCE.

This suite exists only to make CI fail when merge behaviour changes unintentionally. It is not a
measure of anything:

- its pairs are SciCo **train** pairs, development data the threshold was tuned on;
- 100 + a few trap pairs are far too few for an interval;
- the expected values are the frozen system's **own recorded decisions**, not the expert labels.

No figure computed on it may appear in the Phase 5 report, the closeout, the README or
`CLAUDE.md`; the only statement allowed is that the suite exists and passes. The expert labels
are kept for provenance and for reading a failure; the number of recorded decisions that disagree
with them is printed, never gated on.

The snapshot (`eval/regression/concept_merge_regression.yaml` and `.npz`) is written once, at the
system freeze (protocol section 15, step 7), with `python -m eval.regression_suite snapshot`, and
regenerated only on purpose, with the reason in the commit message. The `.npz` holds the raw
vector of every text the encoder backend was asked for (recorded below the application's
`Embedder`, so its prefix, normalisation and cache still run), so CI replays the embedding stage
without a model.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.concept_pairs import Pair, Unit, load_frozen  # noqa: E402
from eval.merge_eval import SEED, Resolver, ordered  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
SUITE_DIR = REPO_ROOT / "eval" / "regression"
SUITE = SUITE_DIR / "concept_merge_regression.yaml"
VECTORS = SUITE_DIR / "concept_merge_regression.npz"
POSITIVES = 50
NEGATIVES = 50
MIN_HIERARCHICAL = 15
TRAPS = 20  # "all, if fewer": the frozen trap set holds 5 (deviation log, 2026-11-13)
SCICO_PROVENANCE = "SciCo expert annotation, Cattan et al. 2021, Apache-2.0"
TRAP_PROVENANCE = "definitional"

HEADER = """\
# Concept-merge regression suite. NOT EVIDENCE (docs/EVALUATION_PROTOCOL_PHASE_5.md, section 8.2).
#
# CI asserts only that every decision below is unchanged, and that no trap pair merges at the
# embedding stage. The expected values are the frozen system's own recorded decisions, not the
# expert labels; the pairs are SciCo train pairs, development data the threshold was tuned on;
# and there are far too few for an interval. No figure computed on this file may be reported.
# Regenerate only on purpose (python -m eval.regression_suite snapshot), with the reason in the
# commit message. SciCo: Cattan et al., AKBC 2021, Apache-2.0.
"""


class Backend(Protocol):
    """The shape of `app.ml.embedder.EncoderBackend`, so a recording or replaying backend can be
    passed to the application's `Embedder(model, backend=...)`."""

    @property
    def dim(self) -> int: ...

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray: ...

    def count_truncated(self, texts: list[str]) -> int: ...


ResolverFactory = Callable[[Backend], Resolver]


class SuiteError(RuntimeError):
    """The snapshot is missing a vector, or the suite file is malformed."""


@dataclass(frozen=True)
class SuitePair:
    pair_id: str
    source: str  # "scico-train" or "trap"
    unit_id: str
    label_a: str  # pairwise order: the label whose key sorts first
    kind_a: str
    label_b: str
    kind_b: str
    expert: str | None  # SciCo gold ("positive" / "negative"); None for traps
    tags: tuple[str, ...]
    provenance: str


def _suite_pair(source: str, unit: Unit, pair: Pair, provenance: str, index: int) -> SuitePair:
    first, second = ordered(unit, pair)
    return SuitePair(
        f"{source}-{index:03d}",
        source,
        unit.unit_id,
        first.label,
        first.kind,
        second.label,
        second.kind,
        pair.gold if source != "trap" else None,
        pair.tags,
        provenance,
    )


def select_pairs(train: Sequence[Unit], traps: Unit, *, seed: int = SEED) -> list[SuitePair]:
    """50 positive and 50 negative SciCo train pairs (at least 15 hierarchical), then up to 20
    trap pairs, all drawn with one seeded generator from deterministically sorted populations."""
    rng = random.Random(seed)
    everything = sorted(
        ((u, p) for u in train for p in u.pairs), key=lambda up: (up[0].unit_id, up[1].a, up[1].b)
    )
    positives = [up for up in everything if up[1].gold == "positive"]
    hierarchical = [up for up in everything if "hierarchical" in up[1].tags]
    chosen_pos = rng.sample(positives, min(POSITIVES, len(positives)))
    chosen_hier = rng.sample(hierarchical, min(MIN_HIERARCHICAL, len(hierarchical)))
    taken = {(u.unit_id, p.a, p.b) for u, p in chosen_hier}
    others = [
        up
        for up in everything
        if up[1].gold == "negative" and (up[0].unit_id, up[1].a, up[1].b) not in taken
    ]
    chosen_neg = chosen_hier + rng.sample(others, min(NEGATIVES - len(chosen_hier), len(others)))
    trap_pairs = rng.sample(list(traps.pairs), min(TRAPS, len(traps.pairs)))
    selected = [
        _suite_pair("scico-train", u, p, SCICO_PROVENANCE, i)
        for i, (u, p) in enumerate(chosen_pos + chosen_neg)
    ]
    selected += [
        _suite_pair("trap", traps, p, TRAP_PROVENANCE, i) for i, p in enumerate(trap_pairs)
    ]
    return selected


# ------------------------------------------------------------------------ embedders


class RecordingBackend:
    """Wraps the real encoder backend at the freeze and keeps every raw vector it produced."""

    def __init__(self, inner: Backend) -> None:
        self.inner = inner
        self.vectors: dict[str, np.ndarray] = {}

    @property
    def dim(self) -> int:
        return self.inner.dim

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        vectors = np.asarray(self.inner.encode(texts, batch_size), dtype=np.float32)
        for text, vector in zip(texts, vectors, strict=True):
            self.vectors.setdefault(text, vector)
        return vectors

    def count_truncated(self, texts: list[str]) -> int:
        return self.inner.count_truncated(texts)


class ReplayBackend:
    """Answers from the snapshot's vectors; a text it does not hold is an error (the input to
    the embedding stage changed, which is itself a behaviour change)."""

    def __init__(self, path: Path) -> None:
        with np.load(path, allow_pickle=False) as data:
            texts = [str(t) for t in data["texts"]]
            self.matrix = np.asarray(data["vectors"], dtype=np.float32)
        self.index = {text: i for i, text in enumerate(texts)}

    @property
    def dim(self) -> int:
        return int(self.matrix.shape[1]) if self.matrix.ndim == 2 else 0

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        missing = [t for t in texts if t not in self.index]
        if missing:
            raise SuiteError(
                f"no recorded vector for {missing[:3]}: the embedding stage's input changed; "
                "regenerate the snapshot on purpose if the change is intended"
            )
        return self.matrix[[self.index[t] for t in texts]]

    def count_truncated(self, texts: list[str]) -> int:
        return 0


# -------------------------------------------------------------------- decisions


def decide(resolve: Resolver, pair: SuitePair, threshold: float) -> tuple[bool, str | None]:
    """Pairwise mode: `[a, b]` in the recorded order; merged, and the stage that joined b."""
    first, second = resolve(
        [(pair.label_a, pair.kind_a), (pair.label_b, pair.kind_b)], threshold=threshold
    )
    merged = first.key is not None and first.key == second.key
    return merged, str(second.stage) if merged else None  # a StrEnum stage is stored as text


def snapshot(
    factory: ResolverFactory,
    backend: Backend,
    pairs: Sequence[SuitePair],
    *,
    threshold: float,
    system: dict[str, Any],
    suite_path: Path = SUITE,
    vectors_path: Path = VECTORS,
) -> dict[str, Any]:
    """Run the frozen system on every pair and write the suite and its vectors."""
    recorder = RecordingBackend(backend)
    resolve = factory(recorder)
    entries = []
    for pair in pairs:
        merged, stage = decide(resolve, pair, threshold)
        entries.append({**asdict(pair), "tags": list(pair.tags), "merged": merged, "stage": stage})
    document = {"threshold": threshold, "system": system, "pairs": entries}
    suite_path.parent.mkdir(parents=True, exist_ok=True)
    suite_path.write_text(
        HEADER + yaml.safe_dump(document, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    texts = sorted(recorder.vectors)
    np.savez_compressed(
        vectors_path,
        texts=np.array(texts, dtype=str),
        vectors=np.stack([recorder.vectors[t] for t in texts])
        if texts
        else np.zeros((0, 0), dtype=np.float32),
    )
    return document


@dataclass(frozen=True)
class CheckResult:
    changed: tuple[str, ...]  # pairs whose decision differs from the snapshot
    trap_embedding_merges: tuple[str, ...]  # must be empty
    disagree_with_experts: int  # printed, never asserted


def check(
    factory: ResolverFactory, suite_path: Path = SUITE, vectors_path: Path = VECTORS
) -> CheckResult:
    document = yaml.safe_load(suite_path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or "pairs" not in document:
        raise SuiteError(f"{suite_path}: not a regression suite")
    resolve = factory(ReplayBackend(vectors_path))
    threshold = float(document["threshold"])
    changed, traps, disagree = [], [], 0
    for entry in document["pairs"]:
        pair = SuitePair(
            **{k: entry[k] for k in SuitePair.__dataclass_fields__ if k != "tags"},
            tags=tuple(entry["tags"]),
        )
        merged, stage = decide(resolve, pair, threshold)
        if (merged, stage) != (entry["merged"], entry["stage"]):
            changed.append(
                f"{pair.pair_id} ({pair.label_a!r}, {pair.label_b!r}): recorded "
                f"{entry['merged']}/{entry['stage']}, now {merged}/{stage}"
            )
        if pair.source == "trap" and stage == "embedding":
            traps.append(f"{pair.pair_id} ({pair.label_a!r}, {pair.label_b!r})")
        if pair.expert is not None and entry["merged"] != (pair.expert == "positive"):
            disagree += 1
    return CheckResult(tuple(changed), tuple(traps), disagree)


# --------------------------------------------------------------------------- CLI


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m eval.regression_suite snapshot --threshold T`: at the system freeze only."""
    parser = argparse.ArgumentParser(description="Write the concept-merge regression snapshot.")
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot", help="run the frozen system and write the suite")
    snap.add_argument("--threshold", type=float, required=True, help="t* as set in the app")
    snap.add_argument("--yes", action="store_true", help="actually write the snapshot")
    args = parser.parse_args(argv)

    from eval.merge_run import bind_resolver, real_backend, system_record

    pairs = select_pairs(load_frozen("scico-train"), load_frozen("traps")[0])
    print(f"{len(pairs)} pairs selected; would write {SUITE} and {VECTORS}")
    if not args.yes:
        print("nothing written: re-run with --yes at the system freeze", file=sys.stderr)
        return 2
    snapshot(
        bind_resolver(),
        real_backend(),
        pairs,
        threshold=args.threshold,
        system=system_record(args.threshold),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
