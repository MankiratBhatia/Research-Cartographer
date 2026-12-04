# NOVARA redesign, step R5.1: foundation

Date: 2026-12-04. Branch `phase-8-r5-1-foundation` (from `main` at `2b723cf`, which holds C4
and the approved R4 plan). The owner said "Start, Plex Sans": start R5.1, with IBM Plex Sans as
the display font (decision R4-6).

Scope from R4 (section 6): tokens, type, density, primitives, the five content labels,
`visuals/` basics, the workspace frame (header band, rail, Inspector, phone sheet), the `data/`
models with tests, the paper-detail loader, and refreshed recordings. Acceptance:

- the contrast test passes;
- the frame works at 1440 px and 390 px;
- keyboard reaches everything;
- the CSP and bundle checks pass.

No lens content is built here; Learn arrives in R5.2. Zero spend: no model request, no build,
no POST. The only API use was GET requests to a local server on `data/app.db`, to record.

## What exists

| Area | What R5.1 adds |
|---|---|
| Tokens (`src/styles/tokens.css`) | The R3 / C4.1 palette under the existing token names (vellum ground by day, deep indigo by night, teal for interaction, gold for selection). Also new tokens: `raised`, `tone`, `tone-2`, `nova-ink`, `nova-soft`, `graticule`, the five label colours `lab-*`, motion (`--dur-*`, `--ease`), density (`--row`, `--pad`, compact under `data-density="compact"`). Headings, body and the NOVARA wordmark use IBM Plex Sans (headings 600/700); Space Grotesk is gone |
| Contrast test (`src/design/contrast.test.ts`) | Plain TypeScript, no dependency. Measures every text token on every ground, text on its own tints and the eight theme colours, in both themes. Text needs WCAG AA 4.5:1; theme colours and graphics need 3:1. It also checks that the OS dark block and the `data-theme="dark"` block are identical and that both themes define the same tokens. Three light tokens were darkened to pass (`faint`, `ev-contrib-l`, `ev-entity-l`) |
| Content labels (`src/design/labels.ts`, `ContentBlock.tsx`) | The five fixed labels: Research, General background, Example, About NOVARA, Gap. Each comes with its one-sentence meaning, a labelled block (the label is read before the text) and a legend with counts. Primer block kinds map 1:1 (`general`, `example`, `app`) |
| Primitives (`src/design/primitives.tsx`, `classes.ts`) | `Button` (primary, secondary, ghost; two sizes), `IconButton`, `Eyebrow`, `Kbd`, `Swatch`, `Chip`, `buttonClass` (so a link can look like a button and stay a link), `themeSwatch` |
| Visuals (`src/visuals/`) | The basics of R4 section 3's SVG layer, with no chart library and no style attribute: `scale.ts` (proportional segments, bottom-aligned columns with a visible minimum, a year span with empty years kept at zero) and three figures, `SignatureStrip` (papers by theme in one bar, now under the header band), `ThemeBars` and `YearColumns`. Each drawing is hidden from assistive technology and its numbers are given as a list instead. Tested on all four recorded landscapes. RoleBars, PipelineStrip, Funnel, MiniMap and Map come with the screens that use them (R5.3, R5.4, R5.6) |
| Data layer (`src/data/`) | `landscapeModel` indexes papers, themes and years. Its rail rule: when every theme is a fallback sharing a leading "X & ", the rail shows what follows; model-written titles are never shortened. `courseModel` gives lesson order, prerequisites, a level fallback to the nearest easier level, the next lesson, progress and counts per label. Both are pure and deterministic. `limit` + `paperDetails` load paper details (R4-4) with at most 6 in flight and an unlimited stale time; these two are not pure (a TanStack hook, and one app-wide limiter) |
| Queries (`src/api/queries.ts`) | `landscapeQuery`, `graphQuery`, `courseQuery`, `paperQuery`. The current version is asked for without `?version`, so it has one cache entry. Paper details are keyed by arXiv id and insight id (R4 5.3): the landscape document names no insight, so the batch asks for each paper's newest usable insight (no `?insight_id`), and a quote that names its insight (a graph edge's `evidence_insight_id`, an open problem's `insight_id`) gets its own entry |
| URL (`workspaceUrl.ts`) | Lenses `learn` (now the default, so `/l/<slug>` opens Learn) and `tour`, then the eight. New validated parameters `lesson` (primer id shape), `level` (beginner, intermediate or technical) and `step` (1–99); anything else is dropped, never echoed |
| Frame (`WorkspaceLayout`, `LensRail`, `ThemeKey`, `Inspector`) | Header band: eyebrow, topic, version and paper count (from `/api/topics`, shown at once), then the themes and year span and the signature strip once the document arrives. Rail from 720 px: lenses grouped Understand, Connect, Explore; the theme key (colour, rail title, count; opens the theme in the Inspector); the year filter. Below 720 px the lenses form one row under the header and the key opens as a "Themes and filters" sheet. The Inspector is a pane from 1100 px and an overlay from 720 px. Below 720 px it is a modal bottom sheet on the native dialog: focus trap, inert page, Escape, a handle (R3 finding 5). The handle is drawn only; swipe to close is not built (see "Not in R5.1"). It names the paper, theme or concept from the document, else its id. Lens canvases stay placeholders |
| Recordings | `fixtures/api/landscapes/` (document, graph and course for each of the four landscapes) and `fixtures/api/papers/` (126 paper details). `course-not-found.json` (404 `COURSE_NOT_FOUND`). All recorded GET-only from a local API on `data/app.db` with `node scripts/record-fixtures.ts --landscapes` (and `--name course-not-found`). About 1.8 MB. MSW serves them by default; Playwright serves them as recorded GETs; the contract test validates every one (139 new) |
| Dependencies | `@radix-ui/react-dialog` removed as a direct dependency (R4-5). It stays installed because `cmdk` depends on it; the palette does not use its dialog. `@fontsource/space-grotesk` removed (owner approved, 2026-12-04: "Yes, remove it"); it had no import left. Nothing added |

