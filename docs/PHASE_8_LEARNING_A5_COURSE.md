# Phase 8 learning step A5: the RAG course (record)

Status: **written and built at zero spend; not frozen.** The freeze (protocol 9.2.1, gate narrowed by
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
- `data/app.db` was not changed.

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
     The evaluator's text-only matching is noted as a finding; nothing in `eval/` was changed.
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

## What remains (each needs the owner's approval)

1. Back up `data/app.db`, then `make curriculum-sync` and `make course-build TOPIC=<slug>` for the
   four topics on the real database.
2. The freeze: `python -m eval.course_run structural` on a registered snapshot, planted errors
   (protocol section 7), record the course version hash.
3. `python -m eval.course_run draw-sample` (once) and the owner's reading against 9.2.
