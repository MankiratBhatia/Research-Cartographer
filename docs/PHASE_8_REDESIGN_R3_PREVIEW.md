# NOVARA redesign, checkpoint R3: high-fidelity preview

> **Outcome (recorded 2026-12-04):** the owner reviewed the preview on 2026-12-03 and asked for
> a learning layer (R3.1, then R3.2). The preview is the design reference for R5 (R4, section
> 3.3). R3-4 was closed by R4-4 (client batching of paper details), R3-2 and R3-3 by R4-9. The
> preview itself (`design/r3-preview/`) stays uncommitted.

Date: 2026-12-03. Status: **built and verified, awaiting the owner's review.** The owner approved
R2 with "Approve, start R3".

Scope:

- No changes to `frontend/`, the backend, the API, the database or any configuration.
- Nothing installed, no model request, no network call beyond 127.0.0.1, nothing committed.

The preview lives in `design/r3-preview/` (untracked, about 2,400 lines of plain JavaScript and
CSS, 1.7 MB including vendored fonts and cytoscape). Run it with:

```bash
cd design/r3-preview && python3 -m http.server 5173 --bind 127.0.0.1
```

Then open http://127.0.0.1:5173/. `design/r3-preview/README.md` lists the files and addresses.

Labels as in R1 and R2: **[data]** stored data, **[local]** kept in this browser only,
**[illus.]** illustrative, **[later]** needs backend, paid AI or infrastructure work.

---

## 1. What it shows

Everything runs on the real export already used by C4.1 (`novara-data.json`, 457 KB). It holds
four landscapes, 126 paper details, 1,168 evidence spans, 16 open problems and the health
response. **[data]**

| Area | Shown in the preview |
|---|---|
| **App bar** | Brand. Landscape switcher in the crumb. Search across landscapes, themes, papers and concepts. Library with a count. A "Builds paused" chip that shows the API's own sentence. Command palette (Ctrl K). Theme toggle. |
| **Atlas** | Statement and big search. "Map this topic" opens a stored landscape, or says that builds are paused, using the API's sentence. Catalogue line. Featured plate: last opened, with readout, signature, theme strip, top concepts, lens shortcuts and a live mini map. Register of all four landscapes on a shared year axis, with three sorts. Across the catalogue: papers per year by landscape, a concept index with kind and text filters, shared concepts. Open problems across maps, filterable by landscape. Your work: history, saved items, paths **[local]**. How to read a map. |
| **Workspace frame** | A single header band: name, version and fallback mark, readout, and an interactive signature whose hover shows the paper and whose click selects it. The lens rail holds the eight lenses with counts, a theme key that focuses the view (sized bars), the filters (year or last three, role, concept kind), and the compare tray. The rail collapses with Ctrl B. Active-filter chips sit above every lens. On phones, a lens picker plus a "Themes and filters" popover. |
| **Inspector** | Paper: grounding ledger, abstract highlights, concepts, papers it "shares concepts with", other landscapes, and actions (save, compare, cite, arXiv). Clicking a ledger row or a highlight selects the other. Concept: grouped by relation, co-occurring concepts, other maps. Theme: signature, concepts, members. Open problem: the member quotes. Previous and next paper with `[` `]`. On phones it is a bottom sheet. |
| **Lenses** | **Overview**: the template text with citation buttons, a themes table, and a glance column (strip, year columns, role bars, top concepts, problems, coverage); every chart filters. **Map**: layers per kind, 1 or 2 steps of neighbourhood, highlight by text, zoom and fit, and an accessible list view. **Themes**: fallback names, concepts, signature per theme, members. **Timeline**: stacked by theme, first-seen concepts per year, top papers. **Matrix**: paper × tasks, datasets or techniques, grouped by theme; each dot opens its quote; items named by one paper can be hidden. **Papers**: sortable, filterable, row ticks for compare and save, CSV, score bars, grounded-field counts. **Open problems**: quotes with sources. **Coverage**: API statement, funnel, grounding by field, clustering, provenance with cost, and the rag v1 against v2 comparison. |
| **Dossiers** | **Paper**: full ledger and abstract, theme box, "why it was selected" (signals × weights, influence marked unused), open problems it states, cite (plain or BibTeX). **Concept**: the quote that names it in each paper, papers per year, a one-step mini map, other maps. |
| **Compare** | Two to four papers in aligned rows (problem to novelty claim). Wording shared by several papers is marked. "Not stated in the abstract" and "Dropped: not grounded" are kept apart. Concepts that all papers share. A note says why no winner is shown. |
| **Library [local]** | Saved papers, concepts and problems, with Markdown and BibTeX export. A suggested reading path built by a fixed rule (survey first, then the best usable paper of each theme, oldest first). Recently viewed. An illustrative seed **[illus.]**, marked on every item. |
| **Style sheet** (`#/sheet`) | Tokens, theme and landscape colours, evidence colours, trust marks, concept glyphs, type scale, controls, signature. |

