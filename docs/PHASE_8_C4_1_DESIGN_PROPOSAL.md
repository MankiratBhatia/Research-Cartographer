# Phase 8, checkpoint C4.1: NOVARA visual design upgrade (proposal)

> **Outcome (recorded 2026-12-04):** the redesign track R1–R4 superseded this proposal's
> composition and kept its visual identity (R4-9). C4.2 is dropped; production follows R5.
> D2 (Spectral) is now R4-6, still open; D6 (commit C4 first) was done in R5.0; D3 (the extra
> skills) is still open.

Date: 2026-12-02. Status: **direction approved by the owner (D1) on 2026-12-02; the preview is
built in `design/c4.1-preview/` and awaits the owner's review.** D2–D6 are still open. Nothing in `frontend/`,
the backend, the API or the database has been changed for it. No dependency was installed for
it, no model request was made, and nothing was committed.

C4.1 sits between C4 (Atlas, built, uncommitted) and C5 (Inspector, not started). Its goal is a
high-fidelity, isolated preview of the redesigned Atlas and Landscape Workspace, approved before
any of it reaches production code.

---

## 1. The two design skills

### What each one is

| | Anthropic **frontend-design** | **UI UX Pro Max** (`ui-ux-pro-max-cli` 2.15.0) |
|---|---|---|
| Source | `anthropics/skills`, `skills/frontend-design`, commit `41bbe19` (2026-09-03), Apache-2.0 | `nextlevelbuilder/ui-ux-pro-max-skill`, npm `ui-ux-pro-max-cli@2.15.0` (2026-08-13), MIT |
| Size | One `SKILL.md` (9 KB) and a licence | Main skill 3.6 MB (SKILL.md, 20+ CSV datasets, 5 Python scripts) plus six bundled extra skills (about 1 MB) |
| Kind | A design method: a point of view and a process | A searchable reference: rules, checklists and datasets, queried with a local script |
| Contributes | How to reach a distinctive direction: ground it in the subject, plan tokens, check the plan against generic AI defaults, spend boldness in one place, self-critique with screenshots, write interface copy well | Breadth and checklists: accessibility, touch, motion, forms and navigation rules by priority; chart-type guidance (e.g. network graphs need shape and an accessible equivalent, not colour alone); font pairings; a pre-delivery checklist |
| Weak spot | No data or concrete numbers; relies on judgement | Its "design system" generator is generic. For NOVARA it proposed neumorphism with an orange palette and a landing-page layout, then (narrower query) a blue "data-dense dashboard" with KPI cards: exactly the SaaS look you want to avoid |
| Scripts | None | `scripts/search.py` and helpers: Python standard library only, read local CSVs, **no network** |
| Network | None | Main skill: none. Two of the six extras reach out (see below) |

### Overlap and how they complement each other

Both cover colour, typography, motion restraint, reduced motion, focus and contrast. They
disagree on style: frontend-design warns against templated defaults; UI UX Pro Max recommends
them. Used together:

- **frontend-design decides the direction** (concept, palette, type, the one memorable element)
  and runs the "is this a default?" review.
- **UI UX Pro Max checks the execution**: its priority rules (contrast 4.5:1, 44 px touch
  targets, motion 1–2 elements per view, no colour-only encoding, deep links) become the
  acceptance checklist, and its chart guidance informs the map and timeline.
- Its style and palette picks are **not** used. Where they were queried, they are reported here
  and rejected with reasons (section 3).

### Installation state: already installed

Both skills are **already in `.claude/skills/`**, installed earlier in this session at your
request (before this brief, which asks not to install). They are untracked and uncommitted.
What was run, so you can approve it after the fact, redo it, or undo it:

**frontend-design** (read in full first; text only):

```bash
mkdir -p .claude/skills/frontend-design
gh api repos/anthropics/skills/contents/skills/frontend-design/SKILL.md -H "Accept: application/vnd.github.raw" > .claude/skills/frontend-design/SKILL.md
gh api repos/anthropics/skills/contents/skills/frontend-design/LICENSE.txt -H "Accept: application/vnd.github.raw" > .claude/skills/frontend-design/LICENSE.txt
```