## Verification (2026-12-04, local)

- `make check-all` passes. Backend: ruff, mypy, 2,585 tests (unchanged). Frontend: API types,
  `tsc`, ESLint 0 warnings, Prettier, **452 Vitest tests** after the review fixes (was 251; the 139 recording contract
  checks included), bundle check (73 files, no secret, strict CSP, no inline script).
- `make frontend-e2e`: **68 passed, 2 skipped**. Its projects run at 1280 px (Desktop Chrome)
  and 412 px (Pixel 7), plus a 900 px resize; 1440 px and 390 px rest on the browser check
  below, until R5.10 adds Playwright at those widths. One skip is the phone-only sheet test on
  desktop; the other is the desktop-only "lens link carries the selection" test on a phone,
  where the sheet is modal and the page is inert. Covered:
  - the frame at desktop and phone widths, with no sideways scroll;
  - the key sheet under the CSP;
  - keyboard reaching every lens, theme and filter, and the Inspector's close;
  - Tab staying out of the page while the phone sheet is open;
  - the pane, overlay and sheet geometry;
  - axe (WCAG 2.1 A/AA) in light and dark with the Inspector open;
  - the theme backgrounds before the app script runs.
- CI on the PR: the first run passed. The second (after the font removal) failed four Atlas
  axe checks in dark mode, all `color-contrast` on the landscape cards. This was a test race,
  not a colour defect: after the switch to dark, 24 colour transitions are still running on
  those cards (measured), so their background fades while the text has already changed. Axe
  measured mid-fade on the slower runner. It did not reproduce locally (48 runs without the fix
  passed). Fix: `a11yViolations` waits for running transitions and animations to finish before
  axe measures. With the fix: 272 passed, 8 skipped over four repeats of the Atlas and shell
  suites.
- Main-session browser check (Playwright MCP, dev server against a local API on `data/app.db`):
  `/l/rag?theme=1` at 1440 px in light and dark, and `/l/rag?theme=2` at 390 px. No console
  errors or warnings. GET only.
