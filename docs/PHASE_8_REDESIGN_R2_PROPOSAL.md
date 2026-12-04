# NOVARA redesign, checkpoint R2: product architecture and design proposal

> **Outcome (recorded 2026-12-04):** approved by the owner on 2026-12-03 ("Approve, start R3"),
> decisions R2-1 to R2-8. R2-7's font choice is carried as R4-6, still open. R3.2 and R4 later
> added the learning stages (Learn and Tour lenses) in front of the eight lenses.

Date: 2026-12-02. Status: **proposal for the owner's review.** Builds on the approved R1 audit
(`docs/PHASE_8_REDESIGN_R1_AUDIT.md`). Nothing in `frontend/`, the backend, the API or the
database was changed; nothing was installed, no model request was made, nothing was committed.

R2 decides *what* NOVARA is and *how it looks and moves*. R3 will show it as a high-fidelity
preview on real data; R4 decides how to build it (refactor, rebuild UI, or fresh foundation) with
exact files, dependencies and tests.

Labels as in R1: **[data]** measured on stored data, **[api]** available from today's API,
**[local]** kept in this browser only, **[illus.]** illustrative in the preview, **[later]**
needs backend, paid AI or infrastructure work.

---

## 1. What NOVARA is for

**One sentence:** NOVARA lets a researcher understand a whole field from its papers, and check
every statement against the words that support it.

Who it serves: a researcher entering or surveying a field (PhD student, engineer, reviewer) who
needs to know *what the field contains, how it is organised, how it moved, and what its papers
say about their own limits*, faster than reading 40 abstracts, without trusting a summary blindly.

### Product principles (from the R1 findings)

1. **Every object is a door.** Landscape, theme, paper, concept, year, evidence span and open
   problem each have an address, a quick view (Inspector) and a full view (dossier). Nothing on
   screen is a dead label. This, not decoration, is where Trace's depth comes from.
2. **Evidence is one click away, always.** A persistent Inspector on every workspace screen; every
   extracted statement carries its grounding mark; selecting a mark highlights the exact words in
   the abstract.
3. **Structure over prose.** NOVARA's text is templated and its labels are fallbacks in
   Development Mode, so richness must come from the structure it computes: themes, graph,
   timeline, matrix, coverage. The design treats generated prose as the least important layer.
4. **Honest emptiness.** An empty cell, year or field means "not stated in these abstracts", never
   "gap", "nobody studied this" or "worse". Numbers are never ranked into a leaderboard.
5. **Density with hierarchy.** Show many things at once, but with one clear primary reading per
   screen, quiet secondary panes and progressive disclosure.
6. **Zero spend, fully featured.** Every screen in this proposal works on today's API in
   Development Mode. Nothing in the interface asks for or hints at a model call.

---

## 2. Product architecture

### 2.1 Objects

| Object | Identity | Source | Quick view | Full view |
|---|---|---|---|---|
| Landscape | slug, version | `/api/landscapes/{slug}` [api] | Atlas row, preview plate | Workspace |
| Theme | rank within version | landscape `themes` [api] | Inspector | Theme dossier (Themes lens, expanded) |
| Paper | arXiv id | landscape `papers` + `/api/papers/{id}` [api] | Inspector | Paper dossier |
| Concept | global concept id, kind | `/graph` nodes + insight fields [api] | Inspector | Concept dossier |
| Evidence span | span id, field, char offsets | `/api/papers/{id}` `evidence` [api] | Highlight in abstract | Grounding ledger row |
| Open problem | rank | landscape `open_problems` [api] | Inspector | Open problems lens |
| Year | four digits | `timeline` [api] | Filter chip | Timeline lens |

### 2.2 Spaces

The brief suggested six environments. Recommendation, with reasons:

