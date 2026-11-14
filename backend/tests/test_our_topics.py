"""Sections 8 and 8.1 on our topics (`eval/our_topics.py`) and the `our-topics` entry point, on
a synthetic run database seeded with the graph pipeline tests' helpers, a fake encoder backend
and a stub resolver. Offline; no real run, model or alias file is read."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import eval.merge_run as merge_run
import eval.our_topics as our_topics
import pytest
import structlog
from eval.our_topics import OurTopicsError, copy_database, frame_order, run_our_topics
from eval.topic_runner import migrate, safe_database_url
from sqlalchemy.orm import Session

from app.storage.db import make_engine
from tests.test_graph_pipeline import embedder, seed, settings


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    """As in the graph pipeline tests: a logger bound to an earlier test's closed stream
    would make the pipeline's own log calls fail."""
    structlog.reset_defaults()


@dataclass(frozen=True)
class Res:
    key: str | None
    stage: str
    similarity: float | None = None


def stub_resolve(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Res]:
    """Exact on case-folded labels; "dense passage retrieval" joins "dense retrieval" (same kind
    only) at the embedding stage."""
    seen: dict[str, str] = {}
    out: list[Res] = []
    for label, kind in items:
        key = label.casefold()
        if key in seen:
            out.append(Res(key, "exact"))
        elif key == "dense passage retrieval" and seen.get("dense retrieval") == kind:
            out.append(Res("dense retrieval", "embedding", 0.99))
        else:
            seen[key] = kind
            out.append(Res(key, "new"))
    return out


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    root = tmp_path / "eval"
    run = root / "runs" / "test-x"
    run.mkdir(parents=True)
    url = safe_database_url(run / "eval.db", root=root)
    migrate(url)
    engine = make_engine(url)
    with Session(engine) as session:
        seed(session)  # topic "rag": four papers, an extraction (ok, ok, unusable, failed)
    engine.dispose()
    topics = [
        {"id": "seed-rag", "text": "rag", "kind": "seed", "split": "test"},
        {"id": "edge-none", "text": "monetary policy", "kind": "out_of_scope", "split": "test"},
    ]
    (run / "record.json").write_text(json.dumps({"topics": topics}))
    return run


def aliases(tmp_path: Path) -> Path:
    path = tmp_path / "aliases.yaml"
    path.write_text("version: 1\nconcepts:\n  large language model: [LLM]\n")
    return path


def run(run_dir: Path, tmp_path: Path) -> dict:  # type: ignore[type-arg]
    root = run_dir.parents[1]
    return run_our_topics(
        threshold=0.86,
        run_dir=run_dir,
        copy_path=root / "phase5" / "our-topics" / "eval-copy.db",
        resolve=stub_resolve,
        embedder=embedder(),
        settings=settings(),
        alias_path=aliases(tmp_path),
        root=root,
    )


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_builds_on_a_copy_in_frame_order_and_never_touches_the_original(
    run_dir: Path, tmp_path: Path
):
    before = digest(run_dir / "eval.db")
    result = run(run_dir, tmp_path)
    assert digest(run_dir / "eval.db") == before  # the original is never written
    assert [t["topic_id"] for t in result["topic_order"]] == ["seed-rag", "edge-none"]
    assert "shared across topics" in result["concept_set"]

    rag, none = result["topics"]
    assert rag["status"] == "graphed" and rag["insights"] == 2  # only ok insights
    assert rag["mentions"] == 7  # PAPER_1: 1 + 2 + 1 + 1; PAPER_2: 1 + 1
    assert rag["build"]["mentions"] == 7 and rag["build"]["threshold"] == 0.86
    assert none["status"].startswith("listed")
    assert result["listed_not_scored"] == [
        {"topic_id": "edge-none", "text": "monetary policy", "reason": none["status"]}
    ]

    own = rag["after_own_build"]
    # every paper of the extraction is a node (4), whatever its insight's status
    assert own["concept_nodes"] > 0 and own["paper_nodes"] == 4
    assert own["dto_stored_edges_without_provenance"] == 0
    assert own["db_edges_without_provenance_for_topic"] == 0
    checks = result["checks"]
    assert checks["concept_nodes"]["limit"] == 120 and checks["concept_nodes"]["topics"] == 1
    assert checks["concept_nodes"]["over_limit_after_own_build"] == 0
    assert checks["edges_without_provenance"]["global_after_all_builds"] == 0


def test_the_shift_indicators_come_from_the_builders_mention_list(run_dir: Path, tmp_path: Path):
    result = run(run_dir, tmp_path)
    pooled = result["shift_indicators"]["pooled"]
    assert pooled["items"] == 7
    # "BM25" twice (exact), "dense passage retrieval" is a method, "dense retrieval" a technique
    assert pooled["stage_shares"]["exact"] == pytest.approx(1 / 7)
    assert pooled["embedding_merges"] == 0  # different kinds are never joined by the stub
    assert len(result["shift_indicators"]["per_topic"]) == 1
    merges = result["checks"]["embedding_merges_across_kind"]
    assert merges["fresh_per_topic"] == [] and merges["shared_one_call"] == []


def test_a_mention_list_that_differs_from_the_pipelines_stops_the_run(
    run_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    real = our_topics.mentions
    monkeypatch.setattr(our_topics, "mentions", lambda views: real(views)[:-1])
    with pytest.raises(OurTopicsError, match="differs from the pipeline's"):
        run(run_dir, tmp_path)


def test_the_copy_is_never_reused_and_the_live_database_is_refused(run_dir: Path, tmp_path: Path):
    root = run_dir.parents[1]
    copy = root / "phase5" / "copy.db"
    copy_database(run_dir / "eval.db", copy, root=root)
    with pytest.raises(OurTopicsError, match="exists"):
        copy_database(run_dir / "eval.db", copy, root=root)
    with pytest.raises(OurTopicsError, match="live database"):
        copy_database(our_topics.LIVE_DATABASE, root / "x.db", root=root)
    with pytest.raises(Exception, match="outside"):
        copy_database(run_dir / "eval.db", tmp_path / "elsewhere.db", root=root)


def test_frame_order_is_the_recorded_order(run_dir: Path):
    assert [(e.topic_id, e.position) for e in frame_order(run_dir)] == [
        ("seed-rag", 0),
        ("edge-none", 1),
    ]


# ----------------------------------------------------------------- the entry point


def test_our_topics_prints_its_plan_and_refuses_what_the_protocol_forbids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    assert merge_run.main(["our-topics", "--t-star", "0.98"]) == 2
    assert "No precision estimate" in capsys.readouterr().out

    out = tmp_path / "our-topics.json"
    out.write_text("{}")
    with pytest.raises(merge_run.RunRefused, match="written once"):
        merge_run.run_our(0.98, out=out)
    with pytest.raises(merge_run.RunRefused, match="no recorded run"):
        merge_run.run_our(0.98, run_id="no-such-run", out=tmp_path / "new.json")

    monkeypatch.setattr(merge_run, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs" / "r").mkdir(parents=True)
    (tmp_path / "runs" / "r" / "eval.db").write_bytes(b"")
    (tmp_path / "runs" / "r" / "record.json").write_text("{}")
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    with pytest.raises(merge_run.RunRefused, match="HF_HUB_OFFLINE"):
        merge_run.run_our(0.98, run_id="r", out=tmp_path / "new.json")
    assert not (tmp_path / "new.json").exists()  # nothing claimed before the checks pass
