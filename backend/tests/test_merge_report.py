"""The Phase 5 report builder (`eval/merge_report.py`) on synthetic inputs shaped by the real
scoring functions over a stub resolver. Offline; no real run is read."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import eval.merge_report as merge_report
import pytest
from eval.concept_pairs import Unit
from eval.merge_eval import (
    acronym_report,
    resolve_topics,
    scico_test_report,
    scirex_report,
    select_threshold,
    shift_indicators,
    sweep,
)
from eval.merge_report import (
    LIMITS_4_9,
    LIMITS_12,
    STATEMENT,
    VERIFIED,
    ReportRefused,
    build_report,
    load_inputs,
    verdict,
)

from tests.test_merge_eval import Stub, unit_of

SIMILAR = {frozenset(("a", "b")): 0.95, frozenset(("a", "c")): 0.9}


def scico_units() -> list[Unit]:
    return [
        unit_of(
            ["a", "b", "c", "d"],
            [(0, 1, "positive", ()), (0, 2, "negative", ("hierarchical",)), (1, 3, "positive", ())],
            unit_id=f"t{i}",
            tags=("hard_20",) if i == 0 else (),
        )
        for i in range(3)
    ]


def payloads(t_star: float = 0.86) -> dict[str, dict[str, Any]]:
    stub = Stub(SIMILAR)
    units = scico_units()
    points = sweep(stub, units, grid=(0.86, 0.9, 0.98))
    system = {
        "git_commit": "abc123",
        "threshold": t_star,
        "aliases_sha256": "6e0f",
        "working_tree_clean": True,
    }  # noqa: E501
    sweep_json = {
        "system": {**system, "threshold": None},
        "points": [asdict(p) for p in points],
        "selection": asdict(select_threshold(points)),
    }
    scirex = [unit_of(["x", "y"], [(0, 1, "negative", ())])]
    acronyms = [unit_of(["GRPO", "grpo"], [(0, 1, "positive", ())])]
    test_json = {
        "status": "complete",
        "system": system,
        "scico_test": asdict(scico_test_report(stub, units, t_star=t_star, seen_keys={"a"})),
        "scirex": asdict(scirex_report(stub, scirex, t_star=t_star)),
        "acronyms": asdict(acronym_report(stub, acronyms, t_star=t_star)),
        "trap_embedding_merges": [],
        "shift_indicators_scico_test": asdict(
            shift_indicators(
                resolve_topics(stub, [[(i.label, i.kind) for i in u.items] for u in units], t_star),
                t_star=t_star,
            )
        ),
    }
    ours_items = [[("dense retrieval", "technique"), ("Dense retrieval", "technique")]]
    ours_json = {
        "status": "complete",
        "system": {**system, "run_id": "test-x"},
        "threshold": t_star,
        "topic_order": [{"topic_id": "seed-rag"}, {"topic_id": "edge-none"}],
        "listed_not_scored": [
            {"topic_id": "edge-none", "text": "monetary policy", "reason": "listed: no papers"}
        ],
        "shift_indicators": {
            "pooled": asdict(
                shift_indicators(resolve_topics(stub, ours_items, t_star), t_star=t_star)
            ),  # noqa: E501
            "per_topic": [],
        },
        "checks": {
            "concept_nodes": {
                "limit": 120,
                "topics": 1,
                "after_own_build": [12],
                "after_all_builds": [12],
                "over_limit_after_own_build": 0,
                "over_limit_after_all_builds": 0,
            },  # fmt: skip
            "edges_without_provenance": {
                "global_after_all_builds": 0,
                "topics_with_any_after_own_build": 0,
            },
            "embedding_merges_across_kind": {"fresh_per_topic": [], "shared_one_call": []},
        },
    }
    return {"sweep": sweep_json, "test": test_json, "ours": ours_json}


def write(tmp_path: Path, data: dict[str, dict[str, Any]]) -> dict[str, Path]:
    paths = {}
    for name, payload in data.items():
        paths[name] = tmp_path / f"{name}.json"
        paths[name].write_text(json.dumps(payload, default=str))
    return paths


def test_the_report_labels_every_figure_and_states_what_is_not_verified(tmp_path: Path):
    paths = write(tmp_path, payloads())
    text = build_report(load_inputs(paths), paths)
    assert STATEMENT in text
    assert "**not verified**: no human labels on our topics" in text
    assert "**not measured**; the shift indicators are diagnostic only" in text
    assert "never a verdict on any target" in text
    assert "**not measured** (D2)" in text  # recognisable ML terms
    assert "not measured for RAG" in text
    assert all(limit in text for limit in LIMITS_4_9 + LIMITS_12)
    tier1 = text.split("## Tier 1")[1].split("## SciREX")[0]
    rows = [r for r in tier1.splitlines() if r.startswith("| merge") or r.startswith("| node")]
    assert rows and all(VERIFIED in r and "Expert-annotated (SciCo)" in r for r in rows)
    assert "No precision estimate for our topics is derived from these" in text
    assert "The concept set is shared across topics" in text and "seed-rag, edge-none" in text
    assert "| edge-none | monetary policy |" in text


def test_the_primary_verdict_follows_section_13(tmp_path: Path):
    paths = write(tmp_path, payloads())
    text = build_report(load_inputs(paths), paths)
    # at 0.86 b and c both join a: (a, b) is right, (a, c) is a hierarchical pair, so 0.5
    assert "**missed**" in text.split("## Verdicts")[1].split("## Threshold")[0]
    assert verdict({"value": 0.95, "low": 0.91, "high": 0.97}) == "met (with confidence)"
    assert verdict({"value": 0.92, "low": 0.85, "high": 0.97}) == "met (point estimate only)"
    assert verdict({"value": 0.80, "low": 0.70, "high": 0.90}) == "missed"
    assert verdict({"value": None, "low": None, "high": None}) == "not measured"


def test_missing_inputs_are_reported_as_not_run(tmp_path: Path):
    paths = {name: tmp_path / f"{name}.json" for name in ("sweep", "test", "ours")}
    text = build_report(load_inputs(paths), paths)
    assert text.count("Not run.") >= 5
    assert "not measured (an input is missing)" in text
    assert STATEMENT in text


def test_a_regression_suite_figure_is_never_reported(tmp_path: Path):
    data = payloads()
    data["test"]["regression_suite"] = {"merged": 3}
    paths = write(tmp_path, data)
    with pytest.raises(ReportRefused, match="regression-suite figure"):
        load_inputs(paths)
    nested = payloads()
    nested["ours"]["checks"]["x"] = [{"disagree_with_experts": 4}]
    with pytest.raises(ReportRefused, match="disagree_with_experts"):
        load_inputs(write(tmp_path, nested))
    suite = merge_report.REGRESSION_DIR / "concept_merge_regression.yaml"
    with pytest.raises(ReportRefused, match="never reported"):
        load_inputs({"test": suite})


def test_an_incomplete_input_is_refused(tmp_path: Path):
    data = payloads()
    data["test"]["status"] = "started"
    with pytest.raises(ReportRefused, match="not complete"):
        load_inputs(write(tmp_path, data))


def test_the_report_is_written_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(merge_report, "INPUTS", write(tmp_path, payloads()))
    out = tmp_path / "report.md"
    assert merge_report.main(["--out", str(out)]) == 0
    first = out.read_text()
    assert merge_report.main(["--out", str(out)]) == 1
    assert out.read_text() == first
