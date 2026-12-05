# NOVARA redesign, step R5.3: the Atlas

Date: 2026-12-05. Branch `phase-8-r5-3-atlas` (from `origin/main` at `f4d2703`, which holds
R5.2). The owner said "Start R5.3".

Scope from R4 (section 6), R5.3 row:

- statement and search;
- featured plate;
- register;
- open problems across maps;
- your work (local);
- Start learning / Tour / Open the map;
- C4's build flow restyled.

Acceptance: C4's acceptance still holds (no POST for a stored topic, the 503 sentence, the 429
`Retry-After` wait).

Also settled here: the three open items the R5.0 reviews left for R5.3
(`docs/PHASE_8_C4_ATLAS.md`, "Open items from the R5.0 reviews").

Zero spend. No model request, no build, no new recording. Tests replay the recordings already in
`frontend/fixtures/api/`.

## What exists

| Area | What R5.3 adds |
|---|---|
| Statement and search (`Atlas.tsx`) | A new statement ("Understand a research field, one step at a time") and a sentence on what a landscape is and where to start ("a few dozen arXiv papers": the 40 is a ranking setting, not an API fact). The search box, examples, filtering and the C4 decision logic are unchanged except for the confirmation (below). A catalogue line: landscapes, "papers across landscapes" (a sum, so a shared paper counts twice), open problems (only once every document has loaded without error, so the total never leaves one out) and the health API's own pause sentence |
| Featured plate (`FeaturedPlate.tsx`) | The landscape this browser opened last, else the one with the most papers (then the newest). Its name, version and date; Start learning, Tour the field, Open the map; a readout (papers, usable, themes, years, open problems) from the landscape document; the signature strip and theme bars (R5.1 visuals); the API's coverage statement verbatim; and, when no theme name or overview came from a model, "This landscape's theme names and overview are built by rule; no model wrote them". A last line says the course's background and examples come from a primer drafted with an AI assistant and not yet reviewed, and that its quotes are the papers' own words. Hidden while the search box filters |
| Register (`Register.tsx`) | Every stored landscape, one row each: name (the main link), version and date, readout, signature strip, the four largest themes by short title ("and n more", then "names built by rule" when they are), "n of m usable", open problems, "Small landscape: n papers" under 10 papers, and the three ways in. Sort by Recent, Size, Oldest first or Name through `?sort=` (links, so a reload keeps it; an unknown value is the default). Ties fall back to the name, so the order never depends on the API's. A document that fails leaves its row with the `/api/topics` fields and a retry |
| Open problems across maps (`ProblemsAcross.tsx`) | All open problems of all stored maps (16 today), each the representative member's quote exactly as stored, labelled Research, with its landscape, its arXiv id (linked only when valid, to the paper in that workspace) and how many papers share it. A filter per landscape through `?problems=` (only a stored slug is accepted). No single-paper hiding: R5.7's rule is for the lens, and nearly every problem today has one paper |
| Your work (`YourWork.tsx`, `lib/recent.ts`) | "Recently opened" and "Learning" (lessons marked done per landscape), labelled "Kept in this browser only; nothing leaves it", or a session-only sentence when the browser refuses storage. The workspace records each landscape it opens (slug and time only, at most six). A stored entry is shown only by looking its slug up in `/api/topics`, so a hand-edited value is never displayed. Saved items and paths are R5.9 (Library) |
| Ways in (`LandscapeActions.tsx`) | Start learning (the course; "Continue learning" once a lesson is marked done in this browser), Tour the field, Open the map. Tour and Map are still placeholders until R5.5 and R5.6. Each link's accessible name adds the landscape ("Start learning: rag"), since the page lists several |
| Data (`data/atlasModel.ts`) | Pure: sort, featured choice, year span, usable count, the coverage statement (typed loosely by the contract, so anything but a non-empty string counts as absent), the rule-built test, open problems across maps, `?sort=` and `?problems=` parsing, the date format |
| Storage (`lib/storage.ts`) | The guarded browser store moved out of `learn/progress.ts` so the Atlas and the Learn lens share it; `progress.ts` adds `doneCount`. A value the browser refused to keep is now read back from this visit's copy, so the Atlas shows what the Learn lens marked until a reload (before, a refused write could be read back as the older stored value) |
| Build flow | The Build page uses the R5.1 primitives: display type, a mark per stage (done, in progress, waiting, error, stopped; decorative, the state is also written out), button-styled Try again and Back to the Atlas. Behaviour and text are unchanged. The confirmation dialog uses the primitives too |

## The three R5.0 items

