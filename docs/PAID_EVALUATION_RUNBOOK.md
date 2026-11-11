# Paid evaluation runbook (Stage E, steps 6 to 11)

How to carry out the paid part of `docs/EVALUATION_PROTOCOL.md`. The protocol is the authority;
this file is only the order of commands. Prepared 2026-11-10.

## Where things stand

| Protocol step | Work | State |
|---|---|---|
| 1 to 5 | Protocol, planted errors, runner, metrics, SciREX code | done (offline) |
| 6 | Topic frame | **done** 2026-11-11: `eval/frames/frame-1.json` (₹0.34, three attempts) |
| 7 | SciREX download and inspection | **done**: 325 abstracts, 302 with gold |
| — | Free rehearsal | done: `data/eval-rehearsal/runs/rehearsal-2` |
| 8 | Pilot | **done**: `pilot-1` (v1), `pilot-2` (v2), `pilot-3` (v3, used for resizing) |
| 9 | SciREX extraction | **done**: `scirex-1` (v2), `scirex-2` (v3, reported) |
| 10 | Test set, 22 topics | **done**: `test-1` (₹46.39), scored once |
| 11 | Report and `docs/PHASE_4_CLOSEOUT.md` | **done** |

Status as of 2026-11-11: complete; ₹96.89 of ₹150 spent. The commands below are kept as the record
of how the protocol was run; prompt changes between runs are in the protocol's deviation log.

Budget: ₹150 for the whole protocol, tracked in `data/eval/spend.json`.
Central estimate about ₹117, high case about ₹175; the runner's cap and the resizing rule
(section 4.4) keep it under ₹150.

## Rules that hold throughout

- Every paid command prints its plan and remaining budget first and does nothing without
  `--yes`. Run it without `--yes`, read the plan, then add `--yes`.
- Order is fixed: frame → pilot → SciREX → test. Never skip ahead.
- **Do not change the system** (prompt, model, code under `backend/app/`, `config/`) between the
  pilot and the test run. A change after test results are seen means a newly drawn test set.
- A topic may be excluded only for an outside failure (arXiv or API outage), with the reason
  logged. Never because of poor results.
- If a run is interrupted, re-run the **same** command with `--resume`; do not start a new
  run id.
- Any change to the protocol goes in its deviation log (section 16) with date and reason.

All commands run from the repo root:

```bash
source backend/.venv/bin/activate
```

```bash
export HF_HUB_OFFLINE=1
```

## Step 0: prepare (free)

1. In the repo-root `.env`, set:
   - `ANTHROPIC_API_KEY=` your key (currently empty)
   - `USD_TO_INR=` today's rate, which you look up (currently unset; no default is invented)
   - `EXTRACTION_MODEL=claude-haiku-5-5` (empty in `.env` today; the default is already this
     model, but set it explicitly)
   - make sure `USE_LLM_FIXTURES` is not `true`
2. Confirm the tree is clean and the checks pass, so the commit recorded in every run is real:

```bash
make check
```

3. Pick one seed (any integer, for example today's date `20261110`) and use it for every step
   below. It is recorded in each run.

## Step 6: build and freeze the topic frame (arXiv, about ₹2)

```bash
python -m eval.topic_frame --frame-id frame-1 --seed 20261110
```

Expected plan: freeze date 2026-11-10, months 2024-11 to 2026-10, 4 test topics per category,
2 pilot seeds, 7 edge topics, 96 arXiv count requests, about ₹2. Then:

```bash
python -m eval.topic_frame --frame-id frame-1 --seed 20261110 --yes
```

It prints every topic (split, kind, id, phrase) and writes `eval/frames/frame-1.json`.
**Commit that file before any run** (this is the pre-registration of the topic list):

```bash
git add eval/frames/frame-1.json && git commit -m "Freeze evaluation topic frame frame-1"
```

Do not edit or hand-pick phrases: rejected phrases are replaced automatically (D6).

## Step 8: pilot (arXiv + API, about ₹12)

```bash
python -m eval.topic_runner --frame eval/frames/frame-1.json --split pilot --run-id pilot-1
```

```bash
python -m eval.topic_runner --frame eval/frames/frame-1.json --split pilot --run-id pilot-1 --yes
```

Each topic is ingested, ranked, extracted, then re-run (the re-run should send 0 requests).
Build the report offline:

```bash
python -m eval.run_report pilot-1
```

Read `data/eval/runs/pilot-1/report.md`. Look at cost per topic (the test set is resized from the
highest one), failures, and timings. Stop and tell Claude if anything looks broken (failed jobs,
repeated provider errors); fixing the system is allowed now, before the test set exists.

## Step 9: SciREX extraction (API, about ₹15)

```bash
python -m eval.scirex_run extract --run-id scirex-1 --seed 20261110
```

```bash
python -m eval.scirex_run extract --run-id scirex-1 --seed 20261110 --yes
```

Then score it (offline, free):

```bash
python -m eval.scirex_run score --run-id scirex-1 --seed 20261110
```

This gives precision and recall for `datasets`, `tasks`, metric names and `method_name`,
verified **on other papers** only, and the role-rule calibration of section 9.

## Step 10: test set (arXiv + API, about ₹88, scored once)

The dry run applies the resizing rule, `min(22, floor(B / (1.2 × c_max)))`, and shows how many
test topics fit the remaining budget:

```bash
python -m eval.topic_runner --frame eval/frames/frame-1.json --split test --run-id test-1 --pilot-run pilot-3
```

If the number and the remaining budget look right:

```bash
python -m eval.topic_runner --frame eval/frames/frame-1.json --split test --run-id test-1 --pilot-run pilot-3 --yes
```

```bash
python -m eval.run_report test-1
```

This is the run the Phase 4 targets are judged on (section 12). It is run once.

## Step 11: close out (free)

Hand the reports to Claude to write `docs/PHASE_4_CLOSEOUT.md`: each target with its verdict and
evidence level, the SciREX numbers as "verified (other papers)", and nothing reported as verified
precision on our own topics. Then merge `phase-4-extraction` into `main` via a pull request.
