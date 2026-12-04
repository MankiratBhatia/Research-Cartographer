# NOVARA redesign, checkpoint R3.1: learning layer

> **Outcome (recorded 2026-12-04):** after reviewing it on 2026-12-03 the owner still could not
> understand the concepts from papers and themes alone. That led to R3.2
> (`docs/PHASE_8_REDESIGN_R3_2_LEARNING_ARCHITECTURE.md`, approved), whose decisions replace
> R3.1-3 to R3.1-6, and to B0 (merged). The paid tiers proposed here were not approved.

Date: 2026-12-03. Status: **built in the preview and verified, awaiting the owner's decisions.**
This follows the owner's review of R3. The owner wants NOVARA to help users *understand* AI
concepts through properly summarised paper content, with a guided, easy-to-follow flow like
Trace's.

Scope:

- Only `design/r3-preview/` changed (untracked).
- No change to `frontend/`, the backend, the API or the database.
- Nothing installed, no model request, nothing committed.

---

## 1. What R3 is, and what changed

**R3 is a design preview, not the application.** It is plain HTML and JavaScript that reads a
copy of the stored data. The production app in `frontend/` is still the C3/C4 version. If the
direction is approved, R4 plans and R5+ build the real React app to match the preview, so the
preview shows how the app *would* look and behave, and it can still change.

**Why R3 did not feel like a learning tool.** R1 classed Trace's learning layer (story mode,
primer, glossary, quiz) as "off NOVARA's mission". R2 and R3 therefore framed NOVARA as an
evidence-auditing tool, and that was a wrong call against what the owner wants. The summaries
already exist: for each of the 124 usable papers, a model wrote the problem, approach,
contributions, limitations and novelty claim from the abstract, and NOVARA checked each sentence
against the abstract. But R3 showed them inside an audit table (the grounding ledger), not as
something to read and learn from.

## 2. What R3.1 adds (zero spend, built and running)

Open http://127.0.0.1:5173/ (served from `design/r3-preview/`, see its README).

| Feature | What the user gets | Built from |
|---|---|---|
| **Guided tour** (new default view of every landscape, first item in the rail, key `0`) | A step-by-step story of the field, like Trace's story mode but for a whole field. The steps are: what this map covers (size, years, what paper roles mean, how to read the tour), the surveys, then one step per theme, how the field developed, its building blocks, what is still open, a short quiz, and where to read next. Each step has a sticky visual on the right: the year strip, the theme strip, a map focused on the theme, year columns, concept bars or the quiz score. A progress bar, step groups, Back/Next, and progress kept in this browser. | Themes, papers, timeline, graph, open problems, insights |
| **Paper brief** (the Inspector opens on it; it heads every paper page) | A readable summary: what kind of paper it is, The problem, Their approach, What it adds, What they say is new, Limits they state, Key terms. Each sentence has a "Quote" button that shows the supporting words in the abstract. The audit view moves to an **Evidence** tab, beside **Connections**. | Grounded insight fields |
| **Linked terms** | Inside every summary, terms on the map are underlined. Clicking one opens its explanation in the Inspector, the way Trace underlines glossary terms. | Concept labels matched in the text (whole words, longest first, first occurrence) |
| **Concept explanation, "What it is, from the papers"** | For 51 of the 83 displayed concepts, a paper on the map introduces the concept, and its one-line description is shown with its quote. For 23 others (often the broadest terms, such as the topic itself), the panel shows the problems that papers using the concept work on, labelled as context, not a definition. For the last 9 there is no grounded sentence, and the panel says so. | `INTRODUCES` edges and method summaries |
| **Theme steps** | For each theme: what its papers work on (their stated problems, quoted), the terms you will meet, the methods introduced there, and the paper to read first with its brief. | Theme membership and insights |
| **Quiz** (3–4 questions per landscape) | Which theme a paper belongs to, which paper introduces a method, which paper stated a limitation, and what kind of thing a concept is. Answers are checked instantly, with an explanation and a link to the source. The questions are built by fixed rules, so they never assert anything the data does not hold. | Stored data only |
| **Reading list** | Each step says why it is there. One button saves the list to the Library, another compares the first two papers. | Existing rule |
| **Atlas** | The heading is now "Understand a research field, one step at a time." Every landscape gets a "Start the guided tour" button, which shows progress once begun. | — |

