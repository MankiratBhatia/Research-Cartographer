# Evaluation harnesses

This file describes how the evaluation harnesses are organised. The pre-registrations are the
protocols (`docs/EVALUATION_PROTOCOL.md`, `_PHASE_5`, `_PHASE_6`, `_COURSES`, `_COURSES_V2`).
Results are in the closeout documents. This file reports no figures.

## Courses under Teaching Standard v2 (protocol `docs/EVALUATION_PROTOCOL_COURSES_V2.md`)

- **Pre-registration:** 2026-12-14, commit `9d597f1` (branch `phase-8-a5-freeze`), approved by
  the owner, including the owner's decisions recorded in its section 22.
- **Protocol** `docs/EVALUATION_PROTOCOL_COURSES_V2.md`: sha256
  `2fd55167dd7e414984be0f04c3efeda3c53ccb7bb71e79a6b8663b964a09c31d`.
- **Standard it is registered against**, revision 3,
  `docs/PHASE_8_LEARNING_TEACHING_STANDARD_V2_PROPOSAL.md`: sha256
  `94189851b8666bf1a059c84e8a425747f2892ddf50c508cfe4a96619bcec85c5`.
- From now on every change to the protocol is a dated row in its deviation log (section 25), made
  before any v2 scoring and never because of a result.
- **No v2 harness exists yet.** The registers, checks TS1 to TS22, the re-read v1 gate, the
  planted cases and the sealing, draw and reading-copy harness are built at checkpoint V2-4c
  (protocol section 23); their command names will be recorded here then. The v1 harness below is
  unchanged and is not the v2 evaluator. No v2 figure exists.

## Courses (protocol `docs/EVALUATION_PROTOCOL_COURSES.md`, step 3; built in A4.E)

The harness is written from the protocol and from `docs/PHASE_8_LEARNING_A4_CONTRACT.md`
(`contract_v1`, clarifications C1 to C17) only. It does not import or read `app/learn/`, the
course stages, deep extraction or their tests (protocol section 14). It reaches the application
only through:

- `build_course` (CC1), imported in exactly one place: `eval.course_builds.bind_stage`;
- the storage models, which it uses to read a database and to seed its own fixture world;
- the generic `app.llm` providers (`OfflineProvider`, `FixtureProvider`) and `app.llm.pricing`;
- `app.ml.embedder.Embedder`, the type CC1 declares for `embedder`, used only as the container
  for the evaluator's own offline hashing backend (`eval.course_encoder.hash_embedder`).

`backend/app/ml/bm25.py` (a Phase 3 module outside the closed set, C17 (g)) is read, never
imported by `eval/`: its stop-word list is copied, and a test pins the copy and the evaluator's
own tokeniser equal to it. Errors are recognised by their class names. Lesson and course
documents are read in the shapes published in `docs/api/openapi.json`.

| Protocol step 3 item | Module | Tests |
|---|---|---|
| Snapshot reader; stored facts; before/after state | `eval/course_snapshot.py` | `test_course_eval_harness.py` (snapshots, `load_facts`) |
| Refusing, fault, scripted and scripted-or-refusing providers | `eval/course_providers.py` | `test_course_eval_harness.py`, `test_course_eval_builds.py` |
| The evaluator's rules (section 4; contract sections 5 and 6; C17 (e)-(h)) | `eval/course_rules.py` | `test_course_eval_rules.py` |
| Input files, reply schemas, fixture world, offline embedder (C17 (a)-(e)) | `eval/course_encoder.py` | `test_course_eval_builds.py` |
| CS1–CS11, CS18 (document checks) | `eval/course_checks.py` | `test_course_eval_checks.py`, `test_course_eval_builds.py` (real build) |
| RC1–RC5 (rules checked against the recorded retrieval candidates: D-5, C2, C4, C17 (f)) | `eval/course_checks.py` | `test_course_eval_retrieval.py`, `test_course_eval_builds.py` (real build) |
| CS12–CS17 (build checks), C18's refusal (D-13), the CC1 binding | `eval/course_builds.py` | `test_course_eval_harness.py` (stub of CC1), `test_course_eval_cc1.py` (CS16, every declared not-ready error and C15), `test_course_eval_builds.py` (CS12–CS15, CS17 and C18 on real builds) |
| Planted-error builder CP1–CP32, self-check, judge | `eval/course_planted.py` | `test_course_eval_harness.py` (planted) |
| Serving planted cases to the stage (C17 (a)-(e)) | `eval/course_planted_serve.py` | `test_course_eval_planted_builds.py` (the `planted` command on real builds) |
| Sampler, score sheets, blinding and unblinding, 9.2.5, 9.2.6 and 11.4 rules | `eval/course_sample.py` | `test_course_eval_harness.py` (sample, sheets, recommendation) |
| SciREX full-text loader and CV1–CV3 matchers | `eval/course_scirex.py` | `test_course_eval_harness.py` (SciREX, synthetic documents) |
| Courses ledger, `data/eval/courses/spend.json` | `eval/course_ledger.py` | `test_course_eval_harness.py` (ledger) |
| Commands | `eval/course_run.py` | `test_course_eval_harness.py` (commands), `test_course_eval_planted_builds.py` |