- Reviews: see "Reviews" below.

## Decisions and open items

- **R4-6 decided:** IBM Plex Sans for display text. The owner then approved removing the unused
  `@fontsource/space-grotesk` ("Yes, remove it"); `package.json` and the lock lose that one
  package and nothing else.
- **Known advisory, not from this step:** `npm audit` reports `cross-spawn` 7.0.6 (critical,
  Windows-only command and argument injection). It was already in the lock on `main`, comes in
  only through ESLint (a development tool), and never reaches the bundle. Updating it is a
  dependency change left for the owner.
- **Not in R5.1:**
  - swipe to close the phone sheet, which R4 section 8 lists for R5.1. The sheet closes with its
    button and with Escape. Swipe needs pointer handling that the native dialog does not give;
    it is planned for R5.4, the first step that puts real content in the Inspector;
  - the remaining figures of `visuals/` (see "What exists");
  - the rail's collapse shortcut (Ctrl B) and the density switch control, which R5.10 lists;
  - a course 410 recording, which needs a scratch database with an old-shape document and comes
    with R5.2.
- **Known limits:**
  - **Paper details are not used by any screen yet.** The loader is tested against recordings
    only; the browser measurement R4-4 asks for comes with the first screen that uses it (R5.4).
  - **The recordings are a snapshot of `data/app.db` on 2026-12-04.** Re-record after any new
    course or landscape version.
  - **jsdom computes accessible names without the spoken separators.** The theme buttons' names
    are therefore checked in the browser tests (axe and keyboard).

## Reviews

Both reviewers read the changed files on 2026-12-04.

**Security and reliability: pass with notes.** No critical, high or medium finding. Verified:
URL parameters validated and never echoed, API text rendered as React text only, the phone sheet
on the native dialog, queries GET only, the recorder GET-only and loopback-only with safe file
names, no private data in the 139 recordings, `@radix-ui/react-dialog` gone as a direct
dependency. Two low notes:

- *The limiter could exceed its maximum by one* while a freed slot passed to a waiter. **Fixed:**
  the slot now passes straight to the waiter. A new test reproduced the overshoot (3 in flight
  against a limit of 2) before the fix and passes after.
- *Paper ids are not re-checked before they are requested.* No change: they come from the
  landscape document, the backend validates them, and requests are bounded by the document.

**Invariants: changes required (one blocking item, in this record).**

- *Blocking: `visuals/` basics were missing and undisclosed.* **Fixed** by building them (see
  "What exists").
- *Limiter overshoot*: fixed, as above.
- *Paper details keyed by arXiv id only*, where R4 5.3 says arXiv id and insight id. **Fixed**,
  with a test that the insight id reaches the request and gets its own cache entry.
- *Swipe to close not built and not disclosed.* **Recorded** under "Not in R5.1".
- *About NOVARA's meaning did not say it is primer text.* **Fixed:** "How NOVARA builds what you
  are reading, from the curated primer. It is not research evidence."
- *ContentBlock's docstring claimed the label is the block's accessible name.* **Fixed:** it is
  the block's first text.
- *Contrast test gaps:* the token filter's missing end anchor (it skipped `raised` in the
  same-tokens check), the alpha tint `tone` carrying text unmeasured, and swatches on
  `nova-soft` unmeasured. **Fixed:** the filter is anchored; tints are laid over each ground they
  sit on (`bg`, `surface`, `sunk`) and measured with what they carry; graphics are measured on
  `nova-soft`. All pass with no colour change.
- *This record said the version and paper count come from the document* (they come from
  `/api/topics`) *and that the frame was tested at 1440 and 390 px* (Playwright runs 1280 and
  412 px). **Fixed** above.
- *CLAUDE.md called all of `src/data/` pure.* **Fixed:** the two models are pure; the loader and
  limiter are not.
- *Test gaps:* a failure-path test for `usePaperDetails` is **added** (a paper that cannot load
  counts as failed and stops the wait). `courseQuery` and `graphQuery` have no caller yet; they
  are exercised from R5.2 and R5.6.
