# NOVARA learning redesign, L1: build plan for the lesson page

Date: 2026-12-05. The owner approved the L1 design ("Approve L1", 2026-12-05): the preview in
`design/l1-lesson/` is the target for the Learn lens's lesson page. Audit and track:
`docs/PHASE_8_LEARNING_L0_AUDIT.md`.

This plan says what has to exist for the app to show that page from real data, in what order,
and what still needs the owner. Zero spend throughout: no model request, no build job.

## 1. Where each part of the preview comes from in the app

| Preview part | Source in the app | Label shown | New? |
|---|---|---|---|
| The idea (one sentence) | primer, new optional `idea` per lesson | General background | primer field |
| Explanation by level | primer, new optional `explain` per level: textbook prose, **no claims about papers and no citations** (the primer rule stays) | General background | primer field |
| Background and example blocks | primer, as today | General background / Example | no |
| Diagram | primer, new optional `diagram`: a small flow (columns of boxes, each with a title, a subtitle and one of four tones), drawn by one generic SVG component, wide and narrow | About NOVARA (diagram) | primer field + component |
| "Follow one question" and "Try the merge" | frontend **models**: small deterministic components with made-up data, named by the primer (`models: [hybrid-walkthrough, rank-fusion]`) from a fixed list | Example / General background | components |
| Try it on the papers | computed by `make course`: for each primer `try_queries` entry (at most 4), the top 5 papers by BM25, by the embedder and by RRF (k = 60) over the course's papers, title plus abstract, using cached embeddings | About NOVARA, "a demonstration, not an evaluation" | course builder + DTO |
| What the papers say | the lesson's evidence, as today, grouped by role; numbers highlighted; a warning on results | Research | layout |
| Read it in its abstract | `/api/papers/{id}` (already has `abstract`), fetched when opened; highlighted only if `abstract[start:end]` equals the quote, else the quote is shown alone | Research | component |
| Two papers side by side, common misreading | **open decision D2** (section 4): they interpret papers, which the primer may not do | — | depends |
| Check yourself | primer, as today | General background | no |
| Where this lesson's text comes from | course coverage and primer info, as today, plus the try-it method | About NOVARA | layout |
| On this page, course path, level switch | frontend | — | layout |

Every new primer field is optional: a lesson without one shows what it has today, so the other
lessons and the other three topics keep working while their content is written.

## 2. Steps

Each step lands on one branch from `origin/main`, which holds R5.3 (PR #17, merged 2026-12-05
at `0d9d807`) and its changes to the Learn lens's storage (`lib/storage.ts`, `progress.ts`).
One PR for L1, with both reviews.

| # | Step | Writes | Checks |
|---|---|---|---|
| L1.1 | Primer schema: `idea`, `explain`, `diagram`, `models`, `try_queries` (and D2's fields if approved), with the same validation as today (plain text, lengths, known model names, at most 8 diagram boxes, at most 4 queries) | `app/learn/primer.py`, tests | refusals name the entry |
| L1.2 | Try-it in the course builder: pure ranking in `app/learn/` (embedder and BM25 injected), cached vectors read in `app/pipeline/course.py`; a paper without a cached vector is embedded the usual way; queries, embedder model, BM25 settings and k join the course's re-run key; course document version bumped | `app/learn/`, `app/pipeline/course.py`, tests | same inputs give the same result; no network in tests |
| L1.3 | DTO and contract: lesson gains `idea`, `explain`, `diagram`, `models`, `try_it`; `make openapi`, `make frontend-types` | `app/learn/dto.py`, `docs/api/openapi.json`, `schema.gen.ts` | OpenAPI pin test |
| L1.4 | Primer content for rag lesson 7, all new fields, from the preview, with the explanation rewritten to make no claim about a paper (the cited sentences in the preview are research claims; they wait for B1). `reviewed: false` stays until the owner reads it | `data/primers/rag.yaml` | primer validation |
| L1.5 | Rebuild the four courses in `data/app.db` (backup first, listed in `docs/DEVELOPMENT_MODE.md`), then re-record `frontend/fixtures/api/landscapes/course-*.json` (GET only, local) | `data/app.db`, fixtures | contract test |
| L1.6 | Type and tokens (if D1 approved): Newsreader and Instrument Sans self-hosted, the L1 colour tokens; theme colours t1–t8 unchanged until L7 | `frontend/src/styles/`, `package.json` | bundle and CSP check |
| L1.7 | Lesson page: head and level switch, idea, explanation, background, diagram, the two models, try-it (tabs on a phone), research by role with abstract context, check, provenance, on-this-page; a lesson without the new fields renders as today | `frontend/src/features/learn/` | Vitest on recorded courses |
| L1.8 | Browser checks: Playwright at 1440, 1024, 768 and 390 px, light and dark, axe, no sideways scroll, nothing under 13 px; then both reviewers | `frontend/e2e/` | `make check-all`, `make frontend-e2e` |

Production differences from the preview, by rule: no inline `style` (the CSP forbids it, so the
merge model's bars are SVG `rect` widths); all text rendered as React text; arXiv links built
from validated ids; no `localStorage` outside `lib/storage.ts`.

## 3. Not in L1

- B1 explanations (paid, separate approval; they would bring back the cited sentences).
- Explanations, diagrams and try-it queries for the other ten rag lessons and the other three
  topics: content work, done lesson by lesson after L1 (a step L1b, or inside L2).
- The retrieval benchmark (L5) and the course path redesign (L2).

## 4. Decisions for the owner

Answered 2026-12-05:

| Decision | Outcome |
|---|---|
| D1 fonts and tokens | **Yes, app-wide**: Newsreader and Instrument Sans 5.3.0 replace IBM Plex Sans (Plex Mono stays); the L1 colour tokens apply to the whole app; theme colours t1–t8 wait for L7 |
| D2 two papers and the misreading | **Wait for B1**: both sections are left out of L1 |
| D3 rebuild the courses in `data/app.db` | **Yes, with a backup** at step L1.5 |
| Retrieval benchmark (L0 section 5) | **After the design work is complete**: not planned before the learning track's design steps are done |
| D4 start | PR #17 is merged; the build starts on the owner's go-ahead |

The options as they were put:

- **D1 — Fonts and tokens.** Add `@fontsource-variable/newsreader` 5.3.0 and
  `@fontsource-variable/instrument-sans` 5.3.0 (OFL-1.1, verified with `npm view` on
  2026-12-05), replacing IBM Plex Sans (R4-6), and switch the app's colour tokens to the L1
  palette. Applied app-wide at once, since a lesson page in one identity inside a shell in
  another would look broken. Recommended: yes.
- **D2 — Two papers side by side and the misreading.** Their text interprets papers, which the
  primer rule forbids. Options: (a) leave them out until B1 can write and check them
  (recommended: keeps the rule); (b) allow a new primer kind "reading", limited to quotes already
  in the lesson, labelled "NOVARA's reading of these quotes, drafted with an AI assistant, not
  checked by machine", and shown only once the owner has reviewed it.
- **D3 — Rebuilding the courses in `data/app.db`** (L1.5): a write to the demo database, after a
  backup. Recommended: yes, when L1.5 is reached.
- **D4 — Start.** PR #17 is merged; L1 starts once D1–D3 are answered.
