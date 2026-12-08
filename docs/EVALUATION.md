# Evaluation harnesses

This file describes how the evaluation harnesses are organised. The pre-registrations are the
protocols (`docs/EVALUATION_PROTOCOL.md`, `_PHASE_5`, `_PHASE_6`, `_COURSES`). Results are in
the closeout documents. This file reports no figures.

## Courses (protocol `docs/EVALUATION_PROTOCOL_COURSES.md`, step 3; built in A4.E)

The harness is written from the protocol and from `docs/PHASE_8_LEARNING_A4_CONTRACT.md`
(`contract_v1`, clarifications C1 to C16) only. It does not import or read `app/learn/`, the
course stages, deep extraction or their tests (protocol section 14). It reaches the application
only through:

- `build_course` (CC1), imported in exactly one place: `eval.course_builds.bind_stage`;
- the storage models, which it uses to read a database;
- the generic `app.llm` providers (`OfflineProvider`, `FixtureProvider`) and `app.llm.pricing`.

It recognises errors by their class names. Lesson and course documents are read in the shapes
published in `docs/api/openapi.json`.

| Protocol step 3 item | Module | Tests |
|---|---|---|
| Snapshot reader; stored facts; before/after state | `eval/course_snapshot.py` | `test_course_eval_harness.py` (snapshots, `load_facts`) |
| Refusing and scripted providers; fault injection | `eval/course_providers.py` | `test_course_eval_harness.py` (providers) |
| The evaluator's rules (section 4; contract sections 5 and 6) | `eval/course_rules.py` | `test_course_eval_rules.py` |
| CS1–CS11, CS18 (document checks) | `eval/course_checks.py` | `test_course_eval_checks.py` |
| RC1–RC5 (rules checked against the recorded retrieval candidates: D-5, C2, C4) | `eval/course_checks.py` | `test_course_eval_retrieval.py` (test-only accessor) |
| CS12–CS17 (build checks), the CC1 binding | `eval/course_builds.py` | `test_course_eval_harness.py` (stub of CC1), `test_course_eval_cc1.py` (real CC1, CS16) |
| Planted-error builder CP1–CP32, self-check, judge | `eval/course_planted.py` | `test_course_eval_harness.py` (planted) |
| Sampler, score sheets, blinding and unblinding, 9.2.5, 9.2.6 and 11.4 rules | `eval/course_sample.py` | `test_course_eval_harness.py` (sample, sheets, recommendation) |
| SciREX full-text loader and CV1–CV3 matchers | `eval/course_scirex.py` | `test_course_eval_harness.py` (SciREX, synthetic documents) |
| Courses ledger, `data/eval/courses/spend.json` | `eval/course_ledger.py` | `test_course_eval_harness.py` (ledger) |
| Commands | `eval/course_run.py` | `test_course_eval_harness.py` (commands) |

### Commands

`python -m eval.course_run ledger|register|structural|planted|draw-sample|complete-sheet|scirex-sample`.

- Every command except `ledger` prints its plan and does nothing without `--yes`.
- Every command needs `HF_HUB_OFFLINE=1`, writes only under `data/eval/courses/` and refuses
  `data/app.db`.
- No command sends a model request. Builds use the refusing stand-in.
- There is no paid command. The paid steps P-A, V, P-B and K belong to A7, and each needs the
  owner's separate approval. Before any of them can run, the ledger and a recording provider
  have to be wired.
- `draw-sample`, `complete-sheet` and `scirex-sample` each run once.
- `draw-sample` refuses before the freeze (9.2.1). It takes `--structural-run` (one or more
  run ids under `data/eval/courses/structural/`) and `--freeze-hash`. Every check except CS19
  (an application test) must appear in those results with the verdict `pass`. "Not measured"
  is not a pass. The runs must have built the freeze hash, and the course drawn from must
  have that hash by the evaluator's rule. It records both the evaluator's hash, which seeds
  the draw, and the course's stored `version_hash` in `sample/freeze.json`. Its `--data-dir`
  must be under the courses root. No command produces CS15–CS17 results yet, and RC1–RC5 are
  "not measured" until C17. So today the gate cannot be passed, which is intended.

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
  whitespace-normalised stored quote of 5.2. A stored line break inside a quote is kept
  (CP7). CS4, CS8, the reference quote in CS9 and the 5.4 move search all use this one
  reading.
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
- **CS17.** A request of any kind that names a shared library lesson fails CS17: lesson,
  check, or a repair. The CC7 subject is `<kind>:<key>`.
