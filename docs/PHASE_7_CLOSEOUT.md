# Phase 7 closeout: built, definition of done met except the live cold run, which was validated on recorded data only

Closed 2026-11-23 on branch `phase-7-api` (uncommitted at the time of writing). Phase 8 (the
frontend) is next.

> **Nothing in Phase 7 reached a live model, and no live run was made through the worker.**
> The project ran in Development Mode (`docs/DEVELOPMENT_MODE.md`) from S6 onward: zero LLM
> spend. The plan's expected output, "`curl -X POST .../api/landscapes` → poll → full landscape
> JSON, cold, in ≤ 5 min", was shown on **recorded** arXiv responses and **recorded** model
> replies, with the internet blocked (`make e2e-fixtures`: 12 to 16 s). Live arXiv through the
> worker, live model requests, model-written labels and overviews, and the 5-minute bound on live
> services are **not validated**.

## What was built

| Step | Record | What |
|---|---|---|
| S1 | commit `908c2fa` | Job queue, worker takeover and fencing: migration `0005` (`jobs.created_at`, `lease_owner`, `attempts`), `claim_next`, `reclaim_expired`, `release`, writes fenced by `lease_owner` |
| S2 | `docs/PHASE_7_S2_BASELINE.md` | The frozen Phase 6 development scoring used as the reference for the stage refactor, and the run equivalence gate (`eval/run_equivalence.py`) |
| S3 | `docs/PHASE_7_S3_REFACTOR.md` | Every stage as an in-job function (inputs from the job's own checkpoint), CLI wrappers unchanged; per-stage LLM budgets |
| S4 | `docs/PHASE_7_S4_ORCHESTRATOR.md` | `PipelineOrchestrator`: search → rank → extract → graph → map in one job, checkpointed, resumable; failures mapped to `PipelineErrorCode`s with fixed sentences |
| S5 | `docs/PHASE_7_S5_WORKER.md` | The asyncio worker: recovery of expired leases only, resume (`RESUME_JOBS`), cancellation watcher, shutdown release, attempt cap |
| S6 | `docs/PHASE_7_S6_API.md` | Every endpoint of plan 14.1, RFC 7807 errors, cache-hit / join / `force_refresh`, rate limits, kill-switch, creator-only cancel, in-process `BackgroundWorker` (`API_RUN_WORKER`) |
| CP1 | this document | `/api/health` readiness (`db`, `embedder`, `worker`) and `generation` (`available`, `reason`, `title`, `detail`, `llm_replies`), from the same rule `POST /api/landscapes` applies (`app/api/readiness.py`); Development and Generation settings documented in `.env.example` |
| CP2 | this document | `OfflineProvider` / `CachedOnlyProvider`, `make seed-offline`; `data/app.db` migrated to `0005` |
| CP3 | this document | The coverage statement credits the model only with text it wrote (Phase 6 deviation log, 2026-11-23); `make import-recorded` |
| CP4 | this document | `docs/api/openapi.json` with a drift test (`make openapi`), TypeScript generation checked, `make e2e-fixtures` |
| CP5 | this document | Reviews of CP1 to CP4, `CLAUDE.md`, README, `docs/DEVELOPMENT_MODE.md`, this closeout |

## Tests

`make check` (ruff, format, mypy, pytest) passes: **2,492 tests** at the time of writing, none
touching the network. Phase 7's own test files:

| File | Tests | Covers |
|---|---|---|
| `test_job_queue.py` | 35 | queue, claim, takeover, fencing, release |
| `test_orchestrator.py` | 72 | stage order, checkpoints, failure codes, resume points |
| `test_pipeline_in_job.py`, `test_pipeline_in_job_map.py` | 26 | each stage inside one job |
| `test_run_equivalence.py` | 35 | the S3 equivalence gate |
| `test_worker.py`, `test_resume.py` | 36 | worker loop, recovery, resume with zero repeat LLM calls, shutdown |
| `test_api.py` | 53 | every endpoint, typed errors, join, cache, `force_refresh`, limits, cancel token, worker switch, end to end through the worker on the real stages |
| `test_health.py` | 19 | readiness, the generation rule agreeing with the POST in six configurations, no secret |
| `test_seed_offline.py` | 17 | offline providers, replay, changed selection, cache miss, re-run, free model prefixes |
| `test_import_recorded.py` | 7 | import from a `0004` source, refusals, all-or-nothing, imported job times |
| `test_openapi_export.py` | 3 | the committed contract is current |
| `test_e2e_fixture_check.py` | 7 | the end-to-end script's safety |
| `test_coverage.py` | 35 | the coverage statement, including who wrote the shown text |

## Definition of done (plan section 20, Phase 7)

| Item | Verdict | Evidence |
|---|---|---|
| All endpoints implemented, tested, documented in `/docs` | **met** | `test_api.py`; `/docs` and `docs/api/openapi.json` (pinned by a test) |
| A killed worker mid-job resumes correctly | **met (tests)** | `test_resume.py`, `test_worker.py`: resume at `extract` with zero LLM calls for already-extracted papers; not exercised by killing a real process |
| No endpoint returns a 500 for any tested input | **met** | `test_api.py` (including oversized numbers and bodies), `test_health.py` |
| Rate limit: 11th request in an hour → 429 | **met** | `test_api.py` |
| OpenAPI schema without warnings; `openapi-typescript` produces valid TS | **met** | `test_api.py`; `openapi-typescript@7.4.4` output (1,269 lines) compiled with `tsc --strict` (`typescript@5.6.3`) in a scratch folder on 2026-11-23; not added to the repository (Phase 8) |
| Expected output: curl → poll → full landscape, cold, ≤ 5 min | **met on recorded data only; live not validated** | `make e2e-fixtures`: a real `uvicorn` with its worker built `hyperspectral image fusion` cold through every stage in 12 to 16 s over three runs, 0 outbound connection attempts, 50 ledger rows all `fixture/` at $0, repeat POST cached |

## Spending

**None in Phase 7.** Evidence:

- `data/app.db`'s ledger: the newest real `claude-haiku-5-5` request is dated 2026-11-14 07:45
  (the 46 requests of the `rag` extraction, $0.0378 in all); Phase 7 began on 2026-11-17. Since
  then only `offline/claude-haiku-5-5` rows (20, all `refused`, $0) were added.
- The Phase 4 evaluation ledger (`data/eval/spend.json`) was last modified on 2026-11-11; the
  Phase 6 paid ledger (`data/eval/phase6/spend.json`) does not exist, so no paid Phase 6 step
  has run.
- The S2 baseline and every Phase 7 scoring used a refusing stand-in; the end-to-end runs used
  fixture replies (their scratch ledgers are all `fixture/`, $0).

## Decisions and deviations

- **No `slowapi`** (S6): an in-repo limiter that counts only requests that would create a paid
  job. Plus a global hourly ceiling (`LANDSCAPE_GLOBAL_LIMIT_PER_HOUR`, default 0) and a
  kill-switch (`API_ACCEPT_NEW_JOBS`).
- **Creator-only cancel** (S6) with a token whose sha256 is stored; an additive change to the
  plan's `DELETE /api/jobs/{id}`.
- **Development Mode** (CP1 to CP4, owner's decision of 2026-11-20): zero spend until a budget is
  approved; generation stays intact and is switched by settings alone.
- **Coverage statement wording** (CP3): a Phase 6 contract change after the freeze, logged in
  `docs/EVALUATION_PROTOCOL_PHASE_6.md` section 17 (2026-11-23). No number, check, measure,
  target or verdict changed; later Phase 6 figures are "after test exposure".
- **`/api/health` fields are additive**; the Phase 0 placeholders `db` and `embedder` now report
  real states, and `index` stays `unchecked` (there is no separate vector index).

## Reviews

S1 to S6 were reviewed when built (their records list the findings and fixes). CP1 to CP4 were
reviewed together in CP5:

- **Security and reliability: pass with notes** (no critical or high finding). Fixed: a
  configured model whose name starts with `fixture/` or `offline/` is now refused by `Settings`
  (it would have been priced at 0 against a real provider); the worst-case spend of Generation
  Mode and the absence of a daily cap are documented; the end-to-end check's docstring says it
  detects proxy-honouring clients only, `HF_ENDPOINT` also points at the listener, and a failed
  scratch migration shows its error. Accepted: `/api/health` is unauthenticated and reports
  environment, worker and fixture state (the frontend needs it; no secret or path appears); one
  database query per health call.
- **Invariants: changes required, now fixed.** Blocking:
  - `readiness.database_status` used a raw `SELECT` on `alembic_version`; it now asks Alembic
    (`MigrationContext.get_current_revision`) after checking the table exists.
  - The importer wrote job timestamps directly after `complete()`, outside `JobRepository`; a
    new `JobRepository.record_imported_times` (complete jobs only, through the guard) writes them
    and clears the lease.
  - `SelectionChanged` was raised only after the replay's extract job had completed, so a second
    `make seed-offline` would have built on the changed selection. The pool is now ranked at the
    recorded clock without a job first, and the test runs the seed twice.

  Also fixed: `build_coverage` no longer defaults to crediting the model (the sources are
  required) and its model-source set is pinned to the DTO literals; `make seed-offline` sets
  `HF_HUB_OFFLINE=1`; the importer states that its held-out refusal is path-based; the two
  Generation Mode paths after seeding are described in one place. Accepted and documented: a
  `CachedOnlyProvider` cache miss leaves an unsent ledger row under the real model name;
  `provenance.landscape_model` names the configured model on fallback-only landscapes; the
  stand-alone `make worker` is not governed by the API's switch.

## Known limitations

- **Queued jobs are never reaped**: a queued job waits indefinitely if no worker runs. In
  Development Mode no job is created, so none can wait.
- **No daily or cumulative spend cap** across jobs in Generation Mode: worst case is
  `LANDSCAPE_GLOBAL_LIMIT_PER_HOUR` × 2 × `MAX_COST_INR_PER_JOB` per hour. Needed before generation
  is public (Phase 9/10).
- Rate limits are in memory and per process; behind a proxy every client shares its address
  unless uvicorn trusts the proxy (Phase 10).
- Topics that differ only in punctuation share a slug.
- `/graph` and `/papers` rebuild the whole document on every request (Phase 9).
- All four demo landscapes have fallback labels and template overviews; `text-to-motion
  diffusion model` has 2 themes, below the plan's 4 to 8.
- Recorded arXiv responses predate commit `a2fe4e8` (stop words dropped from the broad query),
  so `make e2e-fixtures` cannot use a topic containing a stop word.

## Deferred

- To Phase 8: adding `openapi-typescript` as a frontend dev dependency (`npm run gen:api`).
- To Phase 9: failure-mode tests across live upstreams, per-stage metrics, response caching, a
  cumulative spend cap.
- To Generation Mode (needs a budget and the owner's approval): one live cold run through the
  worker, which would validate the plan's expected output on live services.
