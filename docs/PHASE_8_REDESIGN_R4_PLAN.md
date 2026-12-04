# NOVARA redesign, checkpoint R4: frontend architecture and migration plan

Date: 2026-12-04. Status: **approved** ("Approve R4", 2026-12-04): decisions R4-1 to R4-5 and
R4-7 to R4-9 as recommended. R4-6 (Spectral or Plex Sans) had no recommendation and stays open
until R5.1. Each R5 step still needs its own go-ahead. The owner said "start R4" after B0 was
merged (PR #12) and the four courses were built in `data/app.db`.

This step is a document only:

- No change to `frontend/`, the backend, the API, the database or any configuration.
- Nothing installed, no model request, nothing committed.
- The one measurement was GET-only and in process against `data/app.db` (section 5.2).

It answers what R1 left to R4: option A, B or C, with scope, files, dependencies, risks,
tests and build order. It also plans the learning-first product agreed in R3.1 and R3.2 on top
of the R2/R3 design.

Inputs: R1 audit, R2 proposal (approved), R3 preview, R3.1 learning layer, R3.2 learning
architecture (approved), B0 (`docs/PHASE_8_B0_LEARNING.md`, merged), C4
(`docs/PHASE_8_C4_ATLAS.md`). C4 and the R1 to R3.1 and C4.1 records were committed in R5.0
(2026-12-04, branch `phase-8-r5-0-c4`); C4 was copied onto a branch from `main` rather than
merged, with the same result.

---

## 1. What we are building

One product, four stages, in the order of R3.2:

| Stage | Where | Built from |
|---|---|---|
| **Prepare / Understand** | Workspace lens **Learn**, the default for a landscape: the course, lesson by lesson, at three levels | `GET /api/landscapes/{slug}/course` (B0) |
| **Connect** | Lens **Tour**: the R3.1 guided tour of the field (themes, history, building blocks, open problems, quiz, reading list) | Landscape document, paper details, graph |
| **Explore** | The eight analysis lenses (Overview, Map, Themes, Timeline, Matrix, Papers, Open problems, Coverage), the Inspector, dossiers, Compare | Landscape document, graph, papers, paper details |
| **Keep** | Library (this browser only): saved items, course and tour progress, quiz results, exports | `localStorage`, labelled as local |

The Atlas is the landing page. Each landscape's main action is **Start learning**; **Tour the
field** comes second, then **Open the map**. A topic that is not stored follows C4's flow: the
API decides, and in Development Mode it answers with its own "paused" sentence.

Five visible content labels everywhere (R3.2-1):

| Label | B0 source | Shown as |
|---|---|---|
| Research | `SentenceEvidenceDTO` (verbatim, with paper, year, offsets, role) | Quote card with paper, year, "on the map" / "stored, not on the map", arXiv link |
| General background | `BlockDTO.kind = general` | Plain block, label "General background" |
| Example | `kind = example` | Block, label "Example" |
| About NOVARA | `kind = app` | Block, label "About NOVARA" |
| Gap | `LevelDTO.gap`, `LessonDTO.gap_note`, `coverage.gaps` | Gap block: "The stored papers do not cover this level" plus the note |

The course notice (AI-drafted, review state) is shown on every course page, never hidden.

**A difference from the R3.2 demonstration.** The demonstration wove each quote into a
hand-written claim ("Research. RAG adds the retrieved knowledge…" followed by its quote). B0 has
no such claim sentences: those need a writer, which is B1's job (model-written and verified,
not approved yet). So the production Learn lens shows, per level, the primer's background and
examples first, then **What the papers say**: the selected quotes themselves, each with its
paper. It reads less smoothly than the demonstration; it says nothing the papers do not. B1
would later add the connecting sentences in the same layout.

## 2. Option A, B or C

| | A. Refactor in place | **B. Rebuild the UI on the C2 foundation** | C. Fresh start |
|---|---|---|---|
| What is kept | Everything, bent to the new layout | The foundation: Vite, router and URL model, TanStack Query, generated types and contract tests, recorded fixtures and MSW, CSP and bundle scan, theme script, native dialog, error boundaries, the status feature, C4's build flow | Nothing |
| What is replaced | Screens reshaped one by one | Every screen and component: Atlas, workspace frame, lenses, Inspector; new design tokens, layout primitives and a `visuals/` layer | Everything |
| Size today | 5,300 lines in `frontend/src` (2,000 of them generated types or tests) | Same; about 1,500 lines of UI are replaced, about 2,000 kept | — |
| Risk | Card-based Atlas and placeholder lenses shape the new layout; slow | Low: the security-relevant parts stay tested and unchanged | Redoes verified CSP, contract and fixture work for no product gain; highest risk |
| Verdict | No | **Recommended** | No |

