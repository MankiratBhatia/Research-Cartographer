# Phase 7 step S3: pipeline stages that run inside one job

Recorded 2026-11-17 on branch `phase-7-api` (uncommitted). Plan step B1, owner-approved as A5
(behaviour-preserving refactor) and A4 (per-stage LLM budgets, decision D7).

## What changed

Each stage now has an in-job function: it runs inside an existing `running` job, reads its
inputs from that job's own checkpoint, writes its stage's checkpoint and leaves the final
write uncommitted for the caller. The CLI functions are thin wrappers around them with
unchanged behaviour, and they still complete the job in the same transaction as the
checkpoint. The orchestrator and worker that chain these functions are S4.

| Stage | In-job function | CLI wrapper (unchanged contract) |
|---|---|---|
| search | `ingest.search_in_job` | `ingest_topic` |
| rank | `extract.rank_in_job` (ranks the job's own pool; refuses to rank a job twice) | inside `extract_topic` |
| extract | `extract.extract_in_job` (selection from the job's `rank` checkpoint, never re-ranked; insight saves fenced in worker sessions) | `extract_topic` |
| graph | `graph.build_graph_in_job` (records `built_at` on this path only) | `build_topic_graph` |
| map | `landscape.build_landscape_in_job` (persists and completes the job in one transaction) | `build_landscape` (contract C1) |

**Supporting changes:**
- **Storage (main session):**
  - `JobRepository.enter_stage` re-enters the current stage when a job resumes.
  - Progress is now per stage: it resets when a stage begins and never decreases within a stage.
  - `LLMCallRepository.usage_for_job(..., purposes=)` counts only the given purposes.
- **Ledger:** `DatabaseLedger(..., purposes=)` counts and admits only its own purposes and refuses any other.
- **Per-stage budgets:** `EXTRACTION_PURPOSES` (`extract`, `extract_repair`) and `LANDSCAPE_PURPOSES` (`label`, `label_retry`, `overview`, `overview_retry`) each get the configured cap.
- **Topic check:** `ingest.check_job_topic` raises `TopicMismatch` when an in-job stage gets text for another topic.
- **Graph time:** `graph_view` takes the graph's time from `built_at` when it exists, so the topic graph and the landscape show the same `as_of`.

**Who did what:** `platform-engineer` did search, rank and extract. `synthesis-engineer` did graph and landscape. The main session did storage, the ledger and the review fixes.

## Evidence

- **`make check`:** 2,273 passed. Ruff, format and mypy are clean.
  - No pre-existing test was edited.
  - New tests are in `test_pipeline_in_job.py` and `test_pipeline_in_job_map.py`, plus additions to `test_repositories.py` and `test_llm_ledger_db.py`.
- **Equivalence gate** (`eval/run_equivalence.py`, sha256 `77d8cbea...abf0b`; expected list `eval/equivalence/s3_gate.yaml`, `917b4c28...ce25`, written before any S3 code):
  - **How the candidate run was made:** zero-spend Phase 6 development scoring of the final tree, exactly as the S2 reference M (`docs/PHASE_7_S2_BASELINE.md`), compared with M.
  - **Result: PASS.** 407 files, 803,756 JSON leaves and every database cell compared, with 0 unexplained differences. The 5 differences are all the system record's `git` fields, which are on the expected list.
  - **Allowed differences:** 26,151 timestamps, 962 job UUIDs remapped consistently (0 conflicts), 36 timings and 4 set orders.
  - **Jobs condition:** all 314 `jobs` rows have no owner, 0 attempts and `created_at` no later than `started_at`.
  - **Final tree:** diff sha256 `0e8aa4d3...b612` on `04cdcad`.
  - **Files:**
    - run: `data/eval/phase7/s2-migrated/phase6/dev-score/s3-final/` (`result.json` `6ab910e1...0f5`)
    - report: `data/eval/phase7/s3/equivalence/gate-s3-final.json` (`141001c4...feb`)
    - manifest: `data/eval/phase7/s3/manifest-s3-final.sha256` (`3a1add77...280`)
    - all read-only
  - An earlier pass, before the review fixes, is in `s3-refactor` / `gate-s3-refactor.json`.
- **Spend:** zero. The run used local stand-ins only, with the API key blanked and the embedder offline. No arXiv access, and no held-out data was opened.
- **Invariant review: pass with notes, no blockers.** The fixed should-fix items are:
  - rank re-entry is refused;
  - a resumed landscape's unknown-cost worst case now counts an earlier attempt's unpriced requests;
  - the graph view and the landscape agree on `as_of`;
  - the topic check.
  The fixes were made before the final gate run.

## Known limits and decisions to carry

- **Budget per worker job.** Each LLM stage has its own cap (approved A4), so one API job can
  reach twice `MAX_LLM_REQUESTS_PER_JOB` and twice `MAX_COST_INR_PER_JOB` (120 requests,
  ₹50 with defaults). The setting names and some docstrings still say "per job", and
  `CLAUDE.md` will be updated in S8. The security reviewer will see this as cost exposure in S5/S7.
- **Progress is per stage.** This replaces the documented "progress never decreases"
  invariant. Every existing caller was checked, and no CLI job's stored progress changes.
- **Commits between stages belong to the orchestrator (S4).** Some stages commit internally
  (for example, the embedding cache in ranking), which would also commit a pending checkpoint
  from the stage before. S4 commits explicitly after each stage.
- **A lapsed lease discards a paid reply.** In a worker session, a lease that lapses without
  a takeover makes a fenced insight save fail (`LeaseExpired`). That reply is discarded and
  paid for again on resume. The ledger renews the lease on every request, so this happens only
  when a single request outlasts the 20-minute lease.
- **What the gate covers.** The gate covers what the Phase 6 harness builds: the landscape
  stage on prepared snapshots. Search, rank, extract and graph rely on the unchanged CLI tests
  and the new in-job tests.
