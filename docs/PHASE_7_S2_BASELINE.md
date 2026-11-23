# Phase 7 step S2: Phase 6 development baseline before the stage refactor

Recorded 2026-11-17 on branch `phase-7-api`. Purpose: a frozen reference for the S3 stage refactor
(plan B1), which must leave every Phase 6 output unchanged. This is an **engineering equivalence
reference, not an evaluation result**: it adds no figure to the Phase 6 closeout, measures nothing
about quality, and uses only the development split (protocol section 5.1). No held-out data was
read or scored, nothing was paid for, nothing went to the network.

## What was run

The protocol's zero-spend development scoring (`docs/EVALUATION_PROTOCOL_PHASE_6.md`, sections
6.2, 6.3, 7; step 4 of section 14): B0 builds with a stand-in provider that refuses every request,
structural checks S1 to S19, planted errors P1 to P21, S11 rebuilds and S14 fatal cases on 3 topics.
Inputs are the two prepared development snapshots made for Phase 6 and never changed:

| Snapshot | Topics | `prepared.db` sha256 (equal to its manifest's `prepared.sha256`, unchanged after both runs) |
|---|---|---|
| `data/eval/phase6/dev/app` | `rag`, `grpo`, `mi` | `cdbaeea064cacec27880d415365bd41f822c76731c0431df653038b5d1e23ab5` |
| `data/eval/phase6/dev/pilot-3` | hyperspectral image fusion, text-to-motion diffusion model, transformers | `6ef57edccda535e1b4f1f4e6c7299847f98d50d93c7df8170091d08d52220daf` |

Two runs, because S1 (migration 0005) changed the `Job` model while both snapshots are at schema
revision 0004, so the current tree cannot open them as they are:

- **B, the canonical baseline.** The plan's command, unmodified, on the unmodified snapshots, from
  a detached worktree at commit `04cdcad` (`main` after PR #6: Phase 6 with no Phase 7 change).
  The worktree's `data/eval` and `.env` were symlinks to the main checkout's (both gitignored, so
  the worktree had no tracked changes); the evaluator confirmed it imported the worktree's code.
- **M, the reference S3 is compared against.** The current tree (`04cdcad` plus the uncommitted S1
  changes) running the evaluator's own `cmd_score` and `bind_stage`, exactly as its `dev` command
  calls them, with `root` pointed at byte copies of the two snapshots upgraded to revision 0005
  (`data/eval/phase7/s2-migrated/phase6/dev/`). Migration 0005 adds the three `jobs` columns, the
  CHECK `ck_jobs_attempts_non_negative` and the index `ix_jobs_status_created_at` (rebuilding
  `jobs`); the verifier confirmed every other table is row-for-row identical to the source
  snapshot and the `jobs` rows equal on all 13 original columns (`created_at` = `started_at`,
  `lease_owner` NULL, `attempts` 0). No evaluator code was edited. S3 will be scored the same way
  and compared with M.

```bash
# B (from the 04cdcad worktree; ANTHROPIC_API_KEY blanked so a real provider could not start)
ANTHROPIC_API_KEY= HF_HUB_OFFLINE=1 python -m eval.landscape_run dev --run-id s2-baseline-04cdcad --yes
# M (from the repository root, current tree)
ANTHROPIC_API_KEY= HF_HUB_OFFLINE=1 python data/eval/phase7/s2/tools/s2_migrated_run.py "$PWD" s2-migrated-s1
```

Environment: Python 3.11.17 on Linux 6.6 (WSL2), 12 CPUs; sqlalchemy 2.1.5, alembic 1.20.0, numpy
2.4.6, torch 2.14.1+cpu, sentence-transformers 5.7.0, scikit-learn 1.9.1, pydantic 2.14.1; embedder
`BAAI/bge-small-en-v1.5` from the local cache with `HF_HUB_OFFLINE=1`; `USD_TO_INR` from `.env`
(needed only to state worst cases in INR). Wall time: B 71 s, M 87 s.

## Results

Both runs completed (`status: complete`, exit 0) with the same figures, which also equal the
Phase 6 development run `dev-2` (commit `9ea16f4`):

| Check | Result |
|---|---|
| S1 theme count 4 to 8 | 3 passed, 1 failed (text-to-motion diffusion model: 6 usable papers, 2 themes) |
| S2 to S4, S6 to S10, S13, S16, S18, S19 | passed on all 4 built landscapes |
| S5 | not applicable on all 4 (no model-written overview) |
| S11 deterministic rebuild | 4 of 4 |
| S12 re-run sends nothing, no new version | 4 of 4 |
| S14 fatal error leaves nothing stored | 6 of 6 |
| S15 abstention | not passed: `grpo` and `mi` (development group) end in `LandscapeNotReady` because they were never extracted |
| Planted errors | every applicable case as expected; P7 0 of 4 applicable (not exercised, as at closeout), P11 3 of 4 (not applicable on text-to-motion), P18 3 of 4 (not applicable on `rag`) |
| Topics | `rag` 39 usable, 7 themes (12, 11, 5, 4, 3, 3, 2); hyperspectral image fusion 40 usable, 6 (17, 6, 6, 5, 4, 2); text-to-motion diffusion model 6 usable, 2 (4, 2); transformers 39 usable, 8 (8, 7, 7, 6, 4, 3, 3, 2); `grpo` and `mi` `LandscapeNotReady` with 0 requests |

### Equivalence (the S3 reference)

Compared with `data/eval/phase7/s2/tools/s2_compare.py` (every JSON file: result, landscape
documents, planted recordings) and `s2_compare_db.py` (12 tables of every run database, rows in
natural-key order, integer ids included). Normalised away only: UUIDs, timestamps, run and repo
path prefixes, wall-clock fields (`seconds`, latencies, `recorded_at`, `git`, absolute snapshot
paths), the three 0005-only `jobs` columns, and the element order of Python set literals that the
evaluator prints inside some `detail` strings (that order follows the per-process hash seed; the
elements must still match).

| Pair | JSON files | Database rows (6 databases) | Differences |
|---|---|---|---|
| `dev-2` vs B | 401 | 46,096 | 0 |
| B vs M | 401 | 46,096 | 0 |

So the current harness reproduces the Phase 6 development run exactly, and S1 changed no Phase 6
output.

**These two tools are too loose to gate S3** (found by the independent verification, below): on
8 planted changes S3 could plausibly make, they flagged none. Their UUID pattern has no word
boundaries and swallows every sha256 (prompt hashes in the re-run key, `source_hash`); all UUIDs
collapse to one token, so a row pointing at the wrong job passes; timestamps are masked
everywhere, hiding deterministic dates (`published_at`, `graph.meta.as_of`); 4 tables
(`authors`, `paper_authors`, `paper_embeddings`, `alembic_version`) and the schema are not
compared; the 0005 `jobs` columns are skipped; volatile keys are dropped at any depth; only
`*.json` and `*.db` are looked at. Their 0-difference result for these runs still stands: the
verifier's stricter comparison finds none either.

### The S3 equivalence gate (decided)

S3 is accepted only if a zero-spend scoring of the refactored tree, made exactly as M was, compares
equal to M under the verifier's comparison `data/eval/phase7/s2/verify/v4_compare.py` (sha256
`a9d986ea...656`): every file inventoried, JSON compared leaf by leaf with no key dropped, every
table and `sqlite_master` compared cell by cell in rowid order, and only these differences
allowed: UUIDs through one consistent one-to-one mapping across the run pair, timestamps under
wall-clock keys only, elapsed-time numbers, and set-literal element order. In addition, every
CLI job S3's run creates must keep `lease_owner` NULL, `attempts` 0 and `created_at` no later
than `started_at`, as all 212 of M's do. Its results so far:

| Pair | Leaves compared | Allowed differences | Real differences |
|---|---|---|---|
| `dev-2` vs B | 791,807 | timestamps, 962 job UUIDs (0 mapping conflicts), latencies, 4 set orders | `git.commit`, `snapshots` path keys, the 2 `latency_b0` percentiles |
| B vs M | as above | as above | as above, plus the 0005 schema objects and `alembic_version` 0004 to 0005 in each of the 6 databases |
| M vs `s2-verify` (a third run by the verifier) | as above | as above | the 2 `latency_b0` percentiles only |

### Zero spend

- Every request in both runs went to a local stand-in, never a model: the refusing provider for
  B0 builds, a fatal-on provider for S14 and scripted fixture replies for planted cases, all
  recorded as `fixture/claude-haiku-5-5` at 0 tokens and 0 USD. B and M each have 536 new
  `llm_calls` rows across 6 databases (356 ok, 68 invalid output, 66 refused, 32 server error,
  14 client error, all scripted).
- Each run database also holds the snapshot's historic `claude-haiku-5-5` rows: $0.115 in the two
  snapshots (`app` 46 rows, $0.0378; `pilot-3` 100 rows, $0.0772), carried into the 6 run
  databases (438 rows per run). They are identical on every column to the snapshots' rows, so
  they were inherited, not sent.
- `data/eval/spend.json` was last modified on 2026-11-11, and `data/eval/phase6/spend.json` does not exist (never drawn on).
- No arXiv access, and no held-out snapshot (`data/eval/phase6/heldout*`, `data/eval/runs/test-1`) was opened.

## Where it is (gitignored, this machine only)

| Item | Path | sha256 |
|---|---|---|
| B output | `data/eval/phase6/dev-score/s2-baseline-04cdcad/` | `result.json` `c4aca030...a7c` |
| M output | `data/eval/phase7/s2-migrated/phase6/dev-score/s2-migrated-s1/` | `result.json` `6a612760...15d` |
| M inputs (0005 copies) | `data/eval/phase7/s2-migrated/phase6/dev/` | manifest `af9fe895...f6b` |
| Per-file manifests | `data/eval/phase7/s2/manifest-B.sha256` (407 files), `manifest-M.sha256` (407), `manifest-M-inputs.sha256` (4) | `c53c34ae...6e1`, `8927d690...54`, `af9fe895...f6b` |
| Tools and logs | `data/eval/phase7/s2/tools/`, `data/eval/phase7/s2/logs/` | `manifest-tools-logs.sha256` `a9a1980c...1e6` |
| Verification (incl. the S3 gate `v4_compare.py`) | `data/eval/phase7/s2/verify/` | `v4_compare.py` `a9d986ea...656` |
| Verifier's third run | `data/eval/phase7/s2-migrated/phase6/dev-score/s2-verify/` | `verify/manifest-s2-verify.sha256` (407 files) |

The run directories, the migrated inputs, the tools, the logs, the verification files and the manifests are read-only
(`chmod -R a-w`).

## Independent verification

By `eval-engineer`, with its own code (`data/eval/phase7/s2/verify/`), offline and at zero spend.
It confirmed integrity (all manifests, both snapshot hashes, the 0005 copies), provenance,
every result above (recomputed from the per-topic rows and the databases, not from `summary`),
equivalence (its own comparison, above), zero spend, and reproducibility (a third run,
`data/eval/phase7/s2-migrated/phase6/dev-score/s2-verify/`, equal to M). `make check` passed
on its side as well (2,206 tests). Its corrections to this record (S12, S15, the historic
spend, the stand-in kinds, the CHECK constraint, the provenance notes, the comparison
weaknesses) are applied here.

## Limitations

- The `result.json` files are not byte-identical between runs (timestamps, UUIDs, paths, the
  set-literal order). Equivalence is defined by the S3 gate's comparison and its listed allowed
  differences, not by file hashes.
- M's system record does not pin the S1 change: `git_state` lists tracked changes only, so the
  untracked migration 0005 and `test_job_queue.py` are missing from it and no hash of the diff is
  stored; the log's `git status` and the databases' schema revision show what ran. M's
  `snapshots` field pairs the migrated input paths with the 0004 source hashes (the 0005 copies
  hash to `e0490cc3...` and `1042442d...`; see `manifest-M-inputs.sha256`).
- No network monitor was used. "No network" rests on the offline flags, the blanked API key,
  the landscape stage not importing ingestion, and no change under `data/cache` since
  2026-11-11.
- M runs the evaluator through a driver rather than its CLI, because the CLI has no `--root`
  option; the driver makes the same call as the CLI.
- The 0005 upgrade of the snapshot copies was done by Alembic from the current tree. Its effect on
  scoring is covered by B vs M being identical, not checked separately.
- Development topics only, at zero spend: model-written labels and overviews, the `top_paper_title`
  and `theme_number` fallbacks (P7), and `grpo` / `mi` landscapes are not exercised, as at the
  Phase 6 closeout.
- The equivalence covers what the Phase 6 harness builds (the landscape stage on prepared
  snapshots). Ingest, rank, extract and graph refactors in S3 are covered by the existing test
  suite, not by this reference.
- The tools live under `data/` (gitignored), so they exist only on this machine. Moving the gate's
  comparison into `eval/` with tests is the evaluator's work, planned at the start of S3 so the
  gate is committed before the refactor it judges.
