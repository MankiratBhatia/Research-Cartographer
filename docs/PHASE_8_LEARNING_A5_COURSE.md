# Phase 8 learning step A5: the RAG course (record)

Status: **written, stored in `data/app.db` and frozen and sampled (2026-12-13); the owner's reading is pending.** The freeze (protocol 9.2.1, gate narrowed by
D-11), the real-database build, the sample draw and the owner's reading are separate, approved
steps (protocol section 23, rows 5 and 6).

The course is development material: **drafted in development sessions with an AI assistant
(Claude Code)**, then run through the A4 verifiers (protocol CD4). The writer is not independent of
the verifiers: the same sessions built them and can read them (protocol section 18). Every figure
below is development-only and says nothing about the A8 generation pipeline.

## What was written

| Item | Where | Count |
|---|---|---|
| Concept library | `data/curriculum/concepts.yaml` | 12 concepts, 9 with a lesson, 13 prerequisite edges |
| Shared library lessons | `data/curriculum/lessons/` | 9 |
| RAG topic lessons | `data/courses/rag/lessons/` | 28 |
| RAG outline | `data/courses/rag/outline.yaml` | 37 lesson entries over all 14 spine parts (no Part Gap) |
| Other topics' outlines | `data/courses/{transformers,hyperspectral-image-fusion,text-to-motion-diffusion-model}/outline.yaml` | shared library lessons only; the remaining parts show the contract's Part Gap sentence |

Blocks across the 37 lessons: 146 prose, 33 steps, 34 comparison, 14 diagram, 24 code, 35
misconception, 72 check, 6 widget, 23 example, 3 computed, 97 research, 9 metadata, 2 gap.

Research quotes cite 36 stored papers. Full-text quotes stay within C18's caps (at most 3 per paper
per lesson, 12 per paper per course; the survey 2312.10997 has the most, 10). Abstract quotes are
exempt from the caps.

## How the course was built and checked (development)

- Every lesson file was built with the A4 stage on a scratch copy of `data/app.db` (development
  path, no client, no model request, no network, `HF_HUB_OFFLINE=1`). The final development build
  of `rag`: 37 lessons (9 shared), 0 of 14 parts gapped, 0 lessons needing review, 0 units dropped
  (verification log: `support_consulted/kept` only).
- The other three topics build with their library lessons reused unchanged.
- At zero spend no Teaching sentence is checked against a reference (the allow-list has no arXiv
  section and the checker is not run), so every Teaching sentence is "standard, not checked". That
  is reported, not hidden: the checker over A5 is the optional paid step K.
- These development builds ran on a scratch copy; `data/app.db` was changed only by the approved build below.

## Structural rehearsal (not the freeze)

Rehearsal `rehearsal-3` (2026-12-12): `python -m eval.course_run structural` on a scratch copy of
`data/app.db` with the concept library synced, under `data/eval/courses/` (gitignored), zero spend
(refusing stand-in; `USD_TO_INR=1` only to satisfy the per-job cap, every request costing a known
0). It is a rehearsal, not the freeze, and none of its figures is evidence.

- Pass: CS1–CS8, CS10–CS14, CS18, RC1–RC3, RC5. RC4: not measured (D-10).
- Fail: CS9, two causes.
  1. **Repeated units across blocks** (lessons 1.4, 2.1, 6.3). CS9 matches `kept` log entries to
     Teaching units by text across a lesson, so a cell or label repeated in two blocks counted
     twice. Fixed in the lessons (wording made unique); repeats inside one block are accepted.
     The evaluator's text-only matching is noted as a finding; the CS9 rule was not changed.
  2. **Metadata records** (9 blocks in 7.1 and 8.2): the application stores the arXiv record's
     `value` as the full `published_at` date and the OpenAlex record's `record_key` as the
     OpenAlex work id; the evaluator reads `value` as the year and `record_key` as the paper id.
     Contract 3.2 and 3.4 do not settle either point. **Owner's decision, 2026-12-12: the
     application follows the evaluator's reading.** The course stage now keys every metadata
     record by the paper id (the OpenAlex work id stays in `paper_external` and in the lesson's
     input fingerprint) and stores the arXiv published record's value as the year the sentence
     shows. Shown sentences are unchanged. No contract or protocol text changed.
