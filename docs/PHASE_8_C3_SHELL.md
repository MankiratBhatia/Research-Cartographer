# Phase 8, checkpoint C3: app shell and navigation

Date: 2026-12-01. Branch `phase-8-c3-shell` (from `main` at `1fdcd60`, which holds C2).
Scope from the owner-approved Phase 8 strategy: layout, lens tabs, legend rail, Inspector frame,
Ctrl+K skeleton, health gating, Status page, global error boundary, theme switch. Acceptance:
the keyboard reaches everything, the URL round-trips every view state, and the paused badge comes
from health. No dependency was added; no backend code changed except one recording script.

## What exists

| Area | What C3 adds |
|---|---|
| Routes | `/` (the C2 foundation page, now linking into workspaces; the Atlas is C4), `/status`, `/l/:slug/:lens?`, `*`. An inner pathless route has its own error boundary, so the app bar survives a page error; `GlobalErrorBoundary` wraps the whole app. Both show fixed sentences only |
| App shell | `AppShell`: skip link, app bar (wordmark, landscape context, Jump to, generation badge, theme switch) |
| Workspace | `features/workspace/`: header (slug, version, paper count from `/api/topics`), eight lens tabs as real links, legend rail, lens placeholders, Inspector frame. Lenses are one-sentence placeholders until C5–C9 |
| URL model | `workspaceUrl.ts` (pure) and `useWorkspaceView` (the one hook that reads and writes view state) |
| Inspector | Shows what is selected (`Paper arXiv:…`, concept, theme); detail arrives in C5. ≥ 1100 px right pane, 720–1100 overlay, < 720 bottom sheet. Non-modal; focus moves to Close on open and back to the opener |
| Palette | Ctrl/Cmd+K: lenses of the open workspace (keeping the view state), stored landscapes, Atlas and Status. It only navigates |
| Status | `/status` explains health in plain words; the "About paused builds" section shows only while generation is unavailable |
| Badge | `generationBadge.ts` reads only `generation` from `/api/health`: "Builds available", "Worker unavailable", "Builds paused", "Checking status", "Status unknown" (a failed refetch replaces stale data). The home page uses the same function |
| Theme | Light / dark / system, stored as `novara-theme` (every storage access in try/catch); `system` removes `data-theme` |
| Error copy | A 502, 503 or 504 without a problem body reads "Could not reach the API (HTTP n)." (owner decision, 2026-11-27); a 503 problem keeps the API's own `detail` |

## Decisions

- **Dialogs and the CSP.** The C2 record asked C3 to settle Radix's scroll lock against
  `style-src 'self'`. Radix Dialog's scroll lock injects a `<style>` element, which the policy
  blocks; an end-to-end test proves the build's policy blocks an injected `<style>` and logs the
  violation. Modals therefore use the native `<dialog>` with `showModal()`
  (`components/ui/Modal.tsx`): the browser supplies the focus trap, the inert background, Escape
  and focus return. cmdk's `Command` (not `Command.Dialog`, which wraps Radix Dialog) sits inside
  it; cmdk's inline styles are set through the CSSOM, which the policy allows. **The CSP is
  unchanged.** Every browser test fails on a console error, so a CSP violation cannot pass
  silently. The backdrop closes the dialog only when both pointerdown and click land on it.
- **No-flash theme under the CSP.** `public/theme-init.js` is a small external, blocking script,
  the first script in `<head>`. It sets `data-theme` only to exactly `light` or `dark`. The bundle
  check requires it to ship, come first and be blocking; a Vitest test runs it in a sandbox and
  checks it uses the same key and attribute as `src/lib/theme.ts`; a browser test blocks the app
  bundle and still sees the dark background.
