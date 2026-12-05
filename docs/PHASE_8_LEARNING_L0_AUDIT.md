# NOVARA learning redesign, L0: audit, comparison with Trace, and the plan

Date: 2026-12-05. Status: **proposal, awaiting the owner's approval**. Nothing here changes
production code, adds a dependency or spends money.

The owner's request: redesign NOVARA one section at a time, designing each section completely
before building it; start with the learning experience, which "feels not understandable, there
are no proper explanations, no visuals"; aim for a learning experience as good as or better than
Trace Research Paper Studio; and have solid, honest retrieval numbers to show. Design guidance:
taste-skill (visual direction) and fontpool (typography).

This document is step L0. Step L1 (the lesson page) is designed in full in
`design/l1-lesson/` (open `index.html`; it works offline).

## 1. What NOVARA has today

| Part | State | Where |
|---|---|---|
| Pipeline | search → rank → extract → graph → landscape, deterministic, checkpointed | Phases 1–7 |
| API | landscapes, jobs, papers, topics, health; RFC 7807 errors; Development Mode refuses new builds | Phase 7 |
| Atlas | statement, search, featured plate, register, open problems across maps, your work | R5.3, PR #17 open |
| Learn lens | a course per landscape (rag: 11 lessons, 3 levels each); each level is one or two background lines plus four verbatim abstract sentences with a role; one check question per lesson; progress kept in the browser | R5.2 |
| Course data (B0) | a hand-ordered primer (lesson order, background lines, examples, check questions; AI-drafted, `reviewed: false`) plus abstract sentences ranked by BM25 per lesson and level, each with its paper, offsets and role | `make course` |
| Explanations (B1) | **not built**: Haiku-written explanations, checked sentence by sentence against the quotes; needs the owner's approval and a budget | planned |
| Tour, Map, Library | placeholders | R5.5, R5.6, R5.9 |

## 2. Weak points, most important first

1. **No explanation.** A lesson is a heading, one background line and four quotes. A newcomer
   gets facts without the connecting idea. This is the main reason the Learn lens does not teach.
2. **No visuals of the idea.** The charts we have (signature strip, theme bars) describe the
   landscape, not the concept. Nothing shows how keyword and meaning search differ.
3. **Quotes have no context, and keyword picking shows.** One sentence lifted from an abstract,
   with no surrounding text and no reason it was chosen. Two examples in the rag retrieval lesson:
   LIGER (2411.18814) is a hybrid of *generative* and dense retrieval, not of keyword and dense,
   yet BM25 picked it for "hybrid"; and "Dense retrieval alone and a simple lexical--dense fusion
   both underperform BM25" (2609.34776) is a finding, but the role rules call it a mechanism.
   Showing the quote in its abstract (L1, L3) and labelling roles as NOVARA's (L1) make such
   misses visible; better selection is a later course-builder change.
4. **Nothing to do.** One multiple-choice question per lesson. No "predict first", no
   experiment, no misreading to correct, nothing that uses the papers as data.
5. **Disagreement is hidden.** The rag retrieval lesson holds two papers that disagree (one finds
   dense and fused retrieval below BM25, one finds hybrid comparable), shown as unrelated quotes.
6. **Numbers in quotes are invisible.** "0.929 Recall and 0.871 nDCG" sits in running text with
   no hint that it is a result, or that results from different papers cannot be compared.
7. **The retrieval behind the course is invisible.** NOVARA ranks 1,971 sentences with BM25 to
   choose the quotes, and ranks papers with BM25 plus embeddings, but the learner never sees it,
   and we have no published retrieval figure to point to.
8. **Visual design.** IBM Plex Sans is a common default; tracked capital eyebrows and 600/700
   weights run against taste-skill; theme colour t4 is violet, which taste-skill rules out for
   interface colour; the reading column has no typographic voice.
9. **Course text is unreviewed.** Every primer line is AI-drafted with `reviewed: false`. The
   page says so, but nothing has been reviewed yet.

## 3. Comparison with Trace Research Paper Studio

Trace reads **one paper in full** (PDF, page-numbered quotes). NOVARA reads **a field** (dozens
to hundreds of abstracts). They are different products. Trace's study tools still show what a
strong learning experience has.