- Re-run `rehearsal-4` after both fixes: **every check the gate requires passes** (CS1–CS14,
  CS18, RC1–RC3, RC5); RC4 not measured (D-10). CS15–CS17 and CS19 are outside the structural run
  (D-11). Still a rehearsal on a scratch snapshot, not the freeze.
- Speed: the first attempt spent about four hours in CS6 (the 5.4 author rule tried every pair of
  ~400 surnames per sentence). The rule now skips names absent from the sentence, with identical
  output pinned by `backend/tests/test_course_eval_author_markers.py`; the whole structural run
  takes about 3 minutes.

## Build on `data/app.db` (2026-12-12, approved by the owner)

- Backup first: `data/app.db.backup-2026-12-12-pre-a5`, a byte copy (sha256
  `1a2cb48a…d83e39bd`, equal to the database before the change; listed in
  `docs/DEVELOPMENT_MODE.md`).
- `scripts.curriculum_sync`: 12 concepts inserted, 13 prerequisite edges, 5 linked to map
  concepts.
- `scripts.course_build` for each topic (no model request, no job, no network):

  | Topic | Course | Lessons (shared) | Part gaps | Needs review |
  |---|---|---|---|---|
  | `rag` | v1 built | 37 (9) | 0 of 14 | 0 |
  | `transformers` | v1 built | 4 (4) | 12 of 14 | 0 |
  | `hyperspectral-image-fusion` | v1 built | 1 (1) | 13 of 14 | 0 |
  | `text-to-motion-diffusion-model` | v1 built | 3 (3) | 12 of 14 | 0 |

  The three other topics reuse the library lessons `rag` stored (37 lesson rows, 1711 claim rows
  in all). A second `rag` build reused v1 and stored nothing. `pragma integrity_check` is ok and
  `foreign_key_check` is empty. The earlier primer-format courses are untouched.
- Run with `DATA_DIR` at this branch's `data/` (curriculum, courses, allow-list) and
  `CACHE_DIR` at the main checkout's cache; the `.course2.json` files were copied to the main
  checkout's `data/out/`.

### Rebuild under `verify_v4` (2026-12-13, approved by the owner)

- Backup first: `data/app.db.backup-2026-12-13-pre-a5-v4`, a byte copy (sha256 `de4a89b4…3c18e0f4`).
- `scripts.course_build` for the four topics: each is now course **v2**, current, built under
  `verify_v4` with no model request, job or network. `rag` stored its 37 lessons as v2; the other
  three reuse the library lessons. Lesson rows: 74 (the v1 lessons stay as history).
- A second `rag` build reused v2 and stored nothing; `integrity_check` ok, `foreign_key_check`
  empty. Stored metadata records now read, for example, `arxiv / 2502.11371 / 2025` and
  `openalex / 2502.11371 / 166`.

## Review findings (2026-12-12)

Both final reviews ran on the branch. The security review passed with notes; the invariant review
required one change.

- **Verifier version (blocking, fixed).** The metadata change altered shown documents without a
  new verifier version, so a lesson stored under `verify_v3` before it shared a re-run key with a
  build after it (confirmed: a scratch rebuild raised `LessonDrift` on `rag/7.1`). The verifier is
  now `verify_v4`, so nothing built under `verify_v3` is reused. The courses in `data/app.db` were
  built under `verify_v3` with the new records and were rebuilt under `verify_v4` on 2026-12-13 (see the build section).
- **Evaluator independence.** Protocol section 14 says the implementer never edits `eval/**`. The
  CS6 speed change in `eval/course_rules.py` was made by the evaluator's agent (eval-engineer) at
  the owner's request ("Yes, speed it up", 2026-12-12), with output pinned identical against the
  original by a test. It is recorded here as an exception, not a rule change.
- **Lesson count.** The plan and protocol K count 36 lessons; the course has 37 (28 topic and 9
  library lessons).
- **Rendering.** The frontend has no renderer for the A4 lesson blocks yet; that is step A6.
  Quotes may hold `[` and `]` and are exempt from the sentence rule's markup checks, so the A6
  renderer must show them as plain React text, as the frontend's trust rules already require.
