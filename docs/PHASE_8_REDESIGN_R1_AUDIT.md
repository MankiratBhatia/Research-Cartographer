# NOVARA redesign, checkpoint R1: Trace study and comparative audit

> **Outcome (recorded 2026-12-04):** approved by the owner on 2026-12-02 ("Approve, start R2").
> R1-3 was closed by R5.0 (C4 committed), R1-5 by R4-9 (the C4.1 identity is kept); R1-4
> (running the Trace studio) is still open. Option B was chosen in R4
> (`docs/PHASE_8_REDESIGN_R4_PLAN.md`).

Date: 2026-12-02. Branch `phase-8-c4-atlas` (C4 built, uncommitted). Status: **for the owner's
review. Nothing in `frontend/`, the backend, the API or the database was changed.** No
dependency was installed, no model request was made, nothing was committed.

This is checkpoint 1 of the redesign brief ("Research and comparative audit"). It is called
**R1** here so it is not confused with the Phase 8 strategy's C1–C11 or the implementation
plan's C1–C14. Later redesign checkpoints would be R2 (product architecture and design proposal),
R3 (high-fidelity preview), R4 (frontend architecture and migration plan), R5+ (production).

## Evidence labels used in this report

| Label | Meaning |
|---|---|
| **[src]** | Verified by reading the source code (Trace at commit `e101dc9`, 2 Oct 2026; NOVARA at the working tree) |
| **[ran]** | Observed in a running interface (Trace's standalone viewer, NOVARA's C4.1 preview) |
| **[shot]** | Observed in Trace's own committed screenshots (`docs/images/*.jpg`, 27 images) |
| **[readme]** | Stated in Trace's README, not verified in code |
| **[data]** | Measured on NOVARA's `data/app.db`, opened read-only |
| **[rec]** | My recommendation or judgement |

### How Trace was inspected

- Cloned (`--depth 1`) into the session scratchpad, outside NOVARA. Nothing imported into NOVARA.
- **Not run: the full Trace studio** (the Next.js app). It needs `npm install` of about 20
  packages and their tree (Next 16, three LLM SDKs, Playwright…). The brief forbids installing
  dependencies without approval, so I did not. The studio's screens were studied through the
  source and its 27 committed screenshots.
- **Run: Trace's standalone viewer.** The repository commits a prebuilt single-file viewer
  (`plugins/.../assets/viewer.html`, the same React components compiled with Preact). I filled
  its placeholders with the shipped example project (*Attention Is All You Need*) using a small
  script of my own, served it on `127.0.0.1:5173` (stopped afterwards) and drove it with the
  Playwright MCP at 1440 px and 390 px. No package was installed and nothing reached the network.
- If you want the studio itself run, that needs your approval for `npm ci --ignore-scripts` in
  the scratchpad (decision R1-4 below).

---

## Part 1: Trace

### 1.1 What Trace is

A **single-paper** studio. You name a paper; Trace downloads the PDF, has a model extract
claims with page and exact quote, and builds an evidence ledger, a deep report, a technical
appendix, a scrollytelling "story" and a learning layer (primer, derivations, formula
playgrounds, quiz, misreadings). Everything is checked against an integrity contract, and a
local library connects papers you have analysed. [readme][src] Its centre of gravity is
*reading, verifying and learning one paper*, then accumulating a personal library.

NOVARA's centre of gravity is different: *one field at a time*, 40 papers selected, clustered
and graphed automatically. This difference decides most of what transfers (Part 2).

### 1.2 Frontend architecture [src]

