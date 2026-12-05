"""Record the build flow's API responses for the frontend, at zero spend (FIXTURE-ONLY).

    python -m scripts.record_build_flow frontend/fixtures/api/build

Run from the repo root with the backend venv active. The frontend's own recorder
(`npm run record:fixtures`) only sends GET requests to the Development Mode API, which refuses
every build, so it cannot record a build request or a job's states. This script records them
from a real `uvicorn` server set up exactly as `make e2e-fixtures` sets it up
(`scripts/e2e_fixture_check.py`): a scratch folder under `data/e2e/`, a scratch database (never
`data/app.db`), recorded arXiv responses, recorded model replies (`USE_LLM_FIXTURES=true`),
a blank API key, and outbound traffic sent to a local listener that refuses it.

What it records (one JSON file per response, the format of `scripts/record-fixtures.ts` plus
the request body and a `source` note):

- Generation Mode server: its health; the empty topic list before any build; a new topic
  (202 with a cancel token); the same topic again (202 joined, no token); a second topic
  queued behind it and cancelled (DELETE without and with its token, then the cancelled job);
  the first job's first answer in each status and stage until it is complete; the topic list
  after the build; the same topic once more (200 cached); a cancel of the finished job (409);
  a third topic with no recorded arXiv response at all, so every blocked live request fails
  and the job fails at search, as an arXiv outage would; a fourth new topic over this
  address's limit (429 with Retry-After); an invalid topic (422); unknown and malformed job
  ids (404, 422).
- Development Mode server on the same scratch database: a new topic (503 NEW_JOBS_DISABLED)
  and the stored topic (200 cached, which needs no build), also spelled with a trailing full
  stop (same slug on the server, no exact match in the Atlas's local list).

Every status is checked against the one its file name stands for, and the failing job must
end with UPSTREAM_ARXIV_ERROR; any surprise stops the run. The output folder's old `*.json`
files are removed first, so a set always comes from one run; for that reason any folder whose
path does not end in `fixtures/api/build` is refused before anything is created or deleted.

Every response comes from the real app on recorded data. None of it is live validation: the
files say so in `source`, and the report printed at the end is headed FIXTURE-ONLY.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402

from scripts.e2e_fixture_check import (  # noqa: E402
    DEFAULT_SOURCE,
    DEFAULT_TOPIC,
    E2E_ROOT,
    TERMINAL,
    E2EError,
    Prepared,
    RefusingProxy,
    free_port,
    migrate,
    prepare,
)

SOURCE_NOTE = (
    "FIXTURE-ONLY: recorded by scripts/record_build_flow.py from a fixture-mode scratch "
    "server (recorded arXiv responses and model replies, internet blocked, zero spend)"
)
CANCELLED_TOPIC = "dense passage retrieval"  # queued behind the first job, then cancelled
# No recorded arXiv response matches any of its queries. (A topic that is only partly
# recorded, such as "text-to-motion diffusion model", gets past search and then fails on a
# missing reply file, a harness artefact reported as INTERNAL_ERROR: not a useful recording.)
FAILING_TOPIC = "origami folding robotics"
LIMITED_TOPIC = "graph neural networks"  # over this address's limit
PAUSED_TOPIC = "speculative decoding"  # Development Mode refuses it
# The stored topic with a trailing full stop: no exact match in the Atlas's local list, the
# same slug on the server, so the POST is answered 200 cached (a real answer, not a filter).
VARIANT_TOPIC = DEFAULT_TOPIC + "."
# Per-address limit: three created jobs (the first, the cancelled one, the failing one), so
# the fourth is refused by the per-address rule and the API's sentence ("from this address")
# is true. The global limit stays above it.
ADDRESS_LIMIT = 3
GLOBAL_LIMIT = 10
KEPT_HEADERS = ("retry-after", "location")
UNKNOWN_JOB = "00000000-0000-4000-8000-000000000000"


class Recorder:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.written: list[str] = []

    def save(
        self, name: str, response: httpx.Response, expect: int, body: Any = None
    ) -> httpx.Response:
        """Write the recording, after checking the status is the one the name stands for."""
        if response.status_code != expect:
            raise E2EError(
                f"{name}: expected HTTP {expect}, got {response.status_code}: {response.text}"
            )
        request = response.request
        doc: dict[str, Any] = {
            "name": name,
            "recorded_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "source": SOURCE_NOTE,
            "request": {"method": request.method, "path": request.url.raw_path.decode()},
            "status": response.status_code,
            "content_type": response.headers.get("content-type", "").split(";")[0],
            "headers": {k: response.headers[k] for k in KEPT_HEADERS if k in response.headers},
            "body": response.json() if response.content else None,
        }
        if body is not None:
            doc["request"]["body"] = body
        (self.out / f"{name}.json").write_text(json.dumps(doc, indent=2) + "\n")
        self.written.append(
            f"{response.status_code}  {request.method:<6} "
            f"{request.url.raw_path.decode():<48} {name}.json"
        )
        return response


def _post(api: httpx.Client, rec: Recorder, name: str, topic: str, expect: int) -> Any:
    payload = {"topic": topic}
    return rec.save(name, api.post("/api/landscapes", json=payload), expect, body=payload).json()


def _job(api: httpx.Client, rec: Recorder, name: str, job_id: str, status: str) -> None:
    response = rec.save(name, api.get(f"/api/jobs/{job_id}"), 200)
    if response.json()["status"] != status:
        raise E2EError(f"{name}: expected a {status} job, got {response.json()['status']}")


def _check(ok: bool, message: str) -> None:
    if not ok:
        raise E2EError(message)


def _wait_for_server(api: httpx.Client) -> dict[str, Any]:
    deadline = time.monotonic() + 90
    while True:
        try:
            return dict(api.get("/api/health").json())
        except httpx.TransportError:
            if time.monotonic() > deadline:
                raise E2EError("the server did not start (see server.log)") from None
            time.sleep(0.5)


def _follow(api: httpx.Client, rec: Recorder, prefix: str, job_id: str, timeout: float) -> str:
    """Record the job's first answer in each (status, stage) until it is final."""
    seen: set[tuple[str, str]] = set()
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        response = api.get(f"/api/jobs/{job_id}")
        body = response.json()
        key = (body["status"], body["stage"])
        if key not in seen:
            seen.add(key)
            name = f"{prefix}-{body['status']}" + (
                f"-{body['stage']}" if body["status"] == "running" else ""
            )
            rec.save(name, response, 200)
        if body["status"] in TERMINAL:
            return str(body["status"])
        time.sleep(0.2)
    raise E2EError(f"job {job_id} did not finish in {timeout} s")


