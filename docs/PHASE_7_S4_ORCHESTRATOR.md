# Phase 7 step S4: the pipeline orchestrator

Recorded 2026-11-17 on branch `phase-7-api` (uncommitted). Plan step B2: the stage state
machine and checkpointing. Built by `platform-engineer`; review fixes by the main session.

## What was built

- **`app/pipeline/errors.py`:** `PipelineErrorCode`, the codes stored in `jobs.error_type`.
  `classify(exc, stage, *, checkpoint)` is a pure rule table that maps an exception to a code
  and a fixed, user-safe sentence. The only additions to that sentence are integers, never
  provider or arXiv text. `code_for_error_type` maps stored values, including the reaper's
  `Abandoned`, to a code for the API.
- **`app/pipeline/stages.py`:**
  - `PipelineDeps` holds dependencies that are built lazily. Its `prepare()` checks the
    configuration before any stage and sends nothing: the API key, `USD_TO_INR`, both models'
    prices, the three prompts and the alias table.
  - The `Stage` protocol and five adapters wrap the S3 in-job functions.
- **`app/pipeline/orchestrator.py`:**
  - `JobRequest` is the API's request record, stored in `checkpoint["request"]`.
  - `PipelineOrchestrator.run(session, job_id)` returns `completed`, `failed` or `lost`.
  - It runs only on a session bound to its worker.
  - It skips a stage whose checkpoint already exists and commits after every stage.
  - It records a failure only while this worker still owns the job, and logs the original
    error even when recording the failure is not possible.
  - It re-raises `CancelledError` without touching the job.
  - An error raised after the landscape and the job's completion are committed (for example
    the `data/out` file write) still counts as `completed`.

| Code | When |
|---|---|
| `NO_PAPERS_FOUND` | the search stored no papers; an empty pool at rank |
| `INVALID_TOPIC` | `TopicError` |
| `SERVICE_NOT_CONFIGURED` | no API key, no `USD_TO_INR`, an unpriced model, an invalid alias table |
| `UPSTREAM_LLM_ERROR` | `FatalProviderError` (the provider rejected the request) |
| `LLM_BUDGET_EXCEEDED` | `BudgetExhausted`; too few usable papers when the budget skipped some |
| `UPSTREAM_ARXIV_ERROR` | `ArxivError` / `httpx.HTTPError` in the search stage |
| `EXTRACTION_MOSTLY_FAILED` | too few usable papers otherwise, including transport failures |
| `JOB_ABANDONED` | the reaper's `Abandoned` (never stored by the orchestrator) |
| `INTERNAL_ERROR` | everything else, including `TopicMismatch` (the request and the job's topic disagree) |
| `TOPIC_TOO_BROAD` | catalogued, never emitted (owner decision) |

## Evidence

- **`make check`:** 2,349 passed. Ruff, format and mypy are clean. No existing test was edited.
- **`tests/test_orchestrator.py`:** 72 tests, using stub stages. They include the plan's test:
  stage 3 raises, the job is `failed` with `error_type` set, and the stage 1–2 checkpoints are
  kept. They also cover every classification path, message safety, lost leases, an API cancel,
  `CancelledError`, configuration errors and an error after the commit.
- **`tests/test_resume.py`:** 4 tests on the real stages with fakes only. They include the
  plan's test: a worker killed during extraction is resumed by another worker, which skips
  search and rank and sends no request for the papers already saved.
- **Invariant review: pass, no blockers.** It confirmed that every stage is safe to re-run if
  the process died before the stage's commit. Fixed after the review:
  - an error after the completion commit was being reported as `lost`;
  - `TopicMismatch` was `INVALID_TOPIC`;
  - the alias table was not checked before the paid stages.

## Requirements carried to S5 (the worker)

1. **Build the LLM client factory once per worker process.** Pass it as
   `PipelineDeps(make_client=...)`. Without that, each job opens an Anthropic client that is
   never closed. Run `prepare()` once at startup and refuse to claim jobs if it fails, so a
   misconfigured worker does not fail the whole queue.
2. **Call `configure_logging` at startup.** Settle `Settings.anthropic_api_key`: it is a plain
   `str`, and a traceback renderer that prints locals could show it. Decision: change it to
   `SecretStr`, reviewed by the security reviewer.
3. **Wrap `run()` in a catch-all.** Database errors while recording a failure or completion,
   `LookupError` and `BaseException`s other than `CancelledError` can still escape. The
   catch-all rolls back, logs, replaces the session and leaves the job to lease recovery.
4. **On a `lost` outcome, write nothing and do not release.** On a shutdown, `release()`. On a
   user cancel, do nothing: the API already cancelled the row.
5. **Keep lease renewal and cancellation polling working in practice.** Rank and graph are
   synchronous and CPU-bound, so they block the event loop while they run. Polling and lease
   renewal must still work around them: progress updates renew the lease, and the 20-minute
   lease is far longer than either stage.
6. **Decide how to treat transient database errors.** A `database is locked` error inside a
   stage is currently classified `INTERNAL_ERROR` and fails the job. Decide whether it should
   instead leave the job for recovery.
