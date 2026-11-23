# Phase 7 step S6: the HTTP API

Recorded 2026-11-19 on branch `phase-7-api` (uncommitted). Plan steps B4 to B11:
- typed errors;
- every endpoint in section 14.1 except health, which is unchanged;
- the cache-hit path, duplicate-job join and `force_refresh`;
- rate limiting and CORS;
- API tests.

Built by the main session.

## What was built

- **`app/api/errors.py`:** every error is an RFC 7807 problem (`application/problem+json`,
  `{type, title, status, detail, instance, code}`).
  - `code` is the stable field a client branches on. It holds the pipeline codes for failed
    jobs, and the API's own codes (`ApiErrorCode`) otherwise.
  - `detail` is a fixed sentence, or field names with pydantic's message templates. It never
    holds exception text or echoed input.
  - Handlers cover:
    - validation errors (422 `INVALID_REQUEST`);
    - unknown routes and methods (404 `NOT_FOUND`, 405 `METHOD_NOT_ALLOWED`);
    - SQLite busy or locked (503 `SERVICE_UNAVAILABLE` with `Retry-After`);
    - anything else (500 `INTERNAL_ERROR`, logged with its traceback, never returned).
- **`app/api/deps.py`:** the session, the settings and the limits all come from `app.state`.
  `create_app(settings)` builds the engine from the settings it is given, so tests run over
  their own database.
- **`app/api/schemas.py`:** the request and response models: `JobStatusDTO`,
  `PaperDetailDTO`, `PapersPage`, `TopicSummary`, `JobAccepted` and `LandscapeCached`. Every
  timestamp is UTC (SQLite returns naive times).
- **Routers:**

  | Endpoint | Behaviour |
  |---|---|
  | `POST /api/landscapes` | 200 `cached` if a current, reloadable landscape exists (unless `force_refresh`); 202 `joined` if a job is in flight; else 202 with a new queued job, its request in `checkpoint["request"]` and a cancel token for the creator only |
  | `GET /api/jobs/{id}` | `JobStatusDTO`; `Retry-After: 2` while queued or running; a failed job shows its code, title and a fixed sentence (the stored message only when the orchestrator wrote it) |
  | `DELETE /api/jobs/{id}` | needs `X-Cancel-Token`; 204 (also when already cancelled), 403 without the right token, 409 once finished |
  | `GET /api/landscapes/{slug}[?version=n]` | the stored document; 404 if there is none; 410 if this version can no longer be reloaded |
  | `GET /api/landscapes/{slug}/graph` | `?max_nodes` (concept nodes; papers are always kept; capped at `MAX_CONCEPT_NODES`) and `?kinds=` |
  | `GET /api/landscapes/{slug}/papers` | `?theme_id`, `?role`, `?limit` (at most 100), `?offset`; returns a page |
  | `GET /api/papers/{arxiv_id}` | the paper, one insight and its evidence spans; `?insight_id=` picks another; stale insights flagged |
  | `GET /api/topics` | current landscapes, newest first |

- **`app/main.py`** wires everything up. With `API_RUN_WORKER=true`, the lifespan starts
  `BackgroundWorker` (`app/worker/runner.py`): `run_worker` on its own thread and event loop.
  The blocking rank and graph stages therefore never block the API's loop, which meets S5's
  carried requirement 2 without changing the stages. The default is `false`, so `make run`
  and the tests never spend money. The worker is stopped on shutdown and the engine disposed.
- **Storage reads added:**
  - `LandscapeRepository.by_version` and `recent_current`;
  - `InsightRepository.for_paper`;
  - `JobRepository.create(checkpoint=)`.

  No schema change.

## Decisions and deviations from plan section 14

1. **No `slowapi`: an in-repo limiter, so no new dependency.** It counts only requests that
   would create a new paid job. Cache hits and joins are free, which `slowapi` cannot express.
   There are two limits:
   - per connecting address: `LANDSCAPE_RATE_LIMIT_PER_HOUR`, 10;
   - for all addresses together: `LANDSCAPE_GLOBAL_LIMIT_PER_HOUR`, a new setting.

   **`LANDSCAPE_GLOBAL_LIMIT_PER_HOUR` defaults to 0**, which means no new paid job: 503
   `NEW_JOBS_DISABLED`. That follows the spending review below. Both limits are in memory and
   per process, so they are not a cumulative budget.