Performance note (CS6 and the planted material): the author rule of 5.4 item 6 skips names that
are not a substring of the sentence before running its patterns, with identical output (same
markers, order and duplicates), pinned against the unfiltered version by
`test_course_eval_author_markers.py`. It is a speed change only; no rule changed.

### Commands

`python -m eval.course_run ledger|register|structural|planted|draw-sample|complete-sheet|scirex-sample`.

- Every command except `ledger` prints its plan and does nothing without `--yes`.
- Every command needs `HF_HUB_OFFLINE=1`, writes only under `data/eval/courses/` and refuses
  `data/app.db`.
- No command sends a model request off the machine. `structural` builds use the refusing
  stand-in. `planted` builds use no client, fault providers, or replies the evaluator scripted
  (C17 (e)) with a refusal for every other request; all are recorded at a known 0.
- A build with a client needs `USD_TO_INR` in the settings (the stage prices the per-job cap in
  INR even when every request costs a known 0). The commands do not invent a rate.
- There is no paid command. The paid steps P-A, V, P-B and K belong to A7, and each needs the
  owner's separate approval. Before any of them can run, the ledger and a recording provider
  have to be wired.
- `planted --snapshot PATH --data-dir DIR --topic SLUG --run-id ID` builds every planted case
  of the topic's material, one fresh working copy of the snapshot per group, with `DIR` copied
  without `courses/<topic>/` and `out/` (the group's inputs replace them). It writes
  `planted/<run-id>/result.json` and never overwrites a run.
- `draw-sample`, `complete-sheet` and `scirex-sample` each run once.
- `draw-sample` refuses before the freeze (9.2.1, with the gate's checks narrowed by D-11 on
  2026-12-10). It takes `--structural-run` (one or more run ids under
  `data/eval/courses/structural/`) and `--freeze-hash`. Every check the structural runs can
  compute (CS1–CS14, CS18, RC1–RC3 and RC5) must appear in those results with the verdict
  `pass`; a `fail`, a missing result or "not measured" for any of them refuses. "Not measured"
  is not a pass. Five checks are excluded from the gate under D-11 and recorded as "not
  measured", with their reasons and the D-11 reference, in `sample/freeze.json`: RC4 (a
  referenced sentence has no log entry, D-10), CS15–CS17 (they run only on builds of the
  evaluator's own fixture worlds, not on a stored snapshot; those results are harness
  evidence, never results on the frozen course) and CS19 (an application test). A recorded
  `fail` of an excluded check still refuses. The runs must have built the freeze hash, and the
  course drawn from must have that hash by the evaluator's rule. It records both the
  evaluator's hash, which seeds the draw, and the course's stored `version_hash` in
  `sample/freeze.json`. Its `--data-dir` must be under the courses root.
- **Before D-11 the gate could not be passed.** `structural` does not produce CS15–CS17, and
  RC4 is "not measured" permanently under D-10, while the gate required a `pass` from both.
  The owner decided on 2026-12-10 to log a deviation (protocol D-11) narrowing the gate to the
  checks the structural runs can compute. No target, frozen constant or check definition
  changed.