| Aspect | What Trace does |
|---|---|
| Framework | Next.js 16.3.1 App Router, React 19.2.8, TypeScript. But the app is **one route**: `src/app/page.tsx` renders `<AppShell/>`. Extra routes are API handlers and two server pages (`/p/[id]` published story, `/r/[id]` shared reading list) |
| Routing | **No router library.** `app-shell.tsx` holds `screen: AppScreen` in `useState`: 11 screens (`home, library, workspace, compare, models, review, exam, concepts, progress, focus, profile`), a `WorkspaceMode` (`lab / story / preview`) and one `WorkspacePanel` (`publish / citations / history`). `use-studio-url.ts` reads query parameters on start (`?project=`, `?mode=`, `?library=1`, `?sample=1`…) and writes the address back; claims and sections have hash anchors (`deep-link.ts`) |
| Shell | Provider stack `TeamProvider → TeamGate → FocusProvider → ReadingListProvider → Studio`. `Studio` is one large state container (`app-shell.tsx` is 522 lines) that passes callbacks down |
| Size | ~42,600 lines of non-test TS/TSX (excluding i18n and generated), 56 component files, 108 unit-test files, a 4,231-line Playwright spec (~107 tests) |
| Styling | Tailwind 4 is installed, but screens are styled with **semantic global CSS classes** (`globals.css` 1,242 lines, plus `focus.css`, `notes.css`, `visuals/styles.css`, `learning.css`). Components read like `className="evidence-drawer"`, `regen-panel wide` |
| Tokens | `src/visuals/tokens.css` is the **single token source** for the studio, the standalone viewer and published pages: paper/surface/ink/muted/line, semantic state colours (good, warn, danger, notice, ins/del for diffs), a rem type scale with a 12 px floor (`--text-2xs` … `--text-xl`) |
| Themes | Light, dark, system via `data-theme` on `<html>`, set by a boot script before first paint. Dark values are duplicated for `dark` and `system`; a test fails if the two copies drift. Shared/published pages are always light |
| Per-paper colour | Each paper has an accent from a 20-colour palette; text uses an OKLCH-derived variant clamped to lightness ≤ 0.5 (light) or ≥ 0.72 (dark) so it always reads |
| Accessibility guards | `type-scale.test.ts` fails on a px font size, a size below 12 px, an accent used raw as text, or any text/background pair under 4.5:1 in either theme. README says the e2e suite checks every visible text on eight screens in both themes [readme] |
| Typography | Geist Sans and Geist Mono (`next/font/google`) for interface; a serif display (system Times-like) for headings and reading [shot] |
| Charts | **No chart library.** `src/visuals/chart.ts` holds dependency-free SVG scales and paths. No graph library either |
| Maths | `temml` renders LaTeX to MathML, passed through a tag/attribute allowlist |
| State and data | Local React state; no query library. Library in IndexedDB (`project-library.ts`) mirrored to server files under `~/.trace/library` (projects, revisions, tags, study progress, notes, reading list). Preferences and reading position in `localStorage`. A service worker caches what was shown for offline reading |
| Contracts | `src/lib/schema.ts` (Zod, 762 lines) is the project contract; `generation-validation.ts` adds cross-contract integrity rules; the **same schema is bundled** into the plugin validator, so a rule cannot pass one side and fail the other |
| i18n | English and Turkish dictionaries; a test fails on literal text in a component |

**The shared visual rendering layer [src].** `src/visuals/` holds the "visual grammars" and
interactive components: 11 grammars (`metric, flow, comparison, concept, layers, quote,
architecture, equation, timeline, matrix, infographic`), three interactives (playground,
simulation, data explorer) and the teaching blocks. It is compiled **twice**: as React inside the
Next app, and with Preact via Rolldown into a single-file `viewer.html` (capped at 600 KB, committed,
drift-checked in CI) used for the standalone site and exports. An ESLint "restricted zone" bans
`next/*`, `lucide-react`, `node:*` and host-only modules inside `src/visuals/**`, so the shared
layer stays portable. **This is the most transferable architectural idea in Trace**: one
render source for every surface (app, export, share), enforced by lint.

### 1.3 Actual user experience

**Studio layout [shot].** A three-pane workspace:

- **Top bar:** brand, "current paper" title, a segmented `Lab / Story / Preview` switch, then
  icon actions (home, library, report, citations, publish/globe), `Export`, `Aa` (text size and
  theme), `+` (new analysis), history.
- **Left rail, "Paper map":** up to 16 Lab sections (Overview, Search, Study, Primer, Concepts,
  Learn & Try, Deep report, Claims, Notes, Evidence health, Learning health, Ask, Review, Method,
  Technical, Metrics, Limitations, Glossary), shown only when the data exists [src `lab-view.tsx`].
- **Centre:** a reading column (serif display title, authors, then the section).
- **Right: a persistent Evidence pane.** Selecting any claim shows its kind, status (`Verified`
  / `Needs review`), the statement in large serif, and the quote card ("PDF · Page 1", the exact
  excerpt, the source). Empty state: "Click a finding, or a source tag inside the story, to see
  where it comes from."

**Story / Preview [ran][shot].** Scrollytelling: numbered section, serif headline, prose on the
left with glossary terms underlined (click opens the definition inline) and "Before this section"
concept chips; a **sticky visual** on the right (equation decomposed term by term, architecture
blocks grouped `INPUT / CORE / OUTPUT / EVIDENCE`); section dots on the far right; "View source ·
p. 6" disclosures under paragraphs.

**Library [shot].** A very large serif headline ("Your paper library."), a count, a
`Papers | Claims` search toggle, tag chips as collections, claim results as cards with the matched
term highlighted, the quote in italics, kind and status chips, year and page.

