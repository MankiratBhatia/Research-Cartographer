# Phase 8, checkpoint C4: Atlas, search and Development Mode

Date: 2026-12-02. Branch `phase-8-c4-atlas` (from `main` at `08c3ecb`, which holds C3).

**Committed on 2026-12-04 as redesign step R5.0** (`docs/PHASE_8_REDESIGN_R4_PLAN.md`), on
branch `phase-8-r5-0-c4` from `main` at `13f6739` (after B0), with the API types regenerated.
Under the approved redesign, the Atlas UI described here is replaced in R5.3; the build flow,
its recordings and the recording script are kept. C4.2 is dropped.
Scope from the owner-approved Phase 8 strategy: find and open stored landscapes, an honest
paused flow, and the build flow with polling and cancel. Acceptance: an existing topic opens with
no POST; a new topic shows the server's 503 sentence (Development Mode); polling stops on every
final state and at 10 minutes; 429 honours Retry-After.

**The build flow is validated on FIXTURE-ONLY recordings.** No build was started against a live
model or live arXiv, and nothing here is live validation.

## What exists

| Area | What C4 adds |
|---|---|
| Routes | `/` is the Atlas (the C2 foundation page is gone); `/build/:jobId` follows a build |
| Atlas | Search box filtering `/api/topics` client-side (trimmed, case-insensitive substring of topic or slug); cards show only fields `/api/topics` has (topic, paper count, version, date); example chips fill the box with real stored topics; empty and failure states. `/?topic=` prefills the box (length-checked, never submitted) |
| Opening | A full topic or slug match opens `/l/<slug>` with **no POST**. Before deciding, the Atlas waits for the topic list, so an exact name typed early is still opened locally |
| Mapping | Anything else goes through `POST /api/landscapes`; the server decides. 200 cached refreshes the topic list, then opens the workspace (so an alias or punctuation variant opens the stored landscape even in Development Mode); 202 opens the Build page; 503 shows the API's sentence with the stored landscapes; 429 shows the API's sentence and disables the action until `Retry-After` has passed (in memory across in-app navigation; 60 s when no usable header); 422 shows the API's sentence. `force_refresh` is always `false` |
| Confirmation | Before any POST that might build, a native-dialog confirmation, skipped only when a **fresh** health read (fetched at submit) says builds are unavailable; a health failure confirms. "Try again" after a failed request goes through the same decision. The copy names a paid pipeline and the operator's per-job limit with no number (health exposes none), switches wording when replies are fixtures, and says cancelling is only possible if this request started the build |
| Build page | UUID-checked id; polling by `Retry-After` clamped to 1–30 s (the API sends 2 s), else 2 s, 5 s after an error; stops on complete, failed, cancelled and any 4xx other than 429 (then a fixed "stopped checking" state with Check again); 10-minute ceiling with Check again; five stages with labelled numeric counts only; complete refreshes the topic list and opens the workspace (replace); failed shows the job's API title and detail; joined notice; "Try again" on failed or cancelled returns to the Atlas with the topic prefilled and never POSTs from the Build page |
| Cancel | Token in a module-level in-memory map (never storage, URL, DOM, title, logs or router state), dropped at a final state; the button shows only in the tab that started the build; sent as `X-Cancel-Token` on DELETE; 204 refreshes, 403 and 409 show the API's sentence |
| Status copy | The C3 "would be queued" sentence is replaced; the paused text says a stored topic opens under its name or a known alias |

## Recordings (FIXTURE-ONLY)

`frontend/fixtures/api/build/` holds 29 responses recorded by `scripts/record_build_flow.py`
(`python -m scripts.record_build_flow frontend/fixtures/api/build`). It runs a real `uvicorn`
server set up like `make e2e-fixtures`: a scratch folder and database under `data/e2e/` (never
`data/app.db`), recorded arXiv responses, recorded model replies, a blank API key, and every
outbound connection sent to a local listener that refuses it. Zero spend.

- Generation Mode server: health; the empty topic list; created (202 with a token), joined
  (202, no token); a second job queued, its cancel refused without the token (403), accepted
  with it (204), then cancelled; the first job's first answer per status and stage (queued,
  search, extract, graph, map, complete; rank finished too fast to catch); the topic list after
  the build; cached (200); cancel of a finished job (409); a topic with no recorded arXiv data,
  failing at search with `UPSTREAM_ARXIV_ERROR`; the per-address limit (429 with Retry-After);
  a blank topic (422); unknown and malformed job ids (404, 422).
- Development Mode server on the same scratch database: a new topic (503 NEW_JOBS_DISABLED), the
  stored topic (200 cached) and a punctuation variant of it (200 cached, same slug).

