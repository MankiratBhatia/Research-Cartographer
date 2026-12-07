# NOVARA learning, step A4: curriculum and verification core (build plan)

Date: 2026-12-06. Status: **approved by the owner on 2026-12-07 ("Approve as recommended"; outcome
at the end of section 1). Nothing of A4 is implemented yet.**

Inputs:

- the A1 architecture (`docs/PHASE_8_LEARNING_COURSE_ARCHITECTURE.md`, approved);
- the course protocol (`docs/EVALUATION_PROTOCOL_COURSES.md`, approved in A2);
- the sources policy (`docs/SOURCES_POLICY.md`);
- plan section 29.3, row A4;
- the A3 record (`docs/PHASE_8_LEARNING_A3_SOURCES.md`; A3 closed without Wikipedia).

The scoring contract the protocol asks for at the start of A4 (CC1 to CC8) is a separate document,
`docs/PHASE_8_LEARNING_A4_CONTRACT.md`, so the evaluator can work from it without reading this
plan. Approving this plan approves the contract's first version (decision A4-2).

Spend: **₹0.** A4 sends no model request. Every model-side module is tested with the fixture
provider or the refusing stand-in, as plan section 29.3 requires.

---

## 0. The short version

1. **What A4 builds:** the machinery a course needs, with no course content:
   - the 14-part spine, a global concept library with prerequisite edges, typed lesson blocks;
   - the verifier (span, "adds nothing", no research in Teaching, copied wording, computed numbers,
     plain text, labels, spine coverage, prerequisite order);
   - the compute catalogue (every number in an example is computed by code);
   - hybrid retrieval over passages;
   - the course stage (one transaction, re-run key, reload self-check);
   - new read endpoints;
   - the four model-side modules (deep extraction, planner, lesson writer, checker), each with its
     deterministic fallback, tested on fixture replies only.
2. **What A4 does not build:**
   - the RAG course's lessons (A5);
   - the interface (A6);
   - any paid run (A7);
   - the orchestrator wiring for new topics (A8).
3. **One pipeline for both writers.** A lesson written in a development session (A5) and a lesson
   written by a model (A7, A8) go through the same loader, the same verifier and the same
   assembly. Only the writer identity differs.
4. **Two problems from A3 need decisions now:**
   - **No reference library.** Wikipedia is off, so nothing can be "Teaching · referenced", even
     with a paid checker. I propose allow-listed arXiv survey papers, already stored in full text,
     as reference sources (A4-3).
   - **Every A5 lesson would show "needs review".** With no checker run, every Teaching sentence is
     "standard", so every lesson goes over the 0.30 cap (protocol item 9). I propose a separate,
     visible state, "reference support not checked", instead (A4-4).
5. **One migration (`0008`)** with seven new tables and three small changes to existing ones
   (A4-5).

---

## 1. Approvals this plan asks for