2. **Kill-switch: `API_ACCEPT_NEW_JOBS` (new setting, default `true`).** When `false`, a
   request that would start a paid job gets 503 `NEW_JOBS_DISABLED`; cached landscapes and
   joins are still served.
3. **Only the creating request can cancel.** It gets a `cancel_token`, and `DELETE` needs it
   as `X-Cancel-Token`. Only the token's sha256 is stored, in `checkpoint["cancel"]`. A job id
   is not secret, since every request that joins a job is told it.
4. **If the in-process worker has died,** a request that would create a job gets 503
   `WORKER_UNAVAILABLE` instead of a job nothing will run. A worker in another process cannot
   be seen from the API.
5. **Additive fields:** `version` on the cached reply; `joined`, `status_url` and
   `cancel_token` on 202 (plus a `Location` header). `/papers` returns
   `{total, limit, offset, items}` instead of a bare list.
6. **A paper's default insight** is the newest current `ok` one, else the newest current one.
   An insight is stale when its `source_hash` no longer matches the paper's text, for example
   after a re-ingested arXiv revision. A stale insight is never the default, and when asked
   for, it is flagged and returned without evidence spans, whose offsets would point at the
   wrong words.
7. **A current landscape that cannot be reloaded** (its job row is gone) is not answered as
   cached; the request queues a rebuild. A GET for it returns 410.
8. **Deferred to S7:** the OpenAPI → TypeScript script (B12), checkpoint 7 (the curl → poll →
   landscape run) and the `/api/health` readiness fields, which are still Phase 0
   placeholders.
   *Done since (2026-11-23, `docs/PHASE_7_CLOSEOUT.md`): readiness in CP1, the contract
   `docs/api/openapi.json` and the TypeScript check in CP4, and checkpoint 7 on recorded data
   only (`make e2e-fixtures`); a live cold run is not validated.*

## Evidence

- **`make check`:** 2,434 passed. Ruff, format and mypy are clean. No existing test file was
  edited.
- **`tests/test_api.py`:** 53 tests. They cover every plan test for B5 to B11:
  - a new topic → 202 and a queued job;
  - the same topic → join, whether the job is queued or running;
  - a cached topic → 200 with no job;
  - `force_refresh` → version 2, with version 1 no longer current;
  - job status following the stages, driven with stub stages;
  - the 11th new landscape in an hour → 429;
  - an OpenAPI schema with no warnings.

  They also cover:
  - every typed error, including no 500 for oversized numbers or bodies;
  - raw text never shown for a failed job;
  - the cancel token, and a cancel racing a claim;
  - the global limit, the kill-switch, a dead worker, and the create and topic races;
  - stale and default insights, and evidence offsets that match the abstract;
  - CORS;
  - the worker switch.

  End-to-end tests build real landscapes through the worker on the real stages (fake arXiv,
  embedder and model).
- **Smoke run** under uvicorn on a scratch database, with the worker off: POST gave 202 with
  `Location`, a repeat POST joined, GET returned `Retry-After: 2`, DELETE returned 204, and a
  missing landscape gave a typed 404.

## Reviews

- **Invariant review: changes required, now fixed.**
  - Blocker: stale insights could return evidence offsets that point into changed text.
    Fixed, as decision 6 above.
  - Also fixed:
    - a cancel racing a claim gave a wrong 409;
    - a non-reloadable landscape was answered as cached;
    - missing tests (a join while running, the create race with the limit refunded, the
      default insight).
- **Security review: changes required, now fixed.**
  - Highs:
    - anyone could cancel a job, using the id a join returns (decision 3);
    - no global ceiling or kill-switch (decisions 1 and 2).
  - Mediums:
    - a dead worker queued unrunnable jobs (decision 4);
    - unbounded integers caused 500s (now `le=2**31-1`);
    - a race creating a new topic's slug caused a 500 (now a savepoint with a re-read);
    - no body bound on the topic (now `max_length=1000`).
  - Low: reload errors other than `LandscapeError` now give 410.

## Open items

- **Behind a reverse proxy,** every client shares the proxy's address unless uvicorn is told to
  trust the proxy (`--proxy-headers`, `--forwarded-allow-ips`). `X-Forwarded-For` is never
  read by the app. This is Phase 10 deployment configuration.
- **Queued jobs are never reaped** (a known gap in `CLAUDE.md`). With the worker in another
  process that is down, POST still queues jobs that wait. Queued-job recovery is still to be
  defined.
- **Slug collisions:** topics that differ only in punctuation share a slug (`C++` and `C#` →
  `c`). This existed before S6 and is now reachable over HTTP.