| Suggested | Decision | Why |
|---|---|---|
| **Atlas** | **Keep, as the home** | The entry point to the catalogue and to search; the "observatory" |
| **Explore** (map and concepts) | **Merge into the workspace** as the Map lens and concept dossiers | A separate app would duplicate the landscape context; exploration *is* the workspace |
| **Research workspace** | **Keep, as the core** | One landscape, eight lenses, persistent Inspector |
| **Compare** | **Keep, inside a landscape** | Papers side by side are high value [api]; landscape-to-landscape compare waits for more landscapes (today's pairs share 0–3 concepts [data]) |
| **Library** | **Keep, labelled "in this browser"** | Saved papers, quotations, reading paths and history are useful now [local]; durable or shared libraries need accounts [later] |
| **Insights** | **Merge into the workspace** as Overview, Open problems and Coverage | Without model-written synthesis there is no separate insight product; pretending otherwise would be dishonest |

Resulting map:

```
NOVARA
├── Atlas                      /                          home: catalogue, search, across-catalogue views
├── Landscape workspace        /l/:slug/:lens             one landscape, eight lenses, Inspector
│   ├── dossiers               /l/:slug/paper/:arxivId    full page for a paper
│   │                          /l/:slug/concept/:id       full page for a concept
│   └── Compare                /l/:slug/compare?papers=a,b,c   2–4 papers aligned
├── Library                    /library                   saved, reading paths, history [local]
├── Build                      /build/:jobId              (exists, C4)
└── Status                     /status                    (exists, C3)
```

Search and the command palette are global (Ctrl/⌘ K, `/` to focus search) rather than a space.

### 2.3 Core workflows

| # | Workflow | Path |
|---|---|---|
| W1 | "What is this field made of?" | Atlas → landscape → Overview (themes, years, roles, top concepts) → Themes |
| W2 | "Which approaches address which tasks?" | Matrix (methods/papers × tasks or datasets) → cell → Inspector with the quote |
| W3 | "How did it move?" | Timeline (papers and first-seen concepts per year) → year → Papers filtered |
| W4 | "Is this claim really in the paper?" | Any statement → grounding mark → abstract with the span highlighted, match score shown |
| W5 | "How do these two papers differ?" | Papers table → select 2–4 → Compare (aligned fields, shared concepts, quotes) |
| W6 | "What do the papers say they cannot do?" | Open problems → member quotes → papers |
| W7 | "Everything about one concept" | Map or any chip → concept dossier (papers by relation, co-occurring concepts, years, quotes) |
| W8 | "Keep what matters" | Save a paper, quotation or concept → Library → reading path → export Markdown/BibTeX |
| W9 | "Can I trust this map?" | Coverage: funnel, extraction outcomes, grounding rates, fallbacks, provenance |

---

## 3. Navigation

### 3.1 App bar (every screen, 48 px)

```
[mark] NOVARA  / rag ▾        [ ⌕ Search landscapes, papers, concepts…   Ctrl K ]   Library   ● Builds paused   ◐
```

- **Breadcrumb with a landscape switcher** (▾ lists the four landscapes with mini signatures).
- **A real search field**, not just a button: typing shows grouped results (Landscapes, Papers,
  Concepts, Themes, Lenses, Actions) from the documents already loaded; Enter opens, arrows move.
  The same component as the palette.
- **Library** link with a count of saved items [local].
- **Builds paused** stays a quiet status chip (C4.1), linking to Status.

### 3.2 Workspace frame

C4.1 stacked title, readout, signature, year chips and tabs, which used **~430 px of a 900 px
screen** before content. The new frame moves navigation to a left rail (Trace's strongest layout
idea) and keeps the header to one band:

```
┌ app bar 48 ───────────────────────────────────────────────────────────────────────────────┐
├ header 88: rag  ·readout·  40 papers  39 usable  7 themes  2022–2026  v2  [signature ▕|||▏] │
├──────────────┬──────────────────────────────────────────────────────┬─────────────────────┤
│ LENS RAIL    │ LENS CANVAS                                          │ INSPECTOR           │
│ 232 px       │ fluid                                                │ 392 px, resizable   │
│ Overview     │                                                      │ (360–560), can pin  │
│ Map       72 │                                                      │ or collapse         │
│ Themes     7 │                                                      │                     │
│ Timeline     │                                                      │                     │
│ Matrix       │                                                      │                     │
│ Papers    40 │                                                      │                     │
│ Open pr.   5 │                                                      │                     │
│ Coverage     │                                                      │                     │
│ ─────────    │                                                      │                     │
│ Theme key    │                                                      │                     │
│ ■1 GraphRAG 12│                                                     │                     │
│ ■2 …        11│                                                     │                     │
│ ─────────    │                                                      │                     │
│ Filters      │                                                      │                     │
│ Year · Role  │                                                      │                     │
│ Kind · Theme │                                                      │                     │
│ ─────────    │                                                      │                     │
│ Compare (2)  │                                                      │                     │
└──────────────┴──────────────────────────────────────────────────────┴─────────────────────┘
```

- Content starts **136 px** from the top (vs ~430 px in C4.1).
- The rail shows **counts** beside lenses (edges on Map, papers, open problems): density that
  answers a question before a click.
- **Filters are global to the landscape** (year, role, theme, concept kind) and every lens
  respects them; active filters show as removable chips at the top of the canvas and are in the
  URL.
- A **compare tray** at the foot of the rail collects up to four papers from any lens.
- The rail collapses to a 56 px icon rail (Ctrl/⌘ B); the Inspector collapses to a 40 px edge.

### 3.3 URL model (extends C3's)

Kept: `/l/:slug/:lens?` with `v`, `paper`, `concept`, `theme`, `year`. Added: `role`, `kind`,
`q` (in-landscape search), multi-year ranges (`year=2024-2026`), the dossier routes and
`compare?papers=`. One Inspector selection at a time stays the rule. Every view remains an
address, so Back, sharing and reload always work.

### 3.4 Keyboard

`Ctrl/⌘ K` palette · `/` search · `1`–`8` lenses · `[` `]` previous/next paper in the current
list · `Esc` close Inspector · `s` save selection · `c` add to compare · `?` shortcut sheet. All
shortcuts are listed in the palette and never fire inside text fields.

### 3.5 Phone (< 720 px)

App bar with search icon; header becomes title + 2 × 3 readout + full-width signature; the lens
rail becomes a **labelled lens menu** (Trace's viewer clips its tabs at 390 px; we will not);
theme key, filters and Inspector are bottom sheets; the map is replaced by the theme list (C4.1
decision); tables become stacked rows with the three most useful columns.

---

## 4. Atlas: the new landing page

### 4.1 Its job

Not a marketing page. The Atlas is the **observatory's catalogue**: it must (1) say in one line
what NOVARA does, (2) show what is in the catalogue in enough depth to choose where to go,
(3) offer several real ways in (search, a landscape, a concept, a year, an open problem, your own
recent work) and (4) state the build situation honestly.

Constraint: there are **four** landscapes [data]. A page of four cards will always look thin, so
the Atlas gets its richness from depth *into* each landscape and from views *across* them, never
from padding.

### 4.2 Composition (1440 px)

```
┌ app bar ────────────────────────────────────────────────────────────────────────────────────┐
│                                                                                             │
│  Maps of research fields, from cited evidence.                          [graticule, faint]   │
│  Search a field, a paper or a concept; open a stored map; check any statement against       │
│  its abstract.                                                                              │
│  [ ⌕ Search landscapes, papers, concepts…                     ] [Map a new topic]           │
│  4 landscapes · 126 papers · 83 concepts on maps · 1,168 evidence spans · builds paused     │
│                                                                                             │
├─ A. FEATURED PLATE (last opened, else the largest) ─────────────────────────────────────────┤
│ ┌──────────────────────────────────────┬──────────────────────────────────────────────────┐ │
│ │ rag  v2 · 23 Nov 2026                │  live mini-map (real graph, static SVG)         │ │
│ │ 40 papers 39 usable 7 themes 2022–26 │   ● papers by theme  ◆ concepts by kind         │ │
│ │ signature ▕ |   ||||||  |||||||| ||▏ │   hover = name · click = open there             │ │
│ │ theme bar [1████ 2████ 3██ 4█ 5█ 6█ 7▌]                                                │ │
│ │ Top concepts: ◆RAG ⬡GraphRAG ▲QA ■PopQA …                                               │ │
│ │ Open: Overview · Map · Timeline · Matrix · Papers                                       │ │
│ └──────────────────────────────────────┴──────────────────────────────────────────────────┘ │
├─ B. THE CATALOGUE (register, one row per landscape) ──────────┬─ C. ACROSS THE CATALOGUE ──┤
│ rag                     40  7  2022–2026  v2   ▕signature▏     │ Papers per year, by map     │
│   ■GraphRAG ■in-context ■BM25 +4   5 open problems  fallback   │  2009 ▏ … 2024 ███ 2026 ████│
│ transformers            40  8  2009–2026  v1   ▕signature▏     │ (stacked by landscape)      │
│ hyperspectral image f.  40  6  2013–2026  v1   ▕signature▏     │                             │
│ text-to-motion diff.     6  2  2023–2026  v1   small map       │ Concept index  [kind ▾] A–Z │
│ sort: recent · size · span · name      filter: has open prob.  │  cross-attention  2 maps    │
│                                                                │  self-attention   2 maps    │
├─ D. WHAT PAPERS SAY THEY CANNOT DO (open problems, all maps) ──┤  diffusion model  2 maps    │
│ "Simulated datasets use spectral and downsampling functions…"  │  …                          │
│   hyperspectral image fusion · 2407.02387 · 1 paper            │                             │
│ "RAGAs based faithfulness shows limited reliability…"          │ Shared between maps         │
│   rag · 2607.01852 · 1 paper                       16 in total │  0–3 concepts per pair      │
├─ E. YOUR WORK (this browser) ──────────────────────────────────┴─────────────────────────────┤
│ Recently opened: rag › Map · 2602.18734 · concept "GraphRAG"     Saved: 3 papers, 2 quotes   │
│ (first visit: "Papers, concepts and quotations you save appear here. Nothing leaves this     │
│  browser.")                                                                                  │
├─ F. HOW TO READ A MAP (collapsible, closed after first visit) ───────────────────────────────┤
│ shapes = concept kinds · colours = themes · gold = selected · ✓ grounded · ○ not grounded    │
│ "Theme names and overviews are built by rule in this mode; no model-written text is shown." │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
```

Every section earns its place:

| Section | What it does | Data |
|---|---|---|
| Statement + search | Explains NOVARA in one line; the main way in | All four documents, loaded once and cached [api] |
| Catalogue line | Real scale of the catalogue in one glance | Counts computed from documents [data] |
| A. Featured plate | Shows what a landscape *contains* (map, themes, years, concepts) and jumps straight into any lens | One document + graph [api] |
| B. Register | Compare landscapes at a glance; sort and filter; every signature line is a paper you can open | Four documents [api] |
| C. Across the catalogue | Ages of the fields side by side; a browsable concept index; the few real cross-map links | Documents + graphs [api]; shared concepts are real (0–3 per pair) [data] |
| D. Open problems, all maps | A research-direction entry point grounded in quotes | `open_problems` with member quotes [api] |
| E. Your work | Continuity, like Trace's "continue reading" | [local] |
| F. How to read | Legend and honesty statement in one place | Static |

"Map a new topic" keeps C4's server-decided flow; in Development Mode it shows the API's paused
sentence beside the stored landscapes. Loading: skeletons in final shapes, signature-shaped rows.

### 4.3 Phone

Statement and search; catalogue line on two lines; featured plate as a stacked card (signature,
theme bar, lens buttons; mini-map omitted); register rows; Across the catalogue and Open problems
as collapsible sections; Your work; How to read.

---

## 5. Landscape workspace: lens compositions

All lenses sit in the frame of section 3.2 and respect the global filters.

| Lens | Composition | Interactions | Data |
|---|---|---|---|
| **Overview** | Left: the overview text in Spectral with `[arXiv:ID]` markers as inline chips. Right column "At a glance": theme strip, papers per year mini-histogram, role mix (core 12, recent 17, survey 3, peripheral 8 [data]), top concepts per kind, top 3 open problems, coverage chip | Hover a marker previews the paper; click opens Inspector; every mini-chart is a filter | Document [api] |
| **Map** | Cytoscape canvas on the graticule (C4.1 treatment). Floating toolbar: layers (papers, methods, techniques, tasks, datasets, co-occurrence links), theme focus, neighbourhood depth 1/2, search-to-highlight, fit, reset. Scale note ("31 of 126 concepts shown"). **"List view" toggle** to an adjacency table, the accessible equivalent | Hover fades non-neighbours; click selects (gold); double-click opens dossier; filters dim instead of remove | `/graph` [api] |
| **Themes** | One row per theme: number, full fallback title, size bar, mini-signature of its papers' years, top concepts, member list (collapsed to 5). Side-by-side "what distinguishes" when `distinguishes_from` exists (empty for fallbacks; says so) | Expand, focus on Map, filter all lenses to a theme | Document [api] |
| **Timeline** | Stacked columns: papers per year by theme; under it, a row of **first-seen concepts** per year (from `new_concepts`); note "The ranking favours recent work; this is not the field's output" | Brush a year range → global filter; click a concept → dossier | `timeline` [api] |
| **Matrix** | Presence matrix. Rows: papers (grouped by theme) or methods. Columns: tasks, datasets or techniques (switch), sorted by frequency, with column totals. Cells: a filled glyph where the paper's grounded insight names it; hover shows the quote. Empty cells blank, legend says "not stated in the abstract". Counts in margins, no colour scale | Click cell → Inspector on the span; click column → concept dossier; transpose; hide sparse columns | Insight fields via `/api/papers/{id}` (40 lazy loads, cached) [api]; datasets are sparse (13 of 39 usable rag papers [data]) and the UI says so |
| **Papers** | Dense table: rank, title, year, theme swatch, role, grounded fields (e.g. 7/9), score breakdown bar, arXiv id (mono). Column chooser; density toggle; sort by any column; multi-select → Compare / Save / Export | Row click → Inspector; `[` `]` step through rows | Document + lazy details [api] |
| **Open problems** | Ranked list: statement, frequency, member quotes with paper and theme, grouped by theme on demand. Header note: "Limitations stated in abstracts, clustered by similarity" | Quote → abstract highlight; save quote | `open_problems` [api] |
| **Coverage** | Pipeline funnel (queries 4 → found 150 → ranked 150 → selected 40 → usable 39 [data]); extraction outcomes; grounding by field (spans per field, dropped fields); theme sizes and singletons; clustering candidates and silhouette; provenance (models, prompt versions, embedding model, dates); the fallback disclosure in full | Each count filters Papers to those papers | `coverage`, `clustering`, `provenance` [api] |

### 5.1 Inspector (quick view, every lens)

For a **paper**: title (Spectral), year, theme, role, arXiv link built from the validated id;
**grounding ledger** (problem, method, contributions, tasks, datasets, metrics, limitations: each
with ✓ grounded + match score or ○ dropped); the **abstract with spans highlighted** in the four
evidence colours (C1 tints), synchronised with the ledger (hover a row, its words light up);
concepts as glyph chips; "Shares concepts with" (top 5 papers with the shared count); actions:
Open dossier, Compare, Save, Copy citation.

For a **concept**: kind glyph, label, papers by relation (introduces / uses / addresses /
evaluates on / surveys / builds on), years first seen, co-occurring concepts with support,
"also on these maps".
For a **theme**: title (with "fallback name" mark), size, members, top concepts, years.
For an **open problem**: statement, members with quotes.

### 5.2 Dossiers (full view)

The Inspector's content at full width with more room: paper dossier adds the score breakdown,
all concepts, the full "shares concepts" list and neighbours in the graph; concept dossier adds
a mini-map of its neighbourhood, a per-year strip and every grounded quote that names it.

### 5.3 Compare (2–4 papers)

Columns per paper; aligned rows: problem, method, contributions, tasks, datasets, metrics (as
stated, words not numbers), limitations, concepts. Shared concepts are marked in every column
that has them; each cell has its grounding mark and opens its quote. A fixed note: "NOVARA aligns
what each abstract states. It does not judge which paper is better." Empty cells read "not stated
in the abstract".

### 5.4 Library [local]

Tabs: **Saved** (papers, quotations, concepts, grouped by landscape), **Reading paths** (your
ordered lists; plus an optional suggested order built by stated rules: surveys first, then core
papers by year, then recent, each step saying which rule placed it), **History** (recent views,
clearable). Export a path or the saved set as **Markdown** (with `[arXiv:ID]` citations and
quotes) or **BibTeX** (authors and DOI from `/api/papers/{id}`). A permanent line: "Stored in
this browser only. Clearing site data removes it." All storage access in try/catch, as C3 does.

---

## 6. Feature priorities

From R1's classification, ordered into waves for R4/R5 planning. All of wave 1–3 needs no backend
change.

| Wave | Features | Why first |
|---|---|---|
| **1. Frame and evidence** | Design system; app bar, search field and palette over loaded data; Atlas (statement, catalogue line, register, featured plate without mini-map); workspace frame (header, lens rail, filters, Inspector); paper Inspector with grounding ledger and highlighted abstract; Overview; Papers; Coverage | The evidence path (W4, W9) and the frame every later lens uses |
| **2. Structure** | Map with list view; Themes; Timeline; concept Inspector and dossier; paper dossier; Atlas featured mini-map and Across the catalogue | The field-level views that make NOVARA distinct (W1, W3, W7) |
| **3. Analysis** | Matrix; Compare; Open problems lens; Atlas open-problems section; keyboard shortcuts | Cross-paper reasoning (W2, W5, W6) |
| **4. Keeping work** | Library (saved, reading paths, history), Markdown and BibTeX export, map SVG export, Atlas "Your work" | Continuity (W8) |
| **Later** | Version diff (only rag has two versions and they are identical [data]); landscape-to-landscape compare; citation links (no paper→paper data); durable or shared libraries (accounts); concept definitions or written reviews (paid AI) | Data or backend not there yet |

---

## 7. Design system

### 7.1 Direction

Keep the approved **Observatory plate** identity (C4.1 D1): survey-plate light theme and night-
plate dark theme, teal for interaction, gold for selection, Spectral for reading, IBM Plex Sans
for the interface, Plex Mono for arXiv ids only, the spectral signature as the one memorable
element. Its palette, theme colours, type scale, spacing, radius-by-role, motion tokens and map
treatment (C4.1 sections 4–10) carry over unchanged except where listed below.

**Self-review against generic defaults (frontend-design method).** What a generic generator
would produce for "dense research dashboard" and why we avoid it:

| Default it would reach for | Our choice |
|---|---|
| KPI card row at the top of every page | One readout line with hairlines; numbers that are also filters |
| Card grid for landscapes | A register with signatures (C4.1) plus one featured plate |
| Dark "deep space" with glows | Equal light and dark; one glow, on selection only |
| Sidebar of icons + tabbed content | A lens rail with words **and counts**, theme key and filters in the same rail |
| Heatmap with a blue-to-red scale for the matrix | Presence glyphs with counts in margins; no colour scale (UI UX Pro Max: matrices must not rely on colour) |
| Force graph as the hero | The register and plate lead; the map is one lens, with a list equivalent |

### 7.2 Changes from C4.1

1. **Density modes**: Comfortable (default) and Compact (tables 32 → 28 px rows, rail 13 px,
   canvas padding 16 → 12). Stored [local].
2. **Trust marks as one component family** used everywhere (Inspector, tables, Compare, exports):
   `✓ Grounded` (with match score on hover), `○ Not grounded` (dropped field), `Unusable`,
   `Failed`, `Fallback name`, `Template text`, `Fixture-only` (development screens). Icon + word,
   never colour alone.
3. **Concept glyphs** (approved shapes: method ◆, technique ⬡, task ▲, dataset ■) appear on chips,
   matrix headers, Inspector and map identically.
4. **Role marks** for papers: core, recent, survey, peripheral, each a small word chip (no new
   colours).
5. **Panels**: Inspector and rail become first-class surfaces (`plate` with hairline), resizable
   with a visible 1 px handle and a keyboard-operable resizer.
6. **Header** reduced to one 88 px band (section 3.2).
7. **Evidence colours** keep the C1 tints (problem, method, contribution, entity) for highlights,
   always paired with the ledger row's word.

### 7.3 Visual grammar (`visuals/` layer)

One set of hand-built SVG components, shared by the Atlas, lenses and exports (Trace's
single-render-source idea, enforced by lint: no API, router or storage imports inside it):

| Component | Used in |
|---|---|
| Signature (paper lines by year and theme) | Atlas register and plate, header, Themes rows, Timeline |
| Theme strip (proportional bar) | Atlas, Overview, Coverage |
| Year columns (stacked by theme or landscape) | Overview, Timeline, Atlas "across" |
| Concept glyph + chip | Everywhere |
| Score bar (four ranking signals, labelled) | Papers, Inspector |
| Grounding ledger and highlighted abstract | Inspector, dossiers, Compare |
| Presence matrix | Matrix |
| Funnel | Coverage |
| Mini-map (static SVG from stored positions) | Atlas plate, concept dossier |

Every chart has a text equivalent and direct labels; numbers use tabular figures.

### 7.4 Components (to restyle or add)

App bar, breadcrumb switcher, search field with grouped results, command palette, lens rail with
counts, theme key, filter chips, readout, signature, Inspector, dossier header, data table
(sortable, column chooser, multi-select, sticky header), compare tray and grid, matrix, trust
mark, concept chip, role chip, quote block, notice, skeletons, empty states with a next action,
dialog (native), bottom sheet, toast (saved, copied), shortcut sheet.

### 7.5 Accessibility and quality floor

WCAG 2.1 AA: 4.5:1 text and 3:1 graphics in both themes, **enforced by a token contrast test**
(Trace's idea, our values); visible focus; full keyboard reach including map selection through
the list view and matrix cells; 44 px touch targets on phones; reduced motion removes all
animation; no horizontal page scroll at 360 px; axe in light and dark on every screen; screen-
reader text for every chart.

---

## 8. Dependencies and backend

- **No backend change** for waves 1–4. The interface works on today's endpoints.
- **Known cost:** Matrix, Papers' grounded-field column, Compare, evidence search and exports
  need `/api/papers/{id}` per paper: up to 40 requests per landscape, made lazily, cached by
  TanStack Query, never all at once on load. R4 will measure it; only if it is too slow would I
  propose a zero-spend backend extension (insight summaries on `/papers`, or summary fields on
  `/topics`), each for your separate approval.
- **Dependencies:** `@fontsource/spectral@5.3.0` (C4.1 D2, still open). Cytoscape and fcose are
  already installed. No chart, state or UI-kit library. Whether to keep the five unused Radix
  packages (popover and tooltip may serve the Inspector and chips) is an R4 decision.
- **Recordings:** landscape documents, graphs, paper pages and paper details must be recorded
  from `make run` (GET only, zero spend) before any lens is tested, as C3 and C4 did.

---

## 9. Risks and trade-offs

| Risk | Mitigation |
|---|---|
| Density turns into clutter | One primary reading per screen; secondary panes quiet; Compact mode opt-in; screenshot self-critique at every step |
| Four landscapes make the Atlas look thin anyway | Featured plate and Across-the-catalogue views give depth; honest copy rather than filler |
| Fallback theme names are long and repetitive ("retrieval-augmented generation & …") | Show the full name once, then a short form with the shared prefix dimmed (display only, the stored title is never changed), marked "fallback name" |
| Sparse datasets and word-valued metrics make the Matrix look empty | Default the Matrix to tasks; say how many papers state datasets; never fill blanks |
| Local Library mistaken for an account | Permanent "this browser only" line; export as the way to keep work |
| N+1 detail requests | Lazy, cached, progressive rendering; measure in R4 |
| Scope grows past the C5–C11 plan | R4 re-plans checkpoints explicitly; each wave is its own gated checkpoint |
| A rebuild breaks C2–C4 guarantees (CSP, contract tests, URL rules) | R4 keeps the foundation and its tests; every new screen goes through the same recorded-fixture and CSP checks |

---

## 10. What R3 will show

A high-fidelity, clickable preview in `design/r3-preview/` (untracked, offline, no API calls),
built from the existing real-data export (`design/c4.1-preview/novara-data.json`: four
landscapes, 126 paper details, 1,168 spans): Atlas (all sections), workspace frame, every lens,
Inspector on a paper, a concept and a theme, paper and concept dossiers, Compare, Library with
illustrative saved items (marked **Illustrative**), Coverage; light and dark; 1440 px and 390 px.

---

## Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| R2-1 | Product architecture: Atlas, workspace with eight lenses and dossiers, Compare inside a landscape, local Library; Explore and Insights merged into the workspace | Approve |
| R2-2 | Workspace frame: lens rail on the left (with theme key, filters, compare tray), one-band header, persistent Inspector | Approve |
| R2-3 | Atlas composition (statement + search, featured plate, register, across the catalogue, open problems, your work, how to read) | Approve or name sections to drop or add |
| R2-4 | Library kept in this browser only, labelled as such, with Markdown/BibTeX export | Approve; durable libraries as a later backend track |
| R2-5 | Design system: C4.1 identity plus the seven changes in 7.2 | Approve |
| R2-6 | Feature waves 1–4 and the "later" list | Approve |
| R2-7 | Spectral font for production (`@fontsource/spectral@5.3.0`, C4.1 D2) | Approve |
| R2-8 | Start R3 (the preview), built from the existing data export, untracked, offline | Approve |
