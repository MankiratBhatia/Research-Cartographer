"""The regression-suite builder (protocol section 8.2) and the run module's guards, on synthetic
pairs and a stub resolver built over an encoder backend. Offline; no model is loaded.

The suite is NOT evidence: these tests check that it records and replays decisions, never that
a decision is right."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import eval.merge_run as merge_run
import numpy as np
import pytest
import yaml
from eval.concept_pairs import Item, Pair, Unit
from eval.regression_suite import (
    HEADER,
    MIN_HIERARCHICAL,
    SCICO_PROVENANCE,
    TRAP_PROVENANCE,
    RecordingBackend,
    ReplayBackend,
    SuiteError,
    check,
    select_pairs,
    snapshot,
)


@dataclass(frozen=True)
class Res:
    key: str | None
    stage: str
    similarity: float | None = None


class FakeBackend:
    """Deterministic vectors: chosen ones for named texts, hashed noise for the rest."""

    def __init__(self, chosen: dict[str, Sequence[float]] | None = None) -> None:
        self.chosen = {k: np.asarray(v, dtype=np.float32) for k, v in (chosen or {}).items()}
        self.calls = 0

    @property
    def dim(self) -> int:
        return 4

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.calls += 1
        out = []
        for text in texts:
            if text in self.chosen:
                out.append(self.chosen[text])
            else:
                seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
                out.append(np.random.default_rng(seed).normal(size=4).astype(np.float32))
        return np.stack(out)

    def count_truncated(self, texts: list[str]) -> int:
        return 0


def make_factory(kind_scoped: bool = True):  # type: ignore[no-untyped-def]
    def factory(backend):  # type: ignore[no-untyped-def]
        def resolve(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Res]:
            concepts: dict[str, tuple[str, np.ndarray]] = {}
            out: list[Res] = []
            for label, kind in items:
                key = label.casefold()
                if key in concepts:
                    out.append(Res(key, "exact"))
                    continue
                vector = backend.encode([key], 8)[0]
                vector = vector / np.linalg.norm(vector)
                scored = [
                    (float(vector @ v), k)
                    for k, (c, v) in sorted(concepts.items())
                    if c == kind or not kind_scoped
                ]
                best = max(scored, default=None)
                if best is not None and best[0] >= threshold:
                    out.append(Res(best[1], "embedding", best[0]))
                else:
                    concepts[key] = (kind, vector)
                    out.append(Res(key, "new"))
            return out

        return resolve

    return factory


def train_units() -> list[Unit]:
    units = []
    for u in range(3):
        items = tuple(
            Item(f"c{c} label {i}", "method", f"c{c} label {i}") for c in range(3) for i in range(6)
        )
        pairs = []
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                same = a // 6 == b // 6
                tags = ("hierarchical",) if not same and (a // 6, b // 6) == (0, 1) else ()
                pairs.append(Pair(a, b, "positive" if same else "negative", tags))
        units.append(Unit(f"topic{u}", items, tuple(pairs)))
    return units


def trap_unit(n: int = 5) -> Unit:
    items = tuple(
        x
        for i in range(n)
        for x in (Item(f"Net{i}", "method", f"net{i}"), Item(f"Net{i}x", "dataset", f"net{i}x"))
    )
    return Unit(
        "cross_kind_traps",
        items,
        tuple(Pair(2 * i, 2 * i + 1, "negative", ("cross_kind",)) for i in range(n)),
    )


# ------------------------------------------------------------------------ selection


def test_selection_follows_section_8_2_and_is_seeded():
    pairs = select_pairs(train_units(), trap_unit())
    scico = [p for p in pairs if p.source == "scico-train"]
    traps = [p for p in pairs if p.source == "trap"]
    assert sum(p.expert == "positive" for p in scico) == 50
    assert sum(p.expert == "negative" for p in scico) == 50
    assert sum("hierarchical" in p.tags for p in scico) >= MIN_HIERARCHICAL
    assert len(traps) == 5  # all, if fewer than 20
    assert {p.provenance for p in scico} == {SCICO_PROVENANCE}
    assert {p.provenance for p in traps} == {TRAP_PROVENANCE} and {p.expert for p in traps} == {
        None
    }
    assert all(p.label_a.casefold() <= p.label_b.casefold() for p in scico)
    assert pairs == select_pairs(train_units(), trap_unit())
    assert len({p.pair_id for p in pairs}) == len(pairs)


# ------------------------------------------------------------------- record/replay


def test_a_snapshot_replays_without_the_model_and_names_a_changed_decision(tmp_path: Path):
    suite, vectors = tmp_path / "suite.yaml", tmp_path / "suite.npz"
    pairs = select_pairs(train_units(), trap_unit())
    real = FakeBackend()
    document = snapshot(
        make_factory(), real, pairs, threshold=0.5, system={"commit": "x"},
        suite_path=suite, vectors_path=vectors,
    )  # fmt: skip
    text = suite.read_text()
    assert text.startswith(HEADER) and "NOT EVIDENCE" in text
    assert "precision" not in yaml.safe_load(text)  # no figure is stored
    assert len(document["pairs"]) == len(pairs)

    result = check(make_factory(), suite, vectors)  # replayed from the .npz only
    assert result.changed == () and result.trap_embedding_merges == ()
    assert isinstance(result.disagree_with_experts, int)

    loaded = yaml.safe_load(text)
    loaded["threshold"] = 0.99  # a behaviour change: fewer embedding merges
    suite.write_text(HEADER + yaml.safe_dump(loaded))
    changed = check(make_factory(), suite, vectors).changed
    merged_by_embedding = [e for e in document["pairs"] if e["stage"] == "embedding"]
    # only embedding merges below 0.99 can change; random 4-d vectors may exceed it
    assert 0 < len(changed) <= len(merged_by_embedding)
    assert all("recorded True/embedding, now False/None" in c for c in changed)
    assert "recorded True/embedding, now False/None" in changed[0]


def test_a_trap_merged_at_the_embedding_stage_is_reported(tmp_path: Path):
    suite, vectors = tmp_path / "suite.yaml", tmp_path / "suite.npz"
    chosen = {f"net{i}": [1, 0, 0, 0] for i in range(5)} | {
        f"net{i}x": [1, 0.01, 0, 0] for i in range(5)
    }
    pairs = select_pairs(train_units(), trap_unit())
    snapshot(make_factory(), FakeBackend(chosen), pairs, threshold=0.9, system={},
             suite_path=suite, vectors_path=vectors)  # fmt: skip
    assert check(make_factory(), suite, vectors).trap_embedding_merges == ()
    leaky = check(make_factory(kind_scoped=False), suite, vectors)
    assert len(leaky.trap_embedding_merges) == 5


def test_replay_refuses_a_text_it_never_recorded(tmp_path: Path):
    recorder = RecordingBackend(FakeBackend())
    recorder.encode(["dense retrieval"], 8)
    np.savez_compressed(
        tmp_path / "v.npz",
        texts=np.array(list(recorder.vectors), dtype=str),
        vectors=np.stack(list(recorder.vectors.values())),
    )
    replay = ReplayBackend(tmp_path / "v.npz")
    assert replay.dim == 4
    assert np.allclose(replay.encode(["dense retrieval"], 8), recorder.vectors["dense retrieval"])
    with pytest.raises(SuiteError, match="input changed"):
        replay.encode(["dense retriever"], 8)


# ------------------------------------------------------------------ run guards


def test_the_run_module_refuses_without_yes_and_when_online(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    assert merge_run.main(["sweep"]) == 2  # plan only
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    with pytest.raises(merge_run.RunRefused, match="HF_HUB_OFFLINE"):
        merge_run.system_record(0.9)


def test_binding_the_real_resolver_loads_no_model():
    assert callable(merge_run.bind_resolver())  # sockets are blocked: a model load would fail


def test_the_test_split_is_scored_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    out = tmp_path / "test-score.json"
    out.write_text(json.dumps({"status": "started"}))
    with pytest.raises(merge_run.RunRefused, match="has been scored"):
        merge_run.run_test(0.9, out)
    assert merge_run.main(["score-test", "--t-star", "0.9", "--out", str(out), "--yes"]) == 1


def test_an_enum_stage_is_stored_as_plain_text(tmp_path: Path):
    from enum import StrEnum

    class Stage(StrEnum):
        NEW = "new"
        EXACT = "exact"

    def factory(backend):  # type: ignore[no-untyped-def]
        def resolve(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Res]:
            return [Res("k", Stage.NEW), Res("k", Stage.EXACT)]  # type: ignore[arg-type]

        return resolve

    pairs = select_pairs(train_units(), trap_unit())[:1]
    snapshot(factory, FakeBackend(), pairs, threshold=0.9, system={},
             suite_path=tmp_path / "s.yaml", vectors_path=tmp_path / "s.npz")  # fmt: skip
    assert yaml.safe_load((tmp_path / "s.yaml").read_text())["pairs"][0]["stage"] == "exact"