**Other screens [shot].** Version history is a large modal: version list on the left, "changed
since this version" with word-level struck/highlighted diffs on the right. Reading order is a
ranked list with "Next", "Read later" items placed by reason ("Before *Attention Is All You
Need*: that paper builds on it"). Review is a flash-card flow with progress bar.

**Standalone viewer [ran].** One column with tabs `Lab / Story / Study / Learn & Try /
Technical`, `Notes`, `Trace JSON ↓`. A first-run tip explains text selection highlighting.
69 buttons on the Story page alone (term chips, predictions "It rises / It falls…", "Check and
show the chart", "Reset to the paper's values"). **At 390 px the tab strip overflows and
"Technical" is clipped** [ran], a real mobile weakness.

**Design and interaction character [rec].** Trace feels substantial because of *depth per
object*, not because of decoration: every claim, term, section and number is clickable and leads
somewhere real (its quote, its page, its definition, its history). Its visual language is quiet
(warm paper, ink, one orange accent, serif for reading), close to the "cream serif terracotta"
default the frontend-design skill warns about. The density comes from structure (rail + column +
evidence pane), consistent trust marks and many small, honest affordances.

### 1.4 Functional inventory

"Backend/AI" says whether a feature needs Trace's server or a model call.

| Feature | Problem solved | Interaction | Data needed | Frontend ↔ backend | FE-only or AI | Why it is valuable |
|---|---|---|---|---|---|---|
| Paper intake and resolution | Find the right paper without the PDF | Type title, DOI, arXiv id, link | arXiv, OpenAlex, repository allowlist | `POST /api/resolve` [src] | Backend, no AI | Near-miss titles are reported, not guessed |
| Generation | Turn a PDF into an evidence project | Pick depth, audience, model team (5 roles) | PDF text per page | `POST /api/generate` streams events [src] | **Paid AI** (user's own keys) | Roles split so non-PDF roles can be local models |
| Evidence ledger and drawer | "Which sentence came from which page?" | Click claim → right pane | Claim, kind, confidence, page, excerpt | Local | FE-only | Every statement is one click from its source |
| Quote check against the page | Model's "verified" is self-reported | Automatic; "Show on the page" renders the page with the quote marked | PDF text (`pdftotext`) | `POST /api/verify-excerpts`, `/api/locate-excerpt` [src] | Backend, no AI | Mechanical check, never upgrades a claim |
| Evidence health | Make "every claim is grounded" auditable | Panel with counts and thin sections | Project data | Local, computed (`evidence-health.ts`) | FE-only | Same numbers offline; points to weak spots |
| Learning health | "Can a reader learn from this?" | Findings with a prefilled fix | Project data | Local | FE-only (fix needs AI) | Turns quality checks into actions |
| Claim review | A person decides if a quote supports a claim | Queue ordered by risk; approve/reject with note | Reviews stored beside claims | Library API; team votes on server | Backend, no AI | Human decision kept separate from model confidence |
| Ask the evidence | Questions answered only from extracted claims | Ask tab | Claims, metrics, glossary | `POST /api/ask` | **Paid AI** | Answer must cite claims; refuses gaps |
| Story and Story editor | Read the paper as a narrative | Scrollytelling; edit sections; templates | Story sections tied to claims | Local + `/api/templates` | Editing FE; generation AI | Visuals sit beside the prose that argues them |
| Section regeneration, Strengthen | Rewrite one part without new facts | Dialog with current vs proposed | Locked evidence | `POST /api/regenerate` | **Paid AI** | Evidence lock enforced by validation |
| Version history | Undo any change, see what changed | Modal, word diffs, named versions | Revisions (40 kept) | `/api/library/revisions` | Backend storage, no AI | Restore is itself undoable |
| Compare two papers | Line up two papers without picking a winner | Pick two from library | Two projects | Local (`compare-projects.ts`) | FE-only | Same benchmark/unit aligned, both sources visible |
| Literature map (3–6 papers) | See several papers over time | Pick 3–6 | Projects | Local (`literature-map.ts`) | FE-only | Explicitly refuses to present rising numbers as progress |
| Library | Keep and find work | Sort, list/cards, tags as collections, undo delete (8 s) | Library store | `/api/library`, `/tags` | Backend storage | Tags never change the project file |
| Claim and note search | "What do my papers say about X?" | `Papers / Claims / Notes` toggle | All claims with quotes | Local (`library-search.ts`) | FE-only | Results are the claims themselves, with trust marks |
| Concepts across papers, aliases | Stop re-learning the same concept | Concept map; "same concept / different" | Primer and glossary names | Local; alias proposals `POST /api/library/aliases/propose` | Matching FE-only; proposals **AI** | Name matching never invents links; a person confirms merges |
| Reading order and list | What to read next and why | Ranked list with reasons; Zotero/.bib import; share link | Concepts assumed/defined; reading list | Local + `/api/library/reading-list`, `/api/reading-list/share` | FE-only order; sharing backend | Each step states its reason; cycles shown as pairs |
| Citation graph | What a paper builds on and what built on it | Panel; "Analyse" on any work | OpenAlex, fetched live, never stored | `GET /api/citations` | Backend (network), no AI | Context labelled as context, not evidence |
| Command palette | Go anywhere from the keyboard | Ctrl/⌘K, fuzzy ("dprt" → Deep report) | Screens, papers, sections, terms, actions | Local (`command-palette.ts`) | FE-only | Commands are data; ranking is local and model-free |
| Learning layer | Learn, not just read | Primer, derivations, playgrounds, quiz, misreadings, study path, spaced review, exam, Anki | Generated teaching blocks | `/api/learning` | **Paid AI** | Every item cites claims; formula grammar is safe (no eval) |
| Notes and highlights | Personal annotation | Select text → colour/note | Notes store | `/api/library/notes`, Obsidian export | Backend storage | Plain text only, never rendered as HTML |
| Export | Take it elsewhere | Markdown, print PDF, slides, Jupyter, BibTeX/RIS, Anki, site | Project | Local (`src/lib/exports/`) | FE-only | Every exported claim keeps quote and page |
| Publish and share | A link you control | Choose blocks, expiry, take down | Frozen copy on server | `/api/publications`, `/p/<id>` | Backend | Strict CSP, `noindex`, missing/expired indistinguishable |
| Focus timer, profile, weekly report | Study habit tooling | Timer, calendar, goals | Work log | `/api/profile` | Backend storage | Off NOVARA's mission |
| Model record | How each model's quotes held up | Table with intervals | Quote-check results per model | Local | FE-only | Honest rates with uncertainty |
| Teams, password gate, PWA, i18n, MCP plugin | Multi-user, offline, Turkish, agent access | Various | Various | Server and service worker | Backend | Breadth, not core to NOVARA |

### 1.5 Technical implementation notes

- **Tests [src]:** Vitest for pure libraries (108 files), Playwright e2e against the production
  build, each worker on its own port and throwaway data folder. Tests also guard tokens,
  contrast, interface text, generated-artifact drift and plugin manifests.
- **Security [src][readme]:** no `eval`/`new Function`; formulas parsed by a restricted grammar;
  allowlisted fetch with redirect checks and size caps; scrypt team passwords; HttpOnly session
  cookie stored as SHA-256; published pages with a strict CSP. **But** the studio's own CSP is
  `default-src 'self'; script-src 'self'` while the layout injects an inline boot script via
  `dangerouslySetInnerHTML` [src], and published/standalone pages allow `'unsafe-inline'`
  scripts and styles [src]. NOVARA's policy is stricter (below).
- **Dependencies [src]:** `next`, `react`, `zod`, `lucide-react`, `temml`, three LLM SDKs;
  dev: `preact` + `rolldown` (viewer build), Tailwind 4, Playwright, Vitest. Deliberately small:
  no chart, graph, state or UI-kit library.

**What is README-only (not verified in code by me):** the claim that e2e checks contrast of
every visible text on eight screens; the offline-copy behaviour; team voting semantics; the
plugin working on three agents. These read as plausible from the file layout but I did not trace
them end to end.

---

## Part 2: NOVARA audit

### 2.1 Repository and checkpoint state (verified)

| Item | State |
|---|---|
| `main` | `08c3ecb`: Phases 0–7, C2 (PR #8, fix PR #9), C3 (PR #10) merged |
| C1 prototype | `design/c1-prototype/`, untracked, approved 2026-11-27 |
| C4 Atlas, search, build flow | On `phase-8-c4-atlas`, **built and reviewed but uncommitted** (19 modified/deleted files, new `features/atlas/`, `features/build/`, 29 FIXTURE-ONLY recordings, `scripts/record_build_flow.py`) |
| C4.1 Observatory Plate | Proposal `docs/PHASE_8_C4_1_DESIGN_PROPOSAL.md` (D1 direction approved); preview `design/c4.1-preview/`, untracked, currently served on `127.0.0.1:4173`. D2–D6 open |
| C5–C11 | Not started (C5 Inspector and evidence, C6 Overview and Coverage, C7 Map and Themes, C8 Timeline and Papers, C9 Matrix/Compare/shortlist/diff/jump-to, C10 responsive and a11y, C11 testing and closeout) |
| Design skills | `frontend-design` (SKILL.md sha256 `d9197063…`, matches the C4.1 record) and `ui-ux-pro-max` installed in `.claude/skills/`, plus six bundled extras (`banner-design`, `brand`, `design`, `design-system`, `slides`, `ui-styling`), all untracked; D3 (remove the extras) still open |

### 2.2 Frontend as built [src]

- **Stack:** React 19.3, Vite 8, TypeScript 5.9, Tailwind 4 (default palette off), React Router
  8, TanStack Query 5, `openapi-fetch` with types generated from `docs/api/openapi.json`, cmdk,
  Lucide, self-hosted IBM Plex Sans/Mono and Space Grotesk; Cytoscape + fcose installed but unused;
  five Radix packages installed and unused.
- **Size:** ~3,100 lines of application code (excluding the 1,269-line generated schema), ~2,300
  lines of unit tests, ~900 lines of Playwright. About 7% of Trace's application code.
- **Routes:** `/` Atlas, `/build/:jobId`, `/status`, `/l/:slug/:lens?` with 8 lenses, `*`.
- **What works:** Atlas (search over `/api/topics`, cards, paused/429/422 flows, confirm dialog),
  Build page (polling, cancel), Status page, app shell, Ctrl+K palette (navigation only), theme
  switch with no-flash script, URL model with validated `v / paper / concept / theme / year` and
  history rules, error boundaries.
- **What is a placeholder:** every lens is one sentence; the Inspector frame shows only *what* is
  selected; nothing in the workspace loads a landscape document yet.
- **Strengths worth keeping:** generated API types with a staleness check; recorded responses
  validated against OpenAPI (`contract.test.ts`); MSW fails on any unhandled request; Playwright
  fails on any request leaving the origin or missing from the recordings; strict production CSP
  (`script-src 'self'`, `style-src 'self'`, no `unsafe-*`) with a bundle scan; native `<dialog>`
  modals compatible with the CSP; ESLint bans on HTML sinks; axe checks in light and dark; 251
  Vitest and 69 Playwright tests passing at C4 (from the C4 record; not re-run for this audit).
- **Gaps for later lenses:** no recorded landscape document, graph, papers page or paper detail
  in `frontend/fixtures/api/` yet (only topics, health, build flow, three problems). C5 onward needs
  them recorded first.

### 2.3 Visual state

- **C4 production Atlas:** generic SaaS cards, eyebrows, Space Grotesk, neutral blue-grey
  (C4.1 proposal §2, agreed).
- **C4.1 preview [ran]:** a real identity (vellum/indigo, teal = interaction, gold = selection,
  Spectral headings, the "spectral signature" strip per landscape). But the **composition is
  still thin**: the Atlas is a hero, a search field and a list of four rows; the workspace header
  (title, readout, signature, year chips, lens tabs) uses about **430 px of a 900 px viewport
  before any lens content**, and the map starts below the fold. Only Atlas, Overview and Map
  exist in it. So the brief's complaint ("short, sparse, basic") applies to C4.1 as well: the
  identity is right, the information architecture and density are not there yet.

### 2.4 Backend data actually available [src][data]

API (all GET except build/cancel): `/api/topics`, `/api/landscapes/{slug}[?version]`,
`/graph`, `/papers` (paged ≤ 100), `/api/papers/{arxiv_id}`, `/api/jobs/{id}`, `/api/health`,
`POST /api/landscapes`, `DELETE /api/jobs/{id}`.

| Data | Where | Reality in `data/app.db` |
|---|---|---|
| Landscapes | `LandscapeDTO`: themes, papers (rank, role, score breakdown, theme), timeline buckets (count, new concepts, top papers), open problems (with member quotes and span ids), coverage, clustering, provenance, overview text | **4 current landscapes**: rag (v2), transformers, hyperspectral image fusion, text-to-motion diffusion model (6 papers). 17 topics exist; 13 have no landscape |
| Versions | `?version=n` | Only rag has two versions, and v1 and v2 carry the same papers, themes and edges (seeded twice). A version diff would currently show no change |
| Theme labels and overviews | `label_source`, `overview_source` | All fallbacks and templates; no model-written text anywhere |
| Graph | `GraphDTO`: paper and concept nodes, edges `INTRODUCES, USES, ADDRESSES, EVALUATES_ON, SURVEYS, BUILDS_ON` (paper → concept) plus computed `RELATED_TO` with supporting papers | 1,158 stored edges; **no paper → paper edges** (no citation graph); concept ids are global |
| Concepts | kinds `technique` 225, `task` 80, `method` 59, `dataset` 37 | Concepts carry only a label: **no definitions** |
| Insights (per paper, via `/api/papers/{id}`) | problem, method name and summary, contributions, techniques, tasks, datasets, metrics, limitations, builds_on, paper type, novelty claim, confidence, dropped fields | 124 `ok`, 1 `unusable`, 1 `failed`. Field coverage of `ok` insights: tasks 96, method name ~60, datasets **29**, limitations 26, metrics **17**, builds_on **15** |
| Metrics | `{name, value, dataset}` | Values are mostly words ("substantial improvements"), rarely numbers; transformers has 3 papers with any metric, hyperspectral 2 |
| Evidence spans | 1,168 spans: field, quote, char offsets, match score | **From the abstract (and a few from the title) only.** No full text, no page numbers |
| Papers | title, abstract, authors, categories, DOI, dates | 1,951 stored; `citation_count` NULL for all |
| Cross-landscape overlap | shared concept ids between current landscapes | **0–3 concepts per pair** (e.g. transformers and hyperspectral share cross-attention, self-attention, segmentation) |

Access limitations that matter for the frontend:

1. **The landscape document has no abstracts, authors, insights or spans.** An Inspector,
   comparison or evidence search for a landscape needs `/api/papers/{id}` per paper: up to 40
   requests per landscape (N+1).
2. **`/api/topics` has no years, theme sizes or counts** (C4.1 decision D4): a rich Atlas needs
   each landscape document (4 × ~120 KB today).
3. **No search endpoint**, so search is client-side over loaded documents.
4. **No user state on the server** (no accounts, collections, notes, history). Anything
   personal is per-browser unless the backend is extended.
5. `/graph` and `/papers` rebuild the whole document per request (known, Phase 9).

---

## Part 3: Trace and NOVARA compared

### 3.1 Side by side

| Dimension | Trace | NOVARA today | Verdict |
|---|---|---|---|
| Unit of work | One paper, deeply | One field, 40 papers, broadly | Different products; NOVARA's map-of-field is its distinct value |
| Evidence | Page + quote from full PDF, mechanically checked, human review | Abstract spans with char offsets and match score, ungroundable fields dropped | Both evidence-first; Trace deeper per paper, NOVARA stricter about dropping |
| Workspace | Rail + reading column + persistent evidence pane | Lens tabs + legend rail + empty Inspector frame | Same skeleton idea; NOVARA's is unfilled |
| Discovery entry | Library page (big headline, search, tags, cards) | Atlas (hero, search, list) | Both sparse at the top; Trace's depth is in the workspace |
| Cross-item views | Compare 2, literature map 3–6, concept map, reading order, claim search | Graph, themes, timeline, open problems (all in the API, none rendered) | NOVARA has richer *automatic* structure but shows none of it |
| Navigation | `useState` screens + manual query sync + hash anchors | React Router with a validated URL model and history rules | **NOVARA better** (every view is an address) |
| Contracts | Zod schema shared with plugin | Generated OpenAPI types + recordings validated against the contract | Both strong; NOVARA's ties the UI to the real API |
| CSP | Studio `script-src 'self'` with an inline boot script; published pages allow `unsafe-inline` | No `unsafe-*`, external theme script, bundle scan | **NOVARA stricter** |
| Visual system | One token file for every surface, contrast tests, per-paper accent | Tokens + Tailwind utilities, axe tests; C4.1 identity not yet in production | Trace more mature; NOVARA's C4.1 identity more distinctive |
| Visualisation | 11 SVG grammars, no library, shared with exports | Cytoscape installed, nothing rendered | Trace far ahead |
| Personal state | Library, notes, tags, history on server | None | Trace far ahead; NOVARA needs a decision (local vs backend) |
| AI dependence of UI features | Many features call a model (ask, regenerate, learning, aliases) | UI must work with zero spend; all text is fallback/template | NOVARA must get its depth from structure and evidence, not generated prose |
| Mobile | Viewer tab strip overflows at 390 px [ran] | Tested at phone width, no overflow (C3/C4) | NOVARA better so far |
| Test depth | ~108 unit files, ~107 e2e, artifact drift checks | 251 Vitest, 69 Playwright for a much smaller UI | Proportionally comparable |

### 3.2 What Trace does better

1. **Every object is a door.** Claims, terms, numbers, sections all open something real. NOVARA's
   data has the same potential (papers, concepts, themes, spans, open-problem members) but no
   doors yet.
2. **The persistent evidence pane** is always on screen, with a useful empty state.
3. **Trust marks are consistent everywhere** (model confidence, mechanical check, human
   decision), shown the same way in search results, drawer, exports.
4. **Self-audit panels** (evidence health, learning health) computed from the project, each
   finding linked to a fix.
5. **Cross-paper views that refuse to over-claim** (compare without a winner; numbers over time
   not presented as progress; reading order with stated reasons; cycles shown as pairs).
6. **One render layer for app, export and share**, enforced by lint.
7. **Keyboard reach**: a palette that covers screens, papers, sections, terms and actions.
8. **Respect for the reader's continuity**: "continue where you stopped", history, undo.

### 3.3 What NOVARA already does better or differently

1. A **field-level** model (themes, concept graph, timeline, open problems, coverage) Trace does
   not have: Trace's cross-paper views only exist over papers the user analysed one by one.
2. **Addressable state** through the router and URL model.
3. **Stricter browser security** (CSP without `unsafe-*`, banned HTML sinks, cancel token in
   memory only).
4. **Contract tests on recorded real responses** rather than hand-built bodies.
5. **Zero-spend operation** as a first-class mode, with honest disclosure of fallback text.
6. **Server-side budget**; no API keys in the browser (Trace asks users to paste keys).
7. A **distinctive identity** in progress (C4.1) rather than Trace's warm-paper default.

### 3.4 Transferable ideas [rec]

| Trace idea | NOVARA form |
|---|---|
| Three-pane workspace with persistent evidence pane | Navigator (themes, filters, concept index) · lens · Inspector, on every lens |
| Evidence ledger with trust marks | Per-paper "grounding ledger": each insight field with its span, match score, or "dropped (not grounded)" |
| Evidence health | **Landscape health** from the document: usable vs selected papers, dropped fields per paper, single-paper themes, stripped sentences, undated papers, fallback labels. All already in `coverage` and papers |
| Claim search | Search across titles, concepts, themes and (after loading details) grounded spans; results are the spans themselves |
| Compare without a winner | Paper vs paper inside a landscape: problem, method, tasks, datasets, limitations aligned, each with its quote; empty fields shown as "not grounded", never filled |
| Literature map, no "progress" claim | Timeline lens: concepts first seen per year, never "improved" |
| Reading order with reasons | Reading path built from explicit rules (role, theme, year, foundations), each step saying which rule placed it. Not prerequisite-based (no definitions, `builds_on` sparse) |
| Command palette | Extend C3's palette to papers, concepts, themes, lenses, actions |
| Shared render layer | A `visuals/` package (signature, theme bar, timeline, matrix, small multiples) used by Atlas, workspace and exports |
| Deep links per claim | Already present for paper/concept/theme; add per-span anchors |
| Exports | Markdown brief with `[arXiv:ID]` citations, BibTeX, CSV of matrix, SVG of map: all deterministic |
| Version history with diffs | Supported by the API; real value only once a topic has two genuinely different versions |

### 3.5 Trace features that do not fit NOVARA now [rec]

- **Learning layer** (primer, quiz, playgrounds, spaced review, exam, Anki): needs paid
  generation and full text; off NOVARA's mission.
- **Story editor, regeneration, Strengthen, Ask**: each is a paid model call; in Development
  Mode they cannot exist, and NOVARA's narrative is deliberately a template.
- **PDF page rendering and quote-on-page**: NOVARA has abstracts only.
- **Browser-held provider keys**: contradicts NOVARA's server-side budget model.
- **Teams, publishing links, PWA, i18n, MCP plugin, focus timer**: backend or infrastructure
  work with no bearing on mapping a field; revisit after Phase 10.

### 3.6 Missing functionality in NOVARA (all supported by data that exists)

Inspector with evidence; Overview with citation markers; Map; Themes; Timeline; Matrix; Papers
table with sort/filter; Open problems with member quotes; Coverage and landscape health; compare;
a palette that finds objects; any personal continuity (recent, saved).

### 3.7 Architectural limitations that could block features

| Limitation | Blocks | Fix (needs separate approval) |
|---|---|---|
| Landscape document lacks per-paper insight summaries and spans | Fast Inspector, compare, evidence search, method × task matrix detail | Frontend: load `/api/papers/{id}` lazily and cache (works now, 40 GETs per full load). Backend option: an `include=insights` on `/papers` or a batch endpoint |
| `/api/topics` is thin | Rich Atlas rows | Frontend: fetch 4 documents (now). Backend option: summary fields on `/topics` |
| No server-side user state | Durable collections, notes, shared reading paths | Per-browser storage now, clearly labelled; accounts are a future backend track |
| No paper → paper edges, no citation counts | Citation graph, influence sizing | Citation enrichment (deferred Phase 1 §7.5 / OpenAlex track) |
| No concept definitions | Concept "learning" | Paid generation, or none |
| Four landscapes, tiny overlap | Cross-landscape exploration feels empty | Honest small-scale UI; value grows only with more landscapes (Generation Mode) |
| No landscape fixtures recorded | Testing any lens | Record GETs from `make run` (zero spend), as C3/C4 did |

---

## Part 4: The 16 candidate features, classified

Classes: **API** = already supported by the backend; **FE** = frontend-only on existing API data;
**BE** = needs a backend extension; **AI** = needs paid model calls; **Future** = research or
infrastructure.

| # | Feature | Class | Real data today | Value | Effort | Evidence reliability | Priority [rec] |
|---|---|---|---|---|---|---|---|
| 1 | Interactive knowledge graph | API → FE | `/graph`: 4 graphs, 27–164 concepts each | High | M (Cytoscape installed) | High: every edge has an insight id | **P1** |
| 2 | Cross-landscape concept exploration | FE (global concept ids) | 0–3 shared concepts per pair | Low today | S | High | P3 (small "also in" chip only) |
| 3 | Method × dataset × task comparison | FE from graph edges (`EVALUATES_ON`, `ADDRESSES`, `USES`) | Tasks rich, datasets sparse (29/124), metrics rarely numeric | High for method × task; low for results | M | High for presence; **no numeric results** | **P1** as a presence matrix, never a leaderboard |
| 4 | Evidence-backed paper comparison | FE via `/api/papers/{id}` ×2 | All `ok` insights with spans | High | M | High (abstract-level) | **P1** |
| 5 | Research evolution timeline | API → FE (`timeline` buckets, new concepts per year) | All landscapes; rag spans 2022–2026, hyperspectral 2013–2026 | High | S–M | High | **P1** |
| 6 | Reading paths | FE, rule-based | Roles, years, themes, ranks | Medium | S | Medium: an ordering rule, must say so | P2 |
| 7 | Navigation history | FE (session/local) | n/a | Medium | S | n/a | P2 |
| 8 | Evidence trail and saved quotations | FE per-browser; BE for durable | Spans | Medium–high | S (local) | High | P2 (local, labelled "this browser") |
| 9 | Landscape comparison | FE (two documents) | 4 landscapes, tiny overlap | Low today | M | High | P3 |
| 10 | Search across papers, concepts, methods, evidence | FE within a landscape; evidence needs details loaded; BE for scale | Yes | High | M | High | **P1** (in-landscape), P3 cross-landscape |
| 11 | Landscape version history | API (`?version`) → FE diff | Only rag v1/v2, identical | Low today | M | High | P3 (version switcher only) |
| 12 | Exports (map, brief, bibliography) | FE deterministic; AI for written reviews | Yes | Medium–high | M | High (deterministic) | P2; written literature review = AI, not now |
| 13 | Guided concept learning | AI (no definitions stored) | No | — | — | — | Not now |
| 14 | Collections and annotations | FE per-browser; BE for accounts | n/a | Medium | M | n/a | P2 local; Future durable |
| 15 | Cross-paper relationships | FE via shared concepts and `RELATED_TO` support; citations = Future | Yes (concept-level) | High | M | High for shared concepts; **no citation links** | **P1** (as "shares N concepts", never "cites") |
| 16 | Concept exploration | FE: concept dossier (papers, relations, kinds, years, quotes) | Yes | High | M | High | **P1** |

Two features in the list risk dishonest output and need guard rails: a "results comparison"
(#3/#4) must not imply numeric benchmarks exist, and "open problems" must stay the extracted
limitations they are; **no gap may be inferred from missing data** (an empty matrix cell means
"not grounded in an abstract", not "nobody studied this").

---

## Part 5: Preliminary recommendations (to be developed in R2 and R4)

These are directions for your reaction, not decisions.

### 5.1 Product shape [rec]

Do **not** copy Trace's `Lab / Story / Preview` triad: it serves authoring one paper. NOVARA's
object is the landscape. A smaller number of deeper places fits better:

- **Atlas**: the observatory home. Not a marketing hero: a catalogue of every landscape with its
  signature, themes, years, concept index, evidence counts, health, and your recent work. With
  only four landscapes, richness must come from depth *into* each one, not from many rows.
- **Landscape workspace**: one persistent three-pane frame (navigator · lens · Inspector) with
  the lenses Overview, Map, Themes, Timeline, Matrix, Papers, Open problems, Coverage. "Explore"
  and "Insights" from the brief live here as lenses, not separate apps.
- **Inspector**: the always-present evidence pane for any paper, concept, theme, span or
  open problem, with grounding ledger and "open in compare".
- **Compare**: papers side by side within a landscape (landscapes later, when there are more).
- **Library** (per browser): saved papers, quotations, reading paths, history; labelled as local.

### 5.2 Frontend architecture [rec]

Preliminary verdict: **Option B, rebuild the UI and component architecture on the C2
foundation.** Reasons:

- The **foundation** (Vite, router and URL model, Query, generated types, recorded-fixture
  contract tests, CSP and bundle scan, theme script, native dialog, error boundaries) is the
  hard, security-relevant part, is tested, and is better than Trace's on routing and CSP.
  Replacing it (Option C) would redo verified work for no product gain.
- The **UI layer** is only ~3,100 lines and most of the workspace is placeholders, so a full
  rebuild of screens and components is cheap. Refactoring in place (Option A) would bend new
  layouts around C4's card-based Atlas for no benefit.
- New pieces to add in B: a design-token layer from C4.1 (one source, contrast-tested like
  Trace's), layout primitives for the three-pane frame, a `visuals/` render layer (SVG, no new
  chart library) shared by Atlas, lenses and exports, and a data layer that lazily loads and
  caches paper details.

The full comparison of A/B/C with scope, files, dependencies, risks and verification belongs to
R4.

### 5.3 Backend [rec]

No backend change is needed to start. Everything in the P1 list works on today's API. Two small
backend extensions would remove the N+1 and the thin Atlas (insight summaries on `/papers`,
summary fields on `/topics`); each would be zero-spend and need your separate approval, and I
would only raise them if measured load times justify it.

---

## Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| R1-1 | Approve this audit and move to R2 (product architecture, landing composition, navigation, design system, feature priorities) | Approve, or name what to study further |
| R1-2 | Checkpoint names: R1–R5 for the redesign, kept apart from C1–C11 | Approve. R2–R4 would replace C4.2 and re-plan C5–C11 |
| R1-3 | C4 is built but uncommitted on `phase-8-c4-atlas` | Commit it (as C4) before R5, so its build flow, recordings and tests are kept even though its Atlas UI will be replaced |
| R1-4 | Run the full Trace studio locally (`npm ci --ignore-scripts` in the scratchpad, never in NOVARA) | Optional. The source, screenshots and viewer were enough for the conclusions above |
| R1-5 | C4.1 preview status | Keep its identity (palette, type, signature) as R2's starting point; its composition is superseded |