### Readings fixed by the evaluator where the text is open

Each reading is also stated where it is used in the code. A disagreement with the application
is listed as a finding. No rule is edited to make the two agree.

- **Storage normaliser.** The steps run in the listed order (NFKC, whitespace runs, then Cc/Cf
  removed), with no end stripping.
- **Percentages.** `%` must follow the number immediately.
- **Metric words.** Words the contract writes in lower case match any case. Acronyms and
  `nDCG` match exactly as written.
- **Link markers in inert text** (quotes, titles, passages) are matched case-sensitively. In
  sentences and code lines they are matched in any case.
- **`many_dropped`.** The denominator is shown written units plus dropped units. A moved
  sentence is counted once.
- **Volatile row-id keys** in the canonical form are `course_id`, `lesson_id`, `claim_id` and
  `support_id`.
- **Pilot outline hash.** This is the sha256 of the canonical JSON of the course document's
  `outline`.
- **Blinding letters** come from the operating system's random source, so they cannot be
  recomputed. The read order is seeded (`"20261205:read"`).
- **Quotes and the plain-text rule (5.6).** The rule applies to the displayed quote: the
  whitespace-normalised stored quote of 5.2 (C17 (h)). A stored line break inside a quote is
  kept (CP7). CS4, CS8, the reference quote in CS9 and the 5.4 move search all use this one
  reading.
- **The decimal end rule (C17 (h)).** "The next character" is the character at `char_end`. So a
  slice carrying trailing whitespace is judged by what follows it, not by its own last
  character. It applies in `boundary_ok`, so the quote checks, `find_quote`, the planted
  material and the reference quotes all follow it. Protocol 4's quote match (CS4, CV3) has no
  whole-sentence condition and is unchanged.
- **`split_v1` (C17 (f)).** "Any closing" marks means zero or more. "A capital letter" is a
  character for which `str.isupper()` holds, and "a digit" one for which `str.isdigit()` holds.
  "A single letter" is one character for which `str.isalpha()` holds.
- **arXiv identifiers (5.4 item 1).** The pattern is `\d{4}\.\d{4,5}(v\d+)?`, exactly as
  written, with no lookarounds added.
- **CS2 availability (C12).** A library lesson outside the outline counts as available only
  if it has a lesson file. A stored row from another course does not count.
- **CS9 support records.** A missing `verdict` or `method` fails; neither has a default. An
  allow-listed passage's source must record a licence and a pinned revision
  (`sources.licence`, `sources.version_label`).
- **CS9 `kept` entries (C2), "for which retrieval ran".**
  - A standard sentence whose support was checked needs exactly one entry, because the
    support check consults retrieval.
  - An unchecked standard sentence may have at most one entry. The document does not show
    whether retrieval ran for it.
  - Every `kept` entry must name a sentence shown as standard.
  - A `not_retrieved` or `not_allow_listed` sentence must be shown as standard and checked,
    with its `kept` entry.
- **CS9 claim rows of code blocks.** `contract_v1` does not say whether code lines are claim
  rows. A code block's rows may be its lines or absent; both are accepted (CD10) and the
  number of code blocks with no rows is noted.
- **CS7 computed rankings (C4, C17 (g)).** Each list ranks every stored course paper of the
  lesson, a zero score included, and RRF fuses the two full lists; the block shows the top
  min(5, n). A shown block whose list differs fails. `bm25` is always recomputed. `cosine` and
  `rrf` are recomputed with the embedder the build was given (the `structural` command passes
  it), and are otherwise noted as not recomputed. The cosine score is the exactly rounded sum
  of products of the vectors' values (`math.fsum`), so a near-tie the stage resolves in float32
  could in principle order differently; it would show as a failure with both lists.
- **Course papers (5.4).** "The papers its Research blocks cite" are those of the shown Research
  blocks. A dropped block's paper is recorded neither in the document nor in the log.
- **The retrieval fields (C17 (f)).**
  - An absent field is read as null.
  - A list is required wherever the table records it, even when its scope is empty: a library
    lesson that cites no paper has an empty course-paper list.
  - Every log entry is checked for fields its rule does not use (they must be null).
  - A `research_in_teaching` entry whose block is no longer shown and which records nothing
    cannot be told apart from a code line; it is noted, not failed.
