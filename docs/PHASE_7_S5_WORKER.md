# Phase 7 step S5: the worker

Recorded 2026-11-19 on branch `phase-7-api` (uncommitted). Plan step B3: the asyncio worker
loop, the stale-job reaper and resume. Built by the main session.

## What was built

- **`app/worker/runner.py`:** the `Worker` runs one job at a time. Each turn of its loop:
  1. **Recovery.** Running jobs whose lease expired and that cannot be resumed are failed
     `Abandoned` (`fail_unresumable`): CLI jobs, and worker jobs that already had
     `WORKER_MAX_ATTEMPTS` claims. With `RESUME_JOBS=false`, every expired running job is
     failed instead, including a job released at shutdown or given back for a retry: with
     resume off, no job is ever continued. Only expired leases are touched, so another
     worker's live job is never killed.
  2. **Take a job.** First the oldest resumable expired job (`reclaim_expired`, only when
     `RESUME_JOBS=true`), else the oldest queued job (`claim_next`).
  3. **Run it** on a fresh session bound to this worker, so every job write is fenced.
  - A watcher reads the job row every `WORKER_POLL_SECONDS` on its own session. It stops the
    run when the API cancelled the job or another worker took it over.
  - `run_worker` is the process entry point (`make worker`, `scripts/worker.py`). It
    configures logging, builds the LLM provider once and closes it on exit, and checks the
    configuration before it claims anything. A misconfigured worker exits with status 2.
- **How a run ends:**

  | Result | Cause | The worker writes |
  |---|---|---|
  | `completed` / `failed` | the orchestrator's outcome | nothing more |
  | `lost` | taken over or reaped | nothing |
  | `cancelled` | the API cancelled the job | nothing (the API already did) |
  | `released` | shutdown (stop signal or the worker task cancelled) | `release()`: lease ended, attempt refunded |
  | `retry` | transient database error | `release(count_attempt=True)` |
  | `crashed` | any other error escaping the orchestrator | nothing: lease recovery resumes it |

  `released` and `retry` become `lost` when the job can no longer be given back (it was
  completed, reaped or taken over meanwhile). After a `retry`, the loop waits one poll before
  its next turn.

