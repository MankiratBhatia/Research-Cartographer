# Phase 8, learning step B0: deterministic concept courses

Date: 2026-12-03. Branch `phase-8-b0-learning` (from `main` at `08c3ecb`). Scope: step B0 of
`docs/PHASE_8_REDESIGN_R3_2_LEARNING_ARCHITECTURE.md` (R3.2 decision R3.2-4), approved by the
owner on 2026-12-03 ("Approve R3.2, start building B0"), with full primer content for `rag` and
short starter primers for the other three stored landscapes (owner's choice). Zero spend: no
model request, no network call, no new dependency, no new landscape. B1 (model-written
explanations) and Option C (full text) are not started.

## What exists

| Area | What B0 adds |
|---|---|
| Schema | Migration `0006`: `evidence_sentences` (one row per sentence of a stored abstract: `paper_id`, `idx`, `text`, `char_start`, `char_end`, `role`, `source_hash`, `index_version`; unique `(paper_id, idx)`; offsets checked; deleted with the paper) and `courses` (a topic's course as a JSON document: `version`, `is_current`, `primer_sha256`, `primer_reviewed`, `inputs`, `document`, `built_at`; unique `(topic_id, version)`; partial unique index `uq_courses_current_topic`). New enum `SentenceRole`. The downgrade drops both tables (courses are rebuilt at no cost) |
| `app/learn/` (pure) | `sentences.py`: splitter with exact offsets (`abstract[start:end] == text` always) and ordered role rules, versioned `split_v1/roles_v1`. `primer.py`: strict primer loader. `course.py`: evidence selection `select_v1`. `dto.py`: the course document (Pydantic only) |
| Primers | `data/primers/rag.yaml` (11 lessons, from the R3.2 demonstration's background, examples and checks only; research blocks are not copied), `transformers.yaml`, `hyperspectral-image-fusion.yaml`, `text-to-motion-diffusion-model.yaml` (4 lessons each). **All four were drafted by an AI assistant (Claude)** and say so (`ai_drafted: true`); all are `reviewed: false` until the owner has read and approved them. The course notice states both, so no reader takes primer text for research or for hand-written text. `.gitignore` now tracks `data/primers/` |
| Stage | `app/pipeline/course.py` `build_topic_course`: checks topic, primer and a current complete landscape before any write; indexes stale or missing abstracts; selects; stores index and course in one transaction with a reload self-check; writes `data/out/<slug>.course.json`. `load_course` reads only |
| CLI | `make course TOPIC="rag" [FORCE=1]` (`scripts/course.py`) |
| API | `GET /api/landscapes/{slug}/course` returns `CourseDTO`; `404 COURSE_NOT_FOUND`, `410 COURSE_UNAVAILABLE` (a stored document of an older shape). Read-only: the router never builds. The contract change is additive (614 lines, none removed); frontend types regenerated and the frontend's pinned error-code list extended |

## The rules

**Scope.** The topic's whole search pool (the `search` checkpoint of its latest completed job),
then the pools of the primer's `related_topics` (rag → dense-retrieval). A related topic that is
not stored is listed in `coverage.missing_topics`, not an error. Papers on the current landscape
are marked `on_map`; the others are still quoted.

**Roles** (`roles_v1`, first match wins): definition ("is a … method/framework/model…", "known
as", "defined as", "consists of") → limitation ("however", "struggles", "fails", "limited",
"challenging", "remains open"…) → result (a digit and an outcome word) → motivation (intent
phrases: "to address", "to improve", "emerged as", "enables", "promising", "widely adopted"…)
→ mechanism ("encode", "retrieve", "score", "rank"…) → other. Roles decide where a sentence is
shown, never what it claims; sentences are always shown verbatim.

**Selection** (`select_v1`): candidates contain a lesson term (whole word, plural `s`/`es`
allowed), are 40–450 characters long, and have a role the level accepts (beginner: definition,
motivation; intermediate: mechanism, definition; technical: result, limitation; a primer may
override per lesson). Ranked by BM25 over all in-scope sentences plus 0.5 per distinct term
matched; ties by paper id, then index. At most 4 per level, one per paper per level, no sentence
twice in a lesson. A searched level with fewer than 2 is a **gap**, listed in
`coverage.gaps`. Map concepts whose terms are not lesson terms get their own evidence when 3
sentences from 2 papers mention them (4 shown, the 24 best supported).

**Re-run key** (`courses.inputs`): primer sha256, index and selection versions (the
selection version also covers the shared BM25 tokenizer), landscape id and version, topic
text, scope and missing topics, and fingerprints of the pool ids, of every in-scope paper's
title, year and abstract, and of the map concepts' labels, kinds and terms: everything the
document shows. Equal inputs reuse the current course and store nothing; a current course
stored in an older shape is rebuilt; `FORCE=1` stores a new version. After the insert the
row is read back from the database and must equal the course built, else nothing is stored.

**Primer rules.** Plain text only; a term listed beside its own plural is refused (the
matcher already accepts plurals, and both forms would count one mention twice); related
topics must be slugs, distinct, and not the primer's own topic; a primer makes no research
claim and no claim about what is stored.

## Deviations from the R3.2 sketch (section 4.1 and 4.4)

| R3.2 sketch | B0 as built | Why |
|---|---|---|
| Sentences embedded with bge-small | No embeddings: term match, BM25 and roles | Deterministic, CPU-cheap, and the API never loads a model. Embeddings can come with B1 if recall needs them |
| `evidence_sentences.source`, `.embedding` | Not added; `source_hash` and `index_version` instead | Only abstracts exist; the hash makes re-indexing exact |
| Tables `curriculum_concepts`, `concept_prerequisites` | The curriculum lives in the primer (prerequisites checked acyclic at load) and in the stored course document | One versioned document is simpler to reload and serve; no query needs the edges as rows |
| Stage `learn_index` inside the orchestrator, checkpointed | A CLI stage with no job; the re-run key is stored on the course | It writes no paper, insight or graph row and sends no request: nothing to lease or resume. Wiring into the orchestrator can come with B1 |
| Gap when fewer than 3 sentences from 2 papers (per concept and level) | Per lesson level: fewer than 2 (from 2 papers, since one per paper). Per map concept: 3 sentences from 2 papers, as sketched | With 4 shown per level, a threshold of 3 marked many well-covered levels as gaps on the small topics |
| Role rules as sketched ("however", "struggle" under motivation) | Those words mean limitation; motivation needs an intent phrase | A test showed the stem rule made every sentence naming "retrieval-augmented generation" a motivation |

These are also plan deviations, now logged in `docs/IMPLEMENTATION_PLAN.md` Appendix A:
two tables beyond plan section 6.2, a new layer `app/learn` (`api → pipeline → {…, learn} →
storage`), an endpoint beyond plan 14.1, and curated primer text shown without a span (a
bounded exception to plan 16.2: labelled background, never research).

## Review

Both reviewers ran on the finished change.

- **security-reliability-reviewer: pass with notes.** It found three low issues, all fixed:
  - `IN` queries are now chunked.
  - The splitter's look-back is bounded, so splitting stays linear.
  - The out file is written atomically.
- **invariant-reviewer: changes required.** The blocking finding was that the rag primer
  made claims no span supports: who introduced RAG and when, what NOVARA stores, a check
  answer framed as "what the research says", and "the evidence below shows…". All were
  removed. The reviewer also asked who wrote the primers. An AI assistant drafted them, so
  the notice no longer says "hand-written" and a required `ai_drafted` field was added.
  Non-blocking findings fixed:
  - The re-run key now covers everything shown.
  - The reload check now reads the row back from the database.
  - The reuse path validates before it commits.
  - The pool tie-break gained `Job.id`.
  - `on_map` is described against the course's own landscape version.
  - Concepts left out for thin evidence are named in `coverage.concepts_without_evidence`.
  - Related topics are validated.
  - Plural duplicate terms are refused, and the primers were fixed to match.
  - The CLI catches `TopicError`.
  - The missing tests were added: each re-run trigger, an index-version bump, a stale
    stored shape, a failed reload, a missing pool, and tie-breaks.
- **Left open:**
  - Per-evidence `source_hash`. A later re-ingest can change an abstract, and the stored
    course's offsets then refer to the abstract as it was. The client should highlight
    inside the quoted sentence, not the live abstract.
  - The same tie-break in `JobRepository.latest_complete`, which is outside this change.

## Real-data dry run (on a copy of `data/app.db`)

Run on 2026-12-03 against a scratch copy migrated to `0006`; `data/app.db` itself was not
changed. No model request, no network.

| Topic | Papers in scope (with abstract) | Sentences | Lessons | Gaps | Map concepts with evidence | Time |
|---|---|---|---|---|---|---|
| rag (+ dense-retrieval) | 262 (262) | 1,971 | 11 | 1 | 10 | 1.0 s |
| transformers | 150 (150) | 1,121 | 4 | 1 | 9 | 0.4 s |
| hyperspectral-image-fusion | 52 (52) | 430 | 4 | 1 | 13 | 0.2 s |
| text-to-motion-diffusion-model | 6 (6) | 44 | 4 | 5 | 0 | 0.0 s |

What was read by eye (not measured): rag's selections are on topic after one primer fix
(the term "fine-tuning" pulled an object-detection sentence into "Why RAG exists"; it was
replaced by narrower terms). Role labels are imperfect, for example "challenging benchmarks"
counts as a limitation. text-to-motion has only 6 stored papers, so most of its levels are
gaps, which the course says instead of filling. **Quality of the selections is not measured.**

## Not done in B0

- No frontend screen reads the course yet (the R3 preview's Understand page is a static
  demonstration; wiring it to this API is frontend work with its own checkpoint).
- `data/app.db` holds no course: `make course` has not been run on it (back it up first).
- Primers are unreviewed; the course says so in its notice until `reviewed: true`.
- B1 and Option C need their own approvals (R3.2-5, R3.2-6).

## Checks

`make check` (ruff, mypy, 2,567 tests) and `npm run check` in `frontend/` (API types, tsc,
ESLint, Prettier, 148 Vitest tests, bundle check) pass. New tests: `test_learn_sentences.py`,
`test_learn_primer.py` (including every committed primer loads), `test_learn_course.py`,
`test_learn_layering.py`, `test_course_pipeline.py` (stage and endpoint on a migrated
database); `test_storage_schema.py` updated for the two tables.