| Item | Outcome |
|---|---|
| Confirm only when builds might start, or always | **Always confirm** (the owner's decision, 2026-12-05). Every request that could start a build is confirmed first, even when health says builds are paused, because the operator may enable them between that answer and the request. The dialog describes the fresh health answer read at submit; while paused it shows the health API's own sentence and "If that is still so when you confirm, the server refuses and nothing is built". If that read fails it says nothing about the server's state rather than repeat an older answer. In Development Mode this is one extra click before the server's 503 sentence |
| Atlas 429 wait up to 999,999 s | Clamped to 1–3600 s (`MAX_BLOCK_SECONDS`): the API's build limits are per hour. A longer `Retry-After` shows "about 60 minutes" and the action comes back after an hour; the server still refuses if asked too early |
| `record_build_flow.py` deletes every `*.json` in the folder it is given | It now refuses any folder whose path does not end in `fixtures/api/build`, before creating or deleting anything (checked by hand: `frontend/fixtures/api` and `/tmp/x/build` are refused with exit 2). The script still has no test and root `scripts/` stays outside ruff and mypy, as before |

## Verification (2026-12-05, local)

- `make check-all` passes.
  - Backend: ruff, mypy and the test suite, unchanged by this step.
  - Frontend: API types, `tsc`, ESLint 0 warnings, Prettier, **697 Vitest tests** (was 669), bundle
    check (73 files, no secret, strict CSP, no inline script).
  - New or changed unit and component tests:
    - the register: every stored landscape with its `/api/topics` fields; filtering; a row opens
      its workspace with no POST; the four sorts through the address; an unknown sort never
      echoed; the small-landscape flag, usable count and open problems from the document;
    - the featured plate: largest when nothing was opened, last opened otherwise; its readout and
      coverage statement against the recording; the rule-built note; Start learning, Tour and
      Map links; "Continue learning"; a malformed or vanished history entry; opening a landscape
      records it; a failing document keeps the page and recovers on retry;
    - open problems: 16 in all, the filter through the address, each quote equal to the
      recording and labelled Research, the paper link; an unknown filter shows all;
    - your work: empty states and the local label; lessons marked done; with storage refused,
      a lesson marked done and a landscape opened still show on the Atlas for this visit, with
      the visit-only sentence;
    - the register's "names built by rule";
    - the build flow: every C4 test now passes through the confirmation; confirming while
      paused quotes the pause and Cancel sends nothing; a fresh health answer is described as it
      is, and a failed fresh read repeats no older one; the 429 clamp;
    - the pure model and the recent-history parser.
  - Every test now starts with empty local storage and no visit copies (`src/test/setup.ts`).
  - Declared derivations (pure-function or failure-mode inputs built from recordings, not
    recorded themselves): `coverage` with a number or missing, `overview_source: "llm"` and a
    `label_source: "llm_retry"` theme (atlasModel tests); a 429 with `retry-after: 999999`.
  - Two tests outside this step (`data/models.test.tsx` paper-detail concurrency and a
    status-page test) failed once each in a full parallel run and passed alone and on the next
    full run: timing under load, noted here, not changed.
- `make frontend-e2e`: **82 passed, 2 skipped** (the 2 skips are the R5.1 ones), on desktop
  (1280 px) and phone (412 px). The Atlas tests now check the plate, 16 open problems, Your work
  and no sideways scroll, with axe in light and dark; the paused path confirms first and axe
  checks the dialog.
- Screenshots of the built app (Playwright, recorded responses) at 1280 and 412 px in light and
  dark, with and without the dialog. They found one fault, fixed: on a phone the page was 565 px
  wide, because a theme name that truncates cannot wrap and widened the grid column. The Atlas
  grids now use `minmax(0, 1fr)` columns. The first version of the e2e check missed it, since a
  phone's `innerWidth` grows with the page; it now compares `scrollWidth` with `clientWidth`, as
  the Learn spec does.

## Decisions and open items

- **No mini map and no concept index on the Atlas.** The R3 preview had both. The map arrives in
  R5.6 and the Atlas reads only `/api/topics` and the documents (R4 5.1); "Shared between maps"
  stays hidden (R3-2) and the Matrix is not featured (R3-3).
- **Tour and Map links lead to placeholders** until R5.5 and R5.6, as R4 orders the steps.
- **A landscape without a course.** Start learning leads to the course for every landscape. All
  four stored ones have a course; one built later through the API has none until `make course`
  runs, and its Learn lens then shows the API's 404 sentence.
- **Request volume.** The Atlas fetches each stored landscape's document at once (4 today, at most
  20, the `/api/topics` default page). Each is fetched once per session and the workspace reuses
  it. A concurrency limit, or fetching only the visible rows, is worth adding if the catalogue
  grows (security review note).
- **Bundle.** 511 KB of JavaScript before compression (490 KB after R5.2), now over Vite's 500 KB
  warning; route splitting is planned with the lenses (R5.10).

## Reviews

- **Security and reliability: pass with notes.** Nothing blocking. It traced every path to
  `POST /api/landscapes` (one call site, only from the dialog's confirm), the clamp, URL
  parameters, links, local storage parsing and the cancel token. Notes: the Atlas's parallel
  document fetches (above); the recorder guard checked only the folder's last name. **Fixed:** it
  now requires `fixtures/api/build`.
- **Invariants: pass with notes.** Nothing blocking. Should-fix, all **fixed**:
  - a write the browser refused could be read back as the older stored value, so the Atlas
    showed nothing the Learn lens had marked; the visit copy is now read back, and the sentence
    matches the Learn lens ("lasts for this visit only"); tested;
  - the plate's "no model-written text" read as covering the course, whose primers are
    AI-drafted; it now names only the theme names and overview, and a line says what the course
    text is;
  - register rows showed rule-built theme names unmarked; each now says "names built by rule".
  Notes, **fixed**: "up to 40" papers, the paper total's label, the open-problem total with a
  failed document, the dialog repeating an older health answer, an e2e assertion that read the
  503 body where it meant health, the recorder's docstring. Noted, not changed: a landscape
  without a course (above); the declared derivations (above).