Installed `SKILL.md` sha256: `d91970639e9f5c37682ac7ab60094d35f1c7c1f38d731bd56396563aee10c1d3`.

**UI UX Pro Max** (tarball read first: no install hooks; default `init` copies bundled files and
makes no network call; the CLI was installed in the session scratchpad, not globally and not
in `frontend/`):

```bash
npm install --prefix "$SCRATCH/uipro-run" --ignore-scripts --no-audit --no-fund --save-exact ui-ux-pro-max-cli@2.15.0
node "$SCRATCH/uipro-run/node_modules/ui-ux-pro-max-cli/dist/index.js" init --ai claude
```

It wrote `.claude/skills/ui-ux-pro-max/` and six extras: `banner-design`, `brand`, `design`,
`design-system`, `slides`, `ui-styling`.

**Recommended clean-up (needs your approval):** remove the six extras. They are about banners,
brand marketing, logos and slides, not NOVARA, and they hold the only risky scripts:
`ui-styling/scripts/shadcn_add.py` runs `npx shadcn add` (adds dependencies, against the pinned
dependency rule), `design/scripts/logo/generate.py` and the icon generator call Gemini with
`GEMINI_API_KEY` (spend, outside the project's provider), and
`design-system/scripts/fetch-background.py` points at Pexels images (blocked by the CSP anyway).
The main `ui-ux-pro-max` skill does not depend on them.

```bash
rm -rf .claude/skills/banner-design .claude/skills/brand .claude/skills/design .claude/skills/design-system .claude/skills/slides .claude/skills/ui-styling
```

To undo everything instead:

```bash
rm -rf .claude/skills/frontend-design .claude/skills/ui-ux-pro-max
```

Whether `.claude/skills/frontend-design` and `.claude/skills/ui-ux-pro-max` are committed (about
3.7 MB) is your decision; neither is needed by the app or CI.

---

## 2. NOVARA today

### What exists

- **Production frontend** (`frontend/`, C2–C4): React 19, Vite 8, Tailwind 4 with the default
  palette switched off, tokens in `src/styles/tokens.css`, self-hosted Space Grotesk, IBM Plex
  Sans and Plex Mono, Lucide icons, Cytoscape + fcose (not yet used), strict CSP.
- **Routes:** `/` Atlas, `/build/:jobId`, `/status`, `/l/:slug/:lens?` workspace with eight
  lenses (Overview, Map, Themes, Timeline, Matrix, Papers, Open problems, Coverage). Every lens
  is still a one-sentence placeholder; the Inspector frame exists with no content.
- **Identity:** the NOVARA mark (two teal orbits and a gold four-point star) and a tracked
  Space Grotesk wordmark.
- **C1 prototype** (`design/c1-prototype/`): the approved structure and features, with real data
  exported on 2026-11-27. Its look is the same as production.
- **Planned next** (strategy page): C5 Inspector and evidence, C6 Overview and Coverage, C7 Map
  and Themes, C8 Timeline and Papers, C9 Matrix, Compare, shortlist, diff, jump-to, C10
  responsive and accessibility pass, C11 testing and closeout.

### Real data the design must carry

| Landscape | Papers | Themes (papers each) | Years | Graph |
|---|---|---|---|---|
| rag (v2) | 40 | 12, 11, 5, 4, 3, 3, 2 | 2022, 2024–2026 | 40 papers, 31 concepts, 72 edges |
| transformers | 40 | 8, 7, 7, 6, 4, 3, 3, 2 | 2009–2026 | 40 papers, 15 concepts |
| hyperspectral image fusion | 40 | 17, 6, 6, 5, 4, 2 | 2013–2026 | 40 papers, 31 concepts |
| text-to-motion diffusion model | 6 | 4, 2 | 2023–2026 | 6 papers, 6 concepts |

Design constraints that follow from it:

- **Theme names are long automatic fallbacks** ("retrieval-augmented generation & activation
  patching"). Titles must wrap to two lines gracefully; nothing may imply a model wrote them.
- **Overviews are templates**, so the reading layout must make plain text look considered.
- **One landscape has 6 papers.** Every view needs a small-landscape form.
- **No citation counts**, so paper size in the map is constant.
- `/api/topics` gives only topic, paper count, version and date. Anything richer on the Atlas
  (years, themes) needs each landscape document (decision D4).

### What the current design gets wrong (C4 screenshots, 1440 px, light and dark)

It is clean and accessible, but generic. Measured against frontend-design's list of templated
defaults, it hits several:

- The Atlas is the SaaS card kit: identical rounded cards with the same border, holding three
  lines of metadata. The cards say nothing about the field they map.
- A tracked uppercase eyebrow ("ATLAS", "THEME LEGEND", "FILTERS") above headings.
- Metadata in monospace joined with middle dots ("40 papers · version 2").
- Space Grotesk, one of the most common display faces in generated interfaces.
- Neutral blue-grey everywhere, so the teal and gold of the mark carry no meaning in the
  interface.
- Nothing visual is borrowed from the subject: no sense of a map, a field or evidence.

---

## 3. Visual direction: "Observatory plate"

### The idea

NOVARA's name and mark already point at astronomy: a nova, orbits, a star. Survey astronomy is
also a precise analogue for what NOVARA does. An observatory photographs a region of sky onto a
glass plate, then catalogues every object on it with coordinates, a spectrum and a
classification. NOVARA photographs a research field: papers are the objects, arXiv ids the
coordinates, themes the classification, and the evidence spans the spectrum that confirms each
reading.

That gives the direction, combining **scientific intelligence** (catalogue precision, readable
type, honest numbers) with a few **knowledge-lab** elements (the night plate, a graticule, a
nova glow on selection), all used sparingly.

- **Light theme, the survey plate:** cool vellum and plate white, deep indigo ink. Calm for long
  reading.
- **Dark theme, the night plate:** deep indigo (not neutral black), with theme colours that read
  like emission lines.
- **Teal means interaction** (links, focus, the current lens), as in the mark's orbits.
  **Gold means "this one"** (selection, the evidence you are looking at), as in the mark's
  star. Neither is decoration.

### The one memorable element: the spectral signature

Every landscape gets a **signature**: a thin strip where each paper is one vertical line, placed
by year and coloured by theme. It looks like a spectrum and it is real data: you can see at a
glance that rag is almost all 2024–2026 and dominated by two themes, while hyperspectral image
fusion stretches back to 2013.

It appears in three places, always the same object:

1. **Atlas rows:** each stored landscape's signature with a year axis.
2. **Workspace header:** larger, interactive. Hover a line to name the paper; choose a year to
   set the existing `year` filter.
3. **Timeline lens (C8):** the full-size version, with counts.

Everything around it stays quiet. It is where the boldness is spent.

### Review against generic defaults (what I changed and why)

frontend-design asks for the plan to be checked against what a generic generator would produce.
Revisions made before this proposal:

| First instinct | Why it was rejected | Revision |
|---|---|---|
| Dark-first "deep space" with glowing nodes, glass panels and gradient nebulae | The "near-black with one bright accent" default; glass and gradients add noise; serious readers often prefer light | Light and dark have equal standing. Dark is indigo, not black. One glow only, on the selected item |
| Serif headings on a warm cream ground | The cream-serif-terracotta default | A cool vellum ground. Serif is used for reading (overviews, abstracts) and headings, with teal and gold rather than clay |
| Workspace header as four KPI cards | The SaaS card kit | A single readout line: numbers with labels underneath, separated by hairlines |
| Keep Space Grotesk for headings | A common default face in generated interfaces | Spectral for headings and reading; Space Grotesk kept only inside the wordmark, which is part of the logo |
| Monospace for all small data | A listed template tell | Mono only for arXiv ids (the coordinates). Counts use tabular figures in the sans |
| Uppercase eyebrows for structure | A listed template tell | Sentence-case section labels; hierarchy from size, weight and spacing |
| UI UX Pro Max's design systems (neumorphism with orange; blue data-dense dashboard with amber) | Off-subject: one is a wellness look with high accessibility risk, the other the generic BI dashboard | Not used. Its accessibility, motion and chart rules are kept as the checklist |

---

## 4. Colour palette

All values were contrast-checked with a script (WCAG 2.x relative luminance). Body-text tokens
pass 4.5:1 on every surface they sit on; theme colours pass 3:1 (graphics) on every surface.

### Light: survey plate

| Token | Hex | Role | Contrast |
|---|---|---|---|
| `ground` | `#ECEFF3` | Page ground, vellum | — |
| `plate` | `#F8FAFC` | Reading and canvas surface | — |
| `raised` | `#FFFFFF` | Floating layers only (Inspector overlay, menus, dialogs) | — |
| `ink` | `#0E1A2E` | Text, deep indigo | 15.1 on ground, 16.6 on plate |
| `muted` | `#4B5871` | Secondary text | 6.2 / 6.8 |
| `faint` | `#6B7891` | Axis ticks, large text, icons only (not body text) | 3.9 / 4.3 |
| `line` | `#D3D9E2` | Hairlines | — |
| `accent` | `#0B5C70` | Orbit teal: links, focus, current lens, primary button | 6.6 / 7.2; white on it 7.6 |
| `nova` | `#B5761A` | Star gold: selection rings and marks (graphic) | 3.6 on plate |
| `nova-ink` | `#8A5510` | Gold when it is text | 5.4 / 5.9 |
| `ok` / `warn` / `bad` | `#24704A` / `#80580A` / `#A8322A` | States, always with an icon or word | 5.2–6.4 |

### Dark: night plate

| Token | Hex | Role | Contrast |
|---|---|---|---|
| `ground` | `#080E1C` | Page ground, deep indigo | — |
| `plate` | `#0D1529` | Reading and canvas surface | — |
| `raised` | `#14203A` | Floating layers | — |
| `ink` | `#E7ECF5` | Text | 16.3 / 15.3 / 13.7 |
| `muted` | `#A0ABC2` | Secondary text | 8.4 / 7.9 / 7.0 |
| `faint` | `#7D89A3` | Ticks, icons | 5.5 / 5.2 / 4.6 |
| `line` | `#25304A` | Hairlines | — |
| `accent` | `#5CC3D6` | Orbit teal; ground-coloured text on it 9.3 | 9.4 / 8.9 |
| `nova` | `#F0B64A` | Star gold, graphic and text | 10.6 / 9.9 |
| `ok` / `warn` / `bad` | `#5FC48E` / `#E5B652` / `#F0857A` | States | 7.2–10.2 |

### Theme colours (map layers)

Eight categorical colours, in rank order, always paired with the theme number and, in the map,
with a shape-independent label. Light set on plate: 4.1–5.6:1; dark set on plate: 6.8–9.2:1.

| # | Light | Dark |
|---|---|---|
| 1 | `#2F64B0` | `#6FA3EE` |
| 2 | `#C2541C` | `#F08B55` |
| 3 | `#23845A` | `#5CC48E` |
| 4 | `#8A46AE` | `#BE8BE0` |
| 5 | `#9A7404` | `#DDB648` |
| 6 | `#BD3A6B` | `#EE80A9` |
| 7 | `#0E7E80` | `#4FC7C8` |
| 8 | `#5E7024` | `#A9BC5C` |

The four evidence colours (problem, method, contribution, entity) keep the approved C1 hues and
their tint-plus-underline treatment; only their dark tints are retuned for the indigo grounds,
with contrast rechecked in the preview.

---

## 5. Typography

| Role | Face | Use |
|---|---|---|
| Display and reading | **Spectral** (Production Type, designed for screen reading; SIL OFL) | Page and landscape titles, section headings, overview text, abstracts in the Inspector |
| Interface | **IBM Plex Sans** (kept) | Controls, labels, tables, readouts, legends |
| Coordinates | **IBM Plex Mono** (kept) | arXiv ids only |
| Wordmark | Space Grotesk (kept) | The NOVARA wordmark only, unchanged |

Why Spectral: it is a serif built for screens with a scholarly, slightly technical voice, it
reads well at 16–18 px in long passages, and its name happens to suit the signature idea. Paired
with Plex Sans, the two are clearly distinct: serif for what the field says, sans for what the
interface does.

**Scale** (from the classical typographic scale): 12.5 · 14 · 15 · 18 · 21 · 28 · 36 · 48 px.

- Atlas title 48/1.05 Spectral 500; landscape title 36/1.1; section headings 21–28 Spectral 500.
- Reading text 18/1.65 Spectral, measure at most 68 characters; Inspector abstract 16/1.6.
- Interface 15/1.5 Plex Sans; tables 14/1.45; metadata 12.5 (the floor, never smaller).
- Readout numbers 21 Plex Sans 500 with `font-variant-numeric: tabular-nums`, label 12.5 below.
- Sentence case everywhere; no tracked capitals except the wordmark.

**Dependency (later, for production only):** `@fontsource/spectral@5.3.0` (published
2026-07-19), self-hosted like the other fonts. Needs your approval before C4.2. The preview loads
Spectral from Google Fonts like the C1 prototype did, installing nothing.

---

## 6. Space, layout and components

- **Spacing:** 4 px base; steps 4, 8, 12, 16, 24, 32, 48, 64.
- **Alignment:** left-aligned throughout; text columns capped at 68 characters; the Atlas on a
  12-column grid up to 1200 px.
- **Surfaces before borders, borders before shadows.** The page is `ground`; content sits on
  `plate`; only floating layers are `raised` and carry a shadow.
- **Radius by role, not one radius everywhere:** 2 px for data marks, 6 px for controls, 10 px
  for floating panels, full for chips. Lists and registers have no radius: rows and hairlines.
- **No card grids.** The Atlas is a register (one row per landscape); themes are a list with
  proportional bars, not tiles.
- **Components restyled, not reinvented:** button (primary teal, secondary outline, ghost),
  text field with a visible label, chips, lens tabs, readout, signature, theme key, provenance
  chip, notice, skeleton, Inspector, dialog, command palette.
- **States:** hover is a tonal step (ink at 4–6%), never a lift or a shadow. Focus is a 2 px teal
  ring with a 2 px offset, always visible. Selected is gold (a ring on marks, a 2 px gold rule
  on list rows). Disabled keeps its label legible and says why nearby.
- **Loading:** skeletons with the final layout's shapes (no layout shift); a signature-shaped
  skeleton for landscape rows. Polite status text for screen readers.
- **Copy:** keep the project's plain, honest sentences. Remove eyebrows; name things by what
  they are ("Stored landscapes", "Builds paused").

---

## 7. Navigation and the app shell

- **App bar:** wordmark, then a breadcrumb (`NOVARA / rag`) set in Spectral for the topic; on
  the right, Jump to (Ctrl K), the builds status, the theme switch. Plate-coloured with a hairline
  rule; 52 px high; no shadow.
- **Builds paused** becomes a quiet status chip with a gold dot and a plain word, linking to
  Status. Not a warning banner: paused is the normal state of Development Mode.
- **Workspace header:** landscape title (Spectral 36); the readout line (papers, read, themes,
  span, version); the signature; then the lens tabs. Tabs are text with a 2 px teal underline on
  the current one, icons kept at 16 px.
- **Legend rail** becomes the **theme key:** numbered swatches, the full fallback title wrapped
  to two lines, and a small proportional bar with the paper count. Filters sit below it.
- **Inspector:** unchanged behaviour (right pane at 1100 px and up, overlay below, bottom sheet
  under 720 px); restyled as a `raised` panel with Spectral for the abstract.

---

## 8. Research map treatment (Map lens, C7)

- **Canvas:** `plate` with a faint graticule (a few concentric rings and meridians at 6–7% ink),
  like a star chart. Replaces the C1 dot grid.
- **Papers:** circles filled with the theme colour, with a 1.5 px ring in the plate colour so
  overlapping nodes stay separate. Constant size (no citation data).
- **Concepts:** the approved shape grammar (method diamond, technique hexagon, task triangle,
  dataset square) in a neutral concept colour, sized by mentions within the landscape.
- **Edges:** hairlines at about 18% ink; derived co-occurrence links dashed.
- **Hover:** the node's neighbourhood stays; everything else fades to 25% in 180 ms.
- **Selection:** a 2 px gold ring and a soft gold halo, the only glow in the product.
- **Theme focus** (from the theme key): a faint hull tinted in the theme colour behind its papers.
- **Labels:** concept labels for the most-mentioned concepts only; paper titles on hover and
  focus. A scale note under the canvas ("40 papers, 31 of 126 concepts shown").
- **Layout:** fcose, seeded and run once per version, then frozen, as planned in C7.
- **Equivalents:** the theme list, matrix and paper table remain the accessible source of truth;
  under 720 px the map is replaced by the theme list, as approved.

---

## 9. Charts and data visualisation

- **Hand-built SVG**, no chart library (as planned). Every chart has a text equivalent.
- **Direct labels over legends** wherever space allows; a number always accompanies a colour.
- **Grid lines** at 6–8% ink; axis text 12.5 px `faint`; numbers in tabular figures.
- **No pies, 3D, gradients or dual axes.** Proportions are horizontal bars; time is a horizontal
  axis.
- **Theme strip** (Overview): one bar divided by theme in proportion to paper counts, numbered
  segments, labels below.
- **Timeline** (C8): papers per year stacked by theme, with the required note that the ranking
  favours recent work, so the chart is not the field's output.
- **Score breakdown** (Papers, Inspector): a segmented bar of the four ranking signals, each
  labelled with its value.
- **Honest empties:** an empty cell or year reads "not seen in these 40 papers", never "gap".

---

## 10. Light and dark themes

- Both are designed, not inverted: separate grounds, a slightly brighter dark theme set, retuned
  evidence tints, and shadows only where something floats (in dark, shadows are replaced by a
  lighter `raised` surface and a hairline).
- The token architecture stays as it is: CSS variables on `:root`, a dark block under
  `prefers-color-scheme` guarded by `:not([data-theme="light"])`, and `[data-theme="dark"]`;
  Tailwind maps names, not colours. Only values change, plus a few new names (`ground`, `plate`,
  `raised`, `nova-ink`, `graticule`).
- **Motion tokens:** 120 ms hover, 180 ms selection and fades, 240 ms panels, one ease
  (`cubic-bezier(0.2, 0.7, 0.2, 1)`), opacity and transform only.
- **The one orchestrated moment:** when a landscape opens, its signature "exposes" left to right
  over 700 ms, like a plate developing. Nothing else animates on load. With
  `prefers-reduced-motion`, everything is immediate.

---

## 11. Desktop and mobile

| Width | Atlas | Workspace |
|---|---|---|
| ≥ 1100 px | Register with signatures; search beside its button | Theme key, lens canvas and Inspector as three panes |
| 720–1100 px | Same register, narrower readout | Theme key and canvas; Inspector as an overlay |
| < 720 px | One column; search and button stacked; each row: title, readout on two lines, full-width signature | Title 28 px; readout as a 3 × 2 grid; lens tabs scroll horizontally with the current tab kept in view; theme key and Inspector as bottom sheets; theme list instead of the map |

Targets: touch targets at least 44 px on phones; no horizontal page scroll at 360 px; the
signature keeps one line per paper down to 320 px (lines narrow, never merge).

---

## 12. How the Atlas and the workspace will look

### Atlas, desktop

```
NOVARA                                          Jump to  Ctrl K   ● Builds paused   ◐
──────────────────────────────────────────────────────────────────────────────────────

  Maps of research fields,                                   ·  ╭───────╮  ·
  from cited evidence                                     ·   ╭─┼───────┼─╮      (faint
                                                             │ │   ✦   │ │       graticule,
  Open a stored landscape, or name a topic to map.           ╰─┼───────┼─╯       right edge)
                                                               ╰───────╯
  Research topic
  ┌──────────────────────────────────────────────────────┐  ┌────────────────┐
  │  retrieval-augmented generation                      │  │ Map this topic │
  └──────────────────────────────────────────────────────┘  └────────────────┘
  New landscapes are paused. Stored landscapes open as usual.

  Stored landscapes                                                     4 landscapes
  ──────────────────────────────────────────────────────────────────────────────────
  rag                                40         7        2022–2026      Version 2
                                     papers     themes   span           23 Nov 2026
  ▕ |      ||||||||||   ||||||||||||||   |||||||||||||||||                         ▏
   2022    2024         2025             2026
  ──────────────────────────────────────────────────────────────────────────────────
  hyperspectral image fusion         40         6        2013–2026      Version 1
  ▕| |  | |  ||  ||  ||||  ||  ||||||  |||||||  |||||||  ||||||                    ▏
  ──────────────────────────────────────────────────────────────────────────────────
  text-to-motion diffusion model     6          2        2023–2026      Version 1
  ▕ ||          |          |          ||        Small landscape: 6 papers          ▏
```

Each `|` is one real paper, coloured by its theme. The whole row is one link.

### Workspace, desktop (rag, Overview lens, a paper selected)

```
NOVARA / rag                                    Jump to  Ctrl K   ● Builds paused   ◐
──────────────────────────────────────────────────────────────────────────────────────
  rag
  40 papers │ 39 read │ 7 themes │ 2022–2026 │ Version 2
  ▕ |      ||||||||||   ||||||||||||||   |||||||||||||||||▏   ← choose a year to filter
  Overview   Map   Themes   Timeline   Matrix   Papers   Open problems   Coverage
  ────────
┌──────────────────┬───────────────────────────────────────────┬────────────────────┐
│ Theme key        │ Overview                                  │ Paper  2602.18734  │
│ ■1 retrieval-    │                                           │ Rethinking         │
│   augmented gen… │ This landscape of rag covers 40 selected  │ Retrieval-Augmented│
│   GraphRAG  ▇▇12 │ papers published from 2022 to 2026        │ Generation as a    │
│ ■2 … in-context  │ ⁽2602.18734⁾. Theme 1, retrieval-augmented│ Cooperative…       │
│   learning  ▇▇11 │ generation & GraphRAG, groups 12 papers…  │                    │
│ ■3 … BM25    ▇ 5 │   (Spectral 18/1.65, 68 characters)       │ Method   ✓ 1 quote │
│ …                │                                           │ Problem  ✓ 1 quote │
│                  │ Themes by size                            │ ┌────────────────┐ │
│ Filters          │ [ 1 ████████ | 2 ███████ | 3 ███ |4 ██|…] │ │abstract with   │ │
│ Year: any        │                                           │ │highlighted     │ │
│                  │ Template overview: no model-written text  │ │evidence spans  │ │
└──────────────────┴───────────────────────────────────────────┴────────────────────┘
```

### Phone, 390 px

```
NOVARA            ⌕  ●  ◐
───────────────────────────
rag
40 papers   39 read   7 themes
2022–2026   Version 2
▕ |   |||||| |||||||| ||||||▏
Overview  Map  Themes  Time›
───────────────────────────
This landscape of rag covers
40 selected papers…
[ Theme key ]   (bottom sheet)
```

The preview (section 13) shows these screens at high fidelity with the real data.

---

## 13. Checkpoint C4.1: plan

### Scope

A high-fidelity, clickable preview of the redesigned **Atlas** and **Landscape Workspace**,
isolated from production, with a small style sheet of tokens and components.

### Where it lives

`design/c4.1-preview/` (untracked, like `design/c1-prototype/`): `index.html`, `preview.css`,
`preview.js`, and a copy of the C1 data export (`novara-data.json`, read-only, exported from the
local API on 2026-11-27; the landscapes have not changed since). Optionally also published as a
private claude.ai artifact so you can open it on a phone (your choice, D5).

### Screens

1. **Style sheet:** palette in both themes with contrast figures, type scale, spacing, buttons,
   field, chips, tabs, focus, hover and selected states, skeletons, notices.
2. **Atlas:** default; filtering as you type; no match; paused notice; loading skeleton; the
   small-landscape row.
3. **Workspace header** with the readout and the interactive signature (hover a paper, choose a
   year).
4. **Overview lens** with the real template overview, citation markers and the theme strip.
5. **Map lens** with the real rag graph: graticule, shapes, hover, theme focus, gold selection.
6. **Inspector** open on a real paper with its evidence spans highlighted.
7. **Small landscape** (text-to-motion diffusion model, 6 papers).

All in light and dark, at desktop and at a 390 px phone frame, with a reduced-motion toggle. A
control bar (like C1's) switches screen, theme, viewport and motion.

### Honesty rules

- Real data everywhere it exists: topics, counts, years, themes and their fallback titles,
  template overviews, graph, papers, evidence spans.
- Anything invented to show a state (a hover caption in a static frame, the rate-limited notice,
  a loading skeleton) carries a visible **Illustrative** label.
- No model-written theme names or overviews are shown, even as examples.
- The preview never calls the API and makes no model request.

### Tools and network

- Spectral and Plex from Google Fonts, and Cytoscape 3.35.0 with fcose 2.2.0 from cdnjs (the
  versions production already pins), as in C1. Nothing installed, so it needs an internet
  connection to render fonts and the map.
- Checked with the Playwright MCP (screenshots at 1440 and 390 px in both themes) and the
  contrast script; the frontend-design self-critique and UI UX Pro Max's pre-delivery checklist
  are applied and reported.

### Acceptance

- You approve the preview explicitly, or ask for changes, which are made in the preview.
- Every text colour pair meets 4.5:1 and every theme colour 3:1 in both themes, with the figures
  shown on the style sheet.
- No horizontal scroll at 390 px; visible focus on every control; reduced motion removes all
  animation.
- Restrictions held: no change to `frontend/`, the backend, the API or the database; nothing
  installed; nothing committed; Development Mode unchanged.

### After approval (not part of C4.1)

**C4.2, apply to production** (separate approval): swap the token values and add the new names
in `tokens.css` and `index.css`; add `@fontsource/spectral@5.3.0`; restyle the app shell, Atlas,
Build and Status pages and the workspace frame; update tests and Playwright expectations;
`make check-all` and the reviewers. C5 then builds the Inspector directly in the new system.

### Order of work

1. Style sheet and tokens in the preview, checked for contrast.
2. Atlas screens.
3. Workspace header, signature and Overview.
4. Map lens and Inspector.
5. Phone frames, dark theme pass, reduced motion.
6. Screenshots, self-critique, checklist report; then your review.

---

## 14. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | Approve the "Observatory plate" direction (sections 3–11) | Approve, or name what to change |
| D2 | Spectral as the display and reading face (production dependency `@fontsource/spectral@5.3.0` at C4.2) | Approve |
| D3 | The six extra skills from UI UX Pro Max | Remove them (command in section 1) |
| D4 | The Atlas signature needs years and themes, which `/api/topics` lacks. Production options: fetch each landscape document lazily per visible row (4 GETs, about 120 KB each, cached), or a small summary field on `/api/topics` later (backend track) | Lazy GETs now; revisit when there are many landscapes |
| D5 | Where the preview lives | Local `design/c4.1-preview/`, plus a private artifact copy for phone review |
| D6 | C4 is built but uncommitted on `phase-8-c4-atlas` | Commit and merge C4 before C4.1 so the redesign starts from a clean base (your call) |