- **Teaching beyond the mechanical rules.** A few Teaching sentences state general findings of
  the field without a citation (for example in 7.1). They carry none of 5.4's markers, so the
  rules pass them; only the checker (paid step K) or the owner's reading can judge them.
- Smaller fixes: the lesson 3.8 prompt-building pseudocode now marks where each source begins and
  ends; the structural test pins `record_key` to the paper id; the author-rule timing test allows
  5 s instead of 0.5 s.

## The freeze (2026-12-13, approved by the owner)

Run on `main` at `2a519fd` (PR #34 merged), zero spend, no network, everything under
`data/eval/courses/` (copied to the main checkout's `data/eval/courses/` as well). `USD_TO_INR=1`
was set only because the commands price the per-job cap in INR; every request was refused or
scripted at a known 0.

- **Snapshot.** `freeze/snapshot.db`, a byte copy of `data/app.db` after the `verify_v4` rebuild,
  registered by `eval.course_run register`: sha256
  `7c56991a61f11b5e75f6da0ab5b2d2c4464d31f0377f9b13fdd9855cc8b5d9f9`. The data folder
  `freeze/data/` is this branch's `data/curriculum/`, `data/courses/rag/` and
  `data/reference_sources.yaml`.
- **Structural (`structural/freeze-1`).** Every check the gate requires passes: CS1–CS14, CS18,
  RC1–RC3, RC5. RC4 not measured (D-10); CS15–CS17 and CS19 are outside the structural run (D-11).
- **Course version hash (the freeze hash).** The evaluator's hash of the course its structural
  run built: **`386c23381e94b03175eb573299424a2b2b4f37d29a92e97e0ec763d5148e206f`** (37 lessons),
  equal in both builds (CS12). The course stored in `data/app.db` (course row 14, v2, development
  path) has `version_hash` `365ed193a38c110d666a81f40da0b79839b8e2ef618162e0d2641804d82b0a20`,
  which the evaluator's rule reproduces. The two differ only in version numbers: the structural
  run builds with the refusing stand-in client, its inputs name that provider, so the stage
  stores the lessons as v3; all 37 lesson documents and verification logs are otherwise
  identical. The draw uses the freeze hash, from the structural run's database.
- **Planted errors (`planted/freeze-1`, protocol section 7, Diagnostic).** 32 types, 53 cases,
  49 judged, **46 handled as expected**; the self-check found no failure.
  - Not served, with the evaluator's reasons: CP28 `budget_second_lesson` (the contract fixes no
    per-job budget setting) and CP30 (needs a stored review record).
  - Not judged: CP26 and CP27 (their planted passage text is not stored in the RAG material).
  - Not as expected: CP24 `not_allow_listed`, CP31 `contradicts` and CP31 `does_not_support`.
    RAG has no allow-listed reference passages (A3 closed without Wikipedia), so reference
    retrieval returns no candidate (`reference_candidates: []`) and the scripted checker
    verdicts name no passage; each sentence stays Teaching·standard. These cases cannot be
    planted on this material as section 7 describes them; the harness still counted them as
    judged. On the evaluator's own fixture world, which has reference passages, the same types
    are handled as expected (`backend/tests/test_course_eval_planted_builds.py`, CP31 3 of 3).
    Recorded as an evaluator finding; nothing was changed.

## The sample draw (2026-12-13, approved by the owner)

`python -m eval.course_run draw-sample` ran once, from the structural run's database
(`structural/freeze-1/a/course.db`), with the gate checked (D-11): every required check passed;
RC4, CS15–CS17 and CS19 are recorded as not measured in `sample/freeze.json`. The evaluator's hash
and the drawn course's stored `version_hash` agree (`386c2338…`).

- Seed `20261205:sample:386c23381e94b03175eb573299424a2b2b4f37d29a92e97e0ec763d5148e206f`; 37
  eligible lessons, none excluded as about-only.
- **Drawn:** `rag/1.2`, `library/tokens-and-context`, `library/vector-indexes`, `rag/5.3`,
  `library/embeddings`, `rag/5.1`: 18 lesson-layers, 10 Research claims, no Teaching·referenced
  sentence (none is checked at zero spend, so CT3 has nothing to compare).
- Files: `data/eval/courses/sample/draw.json`, `freeze.json` and the pre-filled `scores.csv`
  (copied to the main checkout). A reading copy of the six lessons as stored, with every block's
  label, is `data/eval/courses/sample-reading/reading.html` in the main checkout; it is not part
  of the sample and changes nothing.

## The v1 baseline (2026-12-15): not accepted

**v1 baseline: AI-assisted owner assessment (Diagnostic).** One reader, with self-reported "some"
familiarity with RAG, assessed six randomly drawn lessons (18 lesson-layers) of the frozen A5
course with AI assistance. This is not an unaided or independent human evaluation, and no external
sources were checked.

The assessment recorded 21 errors: 10 central and 11 detail. Fifteen were omissions. At least one
central error was recorded in 5 of the 6 lessons, so the course **does not meet its acceptance
criterion** (protocol 9.2.7). Both factual errors were details.

Mean scores out of 4 over 18 lesson-layers were: accurate 2.89, complete 2.39, clear 3.72,
correctly labelled 3.56. All 10 Research claims were judged to be stated by their quotes as shown;
the original papers were not checked.

These figures describe the six lessons read. The protocol's 95% upper bound on lessons with a
central error, as judged by this reader, is 36 of 37. That is simply 37 minus the one sampled
lesson with none, so it says almost nothing about the 31 lessons not read. The bound does not cover
errors of judgement. The figures are a descriptive baseline for Teaching Standard v2, not a
controlled comparison.

### Errors by type and severity

| Type | Central | Detail | Total |
|---|---|---|---|
| Omission | 8 | 7 | 15 |
| Unclear | 1 | 1 | 2 |
| Mislabel | 1 | 1 | 2 |
| Factual error in Teaching | 0 | 2 | 2 |
| Research claim not supported by its quote | 0 | 0 | 0 |
| **Total** | **10** | **11** | **21** |

Central errors by lesson: `library/vector-indexes` 3, `library/tokens-and-context` 2,
`library/embeddings` 2, `rag/5.1` 2, `rag/5.3` 1, `rag/1.2` 0.

### Scores

Each cell is accurate / complete / clear / labelled.

| Lesson | Core | Deeper | Under the hood |
|---|---|---|---|
| `rag/1.2` | 3/3/4/3 | 3/3/4/4 | 3/2/3/4 |
| `library/tokens-and-context` | 3/3/4/4 | 3/2/4/2 | 3/2/3/4 |
| `library/vector-indexes` | 3/3/4/4 | 2/2/3/3 | 3/2/3/4 |
| `rag/5.3` | 3/3/4/2 | 3/2/4/3 | 3/2/4/4 |
| `library/embeddings` | 3/3/4/4 | 2/2/4/3 | 3/2/4/4 |
| `rag/5.1` | 3/3/4/4 | 3/2/4/4 | 3/2/3/4 |

### Record

- **Units:** 18 read, 0 absent. **Sentences:** 155 in the prose, steps, example and Research
  blocks read; tables, diagrams, checks, misconceptions and code are not counted as sentences.
  **CT4:** 10 `yes`, 0 `no`, 0 `unsure`. **CT3:** nothing to compare
  (no Teaching·referenced sentence).
- **How the judgements were made** (deviation D-14, protocol section 22): AI tools advised and the
  reader made every final judgement. The reader had already seen a development-session assessment
  of these lessons. A development session entered the sheet from chat.
- **Score sheet:** declared complete once, 2026-12-15T11:39:23Z, sha256
  `1a3eee09c1d4125fa38e7ef3f0307788c649d16df8ef990bd10d956f87319a03`
  (`data/eval/courses/sample/scores.csv`, gitignored). D-14 was committed first (`c899f1c`).
- **Not measured:** RC4, CS15 to CS17 and CS19 (D-11).
- The frozen course and its sample are unchanged. The findings feed Teaching Standard v2; these
  lessons are not corrected and re-scored under this sample.
