"""Zero-spend end-to-end check on recorded data: `make e2e-fixtures` (Phase 7 checkpoint 7).

A real `uvicorn` server with its in-process worker builds one topic cold, through every
stage (search -> rank -> extract -> graph -> map), from RECORDED inputs only, in a scratch
folder `data/e2e/<run>/`:

- arXiv: the recorded responses of a development run (`data/eval/runs/pilot-3/arxiv_cache`),
  copied into the scratch cache with a long expiry, so every search is a cache hit;
- extraction: that run's recorded model replies, replayed by the fixture provider
  (`USE_LLM_FIXTURES=true`; a missing reply is a hard error, never a call);
- theme labels and overview: two recorded refusals per section, so they take their
  deterministic fallbacks (as the zero-spend seeding does).

The server process gets a blank API key, `HF_HUB_OFFLINE=1`, and `HTTP(S)_PROXY` pointed at a
local listener that this script runs and that refuses everything: any attempt to reach the
internet through an HTTP client that honours the proxy variables fails, and is counted, and
any attempt fails the check. That covers the only outbound client in `app/` today (arXiv; the
Anthropic client is never built in fixture mode). It is detection, not a sandbox: a future
client with `trust_env=False`, a raw socket or a DNS lookup would not be seen.

The default topic is `hyperspectral image fusion`. A topic whose words include a stop word
(for example `text-to-motion diffusion model`) fails: commit a2fe4e8 (2026-11-11) dropped stop
words from the broad keyword query after `pilot-3` was recorded, so today's query has no
recorded response and the check sees the blocked live request. The selection (40 of 52) is
ranked at today's clock; if recency ever moves a paper with no recorded reply into it, the
fixture provider fails the job rather than calling the model.

The report is headed FIXTURE-ONLY: it shows the API, the worker and every stage working
together on recorded data. It does not validate live arXiv, a live model, model-written
labels or overviews, or the plan's "cold in <= 5 min" on live services. `data/app.db` is
never opened; held-out (`test-1`) and Phase 6 snapshot data are refused as sources.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.topic import expand_topic  # noqa: E402
from app.pipeline.import_recorded import RecordedImportError, check_source  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.models import LLMCall  # noqa: E402

E2E_ROOT = ROOT / "data" / "e2e"
LIVE_DATABASE = ROOT / "data" / "app.db"
DEFAULT_SOURCE = ROOT / "data" / "eval" / "runs" / "pilot-3"
DEFAULT_TOPIC = "hyperspectral image fusion"
TERMINAL = {"complete", "failed", "cancelled"}
REFUSAL = {"text": "", "stop_reason": "refusal"}
# Recorded-run settings that shape the arXiv requests (the cache key) and the selection.
RECORDED_KEYS = ("max_candidates", "top_k", "mmr_lambda")


class E2EError(Exception):
    """The check could not be set up or did not pass."""


class RefusingProxy:
    """A local TCP listener used as HTTP(S)_PROXY: counts and closes every connection."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self._sock.settimeout(0.2)
        self.port = int(self._sock.getsockname()[1])
        self.connections = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> RefusingProxy:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join(2)
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except (TimeoutError, OSError):
                continue
            self.connections += 1
            conn.close()


