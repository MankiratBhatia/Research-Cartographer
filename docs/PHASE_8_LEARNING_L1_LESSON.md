# NOVARA learning redesign, L1: the lesson page (record)

Built 2026-12-05 on branch `phase-8-l1-lesson`, from the approved plan
`docs/PHASE_8_LEARNING_L1_PLAN.md` (owner approval "Approve L1"; decisions D1–D3 below). Zero
spend: no language model wrote or read anything in this step.

## What was built

| Step | Result |
|---|---|
| L1.1 primer schema | `app/learn/primer.py`: optional `idea`, `explain` (1–5 paragraphs per level), `diagram` (2–5 columns, 1–3 boxes each, at most 8 boxes, four tones), `models` (from a fixed list) and `try_queries` (at most 4, each at most 120 characters, no repeats). All plain text; `idea` and `explain` refuse any arXiv id, so the primer still cannot cite a paper. Refusals name the entry. |
| L1.2 try-it | `app/learn/tryit.py` (pure, `try_v1`): for each question, the top 5 of the course's papers that have an abstract (title + abstract) by BM25 (k1 1.5, b 0.75), by the embedder (unit vectors, dot product) and by reciprocal rank fusion of the two complete rankings (k = 60); ties break on paper id. `app/pipeline/course.py` embeds only when a lesson has questions, reusing `paper_embeddings` through `embed_papers`. The re-run key gains `try` (version, embedding model, top, k, k1, b). All model work runs before the build's first write, so SQLite's write lock is never held while the embedder works; a model that cannot be loaded is a `CourseError`. `make course` keeps the hub offline. |
| L1.3 contract | `LessonDTO` gains `idea`, `diagram`, `models`, `try_it` and `LevelDTO.explain`; `docs/api/openapi.json` and `schema.gen.ts` regenerated. A stored course of the older shape fails validation and is rebuilt (B0's rule); no separate document version was added. |
| L1.4 content | `data/primers/rag.yaml` version 2: the retrieval lesson (lesson 7) has every new field, drafted with an AI assistant from the L1 design preview (`design/l1-lesson/`) with every claim about a paper removed. `reviewed: false` stays. |
| L1.5 database | `data/app.db` backed up (`data/app.db.backup-2026-12-05-pre-l1`, listed in `docs/DEVELOPMENT_MODE.md`); the four courses rebuilt as version 2, `rag` once more as version 3 after review; the course recordings re-recorded (GET only, loopback). |
| L1.6 type and colour (D1) | Newsreader (reading, headings) and Instrument Sans (interface) replace IBM Plex Sans app-wide, self-hosted from `@fontsource-variable/*` 5.3.0 (OFL); IBM Plex Mono stays. The L1 palette replaces the old one in light and dark; `--first` / `--second` (and their soft tints) mark the two searches. Theme colours t1–t8 are unchanged until L7. |
| L1.7 page | `LessonView` in this order: header and level switch, "On this page" (lessons with at least four sections), the idea and explanation, background, the diagram (`FlowDiagram`, one image named by its description), the models (`HybridWalkthrough`, `RankFusion`: made-up pages, predict first, k from 1 to 100), "Try it on this course's papers" (`TryIt`: question chips, shared count, three lists, tabs on a phone), "What the papers say" grouped by role (`groupByRole`) with numbers set apart and a warning on results, the check question, and where the text comes from. A lesson without the new fields renders as before. |
| L1.8 checks | `make check-all` and `make frontend-e2e` pass (counts in the PR). `e2e/lesson.spec.ts`: lesson 7 at 1440, 1024, 768 and 390 px, light and dark, axe, no sideways scroll, no text under 13 px in the lesson or the lesson path, the "On this page" link, the two fonts. |

## Labels on the page

| Part | Label | Why |
|---|---|---|
| Idea, explanation, background, check | General background | primer text, not research evidence |
| Diagram | General background | **Deviation from the plan** (which said "About NOVARA"): the diagram shows how hybrid retrieval works in general, not how NOVARA works, so "About NOVARA" would mislead. |
| Models | Example (and General background for the formula) | made-up pages and ranks; the merged lists are computed |
| Try it | About NOVARA | computed by NOVARA; the page says it shows how the searches differ, not which is better, because nobody has judged relevance |
| Quotes | Research | verbatim abstract sentences, as before |

## Reviews

- **Security and reliability:** pass with notes. Fixed: the embedder ran inside the course's open
  write transaction (now before the first write; tested by the order of encodes and flushes), and
  an unloadable model surfaced as a raw error (now `CourseError`, tested; `make course` sets
  `HF_HUB_OFFLINE=1`).
- **Invariants:** changes required, all fixed:
  - the rag explanation said "the papers quoted on this page show the range" (a claim about papers), now rewritten;
  - text under 13 px in the check question and the lesson path, now raised to 13 px and checked in the browser;
  - "On this page" was missing, now built and tested;
  - the try-it settings joined the re-run key only through `TRY_VERSION`, so top, k, k1 and b are now in it, each tested to force a rebuild;
  - the try-it wording now says "papers that have an abstract";
  - contrast for the diagram tints was added to `contrast.test.ts`;
  - the primer's literals are pinned to the DTO's.

  Left as is:
  - numpy is allowed for all of `app/learn` in the layering test, though only `tryit.py` uses it;
  - the diagram label deviation (above).

## Not in L1

- Two papers side by side and the common misreading (D2: wait for B1, which needs its own approval).
- New lesson content for the other lessons and topics: their primers have none of the new fields yet.
- The shell, the workspace frame and the other lenses still have text under 13 px; they are
  redesigned in later steps.
- The benchmark (after the design work, as the owner asked).