- **URL state.** Path `/l/:slug/:lens?`, the default lens (`overview`) omitted. Parameters, in
  canonical order: `v` (positive integer), `paper` (the API's arXiv-id rule, ≤ 40 characters),
  `concept` (concept id), `theme` (the theme's `rank`, its stable identity; the database id is
  volatile), `year` (four digits). An invalid value is dropped and never echoed; for a repeated
  parameter the first wins. **One selection at a time**: paper, else concept, else theme, the
  others dropped, so two addresses never show the same view.
- **Unknown lens or malformed slug** renders the not-found page with no redirect and no fetch (a
  silent redirect would show the wrong view for a mistyped address). A well-formed slug that is
  not in `/api/topics` gets a fixed "No stored landscape matches this address" page. The slug
  check allows up to 1000 characters: the backend has no slug limit and topics are capped at 1000.
- **History.** Opening a selection pushes an entry that records the non-selection parameters at
  open time; changing the selection, year or version replaces the entry. Close and Escape go Back
  when those parameters are unchanged (so Back and Close agree); otherwise they replace the
  current entry with the selection cleared, so a filter or version changed while the Inspector
  was open survives. A link that arrives already open is closed in place, never by leaving the app.

## Recordings

Three health states cannot be produced by the Development Mode API that `npm run
record:fixtures` records. They are recorded from the real app, in process, by
`scripts/record_health_variants.py` (`python -m scripts.record_health_variants
frontend/fixtures/api`): FastAPI's TestClient, GET only, no socket, no job and no model request.

| Fixture | Settings | Body |
|---|---|---|
| `health-generation-available.json` | new jobs accepted, limit 1/hour, worker off | available, worker `external` |
| `health-worker-stopped.json` | as above with an in-process worker whose entry point returns at once | `WORKER_UNAVAILABLE`, the API's own title and detail, worker `stopped` |
| `health-llm-fixtures.json` | Development Mode with `USE_LLM_FIXTURES=true` | paused, `llm_replies: fixtures` |

They replace hand-derived variants that the invariant review rejected (an invented sentence and
an impossible `external` + `WORKER_UNAVAILABLE` pair). Each is validated against
`docs/api/openapi.json` by the contract test like every other recording.

## Verification (2026-12-01, local)

- `make check-all` passes. Frontend: API types match the contract; `tsc` on three configs;
  ESLint 0 warnings; Prettier; **148 Vitest tests** (was 70); the bundle check (79 files, no
  secret, strict CSP, no inline script). Backend: ruff, mypy, 2,492 tests.
- `make frontend-e2e`: **49 passed, 1 skipped** (desktop and phone; the skip is the phone-only
  legend sheet test on desktop). Covered: keyboard walk (skip link, home, Jump to, badge, theme
  buttons, 8 lens links, legend, Inspector close), layouts at 1280, 900 and phone width with no
  horizontal overflow, theme persistence and blocked storage, no-flash, palette open, navigate and
  close, the three recorded health states, the injected-`<style>` CSP proof, and axe (WCAG 2.1
  A/AA) in light and dark on the workspace with the Inspector open, with the palette open, the
  Status page and the not-found pages.
- URL round-trip: all 30 canonical parameter states serialise and parse back equal, on every lens.
  History rules are tested through a harness that stands where a lens will, because no C3 control
  selects anything yet.
- Main-session browser check (Playwright MCP, dev server against `make run` in Development Mode):
  workspace with the Inspector open, palette, phone width in dark, Status page; no console
  warning or error. No paid call, model request or build was made.
- Reviews: security-reliability (pass with three low notes, all fixed or recorded below) and
  invariant (one blocking finding, the hand-built health bodies, fixed by the recordings above;
  its non-blocking notes fixed).

## Known limits and follow-ups

- **No control opens the Inspector yet.** Only an address can, until the lenses (C5 onward).
  Back-closes-Inspector is covered by the harness test, not a browser test.
- **Version context.** The header shows `/api/topics` data (current version, paper count). For a
  `v` that differs it shows "Version N requested" without checking that the version exists; that
  needs the landscape document (C5).
- **Unused dependencies.** The five Radix packages are unused after the native-dialog decision.
  Removing or keeping them (popover, tooltip and tabs may still serve C5 onward) is the owner's
  dependency decision.
- **JSX `href` sinks** are still not linted; C5's safe-link component closes this (C2 record).
- **Palette slug filter** (topics whose slug fails the slug rule are skipped) has no test: the
  only way to produce one is a hand-modified `/topics` body, which the fixture rule forbids.
- **Status copy for build flows** ("A request for a new topic would be queued") must be revisited
  when C4 adds the build flow.
- **Bundle.** About 442 KB of JS before compression (363 KB in C2), still one chunk; route
  splitting comes with the lenses.
- **Production headers (Phase 10)** are unchanged from the C2 record.