@dataclass
class Prepared:
    run_dir: Path
    database: Path
    env: dict[str, str]
    slug: str
    topic: str
    recorded: dict[str, Any]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def prepare(
    source: Path,
    topic: str,
    *,
    run_dir: Path,
    proxy_port: int,
    server_port: int,
    root: Path = E2E_ROOT,
) -> Prepared:
    """Build the scratch folder and the server's environment. Refuses unsafe sources."""
    source = source.resolve()
    check_source(source / "eval.db", LIVE_DATABASE)
    run_dir = run_dir.resolve()
    if not run_dir.is_relative_to(root.resolve()):
        raise E2EError(f"the scratch folder must be under {root}")
    if run_dir.exists():
        raise E2EError(f"{run_dir} already exists; every run gets a new folder")
    cache, replies = source / "arxiv_cache" / "arxiv", source / "replies"
    record_path = source / "record.json"
    if not cache.is_dir() or not replies.is_dir() or not record_path.is_file():
        raise E2EError(f"{source} has no recorded arXiv cache, replies or record.json")
    recorded = json.loads(record_path.read_text(encoding="utf-8"))
    slug = expand_topic(topic).slug

    run_dir.mkdir(parents=True)
    shutil.copytree(cache, run_dir / "cache" / "arxiv")
    fixtures = run_dir / "fixtures"
    shutil.copytree(replies, fixtures)
    for version in ("label_v1", "overview_v1"):
        (fixtures / version).mkdir(exist_ok=True)
        payload = {"responses": [REFUSAL, REFUSAL]}  # one call and its retry, both refused
        (fixtures / version / f"{slug}.json").write_text(json.dumps(payload), encoding="utf-8")
    database = run_dir / "app.db"
    if database.resolve() == LIVE_DATABASE.resolve():  # defensive: cannot happen
        raise E2EError("refusing to use data/app.db")

    proxy = f"http://127.0.0.1:{proxy_port}"
    env = {
        **{k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")},
        "DATABASE_URL": f"sqlite:///{database}",
        "DATA_DIR": str(run_dir / "data"),
        "CACHE_DIR": str(run_dir / "cache"),
        "CACHE_TTL_DAYS": "36500",
        "USE_LLM_FIXTURES": "true",
        "LLM_FIXTURES_DIR": str(fixtures),
        "ANTHROPIC_API_KEY": "",
        "API_RUN_WORKER": "true",
        "API_ACCEPT_NEW_JOBS": "true",
        "LANDSCAPE_GLOBAL_LIMIT_PER_HOUR": "1",
        "WORKER_POLL_SECONDS": "0.5",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_ENDPOINT": proxy,  # a Hugging Face download, were one attempted, hits the listener
        "HTTP_PROXY": proxy,
        "HTTPS_PROXY": proxy,
        "ALL_PROXY": proxy,
        "http_proxy": proxy,
        "https_proxy": proxy,
        "all_proxy": proxy,
        "NO_PROXY": "",
        "no_proxy": "",
        "API_PORT": str(server_port),
        **{k.upper(): str(recorded["settings"][k]) for k in RECORDED_KEYS},
    }
    env.setdefault("USD_TO_INR", str(recorded["settings"].get("usd_to_inr") or ""))
    if not env["USD_TO_INR"]:
        raise E2EError("USD_TO_INR is needed (the stage budgets are in INR)")
    return Prepared(run_dir, database, env, slug, topic, recorded)


@dataclass
class Result:
    passed: bool = True
    failures: list[str] = field(default_factory=list)
    stages: list[tuple[str, str, float]] = field(default_factory=list)  # (status, stage, s)
    facts: dict[str, Any] = field(default_factory=dict)

    def check(self, ok: bool, message: str) -> None:
        if not ok:
            self.passed = False
            self.failures.append(message)


def migrate(env: dict[str, str]) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT / "backend",
        env=env,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        tail = "\n".join(done.stderr.strip().splitlines()[-10:])
        raise E2EError(f"the scratch database could not be migrated:\n{tail}")


def run_check(prepared: Prepared, proxy: RefusingProxy, port: int, timeout: float) -> Result:
    result = Result()
    env = prepared.env
    migrate(env)
    log_path = prepared.run_dir / "server.log"
    with log_path.open("w", encoding="utf-8") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1"]
            + ["--port", str(port)],
            cwd=ROOT / "backend",
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            _drive(prepared, result, f"http://127.0.0.1:{port}", timeout)
        finally:
            server.terminate()
            try:
                server.wait(30)
            except subprocess.TimeoutExpired:
                server.kill()
    result.facts["outbound_connections"] = proxy.connections
    result.check(proxy.connections == 0, f"{proxy.connections} outbound connection attempts")
    _ledger(prepared, result)
    return result


def _drive(prepared: Prepared, result: Result, base: str, timeout: float) -> None:
    with httpx.Client(base_url=base, trust_env=False, timeout=30) as api:
        deadline = time.monotonic() + 60
        while True:
            try:
                health = api.get("/api/health").json()
                break
            except httpx.TransportError:
                if time.monotonic() > deadline:
                    raise E2EError("the server did not start (see server.log)") from None
                time.sleep(0.5)
        result.facts["health"] = health
        gen = health["generation"]
        result.check(gen["available"] is True, f"generation not available: {gen}")
        result.check(gen["llm_replies"] == "fixtures", "the server is not in fixture mode")
        result.check(health["worker"] == "running", f"worker is {health['worker']}")

        started = time.monotonic()
        posted = api.post("/api/landscapes", json={"topic": prepared.topic})
        result.check(posted.status_code == 202, f"POST gave {posted.status_code}: {posted.text}")
        if posted.status_code != 202:
            return
        job_id = posted.json()["job_id"]
        last: tuple[str, str] | None = None
        status: dict[str, Any] = {}
        while time.monotonic() - started < timeout:
            status = api.get(f"/api/jobs/{job_id}").json()
            now = (status["status"], status["stage"])
            if now != last:
                result.stages.append((*now, round(time.monotonic() - started, 1)))
                last = now
            if status["status"] in TERMINAL:
                break
            time.sleep(0.5)
        result.facts["seconds"] = round(time.monotonic() - started, 1)
        result.facts["job"] = {k: status.get(k) for k in ("status", "stage", "error")}
        result.check(status.get("status") == "complete", f"job ended as {status}")
        if status.get("status") != "complete":
            return

        slug = prepared.slug
        doc = api.get(f"/api/landscapes/{slug}")
        result.check(doc.status_code == 200, f"GET landscape gave {doc.status_code}")
        body = doc.json()
        themes = body.get("themes", [])
        result.facts["landscape"] = {
            "themes": len(themes),
            "papers": len(body.get("papers", [])),
            "label_sources": sorted({t["label_source"] for t in themes}),
            "overview_source": body.get("overview_source"),
            "statement": body.get("coverage", {}).get("statement"),
        }
        result.check(len(themes) >= 1, "no theme")
        graph = api.get(f"/api/landscapes/{slug}/graph")
        papers = api.get(f"/api/landscapes/{slug}/papers")
        result.check(graph.status_code == 200, f"graph gave {graph.status_code}")
        result.check(papers.status_code == 200, f"papers gave {papers.status_code}")
        if papers.status_code == 200 and papers.json()["items"]:
            pid = papers.json()["items"][0]["paper_id"]
            detail = api.get(f"/api/papers/{pid}")
            result.check(detail.status_code == 200, f"paper detail gave {detail.status_code}")
            result.facts["evidence_spans"] = len(detail.json().get("evidence", []))
        result.facts["graph_nodes"] = len(graph.json().get("nodes", []))
        again = api.post("/api/landscapes", json={"topic": prepared.topic})
        result.check(
            again.status_code == 200 and again.json().get("cached") is True,
            f"the repeat POST gave {again.status_code}: {again.text}",
        )


def _ledger(prepared: Prepared, result: Result) -> None:
    engine = make_engine(f"sqlite:///{prepared.database}")
    try:
        with Session(engine) as session:
            query = (
                select(
                    LLMCall.model,
                    LLMCall.status,
                    func.count(),
                    func.coalesce(func.sum(LLMCall.cost_usd), 0.0),
                )
                .group_by(LLMCall.model, LLMCall.status)
                .order_by(LLMCall.model, LLMCall.status)
            )
            rows = [tuple(row) for row in session.execute(query)]
    finally:
        engine.dispose()
    result.facts["ledger"] = [
        {"model": m, "status": s, "requests": n, "cost_usd": c} for m, s, n, c in rows
    ]
    real = [r for r in rows if not str(r[0]).startswith("fixture/")]
    result.check(not real, f"ledger rows not from fixtures: {real}")
    result.check(all(r[3] == 0 for r in rows), "a ledger row has a non-zero cost")


def render(prepared: Prepared, result: Result) -> str:
    facts = result.facts
    lines = [
        "FIXTURE-ONLY END-TO-END CHECK (recorded arXiv responses and recorded model replies)",
        f"verdict: {'PASSED' if result.passed else 'FAILED'}",
        f"run folder: {prepared.run_dir.relative_to(ROOT)}",
        f"topic: {prepared.topic} ({prepared.slug})",
        "",
        "job stages (status, stage, seconds since POST):",
        *(f"  {status:<9} {stage:<9} {secs:>6.1f}" for status, stage, secs in result.stages),
        f"total: {facts.get('seconds', '?')} s",
        "",
        f"landscape: {json.dumps(facts.get('landscape'), ensure_ascii=False)}",
        f"graph nodes: {facts.get('graph_nodes')}  evidence spans on one paper: "
        f"{facts.get('evidence_spans')}",
        "ledger:",
        *(
            f"  {r['model']:<28} {r['status']:<14} {r['requests']:>3} requests  "
            f"${r['cost_usd']:.4f}"
            for r in facts.get("ledger", [])
        ),
        f"outbound connection attempts: {facts.get('outbound_connections')}",
        "",
        "Not validated by this check: live arXiv, a live model provider, model-written labels",
        "and overviews, and the plan's 'cold in <= 5 min' on live services.",
    ]
    if result.failures:
        lines += ["", "failures:", *(f"  - {f}" for f in result.failures)]
    return "\n".join(lines)


def main(source: Path, topic: str, timeout: float) -> int:
    run_dir = E2E_ROOT / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    port = free_port()
    with RefusingProxy() as proxy:
        try:
            prepared = prepare(
                source, topic, run_dir=run_dir, proxy_port=proxy.port, server_port=port
            )
            result = run_check(prepared, proxy, port, timeout)
        except (E2EError, RecordedImportError, subprocess.CalledProcessError) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    report = render(prepared, result)
    (prepared.run_dir / "report.txt").write_text(report + "\n", encoding="utf-8")
    (prepared.run_dir / "result.json").write_text(
        json.dumps({"passed": result.passed, "failures": result.failures,
                    "stages": result.stages, "facts": result.facts}, indent=2, default=str),
        encoding="utf-8",
    )
    print(report)
    return 0 if result.passed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds (default 600)")
    args = parser.parse_args()
    sys.exit(main(args.source, args.topic, args.timeout))