Preview controls: theme (auto, light, dark), 390 px phone frame, density (comfortable,
compact), reduced motion, and a jump list of screens. Keyboard: Ctrl K, `/`, `?`, 1–8, `[` `]`,
`s`, `c`, Esc and Ctrl B.

## 2. Verification

Done with the Playwright MCP (headless, local origin only):

| Check | Result |
|---|---|
| Every route at 1440 px: Atlas, Library, style sheet, and for each landscape the 8 lenses, each selection type, the dossiers, Compare, filters and the map list view (79 routes) | No script errors, no horizontal scroll, nothing blank |
| The same set at 390 px (67 routes) | No script errors, no horizontal page scroll; wide tables scroll inside their own frame |
| 8 lenses × 4 landscapes × 2 densities, with a selection and a filled compare tray | No horizontal scroll; the rail never overflows |
| Console over the whole session | 0 errors, 0 warnings |
| Network | Every request went to `http://127.0.0.1:5173`, so nothing left the machine |
| Visual review | Atlas, Overview with the Inspector, Matrix with an active quote, Map with a selected concept, paper dossier (dark), Compare (dark), Library, palette, and phone Atlas, Matrix, Map and Inspector (dark) |

Fixed during verification:

- A stray "null" printed under the search box and in the concept index (a native `append` was
  given `null`).
- The preview bar covered the app bar.
- The browser restored the scroll position, so the header was hidden.
- Selecting a quote scrolled the whole page instead of only the Inspector.
- The signature's reveal replayed on every click.
- The header readout wrapped.
- The dossier's metadata ran together.
- Long compare-tray titles stretched the rail to 613 px.
- Year labels collided on narrow charts.
- On phones: the switcher overlapped the Library button, the matrix row headers were too wide,
  and the map caption sat under the zoom buttons.

Not checked:

- A full keyboard-only pass.
- A screen reader.
- Measured contrast for the new tokens (landscape colours, trust marks). C4.1's checks covered
  its own tokens only.

## 3. Self-critique

What works:

- The Inspector and the grounding ledger give the depth Trace's evidence drawer gave.
- Every number and chart is a door: a chart filters every lens, and a selection survives a lens
  change.
- The rail fixes C4.1's 430 px header.

What the preview exposes:

1. **Fallback names dominate.** Theme names like "retrieval-augmented generation & BM25" repeat
   their first half across most themes. The rail shortens them to the half that differs, by a
   display rule only. Model-written labels would change the feel more than any layout change, but
   they need a paid build (Development Mode). **[later]**
2. **The matrix is thin.** Only 1–6 tasks per landscape are named by two or more papers (rag 4,
   transformers 3, hyperspectral image fusion 6, text-to-motion 1). With single-paper items
   hidden, the matrix is honest but small. Recommendation: keep it as lens 5, but do not
   advertise it on the Atlas. **[data]**
3. **"Shared between maps" is empty.** No displayed concept appears on two maps today. The
   section says so plainly. Recommendation: hide it until the catalogue holds two or more
   related landscapes.
4. **The overview prose is repetitive.** It is template text. The layout already demotes it
   beside the glance column, and that should stay.
5. **The phone Inspector** covers 70% of the screen with no backdrop or drag handle. Production
   needs a proper sheet: focus trap, a handle, and Esc or swipe to close.
6. **The palette** ranks every landscape's matches together. Production should rank the current
   landscape first.
7. **Data access in production.** The preview reads every paper's detail from one file. The API's
   landscape document has no per-paper detail, so the Matrix, Compare, Papers' grounded counts
   and Coverage's grounding bars would need one `/api/papers/{id}` call per paper (40 per
   landscape). R4 must choose between client-side batching with caching (no backend change) and
   a new endpoint, which needs separate backend approval. This is the one possible blocker found.

## 4. Departures from R2

- **The map's paper-size encoding** stays constant, and the legend says why: there are no
  citation counts.
- **The version comparison** is a one-line summary inside Coverage, not its own screen. rag v1
  and v2 select the same papers in the same order, so a diff screen would show nothing.
- **The Library seed** is a button, not seeded automatically. Nothing illustrative appears unless
  the viewer asks for it.

## 5. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| R3-1 | Accept the preview as the reference for R4 and production | Approve |
| R3-2 | Hide "Shared between maps" on the Atlas until two or more related landscapes exist | Approve |
| R3-3 | Keep the Matrix as lens 5 with tasks by default; do not feature it on the Atlas | Approve |
| R3-4 | Per-paper detail in production: R4 plans client-side batched `/api/papers/{id}` with caching first; a backend endpoint only if R4 shows it is needed, asked for separately | Approve |
| R3-5 | Start R4 (architecture and migration plan: option A, B or C, with files, dependencies, tests and order) | Approve |

Still open from earlier checkpoints:

- R1-3: commit C4 first.
- R1-4: run the Trace studio locally.
- R1-5: keep the C4.1 identity.
- R2-7 / C4.1 D2: Spectral for production, with an exact version at R4.
- C4.1 D3: remove the six extra UI UX Pro Max sub-skills.