| | Trace | NOVARA today | NOVARA after this track |
|---|---|---|---|
| Unit of study | one paper, full text | a field, abstracts only | a field, abstracts only (full text stays deferred, option C) |
| Claim check | each quote found by `pdftotext` on its page (their example: 75/75) | each quote equal to `abstract[start:end]` (**209/209** across 4 courses, checked 2026-12-05) | same, plus the quote shown in its abstract |
| Explanations | model-written, tied to evidence | none | B1: model-written, each sentence checked against the quotes it cites (needs approval) |
| Visuals | the paper's own figures, a visual story | landscape charts only | one concept diagram per lesson, plus small interactive models |
| Interactive | formula sliders with "predict first", derivation steps, quiz, explain-it-back, spaced review, practice exam | one question per lesson | predict-first models, misreadings, papers that disagree, retrieval you can try, a question with the reason |
| Retrieval | keyword claim search, concept match by name; no retrieval figures | BM25 sentence ranking, hybrid paper ranking; no published figures | figures on a public benchmark (proposed, section 5) plus a live demonstration on the field |
| Breadth | one paper | many papers: themes, open problems, timeline, agreement and disagreement | same, made visible in lessons |
| Exports, TTS, timer | yes | no | not in this track (later, if wanted) |

Where NOVARA can be better: **many papers at once**. A lesson can show where papers agree,
where they disagree, and what they measured, and can let the learner run the same retrieval the
field writes about over the field's own abstracts. Trace cannot do that from one PDF.

Where Trace is ahead and we should catch up: explanations, interaction depth, and practice over
time (spaced review).

## 4. Numbers we can show today, with their evidence level

Use each number with its level; never drop the level. "Other papers" means a public dataset, not
our topics.

| Claim | Figure | Evidence level | Source |
|---|---|---|---|
| Course quotes are verbatim | 209 of 209 quotes equal their abstract at the stored offsets (4 courses, 139 papers) | mechanical check, complete | checked 2026-12-05 against `data/app.db` |
| Course retrieval scale (rag) | 1,971 abstract sentences from 262 papers ranked for 11 lessons × 3 levels | count | `course-rag.json` coverage |
| Extraction groundedness | 0.921 (0.907–0.934); target 0.95 **missed** | provisional, our topics | `docs/PHASE_4_CLOSEOUT.md` |
| Extraction precision | method_name 0.659, datasets 0.580, metric names 0.515, tasks 0.441 | verified on other papers (SciREX) | Phase 4 |
| Extraction cost and speed | median ₹3.40 per topic (max ₹4.36); 40 papers in p50 31.6 s, p95 43.7 s; 15 of 15 re-runs sent 0 requests | measured | Phase 4 |
| Concept merging | precision 0.884 (0.828–0.929) at recall 0.027 | verified on other papers (SciCo test, scored once) | Phase 5 |
| Ranking | precision@40 about 0.94–0.96 on 2 gold topics; gain over arXiv order **not demonstrated** | provisional | Phase 3 |
| Keyword vs meaning differ | on 4 queries over the rag pool, BM25 and bge-small share 0–3 of their top 5 | demonstration, not an evaluation | computed 2026-12-05 |

What is **not** measured and must not be claimed: explanation accuracy (B1 is not built),
theme quality, overview accuracy, learning outcomes, retrieval quality on our topics.

## 5. A retrieval figure worth putting on a résumé (proposed, zero spend)

The owner asked for "solid evidence and numbers of retrieval". The honest way is a public
benchmark with human relevance judgements, run with **NOVARA's own retrievers**:

- Data: BEIR SciFact (scientific claims against abstracts; human judgements) and, if wanted,
  NFCorpus or TREC-COVID. Downloaded once, offline after that.
- Systems: NOVARA's BM25 (`app/ml/bm25.py`), its embedder (`bge-small-en-v1.5`) and RRF (k = 60),
  exactly as the course and the ranker use them.
- Metrics: nDCG@10 and Recall@100, with bootstrap intervals; published BM25 baselines on the same
  data as a sanity check of our BM25.