**Recommendation: B**, as R1 leaned. The foundation is the hard, tested part; the UI is small
and mostly placeholders. C4's Atlas UI is replaced, but its build flow (Build page, polling,
cancel, 429/503 handling, confirmation dialog) and its 29 FIXTURE-ONLY recordings are kept and
restyled.

## 3. Architecture

### 3.1 Routes (extending C3's URL model)

| Route | Screen |
|---|---|
| `/` | Atlas |
| `/l/:slug/:lens?` | Workspace. Lenses: `learn` (default), `tour`, `overview`, `map`, `themes`, `timeline`, `matrix`, `papers`, `problems`, `coverage`. Query parameters as today (`v`, `paper`, `concept`, `theme`, `year`) plus `lesson`, `level` (`beginner`/`intermediate`/`technical`), `step` (tour) |
| `/l/:slug/paper/:arxivId` | Paper dossier |
| `/l/:slug/concept/:conceptId` | Concept dossier |
| `/l/:slug/compare?p=a,b,c` | Compare (2 to 4 papers) |
| `/library` | Library (local) |
| `/build/:jobId` | Build page (C4) |
| `/status` | Status (C3) |

`workspaceUrl.ts` stays the one parser; every new parameter is validated there (unknown lesson
ids and levels fall back to the default, as unknown lenses do today). The selection rule (one of
paper, concept, theme) is unchanged.

### 3.2 Folders

```
src/
  api/          as today: client, errors, generated types, queries (one file per resource)
  data/         NEW. Pure, tested: landscape model (indexes by paper, theme, concept, year),
                paper-detail batch loader, course model (lesson order, prerequisites, level
                fallback), tour builder (R3.1 rules), quiz builder, linked-term matcher
  design/       NEW. tokens.css (R3 + C4.1 identity), type scale, primitives: Button, Chip,
                Label (the five content labels), Panel, Sheet (phone), Tabs, Kbd, Empty, Gap
  visuals/      NEW. SVG only, no chart library: Signature strip, YearColumns, ThemeBars,
                RoleBars, PipelineStrip, Funnel; MiniMap and Map on cytoscape
  features/
    atlas/      replaces C4's Atlas UI; reuses its search and "map this topic" logic
    build/      C4, restyled
    workspace/  frame: header band, lens rail (theme key, filters, compare tray), Inspector,
                phone sheet; the URL hook stays
    learn/      course: lesson path, level switch, blocks, quote cards, gap blocks, check question
    tour/       R3.1 tour steps and quiz
    lenses/     overview, map, themes, timeline, matrix, papers, problems, coverage
    dossiers/   paper and concept
    compare/
    library/    local store with a schema version, Markdown and BibTeX export
    status/     C3, restyled
  lib/          env, apiBase, theme, storage (every access in try/catch)
```

Rules carried over unchanged: API text is rendered as React text only; arXiv links come from
validated ids; only a problem's fixed `detail` is shown; one build-time variable; strict CSP.

### 3.3 Design system

- Tokens: the R3 preview's `styles.css` custom properties become `design/tokens.css` (vellum and
  indigo grounds, teal for interaction, gold for selection, landscape colours, evidence and
  trust colours, the five label colours). Tailwind's default palette stays off; utilities
  map to tokens.
- **A contrast test** computes WCAG ratios for every text/background token pair in both themes
  (plain TypeScript in Vitest, no new dependency). R3 did not measure the new tokens.
- Type: IBM Plex Sans and Mono (installed). Spectral for display text needs a new dependency
  (R2-7, decision R4-6). Without it, display text uses Plex Sans and the plan still works.
- Motion respects `prefers-reduced-motion`; density (comfortable, compact) is a local setting.

## 4. Dependencies

| Package | Today | Plan |
|---|---|---|
| `cmdk` | used (palette) | keep |
| `cytoscape`, `cytoscape-fcose` | installed, unused | **use** for Map and MiniMap; it draws on canvas and sets styles through the DOM API, which the CSP allows (R3 used the same library) |
| `@radix-ui/react-tabs`, `-tooltip`, `-popover`, `-dropdown-menu` | installed, unused | use Tabs, Tooltip and Popover if each passes the CSP test (no injected `<style>`); otherwise remove |
| `@radix-ui/react-dialog` | installed, unused (blocked by the CSP, C3) | **remove** (decision R4-5) |
| `@fontsource/spectral` | not installed | optional, decision R4-6, exact version verified at install |
| `@axe-core/playwright` | installed (4.14.0, dev), used by C3's shell tests | keep; extend the axe checks to every new route (see the correction under R4-7) |