def _serve(
    prepared: Prepared, env: dict[str, str], port: int, log_name: str
) -> subprocess.Popen[bytes]:
    log = (prepared.run_dir / log_name).open("w", encoding="utf-8")
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1"]
        + ["--port", str(port)],
        cwd=ROOT / "backend",
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )


def _stop(server: subprocess.Popen[bytes]) -> None:
    server.terminate()
    try:
        server.wait(30)
    except subprocess.TimeoutExpired:
        server.kill()


def record_generation(prepared: Prepared, rec: Recorder, port: int, timeout: float) -> None:
    env = {
        **prepared.env,
        "LANDSCAPE_RATE_LIMIT_PER_HOUR": str(ADDRESS_LIMIT),
        "LANDSCAPE_GLOBAL_LIMIT_PER_HOUR": str(GLOBAL_LIMIT),
        "WORKER_POLL_SECONDS": "2",  # long enough to see a job while it is still queued
    }
    server = _serve(prepared, env, port, "server-generation.log")
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30) as api:
            _wait_for_server(api)
            health = rec.save("health-generation-running", api.get("/api/health"), 200).json()
            _check(health["generation"]["available"] is True, f"generation off: {health}")
            topics = rec.save("topics-empty", api.get("/api/topics"), 200).json()
            _check(topics == [], f"the scratch database is not empty: {topics}")

            first = _post(api, rec, "post-created", prepared.topic, 202)
            _check(first["joined"] is False and bool(first["cancel_token"]), "not a new job")
            joined = _post(api, rec, "post-joined", prepared.topic, 202)
            _check(joined["joined"] is True and joined["cancel_token"] is None, "not a join")

            queued = _post(api, rec, "post-created-second", CANCELLED_TOPIC, 202)
            _job(api, rec, "job-second-queued", queued["job_id"], "queued")
            rec.save("cancel-forbidden", api.delete(f"/api/jobs/{queued['job_id']}"), 403)
            rec.save(
                "cancel-accepted",
                api.delete(
                    f"/api/jobs/{queued['job_id']}",
                    headers={"X-Cancel-Token": queued["cancel_token"]},
                ),
                204,
            )
            _job(api, rec, "job-cancelled", queued["job_id"], "cancelled")

            outcome = _follow(api, rec, "job", first["job_id"], timeout)
            _check(outcome == "complete", f"the first job ended as {outcome} (see server log)")
            rec.save("topics-after-build", api.get("/api/topics"), 200)
            cached = _post(api, rec, "post-cached", prepared.topic, 200)
            _check(cached["cached"] is True, f"not cached: {cached}")
            rec.save(
                "cancel-finished",
                api.delete(
                    f"/api/jobs/{first['job_id']}",
                    headers={"X-Cancel-Token": first["cancel_token"]},
                ),
                409,
            )

            failing = _post(api, rec, "post-created-failing", FAILING_TOPIC, 202)
            outcome = _follow(api, rec, "job-failing", failing["job_id"], timeout)
            failed = api.get(f"/api/jobs/{failing['job_id']}").json()
            _check(
                outcome == "failed" and failed["error"]["code"] == "UPSTREAM_ARXIV_ERROR",
                f"the failing job ended as {outcome} / {failed['error']}",
            )

            limited = _post(api, rec, "post-rate-limited", LIMITED_TOPIC, 429)
            _check(limited["code"] == "RATE_LIMITED", f"not rate-limited: {limited}")
            _post(api, rec, "post-invalid-topic", "   ", 422)
            rec.save("job-not-found", api.get(f"/api/jobs/{UNKNOWN_JOB}"), 404)
            rec.save("job-invalid-id", api.get("/api/jobs/not-a-job-id"), 422)
    finally:
        _stop(server)