- **RC1.** Course-paper lists have exactly min(5, n) ids, n being the stored passages of the
  lesson's course papers plus the `split_v1` sentences of their stored abstracts. Reference
  lists have exactly min(5, counted reference passages).
- **RC3.** The Research block a moved sentence went to is the one `moved_to` names. A moved
  claim that a later rule dropped (an entry for the same sentence with outcome `dropped`) need
  not be shown; it is noted.
- **CV1 to CV3 (C17 (e)).** Names come from the kept findings' `method`, `dataset` and `metric`.
  CV3's offsets are read as offsets into the passage text of the finding's `passage_id`.
- **`check_v1` replies.** `sentence` and `claim` are the request's numbers, from 1 (C17 (e):
  "one verdict per sentence number").
- **11.4 cost tie.** "Equal c_m (to ₹0.01)" means within ₹0.01 of the lowest c_m. Within that
  group the arm with the higher Q wins, then the higher A, then the cheaper list price.
  Rounding is not used, because it could split two costs that are ₹0.002 apart.

- **C18, the course cap for library lessons (protocol D-13).** A course whose library lessons
  together hold more than 12 full-text quotes of one paper is refused with `LibraryQuoteCap`
  (a `CourseBuildError`, after verification, not a not-ready error): nothing of the course
  stored, no file; no job without a client, one failed job with one.
  `course_builds.c18_library_quote_cap` checks that on real builds
  (`test_course_eval_builds.py`: 13 quotes of one paper across five library lessons are
  refused with and without a client; 12 build, with every library quote kept). The per-paper
  caps themselves stay a CS4 diagnostic (`contract_5_2_diagnostics`), whose course count
  includes library lessons; it counts Research quotes only, not shown reference sentences.

### Not measured, or not built, and why