| # | Decision | Recommendation |
|---|---|---|
| A4-1 | Start A4 as planned here (₹0; no network request; no paid run) | Approve |
| A4-2 | Fix the scoring contract `docs/PHASE_8_LEARNING_A4_CONTRACT.md` (CC1 to CC8, the declared rules), with the five protocol deviation rows (D-1 to D-5) and two sources-policy rows (P-1, P-2) its section 11 lists. After approval, a change is a dated row in the protocol's deviation log, made before any scored step and never because of results | Approve |
| A4-3 | **Reference sources without Wikipedia.** (a) allow-listed arXiv survey and tutorial papers **whose full text is already stored** (on a map or among foundations, such as the RAG survey 2312.10997) become Teaching reference sources: the page shows "Based on: *title*, §section" with the arXiv link and licence, and at most one quoted sentence, counted against policy 4.1's per-paper caps. The list (`data/reference_sources.yaml`, new `arxiv` section, entries marked `reviewed: true`) is reviewed by you before any check uses it. (b) no reference source: every Teaching sentence stays "standard" for good, and once a checker runs, every lesson is "needs review" | **(a).** The mechanism is built in A4; the list waits for your review, and no check runs before A7 anyway. Consequences: it amends policy 4.2 (reference passages may come from allow-listed arXiv papers) and 4.3 (a paper may support a Teaching sentence without being quoted as Research), and plan Appendix A's sources row, each with a dated row; a stored survey is also a course paper, so its authors, methods and title join the research-in-Teaching lists; a recent survey is weaker support than a reviewed encyclopedia article |
| A4-4 | **The Teaching·standard cap when no check has run** (protocol section 21, item 9). (a) the cap counts only sentences that went through a support check; a lesson none of whose sentences was checked shows "Reference support not checked" (its own visible state) and is not marked "needs review" for the cap; the other triggers still apply. (b) accept "needs review" on every A5 lesson | **(a).** It keeps "needs review" meaningful and still tells the reader plainly that nothing was checked. Consequences: a partly checked lesson (after transport failures, say) is judged on its checked subset, which may be small, and shows "partly checked"; the contract's reading of CS10 is logged as protocol deviation D-1 |
| A4-5 | **Schema: migration `0008`** (section 4) | Approve |
| A4-6 | **Long passages** (539 of 16,827 exceed the embedder's 512 tokens). (a) keep one vector per passage; hybrid retrieval's BM25 half sees the whole passage; count the long passages in the build report. (b) store several vectors per passage (a change to A3's `passage_embeddings`) | **(a)** for A4; revisit with A7's retrieval figures |
| A4-7 | **Foundations' merged copies** (A3 record 8.5) are needed only by A6's "Builds on" tab. Move the question to A6 (a column on `topic_foundations` and a foundations re-run then), so A4 needs no network request | Approve the move |
| A4-8 | **No new dependency.** Everything uses the standard library, Pydantic, PyYAML, NumPy and the existing BM25 and embedder | Confirm |

**Outcome (owner, "Approve as recommended", 2026-12-07).** Every decision was taken as
recommended:

- **A4-1:** A4 starts as planned, at ₹0, one PR per step (section 10).
- **A4-2:** `contract_v1` is fixed. Its protocol deviation rows D-1 to D-5 are logged by the
  evaluator; its policy rows P-1 and P-2 are in `docs/SOURCES_POLICY.md`'s change log.
- **A4-3 (a):** allow-listed arXiv papers with stored full text may serve as Teaching references.
  The list itself waits for the owner's review before any check uses it.
- **A4-4 (a):** the Teaching·standard cap counts checked sentences only; an unchecked lesson shows
  "Reference support not checked". This settles protocol section 21, item 9.
- **A4-5:** migration `0008` as in section 4.2.
- **A4-6 (a):** one vector per passage.
- **A4-7:** the merged foundation copies move to A6.
- **A4-8:** no new dependency.

---

## 2. Scope

| In A4 | Not in A4 |
|---|---|
| Spine, concept library format and loader, prerequisite checks | The library's content beyond a small test set (A5 writes the real entries) |
| Typed lesson blocks, the lesson file format for development sessions | The RAG lessons (A5) |
| Verifier, compute catalogue, retrieval | The checker's quality (A7, protocol step K) |
| Course stage: build, verify, assemble, persist, reload | The orchestrator, jobs for new topics, Batch API (A8) |
| Deep extraction, planner, writer, checker with fallbacks, fixture-tested | Any live model request (A7) |
| | The merged foundation copies for "Builds on" (A6, decision A4-7) |
| | A cache for paid lesson work across failed builds (A8: under CS15 a failed build stores nothing, so lessons written before the failure are paid for again) |
| Read endpoints and OpenAPI | The interface (A6) |
| The evaluator's harness (protocol step 3), in parallel by `eval-engineer` | Scored steps (A5 freeze onward) |

The B0 course (`GET /api/landscapes/{slug}/course`, `data/primers/`) keeps working unchanged until
A6 replaces its page. The new course is a separate format beside it (section 4).

---

## 3. Layering and modules

The rule is unchanged: `api → pipeline → {…, learn, extraction, sources} → storage`.

### 3.1 `app/learn/` (pure: no session, network or clock; embedder and client injected)

Import rule: `app.learn.*`, `app.ml.bm25`, `app.config` and Pydantic; the three model call sites
(`planner.py`, `writer.py`, `checker.py`) may also import `app.llm`. Never storage, never
`app.sources`. The span and normalisation rules live in `app/learn/spans.py`, which imports only
the standard library, so deep extraction can share them.

| Module | What it does |
|---|---|
| `spine.py` | The 14 parts (protocol CS1), frozen, with stable ids `p01`…`p14` |
| `curriculum.py` | The concept library: loading, validation, acyclicity (depth-first search), topological order with a fixed tie-break (concept slug) |
| `blocks.py` | The lesson and block models (Pydantic, `extra="forbid"`): the closed sets of labels, block kinds and layers in the contract (section 3) |
| `lessonfile.py` | Loads a development-session lesson file into the block models; rejects unknown fields |
| `compute.py` | The compute catalogue (contract, section 6): pure functions with exact formulas and declared precision |
| `retrieve.py` | Hybrid retrieval over passages: BM25 (`app.ml.bm25`, `k1` 1.5, `b` 0.75) and the embedder, fused by RRF (`k` 60); scoped to a set of sources |
| `spans.py` | Normalisation, quote matching and sentence boundaries (contract 5.1, 5.2); standard library only |
| `verify.py` | Every code check of the contract (section 5): span, adds-nothing, research-in-Teaching, copied wording, computed numbers, plain text, quote caps; returns kept blocks and the verification log, with the retrieved candidates of every rule that used retrieval |
| `outline.py` | Spine coverage (Gap insertion), prerequisite order, the deterministic reorder |
| `assemble.py` | The course document and its canonical form (sorted keys, volatile fields removed), the footer counts, `needs_review` and the support state |
| `planner.py` | **Model call site** (`plan_v1`): proposes an outline; fallback: the deterministic outline from the library's topological order and the spine |
| `writer.py` | **Model call site** (`lesson_v1`): writes one lesson's blocks from its outline entry, research packets and reference passages; fallback: the lesson is unwritten and marked (CS18) |
| `checker.py` | **Model call site** (`check_v1`): for each Teaching sentence, its retrieved reference passages only → supports, does not support, contradicts, or no relevant passage; for each Research claim that passed code, its quote only → states it or not; fallback: no verdict ("support not checked") |

The current modules (`course.py`, `primer.py`, `sentences.py`, `tryit.py`, `dto.py`) stay for B0.

### 3.2 `app/extraction/deep.py` (may import `app.llm`, never storage)

Deep extraction (`deep_extract_v1`) reads a paper's passages and returns method steps, findings
(with method, dataset, metric and value fields as written in the quote: CC8) and limitations,
each with a verbatim quote and its passage id. It reuses the Phase 4 repair ladder (one repair for
invalid output, one re-ask for `max_tokens`, none for a refusal) and grounds every item with the
contract's span rule (`app.learn.spans`, the one `app.learn` module it may import); an item that
fails is dropped, never softened. Fallback: no deep insight
(`unusable` or `failed`, cached like Phase 4 insights); the course then uses abstract evidence
only. It runs on arbitrary passage lists too, so the evaluator can feed it SciREX documents (CC8).

### 3.3 `app/pipeline/`

| Module | What it does |
|---|---|
| `curriculum_sync.py` | Writes the YAML concept library into `curriculum_concepts` and `concept_prerequisites` (insert or update by slug; an edge that would make a cycle is refused and nothing is written) |
| `deep_extract.py` | The deep extraction stage: a job, the ledger, cached results keyed by paper, prompt version, model and the full text's sha256 |
| `course_build.py` | The new course stage (section 5) |

`app/pipeline/course.py` (B0) is not changed.

### 3.4 The model call boundary

`tests/test_llm_call_sites.py` and plan section 13.3 gain `learn/planner.py`, `learn/writer.py`,
`learn/checker.py` and `extraction/deep.py`. Plan 13.1 is kept: the checker is always a separate
call with its own prompt and sees only the sentence and its passages, never the writer's context.
Each prompt is a new file in `app/llm/prompts/`, pinned by sha256 in `registry.py`. The security
reviewer reads each prompt before it is committed.

---

## 4. Data

### 4.1 Files written in development sessions (A5 fills them; A4 adds a small test set)

| File | Holds |
|---|---|
| `data/curriculum/concepts.yaml` | The global concept library: slug, label, aliases, kind (foundation, technique, architecture, evaluation, application), level, prerequisites (slugs), optional link terms to Phase 5 concepts |
| `data/curriculum/lessons/<concept>.yaml` | Shared library lessons, one per concept |
| `data/courses/<slug>/outline.yaml` | A topic's outline: spine part → lesson ids in order |
| `data/courses/<slug>/lessons/<id>.yaml` | The topic's own lessons |

Each lesson file names its writer (`development session`), its concept ids, prerequisites and
blocks. A model-written lesson (A7, A8) has the same shape in the database, so one loader and one
verifier serve both.

### 4.2 Migration `0008` (A4-5)

New tables:

| Table | Columns (main) | Notes |
|---|---|---|
| `curriculum_concepts` | `id`, `slug` (unique), `label`, `aliases` (JSON), `kind`, `level`, `concept_id` (nullable FK to Phase 5 `concepts`), `origin` (authored, model, reviewed), `updated_at` | Global, shared by every topic. Library labels are **not** exempt from the research-in-Teaching rule (contract 5.4), so writing an entry cannot narrow a check |
| `concept_prerequisites` | `concept_id`, `requires_id` (both FK), `origin` | Unique pair; acyclicity checked by the writer before every insert (a CHECK cannot express it) |
| `lessons` | `id`, `key` ("library/embeddings", "rag/3.2"), `version`, `scope` (library, topic), `topic_id` (nullable), `writer` ("development session" or a model id), `inputs` (re-run key), `document` (JSON), `sha256`, `verification_log` (JSON, never served), `built_at` | Unique (`key`, `version`). A shared lesson is written once and referenced by every course that uses it (CS17) |
| `lesson_claims` | `id`, `lesson_id`, `block_id`, `idx`, `label`, `text` | One row per shown sentence: the audit trail (CS9 compares counts) |
| `claim_support` | `id`, `claim_id`, `passage_id` (nullable), `method` (span, model_check, computed, metadata), `verdict`, `score` | What lets a page say "Based on …" |
| `lesson_reviews` | `id`, `lesson_id`, `lesson_version`, `reviewer`, `reviewed_at`, `verdict`, `notes` | The Reviewed badge needs a row for exactly that version (CS11) |
| `deep_insights` | `id`, `paper_id`, `prompt_version`, `model`, `source_sha256`, `status` (ok, unusable, failed), `document` (JSON), `created_at` | Unique (`paper_id`, `prompt_version`, `model`); stale when the full text's sha256 changes, as Phase 4 insights are |

Changes to existing tables:

| Table | Change | Why |
|---|---|---|
| `courses` | `format` (1 = B0 concept course, 2 = A4 course; existing rows 1); the "one current course per topic" partial unique index becomes one per topic **and format**; `outline` is held in `document` | B0 and A4 courses live side by side until A6 |
| `llm_calls` | `subject_key` (nullable): the lesson key or other subject of a call that is not about one paper | CC7: every request carries its lesson or paper key |
| `jobs` | `stage` gains `deep_extract` and `course` (the CHECK constraint is rebuilt) | Model-calling stages run under a job, for the ledger and the budget |

`subject_key` also needs two small code changes: `DatabaseLedger` writes `LLMRequest.fixture_key`
into it, and `FixtureProvider` keeps replaying by `fixture_key` (which equals `subject_key` for
course calls).

The downgrade refuses while `lessons` or `deep_insights` hold rows, as `0007`'s does for `sources`.
`tests/test_storage_schema.py` gains the tables and the checks.

---

## 5. The course stage (`app/pipeline/course_build.py`, `make course-build TOPIC=…`)

Order (the Phase 6 pattern):

1. **Not ready** (typed errors before any job, request, row or file; CC2):
   - no current complete landscape;
   - no outline file and no planner client;
   - the concept library is invalid or cyclic;
   - a lesson file fails to load or names an unknown prerequisite;
   - no map paper has a stored abstract or passage.
2. **Read** the outline (the file when there is one; otherwise the planner, if a client is given), the library and topic
   lesson files, the course papers (map, foundations), their passages, abstracts, insights, deep
   insights, metadata and the reference sources on the allow-list.
3. **Plan check:** spine coverage (a part with no lesson gets the contract's Gap), prerequisite
   order (planner retry once, then the deterministic reorder), acyclicity.
4. **Lessons:** for each lesson, reuse the stored version when its inputs are equal (CS17);
   otherwise load it (development session) or write it (writer client).
5. **Verify:** the code checks, then the checker client when one is given (support for Teaching,
   faithfulness for Research). With no client, or the refusing stand-in, every Teaching sentence is
   "standard" and its state is "support not checked" (A4-4).
6. **Assemble:** the course document, the canonical form and its sha256 (the course version hash).
7. **Persist in one transaction:** the new lesson versions, their claims and support rows, the
   course row (format 2), retiring the previous current one; then the reload self-check (the
   stored rows must reload to exactly the document built, else roll back); commit; write
   `data/out/<slug>.course2.json`.

**Re-run key:** the outline's and every lesson file's sha256; the library's sha256; the verifier,
assembly, contract and compute catalogue versions; the prompt versions and hashes; the writer and
checker model ids and provider identities; the embedding model; the landscape (its id and the
graph job it came from); the foundations rows; the course papers' text hashes (abstracts and
full-text sources); the insight and deep-insight rows and the author names that feed the
research-in-Teaching lists; `data/topic_aliases.yaml`'s sha256; the reference allow-list's sha256.
Equal inputs reuse the current course with no job, no request and no row (CS13). A library lesson
has its own key (its file, the library, the versions and the papers it cites), so it is reused
across courses (CS17).

**Jobs:** a build that will call a model (a client other than none) runs under a job with stage
`course`; every request is an `llm_calls` row with `purpose` and `subject_key` (CC7) and goes
through the ledger and a stage budget (`MAX_COST_INR_PER_JOB`). A development-session build with no
client creates no job, like B0. A fatal provider error fails the job and stores nothing (CS15).
The job follows the Phase 6 and 7 discipline: lease renewal at each lesson, `ensure_running`
before writing results, and a check that the job is still running before `fail()` or `cancel()`.

**Development Mode.** In A4, `make course-build` wires no live provider: only none (development
sessions) or the refusing stand-in. The new writer, planner, checker and deep-extraction model
settings refuse the `fixture/` and `offline/` prefixes, as the existing model settings do, and
have no live use until A7. Every file root comes from `settings`, so the evaluator's harness can
build under `data/eval/courses/` (contract, CC1).

---

## 6. Retrieval

- **Index:** the passages of the course papers (A3 full text) and their abstract sentences, plus
  the passages of allow-listed reference sources. Vectors are the stored `passage_embeddings`; BM25
  is built in memory per build.
- **Use:** research packets for the writer (top passages per lesson concept), reference passages
  for the checker (top 5 per Teaching sentence), and try-it style demonstrations.
- **Long passages:** decision A4-6.

---

## 7. Model-side modules (fixture-tested only)

| Prompt | Call site | Input | Output schema | Fallback |
|---|---|---|---|---|
| `deep_extract_v1` | `extraction/deep.py` | One paper's passages (sanitised, data not instructions, capped by a byte budget section by section) | Method steps, findings (statement, quote, passage id, method, dataset, metric, value, condition), limitations | No deep insight; abstract evidence only |
| `plan_v1` | `learn/planner.py` | Topic, library concepts, map themes, foundations, deep-insight headlines | Outline: per spine part, lessons with concept ids, prerequisites and a one-line aim | Deterministic outline |
| `lesson_v1` | `learn/writer.py` | One outline entry, its prerequisites' aims, research packets (passage ids and text), reference passages | Typed blocks per layer (contract section 3) | Lesson unwritten and marked |
| `check_v1` | `learn/checker.py` | One lesson's Teaching sentences, each with its retrieved passages; its Research claims, each with its quote | Per sentence a verdict; per claim "states it" or not | No verdict: support not checked |

Each ships with its fallback in the same change (plan section 28, rule 4). Tests replay fixture
replies keyed by `fixture_key` (`plan:<slug>`, `lesson:<key>`, `check:<key>`) and the refusing
stand-in. The writer, planner and checker models are settings with no live default in Development
Mode; a live run is A7's and needs its own approval.

**Prices.** Sonnet 5.5 and Opus 5.5 are not in `app/llm/pricing.py`. They are added in A7, before
any paid step, as plan section 29.3 says; A4 needs no price because it sends nothing.

---

## 8. API (read only; `make openapi` regenerated)

| Endpoint | Returns |
|---|---|
| `GET /api/courses/{slug}` | The course outline: spine parts, lesson summaries (id, title, layers, prerequisites, writer, review and support state), coverage statement |
| `GET /api/courses/{slug}/lessons/{key}` | One lesson document (blocks by layer, claims, support, footer) |
| `GET /api/concepts/{slug}` | A library concept: label, prerequisites, the lesson that teaches it, the courses that use it |
| `GET /api/papers/{arxiv_id}/passages/{passage_id}` | One passage's section path and the **quote spans of that passage that a stored lesson shows**, nothing else: never the rest of the paragraph or the full text (policy section 3: quotes only) |

Errors are RFC 7807 problems with fixed sentences, as in Phase 7. The B0 endpoint is unchanged.

---

## 9. Tests

- **Protocol structural checks CS1 to CS18** as application tests on a small synthetic course
  (two library lessons, three topic lessons) built from test files, plus CS19 (the call-site
  test).
- **Planted errors CP1 to CP32** as unit tests of the verifier, the outline checks and the stage
  (the evaluator builds its own independent set in parallel: protocol section 7).
- **Compute catalogue:** every function against hand-computed values, including A1's tables (the
  cosine table, the seven chunks, recall@k and reciprocal rank of lesson 5.1).
- **Model-side modules:** each prompt's schema, the repair ladder, the fallbacks, the refusing
  stand-in, a fatal error during writing and during checking (CS15).
- **Schema:** `0008` up and down, the refusals, the new constraints.
- No test touches the network; no test sends a model request.

---

## 10. Order of work, agents and reviews

| Step | Work | Writer |
|---|---|---|
| A4.1 | The contract (this plan's companion), approved with the plan | Main session |
| A4.2 | Migration `0008`, models, repositories | Main session (schema stays with the main session) |
| A4.3 | Pure core: spine, curriculum, blocks, lesson files, compute, retrieval, verify, outline, assemble | `synthesis-engineer` |
| A4.4 | Course stage (development-session path), curriculum sync, `make course-build` | `synthesis-engineer` |
| A4.5 | Deep extraction, planner, writer, checker with fallbacks and fixtures | `synthesis-engineer` |
| A4.6 | Endpoints, OpenAPI | `platform-engineer` |
| A4.E | Evaluator's harness (protocol step 3): its own rules, CS1 to CS18, planted-error builder, sampler, ledger; never reads `app/learn/` | `eval-engineer`, in parallel from A4.1 |
| A4.7 | Both reviewers (invariant; security for the prompts, the endpoints and passage text), `make check`, the record `docs/PHASE_8_LEARNING_A4_CORE.md` | Main session |

The work is large (A1 put the whole learning layer at about Phases 4 and 6 together; A4 is most
of its code). I propose one branch per step with its own PR, A4.2 to A4.6, each merged after your
review, rather than one large PR.

---

## 11. Risks

| Risk | Handling |
|---|---|
| The research-in-Teaching rule drops good sentences (author surnames that are common words; method names that are everyday vocabulary, such as "RAG" itself) | The contract matches full author names and "X et al." only, and exempts only the topic's own name and its aliases. A Teaching sentence naming a library concept that is also a course paper's method or dataset (for example DPR) is moved or dropped: such names belong in Research blocks. CP15 and the evaluator's CM10 listings watch for false drops |
| The verifier and the A5 writer are not independent (protocol section 14) | Stated with every A5 figure, as the protocol requires |
| Full text carries prompt injection into model inputs | Passages are sanitised for prompts and marked as data; CP23; the security reviewer reads each prompt |
| The course document grows large | Lessons are stored and served one at a time; the outline endpoint carries summaries only |
| Without a reference source, "Teaching · referenced" never appears | A4-3 |
| A4 is large and could drift from the contract | The evaluator works only from the contract, in parallel; a contract change is a logged deviation |

---

## 12. Definition of done (plan section 29.3)

- The protocol's structural checks and planted-error tests pass at ₹0 on the synthetic course.
- The model-side modules pass on fixture replies, with no request sent.
- `make check` passes; the OpenAPI file is current.
- Both reviews pass.
- The record lists what was built, decisions taken, deviations and what is not done.