def record_development(prepared: Prepared, rec: Recorder, port: int) -> None:
    env = {
        **prepared.env,
        "API_RUN_WORKER": "false",
        "LANDSCAPE_GLOBAL_LIMIT_PER_HOUR": "0",
    }
    server = _serve(prepared, env, port, "server-development.log")
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30) as api:
            _wait_for_server(api)
            paused = _post(api, rec, "post-paused", PAUSED_TOPIC, 503)
            _check(paused["code"] == "NEW_JOBS_DISABLED", f"not paused: {paused}")
            _post(api, rec, "post-cached-development", prepared.topic, 200)
            variant = _post(api, rec, "post-cached-variant", VARIANT_TOPIC, 200)
            _check(variant["slug"] == prepared.slug, f"the variant has another slug: {variant}")
    finally:
        _stop(server)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    out = Path(argv[0]).resolve()
    # Every *.json in the folder is deleted below, so only a `fixtures/api/build` folder is
    # accepted: passing `frontend/fixtures/api` (or any other `build`) by mistake must not delete
    # recordings or anything else.
    if out.parts[-3:] != ("fixtures", "api", "build"):
        print(f"error: the output folder must end in fixtures/api/build, not {out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):  # a recording set is always made in one run
        old.unlink()
    rec = Recorder(out)
    run_dir = E2E_ROOT / ("record-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"))
    with RefusingProxy() as proxy:
        port = free_port()
        prepared = prepare(
            DEFAULT_SOURCE,
            DEFAULT_TOPIC,
            run_dir=run_dir,
            proxy_port=proxy.port,
            server_port=port,
        )
        migrate(prepared.env)
        record_generation(prepared, rec, port, timeout=600)
        record_development(prepared, rec, free_port())
        outbound = proxy.connections
    print("FIXTURE-ONLY RECORDING (recorded arXiv responses and model replies, zero spend)")
    print(f"scratch folder: {run_dir.relative_to(ROOT)}")
    print(*rec.written, sep="\n")
    print(f"outbound connection attempts refused: {outbound}")
    if outbound == 0:  # the failing topic must have tried (and been refused) live arXiv
        print("error: the failing topic made no outbound attempt", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
