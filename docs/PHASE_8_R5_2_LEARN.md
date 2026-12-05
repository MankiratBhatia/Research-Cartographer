# NOVARA redesign, step R5.2: the Learn lens

Date: 2026-12-04. Branch `phase-8-r5-2-learn` (from `main` at `223a422`, which holds R5.1). The
owner said "merged, start R5.2".

Scope from R4 (section 6), R5.2 row:

- the course lens: a lesson path with prerequisites and progress;
- a level switch;
- blocks with labels;
- quote cards that open the paper's Evidence tab with the sentence highlighted;
- gap blocks;
- check questions;
- the notice;
- "Continue in the map".

Acceptance:

- all 4 courses × 3 levels render;
- every quote's text equals the recording;
- gaps are shown;
- no sideways scroll at 390 px.

Zero spend. No model request, no build, no POST. The API was used only for GET requests to a
local server on `data/app.db` and an in-process request to a temporary copy of it, for the
recordings.

## What exists

| Area | What R5.2 adds |
|---|---|
| Learn lens (`src/features/learn/`) | `LearnLens` loads the course (`GET /api/landscapes/{slug}/course`) and shows the course notice first, always, as a note. Then it shows lessons marked done ("saved in this browser only"), a collapsible key to the five labels, the lesson path and the open lesson. The lesson and level live in the URL (`?lesson=`, `?level=`; beginner is the default and is left out). Without `?lesson=`, the course opens at the first lesson not marked done whose prerequisites are (the first lesson once all are done), fixed for the visit, so marking a lesson done never moves the page; a new topic opens its own course afresh. A link to another landscape version than the course was built from gets a note that "On the map" refers to the course's version. An unknown lesson id is ignored and never echoed. A 404 or 410 course shows the API's fixed sentence with Try again |
| Lesson path (`LessonPath`) | Real links in primer order: number or a tick, title, and "Builds on …" while a prerequisite is not done; the open lesson is `aria-current="step"`. Beside the lesson from 1280 px (1440 px while the Inspector is open); otherwise inside an "All lessons (n of N done)" disclosure above it |
| Lesson (`LessonView`) | Number, title, short line and "Builds on" links (underlined, inside the sentence). It also has the level switch (links; a missing level falls back to the nearest easier one and says so). Then come the primer's background and examples, each under its label. Then "What the papers say": the selected sentences as quote cards, or, for a lesson that does not search the papers, a sentence saying so. A level the papers do not cover is a Gap block ("The stored papers do not cover this level.") plus the lesson's gap note. Next come the check question, a "Lesson done" toggle (`aria-pressed`), previous and next lessons (keeping the level) and "Continue in the map". A new lesson moves focus to its title |
| Quote card (`QuoteCard`) | The Research label, then the sentence exactly as stored (React text). Below it: the paper's title, year (or "Year not stated"), "On the map" or "Stored, not on the map", and the arXiv id. Two actions: "Open the paper" (Inspector) and "arXiv page", a new tab with `noopener noreferrer` built from the validated id only, never from `abs_url` |
| Check question (`CheckQuestion`) | A fieldset of radio options and a Check answer button; the result is announced ("Right." or "Not quite. The answer is: …") with the primer's explanation. It says the question is from the curated primer. Answers are not stored |
| Inspector paper evidence (`PaperEvidence`, `quotes.ts`) | For a paper selection, the Inspector loads `GET /api/papers/{id}`. It names the paper from the landscape document, else from the detail (most quoted papers are not on the map), and says "on the map" or "stored, not on the map". It shows year, authors and the abstract exactly as stored. When a quote card opened it (`?paper=…&span=start-end`), the quoted sentence is marked in place and scrolled into view. **Only if the course quotes exactly those offsets for that paper and the abstract holds that text there**: a hand-edited span highlights nothing and says so. This is R5.2's part of R5.4's paper tabs (Brief and Connections come there) |
| URL (`workspaceUrl.ts`) | New parameter `span` (`start-end`, digits only, start < end, at most 5 digits each), kept only with `paper` and cleared with it. `arxivUrl(id)` builds an arXiv page link from a validated id |
| Progress (`progress.ts`) | One JSON record per topic in `localStorage` (`novara:learn:v1:<slug>`, `{"done": [ids]}`). Every read and write is guarded. A record that does not validate counts as nothing done; only lesson-id shapes are read, at most 200. With storage blocked (tested once with a throwaway key) the progress lasts for the visit and the page says so from the start. R5.9's Library takes this over |
| Focus | The Inspector now returns focus to its opener when it closes as a phone sheet too. The sheet is removed with its dialog still open, so the browser never did this; the pane already did |
| Recordings | 122 more paper details: every paper a course quotes (lesson and concept evidence; 91 of the lesson quotes' 139 papers were missing), recorded GET-only from a local API on `data/app.db` with `node scripts/record-fixtures.ts --landscapes`, now 248 in all. `course-unavailable.json` (410 `COURSE_UNAVAILABLE`) is recorded by the new `python -m scripts.record_course_unavailable data/app.db frontend/fixtures/api`. That script copies the database read-only into a temporary folder, removes the `primer` key from the copy's current rag course (an older document shape) and asks the real app in process, with the worker, new jobs and the hourly limit pinned off whatever `.env` says. `data/app.db` is untouched (its modification time is unchanged). Re-recording the existing files changed only their timestamps, so those changes were not kept |

## Verification (2026-12-04, local)

- `make check-all` passes.
  - Backend: ruff, mypy, 2,585 tests (unchanged); the new script is linted and type-checked.
  - Frontend: API types, `tsc`, ESLint 0 warnings, Prettier, **669 Vitest tests** after the review fixes (was 452),
    bundle check (73 files, no secret, strict CSP, no inline script).
  - New unit and component tests:
    - every one of the 69 (course, lesson, level) combinations, checking for each: labelled
      blocks in order with unchanged text, every quote equal to the recording, the Gap block
      exactly where the course has one, and the no-search sentence;
    - the notice;
    - path, levels and next/previous links through the address, and focus on a new lesson;
    - an unknown lesson id;
    - progress kept and resumed;
    - blocked storage;
    - a malformed stored record;
    - the check question, right and wrong;
    - 404 and 410 as fixed sentences;
    - a quote opening an off-map paper with the sentence highlighted;
    - a hand-edited span highlighting nothing;
    - a paper that cannot load;
    - the phone path disclosure;
    - URL `span` rules;
    - the progress record parser;
    - the recorder's course paper ids.
  - Contrast: muted text on `nova-soft` (the open lesson in the path) is now measured; it passes.
- `make frontend-e2e`: **82 passed, 2 skipped** (the 2 skips are the R5.1 ones). New in
  `e2e/learn.spec.ts`, on desktop (1280 px) and phone (412 px):
  - every lesson at every level of all four courses renders its recorded quotes and gaps, with
    no sideways scroll;
  - axe in light and dark with the notice, the label key and a gap;
  - a quote opened by keyboard: the Inspector names the paper, marks exactly the quoted
    sentence and has it in view, axe passes in both themes, and Escape closes it and gives
    focus back to the button;
  - progress kept across a reload.
- Main-session browser check (Playwright MCP, dev server against a local API on `data/app.db`):
  - `/l/rag?lesson=retrieval` at 1440 px in light, then dark with a quote open in the Inspector;
  - `/l/hyperspectral-image-fusion?lesson=methods&level=technical` at 390 px, with a quote
    opened in the sheet;
  - no sideways scroll, no console errors or warnings, GET only.
  - Two things it found were fixed:
    - the lesson title showed a focus ring on first load, because React's development double
      run defeated a first-render flag; it now tracks the previous lesson;
    - the highlight scrolled the whole page to centre; it now scrolls only as far as needed.

## Decisions and open items

- **Evidence tab, scoped.** R4 puts the paper's Brief, Evidence and Connections tabs in R5.4.
  R5.2 needs only Evidence, so the Inspector shows the abstract with the quote marked, and no
  tabs yet.
- **Quote cards show no sentence role.** B0 stores a role per sentence (definition, mechanism…)
  chosen by fixed rules. R4's card lists paper, year, map status and arXiv link only, and a role
  shown beside a quote could read as a claim about it, so it is left out.
- **Not in R5.2:**
  - B1's connecting sentences (not approved);
  - the Atlas "Start learning" action (R5.3);
  - the map's learning overlay (R5.6);
  - progress in the Library (R5.9);
  - Playwright at exactly 1440 and 390 px (R5.10; the automated runs are 1280 and 412 px).
- **Known limits:**
  - **On a phone, the sheet scrolls to the quoted sentence.** That pushes its eyebrow above the
    fold; the close button and Escape stay available.
  - **The four primers are AI-drafted and not reviewed** (B0). Every course page says so in its
    notice.
  - **The lesson's short line is primer text without a label.** It is a navigational subtitle
    ("Sparse, dense and hybrid"); the course notice covers it with the rest of the primer.
  - **jsdom drops spoken separators in accessible names.** Two tests therefore match visible
    text; the browser tests check the names.

## Reviews

Both reviewers read the changed files on 2026-12-04.

**Security and reliability: pass with notes** (no critical, high or medium finding). Verified:
API and primer text rendered as React text only; arXiv links only from validated ids with
`noopener noreferrer`; `span`, `lesson` and `level` validated and never echoed; a crafted span
cannot highlight anything the course does not quote and cannot crash; storage guarded, bounded
and validated; no extra requests; the recorder opens the source read-only and writes nothing
unless the answer is 410; no private data in the new recordings. Three low notes, all fixed:

- *Offsets compared in two string models.* B0's offsets are Python code points, JavaScript's
  `slice` counts UTF-16 units, so a character outside the Basic Multilingual Plane before a
  quote would have made a real quote "not quoted". **Fixed:** the check and the highlight slice
  by code points (`slicePoints`), with a test on a math letter. None of the 248 recorded
  abstracts has such a character today.
- *The storage write ran inside a state updater.* **Fixed:** it runs in the handler.
- *The recorder's settings still read `.env`.* **Fixed:** worker, new jobs and the hourly limit
  are pinned off; the output folder is checked. Re-run: same 410.

**Invariants: changes required (one blocking finding).**

- *Blocking: "This course has no lessons." could appear for a real course,* once every lesson
  was marked done (the next-lesson rule returns nothing) or after changing topic inside the
  workspace (the opening lesson outlived the topic). **Fixed:** a finished course opens at its
  first lesson; the lens is keyed by topic; a stale opening id falls back to the first lesson.
  Both cases are now tested.
- *The recorder's zero-spend claim depended on `.env`.* Fixed, as above.
- *CLAUDE.md called the copy read-only.* **Fixed:** the source is opened read-only; only the
  copy is changed.
- *"Saved in this browser only" was shown in a browser that refuses storage until the first
  click.* **Fixed:** storage is probed once; the test checks the sentence before any click.
- *Code-point offsets*: fixed, as above.
- *With `?v=` for another version, quotes' "On the map" follows the course's own version.*
  **Fixed by saying so:** a note names the version the course was built with.
- *The lesson's short line has no label.* **Recorded** under known limits.
- *A test line wrote to storage and checked nothing.* **Removed.**
- *390 px is checked by hand; the automated phone width is 412 px.* Already disclosed; R5.10.
