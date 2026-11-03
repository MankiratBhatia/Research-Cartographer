"""The evaluation commands: plan-only by default, the section 4.4 resizing rule, and the
offline SciREX format check. Nothing here reaches the network or spends anything."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import eval.scirex_run as scirex_run
import eval.topic_frame as topic_frame
import eval.topic_runner as topic_runner
import pytest
from eval.topic_runner import (
    EvalSafetyError,
    SpendLedger,
    TopicSpec,
    allowed_test_topics,
    pilot_cost_max,
    resize,
)

from tests.test_scirex import raw


def seeds() -> list[TopicSpec]:
    return [
        TopicSpec(f"{c}-{n}", f"topic {c} {n}", "seed", "test", category=c, seed_paper_id=f"{c}{n}")
        for c in ("cs-cl", "cs-lg", "cs-ai", "cs-cv")
        for n in range(1, 5)
    ]


EDGES = [TopicSpec(f"edge-{k}", k, k, "test") for k in ("a", "b", "c", "d", "e", "f")]


def spend_entry(run_id: str, topic: str, known: float, unknown: float = 0.0) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "topic_id": topic,
        "stage": "extract",
        "job_id": f"{topic}-j",
        "known_inr": known,
        "unknown_worst_inr": unknown,
        "unknown_requests": 0,
        "recorded_at": "t",
    }


# ------------------------------------------------------------------ resizing


def test_the_full_test_set_is_kept_when_the_budget_allows():
    kept, removed = resize([*seeds(), *EDGES], 22)
    assert len(kept) == 22 and removed == []


def test_seed_topics_are_removed_evenly_last_drawn_first_and_edges_kept():
    kept, removed = resize([*seeds(), *EDGES], 14)
    assert len(kept) == 14 and set(EDGES) <= set(kept)
    assert sorted(removed) == [
        "cs-ai-3",
        "cs-ai-4",
        "cs-cl-3",
        "cs-cl-4",
        "cs-cv-3",
        "cs-cv-4",
        "cs-lg-3",
        "cs-lg-4",
    ]


def test_edge_topics_survive_even_a_tiny_budget():
    kept, _ = resize([*seeds(), *EDGES], 3)
    assert kept == EDGES


def test_the_test_size_formula():
    assert allowed_test_topics(100.0, 4.0) == 20  # floor(100 / 4.8)
    assert allowed_test_topics(500.0, 1.0) == 22  # capped
    assert allowed_test_topics(3.0, 4.0) == 0
    assert allowed_test_topics(10.0, 0.0) == 22


def test_the_costliest_pilot_topic_counts_every_stage_and_unknown_costs(tmp_path: Path):
    spend = SpendLedger(tmp_path / "spend.json")
    spend.add(spend_entry("pilot", "a", 2.0))
    spend.add(spend_entry("pilot", "a", 0.5, unknown=0.3))  # e.g. its re-run
    spend.add(spend_entry("pilot", "b", 2.5))
    spend.add(spend_entry("other", "c", 9.0))
    assert pilot_cost_max(spend, "pilot") == pytest.approx(2.8)
    with pytest.raises(EvalSafetyError, match="no spending"):
        pilot_cost_max(spend, "missing")


# ------------------------------------------------------------------- commands


@pytest.fixture
def frame_file(tmp_path: Path) -> Path:
    topics = [
        *seeds(),
        *EDGES,
        TopicSpec("cs-cl-pilot", "pilot topic", "seed", "pilot", category="cs-cl"),
    ]
    path = tmp_path / "frame.json"
    path.write_text(json.dumps({"topics": [t.__dict__ for t in topics]}))
    return path


def test_the_frame_command_only_prints_its_plan_without_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(topic_frame, "EVAL_ROOT", tmp_path)
    assert topic_frame.main(["--frame-id", "f", "--freeze", "2026-11-03", "--seed", "1"]) == 2
    out, err = capsys.readouterr()
    assert "2024-11 to 2026-10" in out and "96 count requests" in out
    assert "nothing run" in err


def test_the_frame_command_freezes_a_committable_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    async def fake_build(**kwargs: Any) -> topic_frame.Frame:
        frame = topic_frame.Frame("f", "2026-11-03", 1, [], "topic_phrase_v1", "x" * 64, "m")
        frame.topics = [
            {"id": "cs-cl-1", "text": "graph robustness", "kind": "seed", "split": "test"}
        ]
        frame.cost_inr = {"known": 0.4, "unknown_worst": 0.0}
        return frame

    monkeypatch.setattr(topic_frame, "EVAL_ROOT", tmp_path)
    monkeypatch.setattr(topic_frame, "FROZEN_DIR", tmp_path / "frames")
    monkeypatch.setattr(topic_frame, "build_frame", fake_build)
    assert topic_frame.main(["--frame-id", "f", "--seed", "1", "--yes"]) == 0
    frozen = json.loads((tmp_path / "frames" / "f.json").read_text())
    assert frozen["topics"][0]["text"] == "graph robustness"
    assert "commit it before any run" in capsys.readouterr().out


def test_the_runner_command_plans_the_pilot_without_running(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frame_file: Path,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setattr(topic_runner, "EVAL_ROOT", tmp_path)
    args = ["--frame", str(frame_file), "--split", "pilot", "--run-id", "p"]
    assert topic_runner.main(args) == 2
    out = capsys.readouterr().out
    assert "cs-cl-pilot" in out and "cs-cl-1" not in out
    assert not (tmp_path / "runs").exists()


def test_the_test_split_needs_a_pilot_run_and_applies_the_resizing_rule(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frame_file: Path,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setattr(topic_runner, "EVAL_ROOT", tmp_path)
    base = ["--frame", str(frame_file), "--split", "test", "--run-id", "t"]
    assert topic_runner.main(base) == 2  # no --pilot-run
    assert topic_runner.main([*base, "--pilot-run", "p"]) == 1  # nothing spent by that pilot

    spend = SpendLedger(tmp_path / "spend.json")
    spend.add(spend_entry("p", "cs-cl-pilot", 10.0))  # INR 140 left -> floor(140 / 12) = 11
    capsys.readouterr()
    assert topic_runner.main([*base, "--pilot-run", "p"]) == 2
    out = capsys.readouterr().out
    assert "test size 11" in out
    assert sum(line.startswith("seed") for line in out.splitlines()) == 5  # 11 - 6 edges


def test_scirex_inspect_reports_located_abstracts_offline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    release = tmp_path / "release_data"
    release.mkdir()
    unlocatable = raw(doc_id="d2", sentences=[[0, len(raw()["words"])]])
    (release / "test.jsonl").write_text("\n".join(json.dumps(d) for d in [raw(), unlocatable]))
    assert scirex_run.main(["--release-dir", str(tmp_path), "inspect"]) == 0
    out = capsys.readouterr().out
    assert "documents read 2; abstract located 1; dropped 1 (50%)" in out
    assert "[d1] Bidirectional Attention Flow" in out and "SQuAD (Material)" in out


def test_scirex_commands_refuse_without_a_release_or_without_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    assert scirex_run.main(["--release-dir", str(tmp_path / "none"), "inspect"]) == 1
    release = tmp_path / "rel"
    release.mkdir()
    (release / "a.jsonl").write_text(json.dumps(raw()))
    monkeypatch.setattr(scirex_run, "EVAL_ROOT", tmp_path)
    args = ["--release-dir", str(release), "extract", "--run-id", "s", "--seed", "1"]
    assert scirex_run.main(args) == 2
    assert "1 calibration + 0 held-out" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_frozen_dates_parse():
    assert date.fromisoformat("2026-11-03") == date(2026, 11, 3)