No other dependency is needed. No backend change is needed (section 5).

## 5. Data access

### 5.1 Which screen reads what

| Screen | Requests |
|---|---|
| Atlas | `/api/topics`, then each landscape document for its signature, themes and years (4 today) |
| Learn | `/course` |
| Tour | landscape document, `/graph`, paper details of the landscape's papers |
| Overview, Themes, Timeline, Problems, Coverage | landscape document (plus paper details for grounded counts) |
| Map | `/graph` |
| Papers, Matrix, Compare, Inspector, dossiers | landscape document plus paper details |

### 5.2 Measured (2026-12-04, GET-only, in process, `data/app.db`, uncompressed)

| Landscape | Document | Graph | Course | Paper details |
|---|---|---|---|---|
| rag | 80 KB | 33 KB | 73 KB | 40 papers, 189 KB in all, median 4.7 KB and 5 ms each |
| transformers | 67 KB | 20 KB | 38 KB | 40 papers, 164 KB |
| hyperspectral-image-fusion | 81 KB | 31 KB | 43 KB | 40 papers, 202 KB |
| text-to-motion-diffusion-model | 17 KB | 6 KB | 15 KB | 6 papers, 30 KB |

Server time stays under 60 ms for every request. Network time is not measured; the API does not
compress responses today.

### 5.3 Decision on per-paper detail (R3-4)

**Client-side batching, no backend change.** A `usePaperDetails(ids)` loader fetches details
with at most 6 requests in flight. It caches each paper in TanStack Query with an unlimited
stale time, keyed by arXiv id and insight id, and starts after the landscape document arrives.
Screens render from the document first and fill in grounded counts as details arrive. The
Inspector fetches one paper on demand, ahead of the batch.

A backend change is worth asking for only if R5's browser measurement shows a landscape taking
more than 2 s to fill on a local connection. The candidates are response compression (a
one-line middleware) and insight summaries on `/papers`, each a separate approval.

### 5.4 Recordings

Tests use recorded responses only. R5.1 re-records `frontend/fixtures/api/` from a local
`make run` on today's `data/app.db` (GET only), adding `/course` for the four topics and every
paper detail. It also adds a course 404 and a 410, recorded from a scratch database. The
contract test checks each recording against `docs/api/openapi.json`.

## 6. Build order (R5, each step gated by the owner)

Learning comes first because it is the product's purpose; the analysis lenses follow.

| Step | Delivers | Acceptance |
|---|---|---|
| **R5.0 Housekeeping** | Commit C4 on its branch, merge `main` into it (regenerate types after B0), PR. Commit the R1–R3.1 and C4.1 records. Previews (`design/`) stay untracked, as C1's did | C4's tests pass on main; PR merged by the owner |
| **R5.1 Foundation** | Tokens, type, density, primitives, the five content labels, `visuals/` basics, workspace frame (header band, rail, Inspector, phone sheet), `data/` models with tests, paper-detail loader, recordings refreshed | Contrast test passes; frame works at 1440 px and 390 px; keyboard reaches everything; CSP and bundle checks pass |
| **R5.2 Learn** | Course lens: lesson path with prerequisites and progress, level switch, blocks with labels, quote cards that open the paper's Evidence tab with the sentence highlighted, gap blocks, check questions, the notice, "Continue in the map" | All 4 courses × 3 levels render; every quote's text equals the recording; gaps shown; no sideways scroll at 390 px |
| **R5.3 Atlas** | Statement and search, featured plate, register, open problems across maps, your work (local), Start learning / Tour / Open the map; C4's build flow restyled | C4's acceptance still holds (no POST for a stored topic, 503 sentence, 429 Retry-After) |
| **R5.4 Inspector, Overview, Papers** | Paper brief, Evidence and Connections tabs, linked terms (opening a lesson when one matches, else the concept), Overview with the glance column, Papers table with CSV | Brief sentences each have a working quote; linked terms never link inside a quote |
| **R5.5 Tour** | The R3.1 tour and quiz, reframed as Connect | 49 steps across the four landscapes render; quiz answers checked against stored data |
| **R5.6 Map, Themes, Timeline** | Map with layers, neighbourhood, list view; learning overlay (concepts grouped by lesson) | The list view gives the map's content without the canvas |
| **R5.7 Matrix, Open problems, Coverage** | As R3, with the R3-2 and R3-3 rules | Single-paper items hidden by default; coverage shows the API's own statement |
| **R5.8 Dossiers and Compare** | Paper and concept dossiers, Compare 2–4 | "Not stated" and "Dropped: not grounded" kept apart |
| **R5.9 Library** | Saved items, course and tour progress, quiz results, Markdown and BibTeX export, schema-versioned local store | Works with storage blocked (private window) |
| **R5.10 Hardening** | Full keyboard pass, screen-reader spot check, performance budget (section 5.3), Playwright at 1440 and 390 px in both themes on every route, axe on every route | Zero console errors; every route passes |