**Verified** (Playwright, headless, local origin only):

- All 49 tour steps across the four landscapes render without errors at 1440 px.
- The same 49 steps have no sideways scroll at 390 px, in dark mode.
- 67 earlier routes still pass at 1440 px.
- 0 console errors or warnings.
- Every request stayed on 127.0.0.1.

## 3. What zero spend cannot do, and what would

The tour makes the existing summaries easy to follow. It **cannot explain a concept that no
paper defines**. On the rag map, "retrieval-augmented generation" itself gets only context
sentences, because NOVARA stores no definitions and the theme names are rule-built. This is the
main gap between today's NOVARA and Trace's learning layer. It closes in three tiers:

| Tier | Adds | What it takes | Cost evidence |
|---|---|---|---|
| **A. Use what is built** | Model-written theme names and descriptions, and a narrated overview, all cited. This code (Phase 6, prompts `label_v1` and `overview_v1`) has never run against a real model. | A paid landscape build per topic: lift Development Mode for those runs only. No new code. | Landscape stage worst case **₹6.09 per topic** (Phase 6 evaluation); 4 topics ≤ about ₹25 |
| **B. New: grounded explanations** | (1) A plain-language explainer per concept, built only from the sentences of papers on the map, each sentence citing its source, with the same rule as today: an ungrounded sentence is dropped. (2) A "Why it matters" paragraph per theme step. (3) Model-written quiz questions with checked answers. | A new prompt version and a new backend stage that verifies each explainer sentence against its cited paper sentences. Needs a plan deviation, a schema change (an `explanations` table), API fields and evaluation. Roughly a Phase 5/6-sized step. | Not yet measured. It would be measured on one landscape first under a small cap (as Phase 4 did) before any wider run |
| **C. Full text** | Trace-level depth: method walkthroughs, equations, architecture, results. Abstracts hold only a few sentences, so summaries from them stay short. | A new ingestion phase: PDF download and parsing, text spans by page, re-extraction, larger prompts. arXiv politeness, storage and cost all grow. | Unknown; several times extraction's median of ₹3.40 per topic |

Never planned: answering from model knowledge without citations. Every shown sentence must stay
traceable to a paper; this is NOVARA's core promise and what makes it trustworthy for learning.

## 4. Other improvements found while building

- **Make the tour the landing view** (done in the preview). The eight analysis lenses stay one
  click away for readers who want to explore.
- **Phone:** the visual sits above the text, and the step label is hidden in the nav buttons. A
  production version should add swipe between steps.
- **Next, at zero spend:**
  - "Explain like a beginner" ordering: theme steps from the most surveyed to the most
    specialised.
  - A per-term "seen in N papers" mini timeline.
  - Saving quiz progress in the Library.

## 5. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| R3.1-1 | Change NOVARA's purpose to *learning a field* (guided tour first, the analysis lenses second); record it as a plan deviation | Approve |
| R3.1-2 | Accept the zero-spend learning layer (tour, briefs, linked terms, concept explanation from the papers, quiz) as the target for R4/R5 | Approve |
| R3.1-3 | Tier A: approve a small paid run (≤ ₹25) to build model-written theme names and overviews for the four stored landscapes, so the preview can show real model text | Approve when convenient; the decision is yours (Development Mode) |
| R3.1-4 | Tier B, grounded concept explainers: plan it as a new backend step after the frontend rebuild, with its own evaluation and spending cap | Approve as planned work; no spend until its own approval |
| R3.1-5 | Tier C, full-text ingestion: defer until A and B show their value | Defer |
| R3.1-6 | Then start R4 with this direction | Approve |