The recorder checks every status against its file name and the failing job's code, removes old
files first, and fails if the failing topic made no (refused) outbound attempt. Every file
carries a `source` beginning "FIXTURE-ONLY"; the contract test requires it on every build file
and validates each recording by method, path and status (204 with no body) and each POST body
against the request schema.

Declared derivations in tests (judged acceptable by the invariant review): a recorded job with
`retry-after: 5` substituted (the API only sends 2, equal to the default), the recorded 429 with
its `retry-after` removed (the 60 s fallback), unknown keys added to a recorded `stage_detail` in
a unit test of a pure function, and the recorded 422 answering a non-blank topic.

## Verification (2026-12-02, local)

- `make check-all` passes. Frontend: API types, `tsc` (three configs), ESLint 0 warnings,
  Prettier, **251 Vitest tests** (was 148), bundle check (79 files, no secret, strict CSP, no
  inline script). Backend: ruff, mypy, 2,492 tests.
- `make frontend-e2e`: **69 passed, 1 skipped** (desktop and phone; the skip is the phone-only
  legend test on desktop). Covered: open without POST (mouse and keyboard), the paused flow, the
  server-200 variant opening the workspace, the full build flow from an empty scratch world to
  the workspace, failure and cancel flows, the 429 wait, keyboard-only search and dialog, axe
  (WCAG 2.1 A/AA) light and dark on the Atlas, its notices, the dialog and the Build pages, no
  console or CSP errors.
- Main-session browser check (Playwright MCP, dev server against `make run` in Development
  Mode): the Atlas; a new topic shows the API's paused sentence with the stored landscapes; the
  alias "retrieval augmented generation" is answered 200 cached and opens `rag`; an unknown job
  id shows the not-found state after a single request. No paid call, model request or build was
  made.
- Reviews: security-reliability (pass with notes: one medium, the unconfirmed "Try again", and
  four low, all fixed or documented) and invariant (changes required: one hand-written test
  type and hand-built bodies where recordings exist; fixed with the recordings above, along with
  its behaviour and copy notes).

## Verification on the new base (2026-12-04, R5.0)

After the copy onto `main` at `13f6739`: `npm run check` passes (API types match
`docs/api/openapi.json` with B0's course schemas, `tsc`, ESLint, Prettier, **251 Vitest tests**,
bundle check: 79 files, no secret, strict CSP); backend `make check` passes (**2,585 tests**);
`make frontend-e2e` **69 passed, 1 skipped** (the same phone-only skip). Both reviewers passed
with notes and nothing blocking; their open items are listed below.

## Known limits and follow-ups

- **Validation is FIXTURE-ONLY.** The build flow has never run against a live backend with a
  live model or live arXiv.
- **The 10-minute ceiling** is tested with fake timers, not in a browser.
- **The 429 wait** does not survive a reload (the server still refuses).
- **Backend follow-up, filed separately:** the INVALID_REQUEST detail echoes a character of a
  malformed UUID (pydantic's message carries input via `ctx`). The global build limit now has
  its own 429 sentence (PR #11); the recorded 429 is the per-address one, which is still
  correct.
- **Open items from the R5.0 reviews, to settle in R5.3 (the Atlas rebuild).** All three are settled in R5.3 (`docs/PHASE_8_R5_3_ATLAS.md`): always confirm (owner's decision), the wait clamped to an hour, the recorder limited to `fixtures/api/build`.
  - The confirmation is skipped when a fresh health read says builds are unavailable. If the
    operator enables generation in the milliseconds between that read and the POST, a build
    starts unconfirmed (the server's switch, limits and job caps still apply). Owner's choice:
    accept, or always confirm.
  - The Atlas 429 wait takes `Retry-After` up to 999,999 s (in memory, cleared by a reload);
    clamp it, as the polling path already does (1 to 30 s).
  - `scripts/record_build_flow.py` deletes every `*.json` in the folder it is given; passing
    `frontend/fixtures/api` by mistake would delete the GET recordings (git recovers them).
    Refuse any folder not named `build`. The script has no test, and root `scripts/` is outside
    ruff and mypy, as for the other root scripts.
  - The `post-created*.json` recordings hold cancel tokens of throwaway scratch-server jobs;
    they grant nothing.
- **Clickjacking.** With build and cancel buttons present, the production host must send
  `frame-ancestors 'none'` (Phase 10, as recorded in C2).
- **Unused dependencies.** The five Radix packages are still unused (owner's decision, C3).
- **Bundle.** About 452 KB of JS before compression (442 KB in C3), still one chunk; route
  splitting comes with the lenses.
- **Workspace** still has no landscape document; it arrives with C5.