- Level: "verified on other papers", like SciREX and SciCo. Zero LLM spend.
- Needs the owner's approval: a dataset download (network) and a new evaluation module
  (`eval-engineer`), pre-registered before the run.

That yields a sentence such as "hybrid retrieval in NOVARA reaches nDCG@10 X on SciFact, against
Y for BM25 alone", with no number known until it is run.

## 6. The plan: one section at a time

Each step is designed completely (copy, layout, states, phone), approved, then built and tested,
then merged, before the next starts.

| Step | Section | Backend needed | Spend |
|---|---|---|---|
| **L1** | **Lesson page** (this proposal): idea, explanation, concept diagram, interactive model, try it on the papers, research grouped by role with context, papers that disagree, misreading, check | course data gains per-lesson diagram, model and misreading fields (hand-written, reviewed); try-it results precomputed by `make course` | zero (the explanation block stays a labelled placeholder until B1) |
| L2 | Course path: lesson order as a map of prerequisites, progress, levels | none | zero |
| L3 | Evidence in context: a quote opens in its abstract, with its role and why it was chosen | none (abstracts already served by `/api/papers`) | zero |
| L4 | Practice: a question per level, predict-first, misreadings, spaced review kept in the browser | course data gains questions | zero |
| L5 | Retrieval lab and figures: the benchmark from section 5, and a page that shows it | an evaluation module; possibly a read-only search endpoint | zero, needs approval |
| L6 | B1 explanations, written by Haiku and checked sentence by sentence | B1 | paid, ≤ ₹10 on rag first, needs approval |
| L7 | Type and colour across the app (Atlas, shell) once L1's system is approved | none | zero |

## 7. Visual direction for L1 (taste-skill and fontpool)

- **Type** (fontpool method: job, query, licence, self-hosted):
  - reading and headings: **Newsreader** (variable, optical sizes; made for long reading on
    screen; OFL-1.1, `@fontsource-variable/newsreader` 5.3.0);
  - interface: **Instrument Sans** (variable; quiet, narrow, not a default; OFL-1.1,
    `@fontsource-variable/instrument-sans` 5.3.0);
  - ids and numbers: IBM Plex Mono (already in the app).
  - Three families, four files. Weights 400 and 500 only; headings 400 with slight negative
    tracking. Adopting them needs the owner's approval of two new dependencies (versions verified
    with `npm view`, 2026-12-05) and replaces the R4-6 choice of Plex Sans.
- **Colour:** warm paper neutrals; one accent (deep ink blue) for links and the current step;
  two data colours for keyword (ochre) and meaning (teal) used only in diagrams and results; no
  violet. Dark mode from the same tokens. Contrast: body 7:1 or better, meta 4.5:1 or better.
- **Layout:** course path on the left, a reading column of about 66 characters, notes in the
  margin on wide screens; one column under 1024 px; 16 px gutters on a phone; no sideways scroll.
- **A sixth label.** B1 text needs its own label ("Explanation", checked against the quotes it
  cites). In the preview it shows as "Sample explanation, not checked", with a dashed outline,
  because the preview's explanations are hand-written.
- **Checked in a browser** (2026-12-05, Playwright against `design/l1-lesson/`): 1440, 1024, 768
  and 390 px, light and dark; no sideways scroll at any width; no text under 13 px; all four
  fonts load from local files; no console errors. Fixed during the check: diagram labels that ran
  outside their boxes, and an unclear tag on merged results.
- **Rules kept:** sentence-case labels (no tracked capitals), nothing under 13 px, one radius
  family, one card recipe, no box inside a box, no fade-in on scroll, reduced motion respected,
  every block labelled with where its text comes from (the five labels).

## 8. Questions for the owner

Answered 2026-12-05: L1 design approved; new fonts approved (app-wide); benchmark to follow
once the design work is complete; B1 not yet decided. Details in
`docs/PHASE_8_LEARNING_L1_PLAN.md`, section 4.


1. Approve L1's design (the preview) as the target for the lesson page?
2. Approve Newsreader and Instrument Sans as new dependencies for L1?
3. Approve the retrieval benchmark (section 5): a SciFact download and a new offline evaluation?
4. B1 (paid, ≤ ₹10 on rag first) stays separate; decide whenever you are ready.
