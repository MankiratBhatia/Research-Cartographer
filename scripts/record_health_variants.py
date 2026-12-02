"""Record `GET /api/health` from the real app under three non-default settings.

    python -m scripts.record_health_variants frontend/fixtures/api

Run from the repo root with the backend venv active (`HF_HUB_OFFLINE=1` recommended). The
frontend's recorder (`npm run record:fixtures`) records the Development Mode API only; these
three states need other settings, so they are recorded here, in process, through FastAPI's
TestClient: GET only, no socket, no network, no job and no model request.

- `health-generation-available`: new jobs accepted, worker external.
- `health-worker-stopped`: an in-process worker whose thread has ended. Its entry point is
  replaced by a coroutine that returns at once, so the real readiness code reports
  `WORKER_UNAVAILABLE` with the API's own title and detail.
- `health-llm-fixtures`: Development Mode with `USE_LLM_FIXTURES=true`.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


async def _exit_at_once(settings: object, stop: object) -> None:
    return None


def record(out: Path, name: str, settings: Settings, stop_worker: bool = False) -> None:
    patch = mock.patch("app.worker.runner.run_worker", _exit_at_once) if stop_worker else None
    if patch is not None:
        patch.start()
    try:
        with TestClient(create_app(settings)) as client:
            if stop_worker:
                for _ in range(50):  # wait for the worker thread to end
                    if client.get("/api/health").json()["worker"] == "stopped":
                        break
                    time.sleep(0.05)
            response = client.get("/api/health", headers={"Accept": "application/json"})
    finally:
        if patch is not None:
            patch.stop()
    body = response.json()
    doc = {
        "name": name,
        "recorded_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "request": {"method": "GET", "path": "/api/health"},
        "status": response.status_code,
        "content_type": response.headers.get("content-type", "").split(";")[0],
        "headers": {},
        "body": body,
    }
    (out / f"{name}.json").write_text(json.dumps(doc, indent=2) + "\n")
    print(name, response.status_code, body["worker"], json.dumps(body["generation"]))


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    out = Path(argv[0])

    def accepting(run_worker: bool) -> Settings:
        return Settings(
            api_accept_new_jobs=True, landscape_global_limit_per_hour=1, api_run_worker=run_worker
        )

    record(out, "health-generation-available", accepting(run_worker=False))
    record(out, "health-worker-stopped", accepting(run_worker=True), stop_worker=True)
    record(out, "health-llm-fixtures", Settings(use_llm_fixtures=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
