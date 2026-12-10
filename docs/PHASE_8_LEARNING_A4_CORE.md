# NOVARA learning, step A4: curriculum and verification core (record)

Date: 2026-12-10. Branch `phase-8-a4-7-record` (from `origin/main` 6a512ef). Plan:
`docs/PHASE_8_LEARNING_A4_PLAN.md`. Scoring contract: `docs/PHASE_8_LEARNING_A4_CONTRACT.md`
(`contract_v1` with clarifications C1–C18). Protocol: `docs/EVALUATION_PROTOCOL_COURSES.md`
(deviation rows D-1 to D-13).

**Status: built, zero spend.** Steps A4.2 to A4.6 and A4.E are merged; A4.7 (this record, both
final reviews and their fixes) closes the step. No model request was sent at any point: every
model-side module is tested on fixture, scripted or refusing providers, and the CLI wires no
live provider (Development Mode). No course of format 2 exists in `data/app.db` yet: the
concept library, outline and lesson files are A5's work.

## 1. Approvals

| Item | Decision |
|---|---|
| A4 plan (A4-1..A4-8) and `contract_v1` | Owner, "Approve as recommended", 2026-12-07 (PR #23) |
| A4.2 go-ahead | "Merged, start A4.2", 2026-12-07 |
| Contract section 12 (C1–C9), A4.3 | "approve the nine contract clarifications and finish A4.3", 2026-12-07 |
| A4.4 go-ahead; section 13 (C10–C13) | "Merged, start A4.4"; "Approve as built", 2026-12-07 |
| A4.5 go-ahead; section 14 (C14, C15) | "Merged, start A4.5"; "Approve as recommended", 2026-12-08 |
| A4.6 go-ahead; section 15 (C16) | "Merged, start A4.6"; "Yes, refuse it", 2026-12-08 |
| A4.E go-ahead | "Merged, start A4.E", 2026-12-08 |
| Section 17 (C18): library quotes count toward the course cap | "Yes, count them"; "Approve and build", 2026-12-10 |
| Section 16 (C17) | "Yes, draft C17", 2026-12-08; "Approve and build", 2026-12-10 |
| Protocol D-11 (sampling gate) and its extension to 9.2.7 | "Yes, log a deviation"; "Yes, align it", 2026-12-10 |
| Protocol D-12 (CP11) | "Any drop counts", 2026-12-10 |
| A4.7 go-ahead | "Merged, start A4.7", 2026-12-10 |

## 2. What was built

| Step | PR | Content |
|---|---|---|
| A4.2 | #24 | Migration `0008`: `curriculum_concepts`, `concept_prerequisites`, `lessons`, `lesson_claims`, `claim_support`, `lesson_reviews`, `deep_insights`; `courses.format`; `llm_calls.subject_key`; job stages `deep_extract` and `course`; repositories |
| A4.3 | #25 | Pure core in `backend/app/learn/`: spine, curriculum, blocks, lesson files, compute catalogue `compute_v1`, retrieval (BM25 + bge-small, RRF), spans, verifier, outline, assembly; contract C1–C9 |
| A4.4 | #26 | Course stage `app/pipeline/course_build.py` (development-session path), `course_inputs.py`, `curriculum_sync.py`; `make course-build`, `make curriculum-sync`; C10–C13 |
| A4.5 | #27 | Deep extraction (`app/extraction/deep.py`, `app/pipeline/deep_extract.py`), planner, writer, checker with fallbacks; prompts `deep_extract_v1`, `plan_v1`, `lesson_v1`, `check_v1`; the course job, lease and ledger path; C14, C15 |
| A4.6 | #28 | Read-only endpoints: `GET /api/courses/{slug}`, `/api/courses/{slug}/lessons/{scope}/{lesson_id}`, `/api/concepts/{slug}`, `/api/papers/{arxiv_id}/passages/{passage_id}`; `job_kind`, 409 `TOPIC_BUSY`; six problem codes; OpenAPI and frontend types |
| C16 | #29 | `ReservedTopicSlug` for the slug `library` |
| A4.E | #30, #32 | The evaluator's independent harness `eval/course_*.py` (rules, CS1–CS18, RC1–RC5, planted cases served through CC1, sampler and blinding, SciREX loader, ledger, commands); `docs/EVALUATION.md` |
| C17 | #31 | Declared input and record formats; `LogEntry.discarded_passage_id`; the decimal end rule; `verify_v2`, `spans_v2` |
| A4.7 | this PR | Final reviews and their fixes (section 5), this record, CLAUDE.md |

## 3. Decisions and deviations

- **Contract clarifications** (all before any scored step, none because of a result): C1–C9
  (section 12), C10–C13 (section 13), C14–C15 (section 14), C16 (section 15), C17 (section 16), C18 (section 17).
  The version stays `contract_v1`.
- **Protocol deviation rows:** D-1..D-5 (with the contract), D-6..D-10 (one per clarification
  section), D-11 (the sampling gate and the A5 acceptance require the checks a stored build can
  compute; RC4, CS15–CS17 and CS19 are reported "not measured"), D-12 (CP11 is caught by any
  drop that keeps the text from the reader), D-13 (C18).
- **Settled by the main session:** a landscape request on a topic with a running course or
  deep-extraction job gives 409 instead of joining it; `/api/jobs` gives 404 for those jobs; the
  passage endpoint serves only quote spans a current lesson shows; the deep-extraction cache key
  is stored in `deep_insights.source_sha256`.
- **Deferred by the owner to A7** (2026-12-08): a draft cache for model-written lessons, so a
  paid build does not pay again for each lesson without a file.
- **Independence record:** protocol section 14 records one exposure (2026-12-10, about 30 lines
  of the application's course tests seen through a search; nothing used).

## 4. Evaluation state (zero spend)

- The application's own tests cover CS1–CS19 and CP1–CP32 on a synthetic course.
- The evaluator's harness checks real builds from its own fixtures: CS1–CS14 and CS18 on
  documents, CS12–CS15 and CS17 on builds, RC1–RC3 and RC5 against the recorded candidates.
  Every planted case it can serve is handled as expected on its fixture world.
- **Not measured:** RC4 (a referenced sentence has no log entry), CV1 for tasks (no task field),
  RC2 in part (course-paper candidates of a shown sentence are not recorded), planted CP14 (no
  stored method name in the fixture world), CP28 "budget" (no fixed per-job budget setting) and
  CP30 (needs A5's review record).
- **Not yet run:** the protocol's measurements on development courses (A5 onward) and every paid
  step (P-A, V, P-B, K; each needs the owner's separate approval).

## 5. Final reviews (A4.7)

Both reviewers passed A4 with notes and no blocking finding. The invariant reviewer re-reviewed the fixes (pass with notes; its notes are fixed below).

**Fixed in A4.7** (each with a test):

| Finding | Fix |
|---|---|
| On the planned path a library lesson file's prerequisites could be dropped as `unknown_prerequisite` when the plan left a prerequisite out, so the shared lesson differed per course (C12, D-3, CS17) | Library files keep their prerequisites as written; a missing one is listed as `unavailable` in the plan problems; no per-course plan log on a library file |
| A cycle between a model-proposed edge and a lesson file's edge could remove the file's edge (C11: C3's removal applies to planner replies only) | Every lesson file (library and topic) is `fixed` in `break_cycles`, which raises if fixed edges alone form a cycle (prevented at load by C11/C12); the stage refuses (`CourseBuildError`, job failed, nothing stored) if a plan changed any file's prerequisites |
| A malformed `library/` outline key raised `InvalidLessonFile` (C10, C17 (c)) | It raises `InvalidOutline`; a well-formed slug not in the library still raises `InvalidLessonFile` |
| The course re-run key did not carry the quote rules' version | `"spans": SPAN_RULES_VERSION` added to the stage versions |
| Deep extraction created its job before finding an unpriced model | Price probe (`worst_case_usd`) before any job, as the course stage does |
| No stage-level test of a 5.4 move | A built, stored, reloaded and reused moved Research block is tested through `build_course` |
| CP30 untested at stage level | An edited reviewed lesson becomes a new version with no review |
| The no-storage rule of `planner.py`, `writer.py`, `checker.py` was not pinned | Layering test added |
| On the planned path a topic lesson file naming a not-yet-planned topic lesson was refused before planning (found by the evaluator's new CS16 case; C15) | Checked after planning against the planned outline, as C15 says; the outline-file path still checks at load |
| The evaluator's CS16 cases were narrower than D-10 | The evaluator added `InvalidOutline`, `InvalidLibrary`, C11, C12 and C15 cases through CC1 |
| CLAUDE.md was stale for A4 | Updated |

**Recorded, not fixed** (none blocks A4; each needs a decision or belongs to a later step):

1. **Model-written lesson titles are not checked for research content** (security review). A
   title passes only the plain-text rule; the research-in-Teaching rule (5.4) is never applied
   to it. No model-written title exists (Development Mode). Before any paid writer or planner
   run (A7): a contract clarification to apply 5.4's checks to titles, or cap them to a short
   label.
2. **Course reads reload whole courses per request** (security review). `GET
   /api/papers/{id}/passages/{n}`, `/api/concepts/{slug}` and the lesson endpoint reload every
   current course; reads are not rate-limited. Bounded by the number of owner-built courses; the
   same pattern as `/graph` and `/papers`. Phase 9: a cache or an index of cited passages.
3. **Library quotes and the 12-quotes-per-paper course cap** (security review): **decided and
   built in A4.7.** The owner chose to count them ("Yes, count them"), then approved C18
   ("Approve and build", 2026-12-10): a course whose library lessons together hold more than 12
   full-text quotes of one paper is refused with `LibraryQuoteCap`, nothing stored, and no
   library lesson is changed (CS17). The verifier is `verify_v3`; protocol row D-13. The
   evaluator counts Research quotes only, not shown reference sentences, and reports the caps as
   a CS4 diagnostic, not a failure.
4. **Library lessons with no file in a planned outline** take the model's prerequisites, which
   are not held to C12's library-only rule, and the writer writes them per course (not
   byte-identical across courses). This is part of the owner's A7 deferral (draft cache) and
   needs a contract reading before A7.
5. **C10's `library/<slug>`**: whether a well-formed slug that is not in the library is
   `InvalidOutline` or `InvalidLessonFile`. Kept as `InvalidLessonFile`. Contract wording.
6. **Passage section paths** are served as stored (not held to the plain-text rule); rendered as
   text only by the frontend.
7. **409 `TOPIC_BUSY`** tells a caller that a CLI course or deep-extraction job is running for a
   topic (fixed sentence, no data).
8. **Exception text** of a failed course or deep job is stored and logged (never served: those
   jobs are 404 on the API).

## 6. Checks

`make check-all` on the final A4.7 tree, 2026-12-10: exit 0. Backend 3,440 tests passed (ruff,
format, mypy clean); frontend 712 tests passed; the bundle check passed (no secret, strict CSP, no
inline script). The OpenAPI file is current (A4.7 changes no endpoint). No paid or live command
was run.

## 7. Not done, and next

- **A5** (the RAG course written in development sessions, the concept library and the freeze):
  needs the owner's go-ahead. Before it: the `.gitignore`
  exceptions for `data/curriculum/` and `data/courses/`.
- **Before A7** (any paid run): item 1 (titles), item 4 (writer-written library lessons), the
  draft cache (owner's deferral), Sonnet prices in `pricing.py` (planner and writer default to the
  unpriced `claude-sonnet-5-5`, which fails closed), sizing `max_llm_requests_per_job` (60) for a
  40-lesson course, and the full 5.4 and plain-text rules on deep-insight `statement`, `condition`
  and `text` before any display.
- **Protocol wording not yet aligned with D-11:** the writer-pilot eligibility (11.4, "all 3
  lessons pass every structural check") and 6.1's "every course built must pass".
- **Still open from earlier steps:** the owner's review of the arXiv reference allow-list (A4-3);
  whether cited passages stay pinned by `ON DELETE RESTRICT` (A4.2).
- **Phase 9:** item 2 (course read caching).