- **Supporting changes:**
  - **Orchestrator:** new outcome `interrupted`, returned for a transient database error
    (`errors.is_transient_database_error`: SQLite busy or locked only, decided by the
    driver's error code when present).
  - **`JobRepository.release`:** new `count_attempt` option.
  - **`app.pipeline.extract`:** `shared_client_factory` gives one provider per process, with
    `close()`; `AnthropicProvider.aclose()` closes the connection pool. Provider construction
    stays in `app/pipeline/`, inside the LLM import boundary (`tests/test_llm_call_sites.py`).
  - **`Settings.anthropic_api_key`** is now a `SecretStr`.

## The six requirements carried from S4

1. **The LLM client factory is built once per worker process,** and `prepare()` runs once at
   startup. If the check fails, the worker raises `WorkerNotReady` and claims nothing.
2. **`configure_logging` runs at startup.** The API key is a `SecretStr`, so its repr, its
   `str()` and the settings' JSON dump are masked.
3. **There is a catch-all.** An `Exception` escaping `run()` is rolled back and logged, and
   the job is left to lease recovery (`crashed`). A `BaseException` such as
   `KeyboardInterrupt` is rolled back, logged and re-raised, since it ends the process. Every
   job gets a fresh session, which is closed afterwards. A failure to read the queue is
   logged and retried on the next turn.
4. **Each kind of stop writes only what it should.** A `lost` run writes nothing. A
   shutdown releases the job. A user cancel writes nothing.
5. **Lease and cancellation polling.** The rank and graph stages still block the event loop.
   The watcher catches up when they return, and progress updates renew the lease. The
   watcher does not renew the lease itself: a hung stage must let its lease lapse so another
   worker can resume the job.
6. **Transient database errors are retried, not failed (decision).** A `database is
   locked` error inside a stage no longer fails the job with `INTERNAL_ERROR`. The
   orchestrator returns `interrupted` and the worker gives the job back with its attempt
   counted, so it is retried from its checkpoint after one poll. After
   `WORKER_MAX_ATTEMPTS` the job ends `Abandoned`. A lock error after the job's completion
   was committed still counts as `completed`. Other database errors are still real
   failures.
   - **Known limit:** a retry re-sends paid requests that were not saved. Extraction
     insights are saved one by one, so they are reused. The landscape is stored in one
     transaction, so a lock at that commit discards the label and overview replies, and the
     retry pays for those requests again: at most 16 requests per attempt. That spend stays
     inside the job's budget, which counts requests across every attempt
     (`build_landscape_in_job`). S4's resume already behaved this way; S5 adds a path that
     triggers it sooner.

## Evidence

- **`make check`:** 2,381 passed. Ruff, format and mypy are clean. No existing test was edited.
- **`tests/test_worker.py`:** 32 tests. One is the plan's resume test, run through the
  worker loop on the real stages: a worker stopped mid-extraction is resumed by another,
  which sends no request for the papers already saved. The rest use stub stages, covering:
  - claim and complete;
  - resume at the checkpoint, ahead of queued jobs;
  - recovery that spares a live job, and failure instead of resume when `RESUME_JOBS=false`;
  - API cancel, takeover, a reap during the run, shutdown release and resume by the next
    worker, a shutdown after a takeover (nothing released), and cancelling the worker task
    itself;
  - a released job with `RESUME_JOBS=false`, which is failed on the next turn;
  - lock retry, `Abandoned` after the maximum attempts, and a lock after completion;
  - the catch-all, and a queue read failure;
  - refusal to start when misconfigured;
  - the loop over two jobs;
  - one provider that is closed on exit;
  - the masked key.
- **Smoke run** on a throwaway database in fixture mode: the worker started and stopped
  cleanly on SIGINT (exit 0). With no API key it refused to start (exit 2).

## Reviews

- **Invariant review: pass, no blockers.** Fixed after the review:
  - a shutdown reported `released` when nothing was released;
  - a lock error after completion was reported as `interrupted`;
  - `BaseException`s were not logged;
  - a misplaced paragraph in the `errors.py` docstring;
  - the claim that a retry repeats no paid work.

  `RESUME_JOBS=false` with release or retry is now documented and tested, and the plan's
  resume test is added at worker level.
- **Security review: pass, no blockers.** The `SecretStr` change is sound. Paid work stays
  bounded because the budget counts per job across attempts, not per attempt. Fixed after
  the review:
  - the loop now waits one poll after a retry;
  - the provider is closed even when building the engine fails.

  Left as they are:
  - `s2_api_key` stays a plain string until the step that first reads it;
  - a failing database gives one logged traceback per poll;
  - SIGTERM during a blocking stage waits for the stage to end (set a compose
    `stop_grace_period` when the worker gets a service).

## Requirements carried to S6 (the API)

1. **Start the worker in the FastAPI lifespan** (one container, plan section 16), with a
   stop event set on shutdown.
2. **Run the synchronous stages off the event loop.** Rank and graph block it, and in one
   process they would also block API requests. Running them with `asyncio.to_thread` needs
   a check that the session's SQLite connection may be used from another thread.
3. **Show only the mapped code and fixed sentence for a failed job.** CLI-started jobs still
   store raw exception text in `error_message`, so the API must not return it.
4. **Decide where the worker is wired.** `run_worker` is a second wiring point beside
   `app/main.py`. With lifespan wiring, the composition should move to `main.py`, or the
   rule in `CLAUDE.md` should name the worker's entry point.
5. **Store the request when enqueueing.** The API puts `JobRequest` in the queued job's
   checkpoint. A cancel is a plain status write on an unbound session, and the worker's
   watcher picks it up within one poll.