These steps replace the strategy's C5 to C11 for the frontend. C4.2 is dropped.

Each step follows the project's rules:

- recorded fixtures only;
- `make check-all` passes;
- both reviewers run (security for rendering of API text);
- a step record goes in `docs/`;
- a branch and PR per step, merged by the owner.

## 7. Testing

- **Unit tests (Vitest).** These cover:
  - the `data/` models: tour, quiz, course order, linked terms, landscape indexes;
  - URL parsing of every new parameter;
  - the token contrast test;
  - the local store with storage blocked.
- **Component tests (Vitest + MSW).** Every screen renders from recorded responses, and an
  unhandled request fails the test. They cover:
  - the five labels;
  - gap blocks;
  - an AI-drafted, unreviewed notice;
  - a 404 or 410 course shown as its fixed sentence.
- **Browser tests (Playwright).** They run on every route at 1440 and 390 px in light and dark
  themes, with no request leaving the preview origin. They check:
  - keyboard paths (Ctrl K, 1–9, `[` `]`, Esc, Ctrl B);
  - that the CSP blocks an injected style;
  - axe accessibility rules in both themes (already done for C3's shell).
- **Security.** The ESLint bans stay. Any new rendering of API text goes to the
  security-reliability-reviewer.

## 8. Risks

| Risk | Mitigation |
|---|---|
| B0 quotes read unevenly next to the demonstration's woven prose | Lay out quotes as "What the papers say", not as claims; B1 is the planned fix, with its own spend approval |
| Primers are AI-drafted and unreviewed | The notice is always shown; review is the owner's step outside R5 |
| Fallback theme names repeat (R3 finding 1) | Display rule shortens them in the rail (R3); model-written labels need a paid build |
| Thin matrix and empty "shared between maps" | R3-2 and R3-3 rules |
| Phone Inspector covering the screen (R3 finding 5) | A proper sheet in R5.1: focus trap, handle, Esc and swipe |
| Scope: ten steps is large | Steps are independent after R5.1; any can be cut or reordered at its gate |
| CSP and third-party UI code | Each Radix package checked against the CSP test before use |

## 9. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| R4-1 | Option B: rebuild the UI on the C2 foundation, keeping C4's build flow and recordings | Approve |
| R4-2 | Product structure of section 1: Learn as the default lens, then Tour, then the eight lenses; Atlas actions Start learning / Tour / Open the map | Approve |
| R4-3 | Production Learn shows B0 as background first, then "What the papers say" quotes, until B1 exists | Approve |
| R4-4 | Per-paper detail by client batching, no backend change unless R5 measures more than 2 s (closes R3-4) | Approve |
| R4-5 | Remove `@radix-ui/react-dialog` (blocked by the CSP); keep the other Radix packages only if used and CSP-safe | Approve |
| R4-6 | Spectral display font (R2-7): add `@fontsource/spectral` at a verified exact version in R5.1, or use Plex Sans | Your choice; the plan works either way. **Decided 2026-12-04: IBM Plex Sans** ("Start, Plex Sans"); nothing added (`docs/PHASE_8_R5_1_FOUNDATION.md`) |
| R4-7 | Add `@axe-core/playwright` (dev only) for automated accessibility checks in R5.10 | Approve. **Correction (2026-12-04, R5.0):** the package is already installed (4.14.0) and used by C3's shell tests, so nothing is added; R5 extends its use to every route |
| R4-8 | R5 order of section 6, starting with R5.0 (commit C4 and the redesign records) | Approve |
| R4-9 | Also close: R3-2 (hide "shared between maps"), R3-3 (Matrix as lens with tasks by default), R1-5 (keep the C4.1 identity) | Approve |

Still open and outside R4:

- Review of the four primers.
- B1, measured with Haiku at ≤ ₹10 (R3.2-5).
- C4.1 D3, the extra skills.
- R1-4, running the Trace studio.
