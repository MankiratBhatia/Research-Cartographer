"""Run the pipeline worker until Ctrl-C or SIGTERM: `make worker`.

Run from the repo root with the backend venv active. The worker claims queued landscape
jobs from the database (`DATABASE_URL`) one at a time and runs them search -> rank ->
extract -> graph -> map; it also resumes jobs whose worker died (`RESUME_JOBS`).

Each job it runs calls the Anthropic API and spends money (within the per-job request and
cost caps) unless USE_LLM_FIXTURES=true; needs USD_TO_INR, and ANTHROPIC_API_KEY unless in
fixture mode. A misconfigured worker refuses to start and claims nothing. On a stop signal
the running job is released and resumes from its checkpoint on the next worker start
(with RESUME_JOBS=false it is failed as abandoned instead). A signal is seen only between
steps: during the rank and graph stages, which block, it waits until the stage ends.
Nothing enqueues jobs yet: the API (Phase 7 S6) will.
"""

from __future__ import annotations

import asyncio
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import get_settings  # noqa: E402
from app.llm.types import LLMConfigError  # noqa: E402
from app.worker.runner import WorkerNotReady, run_worker  # noqa: E402


async def main() -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    try:
        await run_worker(get_settings(), stop)
    except (WorkerNotReady, LLMConfigError) as exc:
        print(f"worker refused to start: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