- **`/graph` and `/papers` rebuild the whole document on every request.** Caching is Phase 9
  hardening.
- **Rendering obligation for Phase 8.** These are returned verbatim and must be rendered as
  text, never as markup:
  - paper titles, abstracts and authors;
  - evidence quotes;
  - insight fields;
  - topic text;
  - model-written theme text and the overview.

  Build arXiv links from the validated id, not from the stored URLs. Strip the version suffix
  before calling `/api/papers/{id}`. Pass `evidence_insight_id` to see the evidence an edge
  used.
- **`CLAUDE.md` (S8, done 2026-11-23):**
  - name `run_worker` as the second wiring point beside `app/main.py`;
  - document the API, the limits and the two new settings.

## Spending review (2026-11-19, no API call made)

The account has **$3.90** of credit left and the owner does not intend to add more. The
figures below come from the code and `.env` (`USD_TO_INR=93.61`, `MAX_COST_INR_PER_JOB=25`,
`EXTRACTION_MODEL=claude-haiku-5-5`), not from any request.

- **A job has two paid stages, each with its own budget,** set by the ledger's purpose scopes
  (`EXTRACTION_PURPOSES`, `LANDSCAPE_PURPOSES`). Search, rank and graph make no paid call:
  arXiv is free and the embedder runs locally.
  - **Extraction:** at most 60 requests and ₹25, which is $0.267. Each request's worst case is
    about $0.0065 to $0.0081: its input bytes at the dearest input rate, plus 8,192 output
    tokens. 60 requests would come to more than $0.267, so the ₹25 cap is the one that binds.
  - **Landscape:** at most 16 requests (2 sections × 2 logical calls × 4 attempts), each at
    most about $0.014 for a 60 KB fact sheet. That is about $0.22, under its own ₹25
    ($0.267).
  - **Hard cap per job: ₹50, which is $0.534.** It is not ₹25: the earlier "₹25 per job"
    describes one stage only.
- **Exchange rate.** The budget converts the price table's USD costs to INR at the configured
  rate and compares them with ₹25. Spend in USD is therefore bounded at 25 / 93.61 per stage,
  whatever the market rate is. A lower configured `USD_TO_INR` would raise the USD cap.
- **Margin.** Input is priced at one token per byte, which overestimates the real token count
  about 3 to 4 times. Output is priced at `max_tokens`. Even allowing the price table to be
  50% below the provider's real prices, a job stays under about **$0.80**.
- **Retries and recovery** do not add spend. Both stage budgets count every request the job
  ever sent, across all attempts: a resumed job, a retry after a lock, and transport retries
  inside a call. A request still in flight or of unknown cost counts at its worst case.
  Worker attempts are capped at 3, but the budget is per job, not per attempt.
- **Concurrency.**
  - Within a job, every reservation takes the job's row lock and checks the worst case, so
    `LLM_CONCURRENCY` cannot overshoot.
  - One worker owns a job (fencing), and a stalled worker's requests are refused once its
    lease lapses.
  - There is **no budget across jobs.** Total exposure is the number of jobs that run times
    $0.534. The API's hourly window resets when the process restarts, is per process, and does
    not see CLI jobs.
- **Hourly exposure.**
  - At the previous default of 20 jobs per hour: 20 × $0.534 = $10.68 per hour (about $16 with
    the margin), well over $3.90.
  - A single address at 10 per hour could reach $5.34.
  - No positive hourly value keeps total spend under $3.90 over time, since the window is not
    cumulative.

  **Decision: the default is 0, so the maximum theoretical hourly exposure through the API is
  $0.** `API_ACCEPT_NEW_JOBS` stays as the emergency switch, and `API_RUN_WORKER` stays
  `false`.
- **State of `data/app.db`, read only:** 17 complete jobs and none queued or running, so
  `make worker` would find nothing to run. Real spend recorded so far is $0.0378 over 46
  requests.
- **What still spends money,** when run with a real key and `USE_LLM_FIXTURES` unset:
  - `make extract` and `make landscape`, which bypass the API limits;
  - `make worker`, or `API_RUN_WORKER=true`, once a job is queued;
  - the Phase 6 evaluation commands `paid-dev`, `paid-extract` and `paid-heldout`, on their
    own ledger;
  - the Phase 4 evaluation's paid steps;
  - checkpoint 7's live run.

  Everything else (tests, `make check`, fixture mode, the API's reads, S7's TypeScript
  generation, S8's docs) sends nothing.
