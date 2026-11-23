"""Safety of the zero-spend end-to-end script (`scripts/e2e_fixture_check.py`).

Only `prepare` and the refusing proxy are exercised here (no server is started): the scratch
folder and the server environment must make a paid request or a live connection impossible.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
from scripts import e2e_fixture_check as e2e

from app.pipeline import import_recorded
from app.pipeline.import_recorded import RecordedImportError

TOPIC = "text-to-motion diffusion model"


def fake_source(base: Path, name: str = "pilot-x") -> Path:
    source = base / name
    (source / "arxiv_cache" / "arxiv").mkdir(parents=True)
    (source / "arxiv_cache" / "arxiv" / "abc.xml").write_text("<feed/>", encoding="utf-8")
    (source / "replies" / "extract_v3").mkdir(parents=True)
    (source / "replies" / "extract_v3" / "2401.00001.json").write_text(
        json.dumps({"responses": [{"text": "{}"}]}), encoding="utf-8"
    )
    (source / "eval.db").write_bytes(b"")
    settings = {"max_candidates": 150, "top_k": 40, "mmr_lambda": 0.7, "usd_to_inr": 90.0}
    (source / "record.json").write_text(json.dumps({"settings": settings}), encoding="utf-8")
    return source


def prepare(source: Path, root: Path, run: str = "run") -> e2e.Prepared:
    return e2e.prepare(source, TOPIC, run_dir=root / run, proxy_port=9, server_port=8765, root=root)


def test_the_server_environment_cannot_spend_or_reach_the_internet(tmp_path: Path) -> None:
    prepared = prepare(fake_source(tmp_path / "runs"), tmp_path / "e2e")
    env = prepared.env
    assert env["DATABASE_URL"] == f"sqlite:///{prepared.database}"
    assert prepared.database.parent == prepared.run_dir
    assert prepared.database.resolve() != e2e.LIVE_DATABASE.resolve()
    assert env["USE_LLM_FIXTURES"] == "true" and env["ANTHROPIC_API_KEY"] == ""
    assert env["HF_HUB_OFFLINE"] == "1"
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        assert env[key] == "http://127.0.0.1:9"
    assert env["NO_PROXY"] == "" and env["no_proxy"] == ""
    assert env["LANDSCAPE_GLOBAL_LIMIT_PER_HOUR"] == "1"  # one job, this one
    assert (env["MAX_CANDIDATES"], env["TOP_K"]) == ("150", "40")  # the recorded requests
    assert env["CACHE_DIR"].startswith(str(prepared.run_dir))
    assert env["LLM_FIXTURES_DIR"].startswith(str(prepared.run_dir))


def test_landscape_sections_get_exactly_two_refusals(tmp_path: Path) -> None:
    prepared = prepare(fake_source(tmp_path / "runs"), tmp_path / "e2e")
    for version in ("label_v1", "overview_v1"):
        path = prepared.run_dir / "fixtures" / version / f"{prepared.slug}.json"
        replies = json.loads(path.read_text(encoding="utf-8"))["responses"]
        assert replies == [e2e.REFUSAL, e2e.REFUSAL]
    assert (prepared.run_dir / "fixtures" / "extract_v3" / "2401.00001.json").is_file()


def test_the_source_is_not_changed(tmp_path: Path) -> None:
    source = fake_source(tmp_path / "runs")
    before = sorted(
        (p.relative_to(source), p.read_bytes()) for p in source.rglob("*") if p.is_file()
    )
    prepare(source, tmp_path / "e2e")
    after = sorted(
        (p.relative_to(source), p.read_bytes()) for p in source.rglob("*") if p.is_file()
    )
    assert after == before


def test_held_out_and_phase6_sources_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(RecordedImportError, match="held-out"):
        prepare(fake_source(tmp_path / "runs", "test-1"), tmp_path / "e2e")
    phase6 = tmp_path / "phase6"
    monkeypatch.setattr(import_recorded, "PHASE6_ROOT", phase6)
    with pytest.raises(RecordedImportError, match="Phase 6"):
        prepare(fake_source(phase6, "dev"), tmp_path / "e2e")


def test_the_scratch_folder_must_be_new_and_under_the_root(tmp_path: Path) -> None:
    source = fake_source(tmp_path / "runs")
    root = tmp_path / "e2e"
    with pytest.raises(e2e.E2EError, match="must be under"):
        e2e.prepare(
            source, TOPIC, run_dir=tmp_path / "elsewhere", proxy_port=9, server_port=1, root=root
        )
    prepare(source, root)
    with pytest.raises(e2e.E2EError, match="already exists"):
        prepare(source, root)


def test_a_source_without_recordings_is_refused(tmp_path: Path) -> None:
    source = tmp_path / "runs" / "bare"
    source.mkdir(parents=True)
    (source / "eval.db").write_bytes(b"")
    with pytest.raises(e2e.E2EError, match="no recorded"):
        prepare(source, tmp_path / "e2e")


def test_the_proxy_counts_and_refuses_connections() -> None:
    with e2e.RefusingProxy() as proxy:
        with socket.create_connection(("127.0.0.1", proxy.port), timeout=2) as conn:
            conn.settimeout(2)
            assert conn.recv(1) == b""  # closed without an answer
        for _ in range(20):
            if proxy.connections:
                break
            import time

            time.sleep(0.05)
    assert proxy.connections == 1