- **11.4 cost tie.** "Equal c_m (to ₹0.01)" means within ₹0.01 of the lowest c_m. Within that
  group the arm with the higher Q wins, then the higher A, then the cheaper list price.
  Rounding is not used, because it could split two costs that are ₹0.002 apart.
- **RC1 course-paper count.** Course-paper candidates also include abstract sentences, and
  their split is undeclared. So the count is checked against a lower bound:
  min(5, stored course-paper passages) ≤ n ≤ 5. The reference list must be exactly
  min(5, allow-listed passages).
- **RC2 and RC4 coverage.** C2 records candidates only for kept standard sentences. So a
  referenced sentence, or an unchecked standard one, usually has no recorded candidates. Such
  sentences are counted in the notes, not failed. This follows from 5.5's declared
  approximation.
- **Deep insight names.** The method, dataset and metric names come from `findings[]`. No task
  field is declared.

### Not buildable from the contract text alone (needs a contract clarification)

- **The input formats.** `contract_v1` does not declare the formats of the concept library,
  outline and lesson files, nor the `plan_v1`, `lesson_v1`, `check_v1` and `deep_extract_v1`
  reply schemas. The following therefore cannot yet be served to the stage:
  - the planted cases, except the provider faults of CP28 and CP29;
  - a course that builds successfully from the evaluator's own fixtures, which CS12–CS15 and
    CS17 on real builds need.
  The checks and the judge are built and tested on synthetic documents and a stub of CC1.
- **CV1 for tasks.** The deep insight declares no task field.
- **Computed-block rankings (C4)** can be recomputed only with a declared tokeniser and
  document text. Until then they are a diagnostic, through an injected ranker.
- **RC1–RC5: every rule checked against the recorded retrieval candidates.** D-5 and C2 say the
  log lists the retrieved passage ids, but they name no field for them. RC1–RC5 are built and
  tested through a test-only accessor. They run behind one declared accessor,
  `eval.course_checks.pending_candidates`, and report "not measured: awaiting contract
  clarification C17 (candidate field name)" until C17 names the field. The not-measured
  checks are:
  - RC1: each consulting entry lists exactly min(5, n) reference ids, at most 5 course-paper
    ids, and distinct ids of the right sources;
  - RC2: copied wording (5.5) of shown Teaching sentences and of `copied_wording` drops,
    checked against the recorded candidates with `shared_run`;
  - RC3: a moved sentence's Research passage and quote are the first passing span over the
    candidates in rank order (`find_quote`), and a dropped `research_in_teaching` sentence has
    no candidate that yields a quote;
  - RC4: a referenced sentence's support passage is among its recorded candidates;
  - RC5: C4's `not_retrieved` (an allow-listed passage that is not among the candidates) and
    `not_allow_listed` (a passage that is not allow-listed). This needs the discarded verdict's
    passage, which is not declared either.

  CS9's "exactly one `kept` entry" does not need the candidate field, so it is measured now.
- **CS4's "shown quote equals".** The document stores only the stored quote, so this needs a
  served copy (for example the passages endpoint).

### Observations on the contract text (findings, no rule changed)

- **Decimals in the 5.4 move search.** For each start, 5.4 takes the shortest span that
  meets 5.2's end rule, and the quote may end at any `.`. A passage sentence that holds a
  decimal ("reached 41.5 exact match.") therefore ends early at "41.". That span fails 5.3 for
  a claim stating 41.5, so the sentence can never be the quote from its own start. The
  evaluator applies 5.4 as written (`course_rules.find_quote`).
- **5.3 is a code check (C5).** A claim with no number, name or comparative passes against
  any whole sentence. The first candidate in rank order then gives the quote, whatever it
  says.

### For A7: start rules not enforced by code

Section 20 orders the paid steps: P-B starts only after P-A, and V only after step 9. The
harness has no paid command, so it does not enforce either rule. When A7 wires the paid
commands, each needs a gate that refuses unless its predecessor is recorded as complete, for
example in the courses ledger or a step record under `data/eval/courses/`.