- **RC4** (a referenced sentence's support passage is among its candidates) is **not measured**:
  a referenced sentence has no log entry (C17 (f), D-10). The stage enforces it through
  `not_retrieved`.
- **CV1 for tasks** is **not measured**: the deep insight declares no task field (C17 (e), D-10).
  `eval.course_scirex.cv1_tasks_not_measured()` reports it.
- **RC2 is partial, a declared known limit.** Copied wording is checked only where an entry
  records the lists. A shown sentence's course-paper candidates are never recorded, so its
  copied wording against course papers is not checked. Its reference candidates are checked
  through its `support_consulted` entry.
- **CS4's served copy.** The passages endpoint is not read, so CS4 compares full-text quotes
  with the stored passage only (C17 (h) allows the comparison, it does not require it).
- **Planted cases not served:** CP28 "budget" (it needs a per-job budget that stops the second
  lesson, a setting the contract does not fix) and CP30 (a review record, step A5). CP14 is
  planted only where a course paper has a stored method name.
- **CS15–CS17 in a command.** They run on real builds in the tests, from the evaluator's own
  world. `structural` does not run them on a development snapshot. CS15 needs a lesson that has
  to be written, CS17 a second topic, and neither is in a snapshot as given.
- **CS16 cases built** (`test_course_eval_cc1.py`, through CC1, each with no client and with
  the refusing stand-in unless noted).
  - Partial worlds: `ReservedTopicSlug` (C16), `NoLandscape`, `NoOutline` (no client only),
    `NoCoursePapers` and `InvalidReferenceList` (C10). These worlds have no library file, so
    each case also accepts the other errors whose condition holds (the order among CC2 errors
    other than C16 is undeclared).
  - One input broken in the ready world of `tests/course_eval_build_world.py`, with the C17
    files and formats, each expecting exactly one error and no job, request, row or file:
    - `InvalidOutline` (C10, C17 (c)): an unknown top-level field, a topic key of the wrong
      shape (`retrieval-qa/Bad Key`), a library key of the wrong shape (`library/Bad Key`), a
      key of another topic, a `topic` that is not the slug, an unknown part id, a key listed
      twice, unparsable YAML;
    - `InvalidLibrary` (C17 (b)): an unknown kind, a prerequisite cycle, a self-loop, a
      prerequisite naming no entry, an unknown top-level key, an unknown entry key, a
      duplicate slug, unparsable YAML;
    - `InvalidLessonFile`: a cycle among written topic lesson files (C11), a library lesson
      naming a topic lesson (C12), an unknown key in a lesson file (C17 (d)).
  - C15, after planning (scripted `plan_v1` reply, no outline file, every other request
    refused): `InvalidLessonFile`, one failed job, only plan requests sent and each in the
    ledger, nothing of the course stored, no file. Two prerequisites are planted:
    `library/ranking` (a library concept the plan leaves out) and `retrieval-qa/missing` (a
    topic key the plan leaves out). Both pass (see the observation below on the second).
  - Not built: an outline key of a valid form naming no library concept (C10 fixes the form
    only), and an outline key with no lesson file in a build with no client (observation
    below).

### Observations on the contract text and the stage (findings, no rule changed)

- **Decimals in the 5.4 move search: resolved by D-10 (C17 (h)).** A passage sentence holding a
  decimal ("reached 41.5 exact match.") is now its own quote. The evaluator's tests show it
  (`test_find_quote_takes_the_shortest_span_per_start`, `test_rc3_decimal_sentence_is_its_own_quote`).
- **5.3 is a code check (C5).** A claim with no number, name or comparative passes against
  any whole sentence. The first candidate in rank order then gives the quote, whatever it
  says.
- **An outline key with no lesson file, in a build with no client,** raises
  `InvalidLessonFile`. With a client it is written, or shown unwritten (CS18). The contract
  does not say which applies with no client. CC2 lists a file that "fails to load", not a
  missing one.
- **Code lines are stored with no claim rows** (see the CS9 reading above).
- **C15 with a topic-key prerequisite: resolved in A4.7 by the application (2026-12-10).** A
  topic lesson file whose prerequisite is `retrieval-qa/missing` (no file, no outline file, a
  client that would plan) was first refused with `InvalidLessonFile` before planning: no job,
  no request. C15 checks a file's prerequisites "right after planning" against "a lesson key of
  the planned outline", and a plan may contain that key as an unwritten lesson, so the
  evaluator expects the post-planning outcome. The application now checks a topic file's
  prerequisites on the planned path only after planning, and the case passes CS16. The
  evaluator's expectation did not change. With `library/ranking` (a library concept the plan
  omits) the build planned first and failed as C15 says on every run.
- **`library/Bad Key` in an outline: resolved in A4.7 by the application (2026-12-10).** It
  raised `InvalidLessonFile` when first run, and now raises `InvalidOutline` (C10, C17 (c)).
  The evaluator's expectation was written from the contract before either result and did not
  change.
- **CP11 "marker": resolved by protocol D-12 (owner, "Any drop counts", 2026-12-10).**
  `[arXiv:2005.11401]` in a Teaching sentence is dropped as `plain_text` (5.6) before the
  research-in-Teaching rule (5.4) runs. The judge as first fixed read protocol 7's "moved to
  Research if a verifiable quote exists, else dropped" as a `research_in_teaching` move or
  drop, so the case was "not as expected". Under D-12, CP11 is caught when it is moved under a
  verifiable quote, or dropped under any rule with the sentence not shown; a CP11 sentence
  that reaches the shown document is not caught. The judge applies this to CP11 only
  (`MOVED_OR_ANY_DROP` in `eval/course_planted.py`); on the evaluator's world all three CP11
  variants are now handled as expected (the marker under `plain_text`, the bare id and the
  word under `research_in_teaching`). No other planted type on that world is caught by an
  earlier rule than the one its expectation names. Harness evidence on the evaluator's
  world, not the planted measurement of section 7.
- **A development-session build runs reference retrieval.** It logs a `support_consulted` /
  `kept` entry for every unchecked standard sentence, a `check` question included. This is
  consistent with the CS9 reading ("at most one").

### For A7: start rules not enforced by code

Section 20 orders the paid steps: P-B starts only after P-A, and V only after step 9. The
harness has no paid command, so it does not enforce either rule. When A7 wires the paid
commands, each needs a gate that refuses unless its predecessor is recorded as complete, for
example in the courses ledger or a step record under `data/eval/courses/`.
