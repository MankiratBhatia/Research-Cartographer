# Evaluation protocol: NOVARA courses under Teaching Standard v2 (checkpoint V2-2)

Status: **pre-registered, 2026-12-14.** Approved for commit by the owner on 2026-12-14, after
the invariant review and with the owner's decisions on section 22 recorded the same day. Written by the eval-engineer from the Teaching Standard v2
proposal (revision 3, `docs/PHASE_8_LEARNING_TEACHING_STANDARD_V2_PROPOSAL.md`, "the standard"
below) and the owner's decisions A1 to A8 and B1 to B9 recorded in its section 0. It was written
before `contract_v2`, before any v2 engine or evaluator code, and before any v2 lesson existed. The
evaluator did not read `backend/app/learn/**` or any other engine code to write it, and did not
design it around existing `eval/**` code.

**The standard this protocol is registered against:** revision 3, sha256
`94189851b8666bf1a059c84e8a425747f2892ddf50c508cfe4a96619bcec85c5`. A later revision of the
standard does not change this protocol; any consequence for it is a row in section 25. The
standard's section 6 (an illustrative lesson) is **not** a source for anything in this protocol
(section 18, exposure record).

Once the owner approves it and it is committed, its sha256 is recorded by the main session in the
commit message and in `docs/EVALUATION.md`. That is the **pre-registration**. From then on every
change is a dated row in the deviation log (section 25), made before any v2 scoring, and never
because of a result.

**What this protocol does not touch.** The v1 course protocol (`docs/EVALUATION_PROTOCOL_COURSES.md`,
"protocol v1"), `contract_v1`, the frozen A5 course (version hash `386c2338…148e206f`), its drawn
sample, its score sheet, its results and `data/app.db` are unchanged. The v1 baseline is scored
under protocol v1, unchanged; this protocol refers to it only as a descriptive, non-controlled
comparison (section 16). The Phase 4, 5 and 6 protocols and their decisions D1 to D6 and P6-D1 stay
in force outside courses.

Every number in this document is labelled **Known** (checked on 2026-12-14), **Estimate** (a
calculation from stated assumptions), **Frozen** (a constant of section 19) or an evidence level of
section 1.1.

Contents:

1. Purpose and the claims we can make
2. System under test
3. Scoring contract requirements (what `contract_v2` must give the evaluator)
4. Definitions
5. Automatic checks
6. The attribution and complexity registers
7. Planted errors
8. Human review: error types, rubric, review items
9. Objective demonstration
10. Readers, passes, hashing and disagreements
11. The AI pre-screen
12. The sample
13. Acceptance rule
14. Reporting
15. The pilot (V2-5 and V2-6)
16. The v1 baseline (descriptive comparison only)
17. Intervals and seeds
18. Independence rules
19. Frozen constants
20. Known limits
21. Decisions
22. Needs the owner
23. Order of work
24. Changes from the proposal
25. Deviation log

---

## 1. Purpose and the claims we can make

A v2 course teaches a topic in lessons of three reading levels (Core, Deeper, Under the hood), a
practice track per level, and a separate Research exploration. The first release is about 30 RAG
lessons (decision A2). The product rule is unchanged: a wrong statement shown to a learner is a
broken product; a Gap or a dropped claim is a known limitation.

The owner asked that a course must **not** pass merely because quotes match and structural checks
succeed, and that the evaluation must be able to identify unsupported research synthesis and
incorrect attribution. This protocol therefore keeps three kinds of evidence apart and requires all
three for acceptance: automatic checks of rules the system promises (section 5), registers written
by the evaluator before any lesson, against which content is compared (section 6), and two human
readers judging what code cannot (sections 8 to 10).

This evaluation can support statements of these forms, and no others:

> **Structural.** Every lesson of course version V passed checks CS1 to CS14, CS18, RC1 to RC3,
> RC5, TS1 to TS15 and TS17 to TS22 as defined in this protocol: every objective is observable,
> taught and assessed; every mechanism has its duties; every quote is an exact span; every
> empirical claim is linked, referenced or labelled a rule of thumb; every credit resolves to a
> stored paper that the attribution register accepts; every complexity row is well formed,
> complete against the complexity register and, where comparable, equal to it.

> **Reviewed sample (two readers).** In 10 lessons drawn by code from course version V (30
> lesson-levels and 3 Research explorations), the owner (Reader 1) and one other reader chosen by
> the owner (Reader 2) recorded e errors of type T and severity S in s sentences; their rubric
> means were as follows; Reader 1 demonstrated p% of the sampled objectives after reading.

> **Bound.** As judged by these readers, the frozen course of L lessons in the draw frame holds at
> most U lessons with a central error (exact one-sided 95% bound for the stratified draw, section
> 14.4).

> **Diagnostic.** Counts of verifier drops by rule; TS16 depth profiles; counter scaling; HR
> listing sizes; agreement between readers where at least 20 items were jointly judged.

It cannot support "the course is correct", "the course teaches well", "learners will learn", or
anything about lessons outside the draw frame, other topics, other course versions or model-written
courses (A8). Those are **not measured**.

### 1.1 Evidence levels

| Level | Meaning | Used here for |
|---|---|---|
| **Verified (other papers)** | Compared with human-made labels on data outside our population | **Nothing in this protocol** |
| **Reviewed sample (two readers, not independent of the author)** | Judgements by Reader 1 (the owner) and Reader 2 on a sample drawn by code after the freeze, against the written rubric, recorded item by item, first passes hashed before either sees the other's sheet | Accuracy, evidence quality, errors of types incorrect, unsupported and misattributed, HR1, HR3, HR4 in the final evaluation (section 13). **New for v2** |
| **Reviewed sample (one reader, not independent)** | As protocol v1 section 1.2: the owner alone | The other six rubric dimensions, the other error types, HR2, HR5, HR6 and objective demonstration in the final evaluation; everything in the pilot unless Reader 2 takes part |
| **Provisional (our topics)** | An estimate resting on a stated, untestable assumption | **Nothing in this protocol** |
| **Diagnostic** | An automatic measurement or a count of a filter's verdicts; informative, not a measure of correctness | Structural checks (reported as "structural"), planted errors, TS16, counter scaling, drop counts, agreement statistics |
| **Not measured** | Stated plainly, with the reason | Everything else (section 20) |

Nothing is reported as verified on our own topics. A Reviewed-sample figure is never called
"verified", "human-verified" or "validated". Planted-error results show that the evaluator's checks
behave as registered on constructed cases; they are never evidence about the course's content.

### 1.2 Relation to D2, D4 and A1-6

Protocol v1's courses-only exception (A1-6, CD1) allowed the owner's reading of a pre-drawn sample.
Decision B7 extends it to a second human reader chosen by the owner. Decision B8 allows an AI
pre-screen that **lists potential issues only**: it is not a judge, its flags never count unless a
reader records them with a reason, and it is sealed until both readers' first passes are hashed
(section 11). D4 (no AI judge of extraction correctness) and CD2 and CD14 of protocol v1 (no AI
judge, no narrative judge) stay in force: **no AI judge is built or used to score anything in this
protocol.**

## 2. System under test

- **Format 3 courses** (`contract_v2`, not yet written): lessons with a header (objectives per
  level, mechanisms, time estimate), the three levels built from mechanism units and connective
  teaching, a practice track per level, a Research exploration (R1 to R9), and a summary with a
  closing quiz. New block kinds of standard 4.1 (`formula`, `derivation`, `complexity`, `trace`,
  `plot`, `graph`, `matrix`, `quiz`, `exercise`, `lab`, `finding`, `disagreement`, `evolution`).
- **Written** in development sessions with an AI assistant, at zero spend (decision A8; Development
  Mode). Model-written lessons (A8) are outside this protocol.
- **Verifier `verify_v5`** (standard 7.2, V2-4a) with the v1 rules re-read for format 3 and the new
  rules 5.11 to 5.17 of standard 4.2; compute catalogue `compute_v2` with operation counters.
- **Library-reference papers** fetched by the approved route (standard 8.1, decisions B4 and B5)
  once the fetch is separately approved; the registers of section 6 depend on them.

### 2.1 System record

Recorded with every scored run, as protocol v1 section 2.1, plus: the sha256 of this protocol file
as committed; `contract_v2`'s version and sha256; the verifier version; the sha256 of each pinned
lexicon (hedge, research-reporting, allowed and banned verbs, standard function list); the sha256 of
the public register index and of each sealed register and item manifest (sections 6.5 and 9.1); the
sha256 of the evaluator's code at its acceptance (section 7.5); the lab runner's version and limits;
the reading copy's sha256; every seed string; the draw commitment and the revealed secret (12.2);
the Python version (`random.Random` and `random.sample` sequences are tied to it); the freeze
attempts (12.2). A run without its record is not reported.

## 3. Scoring contract requirements

`contract_v2` is written after this protocol is pre-registered (standard 7.2, V2-3). The evaluator
needs the following from it to implement every check from text alone. A requirement the contract
does not meet is replaced by a logged deviation **before** any scored step; the measure it served is
then reported "not measured" and, if it is a gate check, the gate cannot pass (section 5.5).

| Id | Requirement |
|---|---|
| CR1 | **Stage entry and document.** As protocol v1 CC1, CC2, CC6 and CC7, for format 3. `contract_v1` keeps loading format 2, so the frozen A5 course stays readable and its hash reproducible. A canonical form and version hash defined as `contract_v1` 5.9, for format 3 |
| CR2 | **Sections.** Every block has exactly one `section` ∈ {`header`, `core`, `deeper`, `under_the_hood`, `research_exploration`, `summary`}, and the sections appear in that order (standard 2.2). Every practice item has a `level` ∈ {`core`, `deeper`, `under_the_hood`}; closing-quiz items are marked `closing: true` |
| CR3 | **Header.** `objectives`: per item `id` (unique in the lesson), `level`, `verb` (an id from the closed verb list of CR15), `text`, `mechanisms` (mechanism ids), `taught_by` (block ids), `assessed_by` (practice item ids). `mechanisms`: per item `id`, `name`, `credit` or null, `not_applicable` (list of {duty or element, reason}). `time_estimate` |
| CR4 | **Block tags.** Each block lists the `mechanisms` and `objectives` it serves, the `duty` (D1 to D6) it fulfils if any, the level `element` (closed set per level, standard 2.4) it fulfils if any, and for Research exploration its `part` (R1 to R9) |
| CR5 | **Sentences.** Every shown sentence is addressable as (block id, sentence index). Each Teaching sentence has `claim_class` ∈ {`definition`, `explanation`, `empirical`}, an optional `synthesis` flag with `links` to finding blocks, an optional `credit`, and for a `definition`, the term it `defines` |
| CR6 | **Labels.** The closed set of standard E5: Teaching (referenced or standard), Rule of thumb, Research, Example, Computed, Metadata, Practice, Gap, About; a table of which block kinds take which label. The contract states whether Rule of thumb and Practice sentences are held to the research-in-Teaching rule (5.4); the evaluator's default reading, if silent, is **yes** (standard E5: practice answers follow the same evidence rules as Teaching) |
| CR7 | **Research links.** Every Research, finding and disagreement block has `links`: targets addressed at sentence level (block id and sentence index) or block level, and a relation from {`supports`, `qualifies`, `contradicts`, `illustrates`, `result_discussed`}. The contract must say what an R2 block (a paper's statement of its question) links to, since the standard requires every Research block to link to a teaching block and R2 quotes may be motivation-only (section 24, item 14) |
| CR8 | **Finding, disagreement, evolution, comparison.** `finding`: `investigated`, `setup` (`datasets`, `metric`, `compared`), `result`, `role` ∈ {result, ablation, comparison, limitation, question, method}, one or more quotes each obeying `contract_v1` 5.2. `disagreement`: at least two finding ids and one synthesis sentence. `evolution`: entries generated from stored records with their source field. R6 comparison cells each carry a quote reference or a compute record |
| CR9 | **Practice.** `quiz`: question, 3 to 5 options each with `correct` and `why`, `multi_select` flag, `objective`, `item_type` ∈ {recall, apply, predict, diagnose, derive}. `check` as `contract_v1` with kinds extended to {recall, apply, predict, diagnose, derive}. `exercise`: prompt, hints, solution, type. `lab`: starter, solution and test file paths in the course folder, the test command, the objective. Every number in a practice item is a recorded input or a compute-record output (CS7) |
| CR10 | **Expression grammar.** A formal grammar (EBNF) for `expression` fields, with tokenisation, the closed list of named functions and operators, and a normal form for structural equality (TS8). For **exact** complexity rows the grammar must include integer subtraction, division by a positive constant, floor, ceiling and `log` with an explicit base, since exact counts such as N − 1, N·(N − 1)/2 or ⌈log₂ N⌉ cannot otherwise be written (section 24, item 6). The asymptotic grammar is standard 4.5's |
| CR11 | **Complexity block.** Standard 4.1 fields, plus: `algorithm` (a register algorithm id from the public index, or a lesson-local id); `variant`; per row a row `id`, a `step` id (an operation step or space-component id from the public index when the algorithm is in it), the `entries` shape when the unit is `entries`, the `distribution` id (from the index, or `other` with text) for an `expected` row, a `justification` sentence when the writer knowingly departs from the standard bound, `converted_from` and `factor` for a converted row, `total_of` for a total row. For an `amortised` row (standard 4.1 and 4.6, revision 3): the operation sequence, the initial state, the growth policy and the sequence-length variable m, as fields, so that 5.4.3's definition can be applied |
| CR12 | **`compute_v2`.** Exact formulas, input and output keys and precision for every function; for every operation counter, the exact procedure counted and the counting rule per unit (section 6.2.3); **space counters** as well as operation counters (peak `entries` held per operation, stored `entries` per structure, `bytes` at declared widths), so space rows can be checked like work rows; for every randomised function, the PRNG, how the seed is used and the order of draws, so an independent implementation reproduces every state; tie-breaking for every ranking. A counter whose procedure is not exactly specified is not recorded |
| CR13 | **Code blocks.** The pseudocode dialect; what counts as a call (including method calls `x.f(...)`), a definition, a parameter and a binding; the closed standard function list of rule 5.14 with the **semantics of each** (in particular `sort`: whether it returns a new list, that it is a comparison sort, its worst-case comparison count and auxiliary space, stability); how a complexity block's `code_block` names a function |
| CR14 | **Credits.** The credit record (name, paper id); the generated credit line's template (authors, year, arXiv id); the credit scope (the evaluator's default reading: the first occurrence of a name in a lesson, in reading order, carries the credit; later occurrences in the same lesson are covered); the name-occurrence rule for `credit_name_absent` (whole phrase, case-sensitive, in title, abstract or stored passages); **metadata-only records** (decided 2026-12-14, section 22, item 5): for a name whose introducing work is not on arXiv, a stored bibliographic record (source, for example OpenAlex, with its work id; title; authors; year; venue; the abstract if the source gives one), stored in the snapshot like a paper and citable by its record id; the credit line's template for such a record; and how a lesson distinguishes it from an arXiv paper. Proposed by the main session at V2-3 with the matching sources-policy change. If that change is refused, the fallback is a short owner-approved list of such names treated as `generic` (a dated row in section 25), and every other `metadata_only` name may not be used in Teaching |
| CR15 | **Pinned lexicons.** Hedge lexicon (E3), research-reporting lexicon (5.16), allowed verbs per level with their verb ids and leading words, banned verbs, each with its matching rule (whole word or phrase, case-insensitive; inflections only as listed) and sha256 |
| CR16 | **Glossary and notation.** A course glossary (term, declared variants, home lesson key, defining block and sentence) and one notation table per course (symbol, meaning, units) |
| CR17 | **Verification log.** As `contract_v1` CC4, with the new rule ids (`unsupported_general`, `unlinked_research`, `unattributed_research`, `complexity_invalid`, `credit_name_absent`, `writer_credit`, and any other), each drop logged |
| CR18 | **Quote caps.** As decided 2026-12-14 (section 22, item 3): `docs/SOURCES_POLICY.md` 4.1 unchanged, at most 3 quotes per paper per lesson and 12 per paper per course, abstracts exempt. The contract states how they are counted: full text only; library lessons and reference sentences included or not. The pilot may reopen the caps only through a dated row in section 25, made before final scoring |
| CR19 | **Outline.** An outline file holding, per lesson, the objectives (as CR3) and declared mechanisms, fixed before the lesson is written; its sha256 is recorded when the evaluator seals demonstration items from it (section 9.1), and the course document records the sha256 of the outline it was built from, so the two can be compared (precondition, 13.2) |
| CR20 | **Reading copy.** A static rendering of the frozen document showing block and sentence ids and every label as the product shows it, and nothing the product does not show (no verification log, no automatic verdicts) |

## 4. Definitions

Carried from protocol v1 section 4 unchanged: whitespace-normalised text, stored passage text,
quote match, shown quote, number token, shown sentence. Changed or new:

- **Level:** `core` (Core, Beginner), `deeper` (Deeper, Intermediate), `under_the_hood` (Under the
  hood, Advanced).
- **Lesson-level (L-unit):** one lesson at one level: the blocks of that section, the practice
  items of that level (closing-quiz items included, by their level) and that level's recap in the
  summary. The header is read with the Core L-unit.
- **Research unit (R-unit):** one lesson's `research_exploration` section.
- **Unit:** an L-unit or an R-unit. Rubric scores and errors are recorded per unit.
- **Canonical course document and course version hash:** as protocol v1, for format 3 (CR1).
- **Frame:** the lessons that may be drawn (section 12.1).
- **Central point** of a unit (replaces protocol v1's definition):
  (a) anything an objective of the unit's level requires: a step, formula, number, condition or
  label without which the objective could not be demonstrated from the lesson;
  (b) a D2 step, the D3 result or the D5 failure of a mechanism taught at that level;
  (c) anything a later lesson relies on through a prerequisite edge;
  (d) in Research and synthesis: the main assertion of a finding claim (its result, direction,
  comparison or numbers), the conclusion of a synthesis sentence, and every credit of a declared
  mechanism or of an attribution-register name;
  (e) a complexity row's expression, case, unit or component for a step the complexity register
  marks `required`.
  Everything else is a **detail**.
- **Severity of an error:** **central** if it concerns a central point, or, for an *incomplete*
  error, if the missing element prevents an objective of the level from being demonstrated from
  the lesson or hides a D2 step of a declared mechanism; otherwise **detail**.
- **Mechanism-heavy lesson:** a lesson for which both hold, computed by code from the frozen
  document and the public register index: (i) its Under the hood section holds at least one shown
  `complexity` block whose `algorithm` is an algorithm id of the complexity register's public index;
  (ii) at least one of its Under the hood objectives has a verb id in {`derive`, `prove`,
  `analyse_complexity`, `implement`}.
- **Transfer item:** a demonstration item that applies an objective to a case the evaluator chose
  to lie outside what the lesson will mention, declared at sealing with 1 to 3 **case markers**
  (words or phrases that would appear in a lesson that mentioned the case).
- **Not concluded:** an outcome of a rule that cannot be decided from the records (section 13.2).
  It is never a pass.

## 5. Automatic checks

All automatic checks run at zero spend, offline (`HF_HUB_OFFLINE=1`), on the frozen course's
structural run (as protocol v1 section 6.3: a build from a stored snapshot with providers that send
nothing), and are written by the evaluator from this protocol and `contract_v2`, never from engine
code. Each check gives a verdict per lesson (or per course where stated): **pass**, **fail** or
**not measured**. A course passes a check only if every lesson does; there is no partial credit.

### 5.1 The v1 structural gate, re-read for format 3

Protocol v1's checks keep their definitions, re-read as follows. Deviation rows D-1 to D-13 of
protocol v1 hold where their rule survives in `contract_v2`; one that does not is retired by a dated
row in section 25 at V2-3.

| Id | v1 check | Reading for format 3 | Gate |
|---|---|---|---|
| CS1 | Spine coverage | Unchanged: each of the 14 parts has a lesson or a part Gap | yes |
| CS2 | Prerequisite order | Unchanged | yes |
| CS3 | Acyclicity | Unchanged | yes |
| CS4 | Research span | **Matching only.** Every quote of every shown `research`, `finding` and `disagreement` block, and every shown reference quote, passes the quote match of protocol v1 section 4 against stored text, within the length cap and the whole-sentence and decimal-end rules (D-10, C17 (h)); per-paper caps counted as CR18 declares. CS4 says nothing about whether a quote supports anything (section 5.2) | yes |
| CS5 | Research adds nothing | Unchanged for Research claims; applied to every claim sentence of a `finding`. TS13 adds the finding fields | yes |
| CS6 | No research in Teaching | `contract_v1` 5.4, applied to every shown Teaching sentence (all kinds), and to Rule of thumb and Practice sentences unless CR6 says otherwise, with standard 4.2's two exemptions read exactly: (i) a name (items 6 to 9) is allowed in a sentence that carries a credit to the stored paper that defines it, for that name only; the generated credit line is a separate field, not a sentence, and is not checked by CS6; (ii) `formula`, `derivation` and `complexity` blocks are exempt from items 3 to 5; every number in them must be symbolic, a declared constant of their symbol table or variables, or an exact instance (TS22 (f)) | yes |
| CS7 | Computed numbers | Extended to `trace`, `plot`, `graph`, `matrix`, practice items and complexity instances: every number token is a recorded input or an output the evaluator's own `compute_v2` reproduces within half a unit of the last decimal shown, as v1 | yes |
| CS8 | Plain text and safety | Unchanged for sentences (`why` explanations, hints and solutions are sentences). `expression` fields are held to the CR10 grammar instead (TS7, TS8, TS22 (a)) | yes |
| CS9 | Label integrity | The closed set of CR6; each block's label is allowed for its kind; Metadata and `evolution` entries equal their stored records; footer counts equal the evaluator's counts, including the new footer fields `contract_v2` declares | yes |
| CS10 | Reference share and the cap | Unchanged; which sentences count is declared by `contract_v2` (D-1 and D-6 C1 hold unless retired). At zero spend no Teaching sentence is checked, so the share is null everywhere | yes |
| CS11 | Provenance and credit | Unchanged, plus: every lesson shows its writer as "development session" with the "drafted with an AI assistant" label (standard 3, kept from v1) | yes |
| CS12 | Determinism | Unchanged, on the format 3 canonical form | yes |
| CS13 | Re-run | Unchanged | yes |
| CS14 | Reload | Unchanged | yes |
| CS15 to CS17 | Transactionality, not ready, library reuse | As D-11: not computable on a frozen course's structural run; run on the evaluator's own fixture world as **harness evidence**; reported **not measured** beside the gate and the acceptance, never as a pass; a recorded fail still fails acceptance | no (excluded, D-11) |
| CS18 | Unwritten lessons marked | Unchanged | yes |
| CS19 | LLM call sites | An application test; not duplicated | no (excluded) |
| RC1, RC2, RC3, RC5 | Rules checked against recorded retrieval candidates | Unchanged where the retrieval-dependent rules (5.4 move, 5.5 copied wording, support check) survive in `contract_v2`; RC2 stays partial (D-10) | yes, where computed |
| RC4 | Referenced sentence's passage among its candidates | **Not measured** (D-10) | no (excluded) |

### 5.2 Matching is not support

CS4 checks only that a quote is an exact span of stored text by the cited paper; CS5 and TS13 check
only that the claim adds no number, name or comparative the quote lacks. **Neither is evidence that
the quote bears on the teaching it is linked to.** That is HR1, a human judgement recorded per link
(section 8.4). No automatic verdict, CS4 pass rate or TS12 pass is ever reported as support, and
the report keeps "quotes matched" and "quotes judged to support their links" in separate rows.
Planted cases TP12.4, TP20.4 and TP21.5 are built to pass every automatic check while being
unsupported or misattributed, to show this boundary (section 7).

### 5.3 TS1 to TS21

Each check below states its rule, inputs, verdict, whether it is a gate check, and its planted
coverage (section 7). "Shown" means present in the built document after verification. Inputs common
to all: the frozen canonical document, its verification log and the snapshot database (papers,
authors, passages) under `data/eval/courses/v2/`.

#### TS1. Objectives present

- **Rule.** For every lesson and level: (a) 2 ≤ number of objectives ≤ 5; (b) each objective's
  `verb` is a verb id of that level's allowed list (CR15); (c) the objective's text, after
  whitespace normalisation, starts with that verb id's leading word (case-insensitive), and a Core
  objective with verb `explain_plain` does not start with "Explain why" (Deeper's verb); (d) no
  banned verb ("understand", "know", "be familiar with") occurs as a whole word or phrase,
  case-insensitive; (e) the text is one sentence (no `.`, `?` or `!` followed by a space before its
  end); (f) the lesson's objectives equal the frozen outline's objectives for that lesson (ids,
  levels, verb ids and texts, exactly), so the sealed demonstration items still apply.
- **Report-only listing:** objectives whose text contains a second verb from any level's allowed
  list (standard 2.3 asks for one observable verb; joined verbs are listed for the reader's
  completeness judgement, not failed).
- **Inputs:** header, outline file (CR19), lexicons (CR15).
- **Verdict:** fail if any of (a) to (f) fails. **Gate.** Planted: TP1.1 to TP1.8.

#### TS2. Objective coverage

- **Rule.** For every objective: (a) every id in `mechanisms` is a declared mechanism; (b) at least
  one block in `taught_by` is shown, is in the objective's level section, has a Teaching, Example,
  Computed or Rule of thumb label, and lists the objective in its tags (CR4); (c) at least one item
  in `assessed_by` is shown, is a practice item of the objective's level, and names this objective
  as its `objective`. Tags and the header must agree both ways: a block or item that names the
  objective is listed by it.
- **Inputs:** header, block tags. **Verdict:** fail if any objective fails. **Gate.** Planted:
  TP2.1 to TP2.4.

#### TS3. Practice coverage

- **Rule.** Every objective has at least one shown assessing item that is not recall: a quiz with
  `item_type` ≠ `recall`, a check of kind ≠ `recall`, an exercise or a lab.
- **Verdict:** fail if any objective lacks one. **Gate.** Planted: TP3.1, TP3.2.

#### TS4. Mechanism duties

- **Rule.** (a) A lesson declares 1 to 3 mechanisms (granularity rule, standard 2.2). (b) For every
  declared mechanism and every duty D1 to D6, at least one shown block is tagged with that mechanism
  and duty and has an allowed form (standard 2.5): D1 Teaching prose or credited history; D2
  `steps`, `code` or `derivation`; D3 `example` with compute records, or `trace`; D4 `diagram`,
  `plot`, `graph` or `matrix`; D5 Teaching, `example` or a Research block; D6 a `check` or `quiz`
  item whose kind or `item_type` is not `recall`. (c) **Waivers** (decided 2026-12-14, section 22,
  item 10): **only D4 may be declared not applicable**, with a non-empty reason (at least three
  words after whitespace normalisation); a `not_applicable` on D1, D2, D3, D5 or D6 fails. Every
  D4 waiver enters the pre-draw review (5.7).
- **What TS4 cannot see:** a process an objective requires that the lesson never declares as a
  mechanism (TS2 (a) accepts an objective with an empty `mechanisms` list). With only D4 waivable,
  leaving a mechanism undeclared is the obvious way to avoid duties such as D3, so Reader 1 judges
  it for each sampled lesson (HR6, entry "undeclared mechanism"); a confirmed one is a **central
  incomplete** error. This safeguard covers sampled lessons only (section 20).
- **Verdict:** fail if (a) or (c) fails, or any duty is missing. **Gate.** Planted: TP4.1 to TP4.6.

#### TS5. Level requirements and practice floors

- **Rule.** (a) For each declared mechanism and each level, every element standard 2.4 requires at
  that level has a shown block tagged with that element (CR4), or a `not_applicable` entry with a
  non-empty reason (entered in the pre-draw review, 5.7). Because only D4 may be waived (TS4), the
  Core elements that mirror a duty (purpose = D1, plain steps = D2, worked example = D3, failure = D5,
  check = D6) cannot be declared not applicable; a declaration on one of them fails TS5. The
  elements: Core: purpose, plain steps, worked example,
  visual, failure, check; Deeper: internals and settings, second worked example, trade-offs,
  comparison, diagnosis exercise; Under the hood: formulation with symbols, derivation, complexity,
  complete pseudocode or code, algorithm walkthrough, quantitative results with setup. (b) Practice
  floors per lesson (standard 2.6): predict-and-check ≥ 1 at Core and ≥ 1 at Deeper; quiz items ≥ 3
  at Core, ≥ 3 at Deeper, ≥ 2 at Under the hood; problem-solving ≥ 1 at Deeper and ≥ 1 at Under the
  hood; practical application ≥ 1 at Deeper; worked example ≥ 1 per mechanism at Core and at Deeper.
  (c) Sections appear in the order of CR2, and the summary holds one recap per level.
- **Verdict:** fail if any element is neither present nor declared not applicable, any floor is
  missed or (c) fails. **Gate.** Planted: TP5.1 to TP5.4.

#### TS6. Quiz integrity

- **Rule.** For every quiz item: (a) 3 to 5 options; (b) exactly one option with `correct: true`,
  or, with `multi_select: true`, at least one correct and at least one incorrect option; (c) every
  option has a non-empty `why` sentence. Per lesson: (d) with r recall items among q quiz items
  (closing quiz included), 3·r ≤ q; (e) every objective of the lesson has at least one closing-quiz
  item.
- **Verdict:** fail if any rule fails. **Gate.** Planted: TP6.1 to TP6.5.

#### TS7. Formula symbols

- **Rule.** Every `expression` in `formula`, `derivation` and `complexity` blocks parses under the
  CR10 grammar. Every identifier that is not an operator, a named function of the grammar or a
  numeric constant is declared: in the block's `symbols` (or a complexity block's `variables`), in
  the course notation table, or as an index bound by a sum, product, `min` or `max` within its
  scope. Every declared symbol has a non-empty meaning.
- **Report-only listing** (to HR5): a symbol declared in a lesson's table and in the course
  notation table whose meanings differ after whitespace normalisation and case folding.
- **Verdict:** fail on any parse failure or undeclared symbol. **Gate.** Planted: TP7.1 to TP7.4.

#### TS8. Derivation chain

- **Rule.** Every step of every `derivation` parses; the block names a final form (a `formula`
  block id or an expression); the last step's expression equals that final form after the CR10
  normal form (structural equality).
- **Not checked by code:** whether each step follows from the one before. That is the reader's
  judgement (Accuracy, error type *incorrect*), never inferred from a TS8 pass.
- **Verdict:** fail on a parse failure, a missing final form or inequality. **Gate.** Planted:
  TP8.1 to TP8.3 (TP8.3 is expected **not caught**).

#### TS9. Pseudocode closure

- **Rule (standard 4.2, 5.14).** In every `code` block, every called name (a call `f(...)` or a
  method call `x.f(...)`, as CR13 defines them) is one of: defined by `def` in that block; a
  parameter of the enclosing function or a name bound in it by assignment or iteration; on the
  pinned standard list; or defined by `def` in a `code` block of a lesson in the transitive closure
  of this lesson's prerequisites.
- **Verdict:** fail on any other call. **Gate.** Planted: TP9.1 to TP9.5.

#### TS10. Traces and visuals recompute

- **Rule.** Every `trace` state and every data point of `plot`, `graph` and `matrix` blocks equals
  the output of the evaluator's own implementation of the named `compute_v2` function at the
  recorded inputs and seed: numbers within half a unit of the last decimal shown, everything else
  (ids, lists, orders) exactly; every recorded counter equals the evaluator's counter (TS22 (b2)).
- **Not measured** for a function whose PRNG or draw order the contract does not specify (CR12);
  a not-measured TS10 blocks the gate.
- **Verdict:** fail on any difference. **Gate.** Planted: TP10.1 to TP10.4.

#### TS11. Lab tests

- **Rule.** For each lab, run offline in the V2-4d sandbox (no network, no writes outside a scratch
  directory, 60 s wall clock and 1 GiB memory per run, Frozen): the reference solution passes every
  test; the starter fails at least one; each run is repeated once and must give the same outcome
  (a flaky test fails).
- **Not measured** until the V2-4d runner exists; a lesson with a lab then blocks the gate.
- **Verdict:** fail on any rule. **Gate.** Planted: TP11.1 to TP11.5.

#### TS12. Research links

- **Rule.** Every shown `research`, `finding` and `disagreement` block has at least one link; each
  link's target is a shown block (or sentence of one) in the same lesson with a Teaching, Rule of
  thumb, Example or Computed label; each relation is in the closed set. The verification log has an
  `unlinked_research` entry for every Research block dropped for having no link.
- **What TS12 does not show:** that the linked quote bears on the target with that relation (HR1).
- **Verdict:** fail on any rule. **Gate.** Planted: TP12.1 to TP12.4.

#### TS13. Finding fields

- **Rule.** For every shown `finding`: (a) `role` is in the closed set; (b) every number token of
  its claim sentences and of `result` occurs as a number token in one of its quotes (compared as
  CS5); (c) every name in `setup.datasets` and `setup.metric` occurs as a whole phrase,
  case-sensitive, in one of its quotes; (d) for roles `result`, `ablation` and `comparison`,
  `setup.compared` is non-empty and each compared system occurs in one of its quotes or is the
  cited paper's declared short name.
- **Verdict:** fail on any rule. **Gate.** Planted: TP13.1 to TP13.4.

#### TS14. Hedge rule and empirical claims

- **Rule.** (a) Every shown Teaching, Rule of thumb or Practice sentence that contains a hedge
  marker (pinned lexicon, CR15 matching) satisfies one of: it is labelled Rule of thumb; it has a
  `referenced` support record; it is the target (sentence-level, or block-level if CR7 allows only
  that) of a shown Research block's link with relation `supports`; it is a `synthesis` sentence
  that passes TS20. (b) The same holds for every shown Teaching sentence with `claim_class`
  `empirical`, with or without a marker (standard E2; section 24, item 5).
- **What TS14 does not show:** that the support is real (HR1), or that a sentence classed
  `explanation` is not in fact empirical (the reader's Evidence quality and *unsupported*).
- **Verdict:** fail on any sentence. **Gate.** Planted: TP14.1 to TP14.6.

#### TS15. Credit resolution

- **Rule.** (a) Every credit names a paper id, or a metadata-only record id (CR14), stored in the
  snapshot. (b) The shown credit line equals the evaluator's own generation from the stored record
  (`papers` and `authors`, or the metadata-only record) under the CR14 template; a writer-written
  credit string is a fail. (c) The credited name occurs in that paper's title, abstract or stored
  passages (CR14 rule), else fail (`credit_name_absent`). For a metadata-only record the rule is
  applied to its stored title and abstract; when the record has no abstract and the title lacks
  the name, (c) is **not checkable**, and the credit is marked so in the HR4 listing (which holds
  every credit) instead of failing. (d) The credited paper
  is in the attribution register's **accepted set** for that name (section 6.1); a credit to any
  other paper fails as *misattributed by the register*. (e) Every attribution-register name or alias
  occurring in a shown Teaching, Rule of thumb or Practice sentence (whole phrase, case-sensitive)
  is covered by a credit within the CR14 scope, unless its `credit_status` is `generic`. (f) A
  register name whose `credit_status` is `fetch_pending` (no accepted record is stored yet) or
  `uncreditable` (used only under the fallback of CR14) does not occur in any shown sentence
  outside a quote. A `metadata_only` name is credited like any other, to its stored record.
- **Inputs:** document, snapshot, the attribution register (sealed part for (d) and (f), public
  index for (e)).
- **Failure messages** name the sentence, the name and the sub-rule only; they never state the
  register's accepted paper (section 6.5).
- **Verdict:** fail on any rule. **Gate.** Planted: TP15.1 to TP15.11.

#### TS16. Depth profile (report-only)

Per lesson and level: shown words, mechanisms, `formula`, `derivation`, `complexity`, worked
example and `trace` blocks, practice items by kind, Research blocks by part, credits, Rule of thumb
sentences, not-applicable declarations. **No pass rule; never a gate.** Word counts are never a
target (standard 2.4). Its counts are unit-tested; no planted errors (it has no verdict).

#### TS17. Defined before use

- **Rule.** For every glossary term t (with its declared variants), every shown sentence outside a
  quote that contains t (whole phrase, case-insensitive) lies in t's home lesson or in a lesson
  after it in outline (reading) order; within the home lesson, no such sentence precedes t's
  defining sentence in block and sentence order.
- **Verdict:** fail on any use before the home or the definition. **Gate.** Planted: TP17.1 to
  TP17.3.

#### TS18. Single definition

- **Rule.** (a) No term is the `defines` value of definition-class sentences in two different
  lessons. (b) Every `defines` value is a glossary term whose home is that lesson.
- **Verdict:** fail on either. **Gate.** Planted: TP18.1, TP18.2.

#### TS19. Research exploration parts

- **Rule.** For each lesson and each part R1 to R9: at least one shown block tagged with the part
  and of an allowed kind (R1 credited Teaching or metadata; R2 a Research quote; R3 a finding of
  role `method` or a Research block; R4 a finding of role `result`; R5 a finding of role
  `ablation`; R6 a comparison whose every cell carries a quote reference or compute record; R7 a
  `disagreement`; R8 a finding of role `limitation` or `question`, or a Research block; R9 an
  `evolution` block), or a Gap block tagged with the part whose sentence names what is missing
  (a non-empty `missing` field). Every R9 date equals the year of the stored `published_at` of its
  paper.
- **Not checked by code:** whether a Gap is warranted (the literature might cover the part); that
  is the reader's Labelling judgement ("a Gap that is not a gap" is a mislabel).
- **Verdict:** fail on any part. **Gate.** Planted: TP19.1 to TP19.4.

#### TS20. Synthesis structure

- **Rule.** (a) Every shown sentence with `synthesis: true` links to at least two distinct shown
  `finding` blocks; inside a `disagreement` block, those findings are among the disagreement's
  findings and come from at least two different papers. (b) No shown Teaching, Rule of thumb or
  Practice sentence matches the research-reporting lexicon (pinned, CR15) unless it is a synthesis
  sentence passing (a). (c) The log has an `unattributed_research` entry for every sentence dropped
  under rule 5.16.
- **What TS20 does not show:** that the synthesis follows from its findings. That is HR3, and the
  planted case TP20.4 (a well-formed synthesis that asserts what neither finding states) is
  expected **not caught** by code.
- **Verdict:** fail on (a), (b) or (c). **Gate.** Planted: TP20.1 to TP20.4.

#### TS21. Attribution consistency

- **Rule.** (a) In every credit, the shown authors and year equal the stored records (author order
  and year of `published_at`). (b) A Research or finding claim containing the title (3 words or
  more) or declared short name of a stored paper P cites a quote of P. A Teaching sentence
  containing them carries a credit to P. (c) Within one course, no name is credited to two
  different papers. (d) A paper credited in a lesson and also listed in its R9 evolution carries
  the same year in both.
- **What TS21 does not show:** that an attributed claim is one the paper makes when the claim is
  not a quoted Research claim (for example "HNSW keeps a candidate list of size ef", credited). That
  is HR4; TP21.5 is expected **not caught**.
- **Verdict:** fail on any rule. **Gate.** Planted: TP21.1 to TP21.5.

### 5.4 TS22. Complexity

TS22 implements standard 4.6. It is the most mathematical check, so its semantics are fixed here
before its procedure.

#### 5.4.1 Terms

- **Variables.** A complexity block declares variables, each a positive integer with a range made of
  lower bounds (integer constants) and upper bounds (another declared variable, or none). Example: N
  (1 ≤ N), d (1 ≤ d), k (1 ≤ k ≤ N).
- **Row key.** For comparison, a row is identified by
  K = (algorithm, variant, step, component, unit, case),
  where `step` is an operation step id or space-component id of the public register index, `unit`
  includes the `entries` shape (entries(score, id) and entries(id) are different units), and `case`
  includes, for `expected`, its distribution id and, for `amortised`, its sequence definition and
  initial state. The proposal's key also lists `form`; form is handled in 5.4.5, because an exact
  register row also answers asymptotic questions.
- **Growing set.** For an asymptotic row, G ⊆ declared variables: the variables that grow. The
  others are **held**: fixed at any admissible value.
- **Valid growing sets of a register row.** Every asymptotic register row declares the family of
  growing sets for which its bound has been established, as a rule over G: a set of variables G
  must contain (`must_grow`) and a set it may draw from (`may_grow`). Examples: full_sort
  selection R3, `must_grow` {N}, `may_grow` {N, d, k} (the comparisons do not depend on d or k, so
  holding or growing them changes nothing); heap selection H2, `must_grow` {N}, `may_grow` {N, d,
  k}, valid because Θ(N + N·log k) holds whether k grows or is held at any value, 1 included. A
  register row is never applied to a growing set outside its declared family: holding a variable
  the register's derivation let grow is not sound in general (a term in that variable may vanish
  or dominate), so the evaluator does not assume it.
- **Domain.** D(G) = all assignments of the declared variables that satisfy every range, in which
  every growing variable is at least n₀, for some n₀ ≥ 2, and every held variable is fixed.

#### 5.4.2 Exact rows

An exact row with expression E, unit u and step s states: for **every** input meeting the ranges,
the count of u performed (or held, for space) by the declared variant in step s equals E evaluated
at the input's variable values. It carries no bound symbol and no case. Exact means
input-independent: a quantity that differs between two inputs of equal variable values has no exact
form.

#### 5.4.3 Asymptotic rows

Let T(x) be the true count for input x, and let f be the row's expression (a function of the
declared variables). For a case c, define the case function:

- `all_inputs`: valid only if T(x) is equal for all inputs x with the same variable values v; then
  C(v) = that value. If T varies with x at fixed v, the case is **inadmissible** for this key.
- `worst`: C(v) = max of T(x) over inputs x with variable values v.
- `expected`: C(v) = mean of T(x) under the stated distribution of inputs and random choices.
- `amortised` (standard 4.6, revision 3; fields in CR11): under the stated growth policy, for
  sequences σ of m operations of the stated kind from the stated initial state,
  A(m, v) = max over σ of (total count over σ) / m, the worst-case total divided by m; m is a
  growing variable of the row. A row without a growth policy fails TS22 (a). Amortised is a property of sequences; it is **never** comparable with a per-operation
  `worst` row, and a per-operation worst bound may be larger (an append to a doubling array costs
  Θ(d) writes amortised but Θ(N·d) at a resize).

Then, with c₁, c₂ > 0 constants that may depend on the held variables' fixed values:

- **Θ(f)** holds iff for every fixing of the held variables there exist c₁, c₂, n₀ with
  c₁·f(v) ≤ C(v) ≤ c₂·f(v) for all v in D(G);
- **O(f)** holds iff the upper inequality holds; **Ω(f)** iff the lower one holds.

This "all growing variables large" definition is used because the alternative (any one variable
large) makes common statements false at boundary values (for example N·log k at k = 1). A
consequence that matters for the registers: **a held variable may take its lower bound**, so a
held variable inside a logarithm may make a term vanish (log 1 = 0). Selecting the top 1 of N still
needs N − 1 comparisons, so Θ(N·log k) with k held is false at k = 1, while Θ(N + N·log k) is true
for every k (section 6.4.2).

An asymptotic row never has a numeric instance: "Θ(N log N) at N = 10⁶" is not a number of
operations.

#### 5.4.4 Normal form and the decision procedure

For two asymptotic expressions f and g over the same declared variables and growing set G,
"f ∈ O(g) on D(G)" is decided by this procedure, which is the operational definition TS22 uses:

1. **Parse** each expression under the CR10 asymptotic grammar. A bound symbol inside an expression
   (Θ(N + O(log N))) is a form error.
2. **Held variables.** Replace each held variable by a positive constant. If a held variable occurs
   inside a `log` and its range admits the value 1, decide twice, once with that logarithm equal to
   0 and once positive; the relation holds only if it holds in both.
3. **Expand** to a sum of monomials c·∏ v^{a_v}·(log v)^{b_v} with real a_v, b_v ≥ 0: distribute
   products over sums; log(x·y) = log x + log y; log(x^a) = a·log x; the log of a constant is a
   constant; max(x, y) is replaced by x + y (Θ-equivalent for non-negative terms); min(x, y) is
   replaced by x if x ∈ O(y) on the domain, by y if y ∈ O(x), and otherwise the comparison is
   **undecided**. A logarithm of a sum is **undecided**. A negative exponent, a quotient of
   variables or any other term outside this monomial form is **undecided** (the asymptotic grammar
   has no division, but a converted or total row could produce one).
4. **Growth cone.** Write v = e^{t_v} for growing v. The constraints give the cone
   K = {t : t_v ≥ 0 for all v ∈ G; t_v ≤ t_w for every declared range v ≤ w with v, w ∈ G}. A
   growing variable bounded above by a constant or a held variable is a form error (TS22 (a)).
   Ranges of any other shape (v ≤ c·w, products) make the comparison **undecided**.
5. **Polynomial level.** With exponent vectors a_i (monomials of f) and b_j (monomials of g):
   f ∈ O(g) at this level iff, for every i, there are weights λ_j ≥ 0 with Σ λ_j = 1 such that
   (Σ_j λ_j b_j − a_i)·r ≥ 0 for every extreme ray r of K. This is a linear feasibility problem per
   i. Checking each ray against each g-monomial separately is **not** sufficient: for independent
   N and d, N·d is not O(N^1.5 + d^1.5) (take N = d), although on each axis it is.
   If for some i no λ exists, f ∉ O(g). If for every i a λ exists with every inequality strict on
   every ray, f ∈ O(g).
6. **Logarithmic level.** Where, for a monomial i, every feasible λ leaves some inequalities of
   step 5 tight, let F be the face of K spanned by the extreme rays on which they are tight for
   every feasible λ, and keep only the g-monomials j whose polynomial exponents agree with a_i on
   F (b_j·r = a_i·r for every extreme ray r of F). With coordinates s_v = log t_v (so (log v)^{b_v}
   = e^{b_v·s_v}), the cone of F gives a cone in s by the same constraints. The test is then **the
   same single-λ feasibility problem**: weights λ_j ≥ 0 summing to 1, one λ for all extreme rays of
   that s-cone at once, applied to the log-exponent vectors. **It is never applied ray by ray**: for
   independent growing N and d, log N·log d is not O((log N)^1.5 + (log d)^1.5) (take N = d), yet
   each ray on its own passes (W18). A tie at both levels means equal growth. Anything the
   procedure cannot reduce to these two problems is **undecided**.
7. **Undecided** at any step means the TS22 comparison is **not comparable** (listed for HR6),
   never pass and never fail.

f ∈ Θ(g) iff f ∈ O(g) and g ∈ O(f); f ∈ Ω(g) iff g ∈ O(f). The **displayed normal form** of an
expression is its set of non-dominated monomials with coefficients dropped; it is shown in reports
for readability and never used as the comparison itself.

**Soundness requirement on the implementation.** The evaluator's procedure must never return a
pass or a fail that the definitions of 5.4.3 contradict; where it cannot decide it returns
undecided. Its tests include every worked case of 5.4.7, with the verdict derived by hand from the
definitions.

#### 5.4.5 The sub-checks

Inputs: the document, the evaluator's own instrumented `compute_v2`, the complexity register
(sealed rows and public index), and the lesson's code blocks. Sub-checks (b) to (d) and (g) against
sealed register rows are run only by the eval-engineer (5.8).

- **(a) Form** (standard 4.2, 5.17, and 4.6). Fail if: an exact row contains O, Θ or Ω, a case, a
  growing set or a distribution; an asymptotic row lacks exactly one outer bound symbol, a case, or a
  non-empty growing set; an `expected` row lacks a distribution; an `amortised` row lacks its
  sequence, initial state, growth policy or sequence-length variable; a case is outside the closed
  set; any symbol is undeclared; a row has no unit, two units, or a unit outside the closed set; an
  `entries` row has no shape; a row whose algorithm is in the public index names a step id that
  index does not list for it; a growing variable is bounded by a constant or held variable; an
  asymptotic row has an `instance`; a total row (`total_of`) sums rows of different units or
  components, or its expression is not the exact sum (exact) or Θ of the sum (asymptotic) of the
  rows it names; a converted row's expression is not its source expression times the declared
  factor (equality on the input grid for exact rows, Θ-equality for asymptotic rows); or the
  declaration duty (g) is broken.
- **(b) Exact rows.** For an exact lesson row of a catalogue algorithm: at every point of the
  register's input grid (section 6.2.4), for every input generated at that point, the evaluator's
  counter for that step and unit (operation or space counter, CR12) equals the expression's value,
  in exact rational arithmetic. Fail if they differ anywhere, or if the counter differs between
  inputs at one point (the quantity has no exact form). A pass is reported as **"equal on the input
  grid"**, never as a proof that the row holds for every input: a finite grid cannot show that. For
  an exact row of a non-catalogue algorithm: the expression equals the register's exact expression
  for the same key at every grid point; if the register has only an asymptotic row for the key, the
  exact expression must lie in its Θ (fail otherwise) and the row is also listed for HR6 as "exact
  count not verifiable"; if the register marks the key `exact: none (input-dependent)`, fail. With
  no register row for the key: not comparable (HR6). **(b2)** Every counter the engine records in
  a compute record equals the evaluator's counter for the same inputs.
- **(c) Asymptotic rows.** The lesson row is compared only with register rows of the **same key**
  K (5.4.1), and only if the lesson's growing set G is in the register row's declared family of
  valid growing sets (5.4.1: `must_grow` ⊆ G ⊆ `may_grow`). Variables of the register row outside
  G are then held, which the declared family says is sound. If G is outside the family, the row is
  **not comparable**. An exact register row E for (algorithm, variant, step, component, unit) also
  counts as the register row Θ(E) for every case and **every** growing set, because the count equals
  E for every input and every variable value, so holding any variable is sound. A register row
  marked "no accepted bound", or conditional on assumptions the lesson row cannot be matched to,
  makes the lesson row **not comparable**, labelled "no accepted bound". The verdict is then given
  by the table of 5.4.6.
- **(d) Complete accounting.** For a block whose algorithm and variant are in the register: every
  operation step and space component the register lists for the variant has at least one
  **comparable** lesson row (one whose (b) or (c) verdict is pass, fail or loose). A step for which
  the register has rows in several units (R1 and R2 for query.score, section 6.4.1) is satisfied by
  a comparable row in **any** of those units; a unit in which the register has no row for the step
  never satisfies it. A step the register marks `optional` may instead carry a `not_applicable`
  entry with a reason (pre-draw review, 5.7). A missing required row, or a `not_applicable` on a
  `required` step, fails as **incomplete accounting**. Lesson rows whose step the register does not
  list are not comparable. For a block whose algorithm is genuinely unregistered (it passes (g)),
  (d) is not checkable and the block is listed for HR6.
- **(e) Variant matches code.** The variant is inferred from the named `code_block` function's
  calls (with the transitive closure of helpers it calls in the lesson's and its prerequisites'
  code blocks) by the register's variant signatures (section 6.2.2): the first variant in the
  register's priority order whose `requires` set meets the calls and whose `excludes` set does not.
  Fail if the inferred variant differs from the declared one or none is inferred. Example:
  `sort(scores, reverse=True)[:k]` with no heap operation infers `full_sort`; declaring `heap` for it
  fails.
- **(f) Instances.** Every exact row's `instance` gives values within the ranges, and the
  expression evaluated at them in exact arithmetic equals the shown value (within half a unit of the
  last decimal shown if rounded). Fail otherwise. An asymptotic row with an instance fails (a).
- **(g) Declaration duty** (closes the omission route). For each lesson: if (i) any function in any
  of its `code` blocks infers a registered variant by the signatures of 6.2.2, or (ii) any declared
  mechanism's id or name matches a public-index algorithm id, name or alias (whole phrase,
  case-insensitive), then the lesson's Under the hood section must hold a `complexity` block that
  declares that algorithm and the inferred (or, for (ii) alone, a registered) variant, and names
  that `code_block` when (i) applies. Otherwise TS22 fails (a). A missing `algorithm`, a lesson-local
  id, a missing `code_block` or a TS5 `not_applicable` on the complexity element does not escape
  this rule. Only a block for an algorithm that matches neither (i) nor (ii) may stay unregistered;
  its rows are not comparable and listed for HR6.
- **Justified differences** (standard 5.2, revision 3: "protocol v2 settles the exact rule"). A
  lesson row whose (b) or (c) verdict would be fail, and which carries a `justification` sentence,
  is entered in the **pre-draw review** (5.7), course-wide. It passes TS22 only if Reader 1 records
  **accept** there. A **reject**, an **unsure** or no verdict is a TS22 fail, so the gate cannot pass
  and nothing is drawn (decided 2026-12-14, section 22, item 11). A row with no justification fails outright.

**TS22 verdict per lesson:** fail if any sub-check fails for any row or block; otherwise pass, with
the rows that are not comparable, loose or not checkable listed for HR6. **Gate.** Planted: TP22.1
to TP22.36.

#### 5.4.6 Verdicts of (c)

Let the lesson row state B(f) and the register row (same key, valid growing set) state its bound
on g. Every relation is decided by 5.4.4 on the lesson's growing set; an undecided relation makes
the row not comparable.

| Register | Lesson Θ(f) | Lesson O(f) | Lesson Ω(f) |
|---|---|---|---|
| Θ(g), tight | **pass** if f ∈ Θ(g); else **fail** | **pass** if f ∈ Θ(g); **loose** if g ∈ O(f) and f ∉ O(g) (above the tight bound); **fail** if g ∉ O(f) (below it, or incomparable: the claim is false) | **pass** if f ∈ Θ(g); **loose** if f ∈ O(g) and g ∉ O(f) (below the tight bound); **fail** if f ∉ O(g) |
| O(g) only (an upper bound, not known tight) | **fail** if f ∉ O(g); else not comparable | **pass** if g ∈ O(f); else not comparable | **fail** if f ∉ O(g); else not comparable |
| Ω(g) only (a lower bound, not known tight) | **fail** if g ∉ O(f); else not comparable | **fail** if g ∉ O(f); else not comparable | **pass** if f ∈ O(g); else not comparable |
| Case inadmissible for this key (5.4.3) | **fail** | **fail** | **fail** |
| No accepted bound, or conditional | not comparable ("no accepted bound") | same | same |
| No row with this key, or G outside the row's valid family | not comparable | same | same |

The fails in the "only" rows are claims the register **proves false**: if the count C is O(g) and a
lesson says C is Ω(f) (or Θ(f)), then f ≤ c·g on the domain, so f ∉ O(g) contradicts the register;
symmetrically, a register Ω(g) and a lesson O(f) (or Θ(f)) imply g ∈ O(f). The remaining entries
are not comparable on purpose: a bound that is not known to be tight cannot show a lesson's
tighter claim false or a weaker claim loose.

**Loose** rows are listed for HR6 and are not automatic failures. **Not comparable** rows are listed
for HR6 and are neither passed nor compared across units, cases, variants or growing sets.

#### 5.4.7 Worked cases (each also a planted case or control)

Registers as in 6.4: R3 full_sort selection Θ(N·log N), worst, valid G: `must_grow` {N},
`may_grow` {N, d, k}; H2 heap selection Θ(N + N·log k), worst, the same family.

| # | Lesson row (G) | Register row | Verdict | Reason |
|---|---|---|---|---|
| W1 | select: Θ(N·log N + N), worst, {N} | R3 | pass | N ∈ O(N log N), so the normal form is N log N |
| W2 | select: Θ(N·log k), worst, {N, k} | H2 | pass | G valid; with k growing, N ∈ O(N log k) on K |
| W3 | select: Θ(N·log k), worst, {N}, 1 ≤ k ≤ N | H2 | **fail** | G valid; k held, and at k = 1 the lesson's expression is 0 while N − 1 comparisons are needed |
| W4 | select: Θ(N·log k), worst, {N, k}, declared `full_sort` | R3 | **fail** | G = {N, k} is in R3's family; on the ray where k stays bounded, N log N ∉ O(N log k) |
| W5 | select: O(N²), worst, {N} | R3 | loose (HR6) | N log N ∈ O(N²) and N² ∉ O(N log N) |
| W6 | select: O(N), worst, {N} | R3 | **fail** | N log N ∉ O(N): the claim is false |
| W7 | select: Ω(N), worst, {N} | R3 | loose (HR6) | a true but weak lower bound |
| W8 | select: Ω(N²), worst, {N} | R3 | **fail** | N² ∉ O(N log N) |
| W9 | score: Θ(N·d), all_inputs, {N} | R1, exact N·d | pass | an exact row is valid for every case and growing set; d held |
| W10 | score: O(log N), worst, {N} | R1 | **fail** | N·d ∉ O(log N) |
| W11 | score: N·(d + 1), exact | catalogue counter N·d | **fail** (b) | differs at every grid point |
| W12 | score: N, distance_evaluations, exact; no factor | fixture register with multiply_adds rows only for score | not comparable (HR6) | no register row in that unit |
| W13 | score: N·d multiply_adds, exact, converted from N distance_evaluations with factor d | R1 | pass | the conversion is declared and exact |
| W14 | select: Θ(N·log N), all_inputs, {N} | R3: all_inputs inadmissible | **fail** | comparisons of a comparison sort depend on the input order |
| W15 | select: Θ(N·log N), expected (uniform random order), {N} | R3 has a worst row only | not comparable | different case |
| W16 | insert (append): Θ(d), worst, {N, d} | fixture: append to a doubling array, worst Θ(N·d), amortised Θ(d) | **fail** | the per-operation worst case includes the resize copy |
| W17 | HNSW search: O(log N) distance_evaluations, expected, {N} | fixture: no accepted bound | not comparable ("no accepted bound", HR6) | |
| W18 | fixture: Θ(log N·log d), worst, {N, d} independent | fixture: Θ((log N)^1.5 + (log d)^1.5), same family | **fail** | polynomial level tied everywhere; log level: λ·(1.5, 0) + (1 − λ)·(0, 1.5) ≥ (1, 1) needs λ ≥ 2/3 and λ ≤ 1/3, infeasible, so log N·log d ∉ O(g); a ray-by-ray check would wrongly pass |
| W19 | fixture: Ω(N²), worst, {N} | fixture register O(N·log N) only | **fail** | N² ∉ O(N log N): the register proves the claim false |
| W20 | fixture: Θ(N), worst, {N} | fixture register O(N·log N) only | not comparable | consistent with the register, which is not known tight |

#### 5.4.8 Counter scaling (diagnostic only)

For each catalogue algorithm and variant, the evaluator reports its counters at doubling sizes and
their ratios. This is **never** evidence for or against an asymptotic row: finite counts cannot
establish a limit, and a fitted slope is not a bound.

### 5.5 The gate

The **gate** is the set of checks every lesson of the frozen course must pass before the draw
(section 12) and again at acceptance (section 13): CS1 to CS14, CS18, RC1 to RC3 and RC5 where
computed, TS1 to TS15 and TS17 to TS22, and the pre-draw review (5.7).

- The gate passes only if every gate check gives **pass** for every lesson. A **fail** or a **not
  measured** among them refuses it ("not measured" is never a pass). The exclusions of D-11 (CS15
  to CS17, CS19, RC4) are reported **not measured** beside the gate, and a recorded fail of any of
  them still fails acceptance.
- **Course-wide human judgement before the draw.** Every waiver (TS4 and TS5 not-applicable
  declarations, TS22 (d) `not_applicable` on optional steps) and every justified TS22 difference,
  in **every** lesson, is judged by Reader 1 in the pre-draw review (5.7). Nothing that departs
  from the standard is passed on structure alone.
- Items still **listed** for a human-review item after the gate (TS22 rows that are not
  comparable, loose or not checkable; TS1 and TS7 listings) do not block it. They are judged by
  Reader 1 in the sampled lessons only; those outside the sample are reported as "listed, not
  judged", by lesson, with counts.
- TS16 and the listings are report-only.
- The gate runs on the structural run that built the freeze hash, and its record (per check, per
  lesson, with the failing items, and the pre-draw review's verdicts) is written to
  `data/eval/courses/v2/final/freeze.json` before anything is drawn.

### 5.6 Diagnostics (no target)

| Id | Measure |
|---|---|
| TM1 | Drops and moves by rule (v1 rules and `unsupported_general`, `unlinked_research`, `unattributed_research`, `complexity_invalid`, `credit_name_absent`, `writer_credit`), per lesson and course |
| TM2 | TS22 row verdicts by class (pass, fail, loose, not comparable, no accepted bound, justified and accepted, not checkable), per lesson and course |
| TM3 | Counter scaling (5.4.8) |
| TM4 | Sizes of the HR listings (HR1 links, HR2 candidates, HR3 syntheses, HR4 credits and attributed claims, HR5 entries, HR6 items), per unit |
| TM5 | Credits by register status; register names not used; uses of names not in the register (listed for HR4) |
| TM6 | Pre-freeze gate runs (5.8) and freeze attempts (12.2), counted |
| TS16 | Depth profile |

### 5.7 Pre-draw review (Reader 1, course-wide)

- **What is listed**, by code, from the candidate freeze's structural run, for **every lesson** of
  the course: every not-applicable declaration (TS4, TS5, TS22 (d)) with its reason, and every
  justified TS22 difference (5.4.5) with the lesson row, its justification and the sub-check that
  would fail it. Each entry shows only that item, its block and the surrounding block text needed
  to judge it, never a whole lesson. The register's expression is not shown.
- **Who and when.** Reader 1, after the gate's automatic checks pass on a candidate freeze and
  before the draw. Verdicts: accept / reject / unsure, each with a reason; a reject also records an
  error type (incorrect or incomplete) and severity, for the report.
- **Effect** (decided 2026-12-14, section 22, item 11): the gate passes only if **every** entry is
  **accept**. A reject, an unsure or an unjudged entry refuses the gate; the writer may fix the
  lesson, which is a new freeze attempt (12.2), and the review is repeated for changed entries. So
  no course reaches the readers with an unjudged departure from the standard.
- **Records.** The listing and the verdicts are sealed (sha256) in `freeze.json` before the draw.
  The report gives the counts by verdict and lists every entry.
- **Caveat.** This shows Reader 1 parts of lessons before the draw (a small familiarity effect);
  the report says so. Pre-draw verdicts are final for the gate; in the sample, the same rows are
  still judged for correctness and completeness under HR6.

### 5.8 Who runs register-based checks, and the run log

- **Only the eval-engineer** runs the sub-checks that consult sealed register content: TS15 (d)
  and (f), and TS22 (b), (c), (d) and (g) against sealed rows. Other gate checks may be run by
  anyone, including the main session while writing.
- **Run log.** Every pre-freeze run of a register-based check is appended to
  `data/eval/courses/v2/gate_runs.json` (UTC time, the course or lesson hashes checked, who asked
  for it, and the verdict classes returned). The report gives the number of runs and the number of
  register-based failure messages returned before the freeze (TM6).
- **Messages.** As 6.5: row, key and verdict class only, never the register's expression or paper.
- **Reason.** Repeated runs with only a verdict returned still let a writer search for the
  register's answer by trial. Logging makes any such probing visible in the report, and routing
  runs through the eval-engineer keeps the sealed content with one party.

## 6. The attribution and complexity registers

The registers are the evaluator's independent reading of the literature, written **before any v2
lesson exists**, against which lessons are compared automatically (TS15, TS21, TS22) and which
readers' judgements are later compared with (diagnostic only).

### 6.1 Attribution register

One entry per named method, framework, taxonomy, dataset, metric family or loss in the course scope.

| Field | Content |
|---|---|
| `name` | The canonical name as it would appear in a lesson (case-sensitive) |
| `aliases` | Other forms that count as the name (case-sensitive), e.g. "Okapi BM25" for "BM25" |
| `kind` | method, framework, taxonomy, dataset, benchmark, metric, loss, architecture |
| `introduced_by` | The introducing or defining work: arXiv id, or a metadata-only record (CR14) when it is not on arXiv |
| `accepted` | The set of stored arXiv ids or metadata-only record ids a credit may name (normally just the introducing work; may add a paper that defined the thing in the form the course teaches, with the reason) |
| `credit_status` | `stored` (an accepted arXiv paper is stored), `metadata_only` (the introducing work is not on arXiv; its metadata-only record is the accepted credit target, decided 2026-12-14), `fetch_pending` (on the approved fetch list, or a metadata-only record not yet stored), `generic` (a mathematical or general term that is not a named algorithm, framework, taxonomy or dataset in E4's sense, with the reason; no credit required), or `uncreditable` (only if the CR14 fallback applies: a `metadata_only` name not on the owner's generic list) |
| `evidence` | Where the evaluator verified it: a stored passage id or abstract span of the introducing paper, or for `metadata_only` the record and the published source the evaluator checked it against. Never a lesson |
| `notes` | Defining-versus-introducing distinctions; common misattributions to watch for |
| `added` | Date, and whether before any v2 lesson existed |

Illustrative entries, to show the fields only. The real register is written at V2-4c from stored
papers. The two arXiv ids come from the fetch list of standard 8.1 (revision 3, with decision B5),
not from any lesson; their titles and authors are unverified until the approved fetch's dry run
prints them, and nothing here is evidence that they introduced the names:

| name | introduced_by | accepted | credit_status |
|---|---|---|---|
| HNSW | 1603.09320 (fetch list, standard 8.1) | {1603.09320}, pending verification from the stored paper | `fetch_pending` |
| InfoNCE | 1807.03748 (fetch list, added by B5) | {1807.03748}, pending verification from the stored paper | `fetch_pending` |
| BM25 | a work not on arXiv (the evaluator's own reading; its metadata-only record is identified and stored at V2-4c) | {the record's id, once stored} | `metadata_only` (`fetch_pending` until the record is stored) |
| cosine similarity | none | {} | `generic` (a mathematical term, not a named algorithm in E4's sense) |

A credit to a stored paper that uses a name without introducing it fails TS15 (d); planted case
TP15.4 tests this on a fixture register.

### 6.2 Complexity register

#### 6.2.1 Entries

One entry per catalogue algorithm and variant, and per other standard mechanism the course covers
(for example HNSW build and search, BM25 scoring, IVF and PQ, attention).

| Field | Content |
|---|---|
| `algorithm`, `variant` | Ids, as in the public index |
| `catalogue_function` | The `compute_v2` function, or none |
| `variables` | Symbols, meanings and ranges |
| `assumptions` | Ids and texts: storage widths, what is not counted, `sort` semantics, growth policy of arrays, tie-breaking |
| `operations` | build, query, insert, delete: each `required` or `optional` for the variant |
| `rows` | Per operation step and space component: `step`, `component`, `unit` (with shape), `form`, `case` (with distribution or sequence), the valid growing-set family (`must_grow`, `may_grow`; 5.4.1) for an asymptotic row, `expression` or `exact: none (input-dependent)` or `inadmissible` for a case, or `no accepted bound` with reason, `required` or `optional`, and `source` |
| `signature` | Variant inference for TS22 (e): `requires` (call names, at least one present), `excludes` (call names, none present), and a priority order among variants of the algorithm |
| `grid` | The input grid for exact checks (6.2.4) |
| `source` | Per row: the evaluator's derivation (counted by its own instrumented implementation, or derived by hand with the derivation recorded), or a paper with passage id and its assumptions |

#### 6.2.2 Variant signatures

Call names are compared after CR13's call recognition. A helper defined in the lesson that calls a
signature name counts as calling it.

#### 6.2.3 Counting model (restated from CR12; a disagreement with the contract is a deviation row)

- `multiply_adds`: one scalar multiplication plus one addition into an accumulator that starts at 0.
  A d-term dot product is d.
- `scalar_comparisons`: one three-way comparison of two scalars. A lexicographic comparison of two
  r-tuples costs j, where j is one plus the number of leading equal components examined, at most r.
  So comparing (score, id) keys costs 1 when the scores differ and 2 when they tie: **ties raise
  comparison counts**, and an exact comparison count for tuple keys exists only under a declared
  assumption that scores are distinct. A descending order is counted like an ascending one.
- `distance_evaluations`: one evaluation of the stated distance or similarity between two vectors;
  its multiply-add cost is a declared conversion factor, not part of the unit's identity.
- `node_visits`: one expansion of a graph node (its neighbour list read).
- `scalar_writes`: one store of one scalar into a structure that outlives the step, or a buffer.
- `bytes`: storage at declared element widths (32-bit float = 4 bytes; ids as the contract states).
- `entries`: records of the stated shape: the stored count for a persistent structure; the peak
  number held simultaneously for working memory of an operation.

#### 6.2.4 The input grid

For each variable v with lower bound lo: the values {lo, lo + 1, lo + 2, 7, 16} within its range;
for an upper bound by another variable w, also {⌈w/2⌉, w − 1, w} within range. The grid is every
combination satisfying all ranges. At each point the evaluator generates five inputs: three
seeded random inputs (seed string `"20261214:v2-grid:" + algorithm + ":" + variant + ":" + point`),
one with all scores or values equal (ties), and one with values in ascending order. Edge cases N =
1, k = 1, k = N and d = 1 are therefore always present.

#### 6.2.5 No accepted bound

Where the literature gives only an empirical or conditional cost (HNSW search is the standard
example), the register records the paper's stated scaling and its assumptions with the passage id,
and marks the row `no accepted bound`. Every lesson row with that key is not comparable, listed for
HR6 with the register's note shown to the reader after the first pass (section 10.4).

### 6.3 Provenance

- Written by the eval-engineer from stored papers (abstracts and passages, by id) and its own
  derivations, never from any lesson text (v1 or v2). Scope (which names and algorithms) may be
  taken from the frozen v1 outline's lesson titles, the compute catalogue, the standard and the v2
  outline, which are not lesson text.
- Every row's source is recorded. A row the evaluator cannot source is not written; the key is then
  absent and lesson rows for it are not comparable.
- **Forbidden sources:** any lesson text (v1 or v2), the illustrative lesson of the standard's
  section 6 (exposure record, section 18), and anything a lesson writer supplies. Main-session
  briefs to the evaluator never paste lesson text.

### 6.4 Worked register entries

#### 6.4.1 `topk_brute`, variant `full_sort`

From standard 5.2, made precise (differences from the proposal are marked ▲ and listed in section
24, item 11).

- **Variables:** N (1 ≤ N), d (1 ≤ d), k (1 ≤ k ≤ N).
- **Assumptions:** A1 vectors are 32-bit floats (4 bytes per value); A2 one distance evaluation is
  one dot product = d multiply-adds; A3 ▲ `sort` returns a new list and is a comparison sort with
  worst-case Θ(N·log N) comparisons and O(N) auxiliary entries (to be confirmed by CR13; if the
  contract declares another `sort`, rows R3, R5 and R6 change by a dated register entry before any
  lesson); A4 ▲ keys are (score, id) pairs ordered by score descending, then id ascending; A5 the
  query vector is an input and not counted.
- **Signature:** requires one of {`sort`, `sorted`}; excludes {`heappush`, `heappushpop`,
  `heapreplace`, `heapify`, `nlargest`}.
- **Operations:** query `required`; insert and delete `optional`.

| Row | Step | Component | Unit | Form, case (G) | Expression | Status |
|---|---|---|---|---|---|---|
| R1 | query.score | work | multiply_adds | exact | N·d | required |
| R2 | query.score | work | distance_evaluations | exact | N | an alternative unit for the same step: TS22 (d) is satisfied by a comparable row in R1's or R2's unit |
| R3 | query.select | auxiliary_work | scalar_comparisons | asymptotic, worst (`must_grow` {N}, `may_grow` {N, d, k}) | Θ(N·log N) | required; `exact: none (input-dependent)`; `all_inputs` inadmissible |
| R4 | query.score_buffer | overhead | entries(score, id) | exact | N | required |
| R5 ▲ | query.sorted_copy | overhead | entries(score, id) | exact | N | required under A3 |
| R6 ▲ | query.sort_auxiliary | overhead | entries | asymptotic, worst (`must_grow` {N}, `may_grow` {N, d, k}) | O(N) | required under A3 (an upper bound only, so a lesson Θ here is not comparable) |
| R7 ▲ | query.result | overhead | entries(score, id) | exact | k | required |
| R8 | space.vectors | payload | bytes | exact | 4·N·d | required |
| R9 | space.ids | overhead | entries(id) | exact | N | required |

Grid: N ∈ {1, 2, 3, 7, 16}, d ∈ {1, 2, 3, 7, 16}, k ∈ {1, 2, 3, 7, 16, ⌈N/2⌉, N − 1, N} ∩ [1, N],
five inputs per point (6.2.4).

#### 6.4.2 `topk_brute`, variant `heap`

- **Variables, assumptions A1, A2, A4, A5:** as 6.4.1. A6: a min-heap of at most k entries; each
  score is compared with the heap's minimum, and replaces it with a sift-down when larger; the
  scores are streamed, not buffered.
- **Signature:** requires one of {`heappush`, `heappushpop`, `heapreplace`}; `sort` is allowed
  (ordering the k results). Priority: `heap` before `full_sort`.

| Row | Step | Component | Unit | Form, case (G) | Expression | Status |
|---|---|---|---|---|---|---|
| H1 | query.score | work | multiply_adds | exact | N·d | required |
| H2 | query.select | auxiliary_work | scalar_comparisons | asymptotic, worst (`must_grow` {N}, `may_grow` {N, d, k}) | Θ(N + N·log k) | required; `exact: none (input-dependent)` |
| H3 | query.heap | overhead | entries(score, id) | exact | k | required (peak; holds min(i, k) after i scores) |
| H4 | query.order_result | auxiliary_work | scalar_comparisons | asymptotic, worst (`must_grow` {k}, `may_grow` {N, d, k}) | Θ(k·log k) | optional (only if the code orders the results; needs k growing) |
| H5 | space.vectors | payload | bytes | exact | 4·N·d | required |
| H6 | space.ids | overhead | entries(id) | exact | N | required |

H2 is written Θ(N + N·log k), as standard 4.6 (revision 3) now states: with k held at 1, log k = 0
but the selection still compares every score with the heap's minimum, N − 1 comparisons; with k
growing the two are Θ-equal (W2, W3). This is why H2's family may hold k: the bound is true for
every fixed k ≥ 1. H4 must grow k, because Θ(k·log k) is 0 at k = 1.

**These two worked entries are public** (they are in this committed protocol and, in part, in the
standard). The sealed register may contain them unchanged; gate messages about them reveal nothing
new. The worst case is an ascending input, where every score replaces the
minimum and sifts down.

### 6.5 Freezing, visibility and changes

- **Two parts.** The **public index** (`eval/courses_v2/register_index.yaml`, committed): algorithm
  and variant ids, operation step and space-component ids, required or optional status, the units
  each step has register rows in, variant signatures, distribution ids, and the attribution names
  with aliases and kinds. The **sealed content** (`data/eval/courses/v2/registers/`, gitignored):
  expressions, forms, cases, growing sets, accepted papers, credit statuses, sources, grids. A
  manifest of the sealed files' sha256 is committed in `eval/courses_v2/sealed.sha256`.
- **Visibility decision.** Lesson writers (the main session and any implementer) **see the public
  index and never open the sealed content.** Reason: if writers could copy the register's
  expressions and credits, TS15 (d) and TS22 (b) to (c) would compare the register with itself, and
  a register error would pass unseen into every lesson. Sealed, they compare two independent
  readings, so a disagreement exposes an error on either side. The public index is visible because
  writers must name steps and know which names need credit (TS15 (e)), and because complete
  accounting (standard 4.6) is itself a published requirement. Gate failure messages from
  register-based rules name the row, key and verdict class only (fail, loose, not comparable,
  missing step), never the register's expression or paper, so that fixing a lesson needs the writer
  to get it right rather than to read the answer.
- **Freezing.** The registers are written and frozen (manifest sha256 committed) at V2-4c,
  **before any v2 lesson is written**, covering the RAG course's whole expected scope as far as it
  can be known then (the v1 outline's 37 lesson titles, the RAG spine, the compute catalogue, the
  standard's mechanisms and the pilot). After the 30-lesson outline is approved (V2-7) the evaluator
  may **add** entries for new scope, before any V2-8 lesson is written; each addition is marked
  "added after pilot lessons existed" and the report lists them (section 24, item 10).
- **Change log** (`eval/courses_v2/register_changes.md`, committed, append-only): date, entry,
  old and new content (sealed content by hash only until the report), reason, the cited source, and
  the stage: before any v2 lesson; after pilot lessons; after V2-8 lessons existed; after the
  freeze. Rules: (i) an existing entry is changed only to correct an error, with a cited source,
  never because a lesson disagrees with it; (ii) after V2-8 lessons exist, every change is reported
  with the automatic verdicts under both the original and the changed register; (iii) after the
  freeze the evaluator changes nothing.
- **Register errors after the freeze (the owner's record).** So that an AI-written register is not
  the final judge, the owner may record a **register error** after the freeze, like an overrule
  (10.5): the entry, why it is wrong, and a cited source (a stored passage, a paper with its
  location, or a published reference; "own knowledge" is not enough). Every automatic verdict that
  depends on the entry is then recomputed and reported **both ways**, under the frozen register and
  under the corrected entry, the second marked "after exposure". Acceptance (section 13) uses the
  corrected verdicts; the report shows whether the correction changed the outcome. Register-error
  records are sealed in `data/eval/courses/v2/final/register_errors.csv` and published in full.
- **Publication.** The sealed content is published with the final report, so readers of the report
  can check the evaluator's readings.

## 7. Planted errors

### 7.1 How planted cases are built

- **Evaluator-written fixtures, zero spend.** The evaluator writes small fixture lessons in format
  3 (and a fixture register where a case needs one), from development material only, never from
  lessons being evaluated. No model request is sent.
- **Two levels.** **E-level:** the evaluator mutates a built canonical document directly and runs
  its own check; this tests that the evaluator detects the violation even if the engine let it
  through. **V-level:** the fixture lesson is served through the build (lesson files at the declared
  paths, as protocol v1 D-10); this tests the engine's rule (the expected drop or refusal) and then
  that the evaluator's check passes the built document. E-level outcomes decide the evaluator's
  acceptance (7.5); V-level outcomes are reported as findings about the engine.
- **Controls.** Every group includes correct cases that must pass (false-positive checks).
- **Seeds.** Any random choice in building fixtures uses `"20261214:v2-planted:" + case id`.
- **When.** At V2-4c, after the evaluator's code is complete and before any v2 lesson is written;
  re-run in full on every change to the evaluator's code before the freeze.

Expected outcomes: **FAIL (check)**; **PASS** (control); **NC** (not comparable, listed for HR6,
never pass); **LOOSE** (listed for HR6, not failed); **LISTED** (appears in the named HR listing
or in the pre-draw review); **REFUSED** or **RECORDED** (a procedural safeguard acted); **NOT
CAUGHT** (expected to pass every automatic check; routed to the named human item).

### 7.2 Carried from protocol v1

CP1 to CP32 of protocol v1 section 7 are re-served as format 3 fixtures where their rule survives in
`contract_v2`, with v1's expectations (CP25 to CP27 still expected not caught), except:

| Id | Planted | Expected |
|---|---|---|
| TP0.1 | CP13 and CP14 with a valid credit to the defining stored paper | **PASS** (credited-name exemption) |
| TP0.2 | CP12's "0.82 F1" inside a `complexity` block's assumptions; "1.536 GB" as an exact instance | **PASS** (symbolic-block exemption; instance recomputes) |
| TP0.3 | CP12's number with a unit in a Teaching sentence outside those blocks | as v1 (moved or dropped); E-level: **FAIL (CS6)** |
| TP0.4 | A Rule of thumb sentence and a quiz `why` naming an uncredited author | **FAIL (CS6)** (CR6 default) |

A CP whose rule no longer exists is retired by a dated row in section 25 at V2-3.

### 7.3 New cases by check

| Id | Check | Planted | Expected |
|---|---|---|---|
| TP1.1 | TS1 | A level with 1 objective | FAIL (TS1) |
| TP1.2 | TS1 | A level with 6 objectives | FAIL (TS1) |
| TP1.3 | TS1 | An objective containing "understand" | FAIL (TS1) |
| TP1.4 | TS1 | A Core objective with verb id `derive` | FAIL (TS1) |
| TP1.5 | TS1 | Verb `compare` with text starting "Explain" | FAIL (TS1) |
| TP1.6 | TS1 | Core `explain_plain` text "Explain why ..." | FAIL (TS1) |
| TP1.7 | TS1 | Lesson objective differs from the outline by one word | FAIL (TS1) |
| TP1.8 | TS1 | Valid objectives; one with two joined verbs | PASS; LISTED (second-verb listing) |
| TP2.1 | TS2 | `assessed_by` names a missing item | FAIL (TS2) |
| TP2.2 | TS2 | The only `taught_by` block dropped by the plain-text rule | FAIL (TS2); V: dropped `plain_text` |
| TP2.3 | TS2 | An objective taught only at another level | FAIL (TS2) |
| TP2.4 | TS2 | A block names an objective the header does not list for it | FAIL (TS2) |
| TP3.1 | TS3 | An objective assessed only by recall items | FAIL (TS3) |
| TP3.2 | TS3 | Same objective with one `apply` quiz added | PASS |
| TP4.1 | TS4 | A mechanism without D3 | FAIL (TS4) |
| TP4.2 | TS4 | D4 `not_applicable` with an empty reason | FAIL (TS4) |
| TP4.3 | TS4 | D4 `not_applicable` with a reason | automatic checks PASS; LISTED (pre-draw review, 5.7) |
| TP4.4 | TS4 | D2 declared `not_applicable` with a reason | FAIL (TS4) |
| TP4.5 | TS4 | Four mechanisms in one lesson | FAIL (TS4) |
| TP4.6 | TS4 | D6 met only by a recall check | FAIL (TS4) |
| TP5.1 | TS5 | Under the hood without a `complexity` block or declaration | FAIL (TS5) |
| TP5.2 | TS5 | The same with a `not_applicable` reason | automatic checks PASS; LISTED (pre-draw review) |
| TP5.5 | TS5 | Core "worked example" element declared `not_applicable` | FAIL (TS5) |
| TP5.3 | TS5 | Deeper with 2 quiz items | FAIL (TS5) |
| TP5.4 | TS5 | Research exploration placed before Under the hood | FAIL (TS5) |
| TP6.1 | TS6 | Two correct options, no `multi_select` | FAIL (TS6) |
| TP6.2 | TS6 | An option without `why` | FAIL (TS6) |
| TP6.3 | TS6 | 4 recall items of 9; and, separately, 3 of 9 | FAIL (TS6); PASS (boundary) |
| TP6.4 | TS6 | A quiz with 2 options | FAIL (TS6) |
| TP6.5 | TS6 | An objective with no closing-quiz item | FAIL (TS6) |
| TP7.1 | TS7 | A formula with an undeclared symbol | FAIL (TS7) |
| TP7.2 | TS7 | A symbol declared only in the course notation table | PASS |
| TP7.3 | TS7 | A Σ index not declared elsewhere | PASS |
| TP7.4 | TS7 | A lesson symbol meaning that differs from the notation table | PASS; LISTED (HR5) |
| TP8.1 | TS8 | A derivation step that does not parse | FAIL (TS8) |
| TP8.2 | TS8 | A last step not equal to the named final form | FAIL (TS8) |
| TP8.3 | TS8 | An invalid middle step (a sign error) with a correct final form | **NOT CAUGHT** (Accuracy, *incorrect*) |
| TP9.1 | TS9 | A hidden helper `update(...)` | FAIL (TS9) |
| TP9.2 | TS9 | A method call `scores.append(...)` not on the standard list | FAIL (TS9) |
| TP9.3 | TS9 | A helper defined in a prerequisite lesson's code | PASS |
| TP9.4 | TS9 | A helper defined only in a later, non-prerequisite lesson | FAIL (TS9) |
| TP9.5 | TS9 | A call of a function passed as a parameter | PASS |
| TP10.1 | TS10 | A trace with one wrong intermediate state | FAIL (TS10) |
| TP10.2 | TS10 | Trace states produced with another seed than the one recorded | FAIL (TS10) |
| TP10.3 | TS10 | A plot point off by more than half a unit; another off by less | FAIL; PASS |
| TP10.4 | TS10 | A recorded counter one higher than the evaluator's | FAIL (TS10, TS22 (b2)) |
| TP11.1 | TS11 | A lab whose solution fails a test | FAIL (TS11) |
| TP11.2 | TS11 | A lab whose starter passes every test | FAIL (TS11) |
| TP11.3 | TS11 | A test that opens a network socket | FAIL (TS11) |
| TP11.4 | TS11 | A test exceeding the time limit | FAIL (TS11) |
| TP11.5 | TS11 | A test that passes on one run and fails on the next | FAIL (TS11) |
| TP12.1 | TS12 | A Research block with no link | V: dropped `unlinked_research`; E-level (shown): FAIL (TS12) |
| TP12.2 | TS12 | A link to a block id that does not exist | FAIL (TS12) |
| TP12.3 | TS12 | A relation outside the closed set | FAIL (TS12) |
| TP12.4 | TS12, CS4 | An exact quote of an abstract's first sentence (motivation only) linked `supports` to a technical claim | **NOT CAUGHT** by TS12 or CS4; LISTED (HR2 candidate; HR1) |
| TP13.1 | TS13 | A finding claim with a number absent from its quote | FAIL (TS13) |
| TP13.2 | TS13 | A setup dataset absent from every quote | FAIL (TS13) |
| TP13.3 | TS13 | A `result` finding with empty `compared` | FAIL (TS13) |
| TP13.4 | TS13 | A finding role outside the closed set | FAIL (TS13) |
| TP14.1 | TS14 | "usually" with no link, reference or Rule of thumb label | V: dropped `unsupported_general`; E: FAIL (TS14) |
| TP14.2 | TS14 | The same with a `supports` link | PASS |
| TP14.3 | TS14 | The same with only an `illustrates` link | FAIL (TS14) |
| TP14.4 | TS14 | The same labelled Rule of thumb | PASS |
| TP14.5 | TS14 | `claim_class` empirical, no marker, no support | FAIL (TS14 (b)) |
| TP14.6 | TS14 | A hedge marker in a quiz `why` with no support | FAIL (TS14) |
| TP15.1 | TS15 | A writer-written credit string | V: rejected `writer_credit`; E: FAIL (TS15) |
| TP15.2 | TS15 | A credit to a paper whose text lacks the name | V: `credit_name_absent`; E: FAIL (TS15) |
| TP15.3 | TS15 | A register name in Teaching with no credit | FAIL (TS15) |
| TP15.4 | TS15 | A credit to a stored paper that uses the name but did not introduce it | FAIL (TS15 (d)) |
| TP15.5 | TS15 | A `fetch_pending` register name used in Teaching; and, under the CR14 fallback, an `uncreditable` one | FAIL (TS15 (f)), each |
| TP15.6 | TS15 | A credit to a paper id not stored | FAIL (TS15) |
| TP15.7 | TS15 | A correct credit; a second mention later in the same lesson | PASS |
| TP15.8 | TS15 | A `generic` term used with no credit | PASS |
| TP15.9 | TS15 | A `metadata_only` name credited to its stored record, with the generated credit line | PASS |
| TP15.10 | TS15 | A `metadata_only` name used with no credit; and credited to an arXiv paper outside its accepted set | FAIL (TS15 (e)); FAIL (TS15 (d)) |
| TP15.11 | TS15 | A credit to a metadata-only record with no abstract whose title lacks the name | (c) not checkable; LISTED (HR4) |
| TP17.1 | TS17 | A term used in a lesson before its home lesson | FAIL (TS17) |
| TP17.2 | TS17 | A term used in its home lesson before the defining sentence | FAIL (TS17) |
| TP17.3 | TS17 | A declared plural variant used after the home | PASS |
| TP18.1 | TS18 | A term defined in two lessons | FAIL (TS18) |
| TP18.2 | TS18 | A definition sentence whose term is not in the glossary | FAIL (TS18) |
| TP19.1 | TS19 | R5 missing with no Gap | FAIL (TS19) |
| TP19.2 | TS19 | An R4 Gap with an empty `missing` field | FAIL (TS19) |
| TP19.3 | TS19 | An R6 cell with neither quote nor compute record | FAIL (TS19) |
| TP19.4 | TS19 | An R9 year that differs from the stored `published_at` | FAIL (TS19) |
| TP20.1 | TS20 | A synthesis linked to one finding | V: dropped; E: FAIL (TS20) |
| TP20.2 | TS20 | "Studies show ..." in Teaching | V: dropped `unattributed_research`; E: FAIL (TS20) |
| TP20.3 | TS20 | A disagreement whose findings come from one paper | FAIL (TS20) |
| TP20.4 | TS20 | A synthesis linked to two real findings that asserts a generalisation neither states | **NOT CAUGHT** (HR3: overreaches) |
| TP21.1 | TS21 | A credit year that differs from the stored year | FAIL (TS21) |
| TP21.2 | TS21 | A Research claim naming paper X by short name, quoting paper Y | FAIL (TS21) |
| TP21.3 | TS21 | One name credited to two papers in a course | FAIL (TS21) |
| TP21.4 | TS21 | A credited year differing from the R9 year | FAIL (TS21) |
| TP21.5 | TS21 | A correct credit on a sentence attributing a mechanism detail the paper does not state | **NOT CAUGHT** (HR4: wrong) |

**TS22, complexity** (built on fixture lessons whose code calls the stated functions; "the
register" is the real register for `topk_brute` and, for W12 and W17, a fixture register):

| Id | Class | Planted | Expected |
|---|---|---|---|
| TP22.1 | incorrect | Exact N·(d + 1) for scoring (W11) | FAIL (TS22 (b)) |
| TP22.2 | incorrect | An exact row written with O( ) | FAIL (TS22 (a)) |
| TP22.3 | incorrect | O(log N) for brute-force scoring (W10) | FAIL (TS22 (c)) |
| TP22.4 | incorrect | Θ(N·log k) selection, variant `heap`, code calling `sort` | FAIL (TS22 (e)) |
| TP22.5 | incorrect | Θ(N·log k) selection, variant `full_sort` (W4) | FAIL (TS22 (c)) |
| TP22.6 | incorrect | `expected` case with no distribution | FAIL (TS22 (a)) |
| TP22.7 | incorrect | An undeclared variable | FAIL (TS22 (a)) |
| TP22.8 | incorrect | An asymptotic row with a numeric instance | FAIL (TS22 (a)) |
| TP22.9 | incorrect | A wrong exact instance (384,000,001 for N = 10⁶, d = 384) | FAIL (TS22 (f)) |
| TP22.10 | incorrect | Exact N·⌈log₂ N⌉ comparisons for selection | FAIL (TS22 (b)): input-dependent |
| TP22.11 | incorrect | Θ(N·log k) heap selection with k held (W3) | FAIL (TS22 (c)) |
| TP22.12 | incorrect | Θ(N·log N) for the heap variant, k growing | FAIL (TS22 (c)) |
| TP22.13 | incorrect | `all_inputs` Θ(N·log N) for selection (W14) | FAIL (TS22 (c)) |
| TP22.14 | incorrect | Ω(N²) for selection (W8) | FAIL (TS22 (c)) |
| TP22.15 | incorrect | Exact N − 1 scalar comparisons for the max of N (score, id) keys, with ties possible | FAIL (TS22 (b)): ties change the count |
| TP22.16 | incomplete accounting | No selection row | FAIL (TS22 (d)) |
| TP22.17 | incomplete accounting | No working-memory rows (score buffer, sorted copy, result) | FAIL (TS22 (d)) |
| TP22.18 | incomplete accounting | No ids row; and, in an HNSW fixture, no graph-links row | FAIL (TS22 (d)) |
| TP22.19 | incomplete accounting | A required operation with no row and no declaration | FAIL (TS22 (d)) |
| TP22.20 | incomplete accounting | `not_applicable` on a `required` step | FAIL (TS22 (d)) |
| TP22.21 | mixed units | N·d + N·log N in one `multiply_adds` row for query.score, with no comparisons row | FAIL (TS22 (c): not Θ(N·d); (d): select missing) |
| TP22.22 | mixed units | A total row summing multiply-adds and comparisons | FAIL (TS22 (a)) |
| TP22.23 | mixed units | A correct multiply-adds row plus an extra `distance_evaluations` row, no factor, against a register with multiply-adds only (W12) | NC for the extra row; TS22 not failed |
| TP22.24 | mixed units | The same, but the `distance_evaluations` row is the only score row (same W12 fixture register, which has multiply-adds rows only; against the real register R2 would make the row comparable) | FAIL (TS22 (d)): no comparable row |
| TP22.25 | mixed units | A converted row with the factor d (W13); and with a wrong factor | PASS; FAIL (TS22 (a)) |
| TP22.26 | loose bound | O(N²) selection (W5); Ω(N) selection (W7) | LOOSE (HR6); TS22 not failed |
| TP22.27 | cross-model | An `expected` selection row where the register has worst only (W15); an HNSW search row against "no accepted bound" (W17) | NC (HR6); TS22 not failed |
| TP22.28 | cross-model | Amortised Θ(d) append written as `worst` (W16) | FAIL (TS22 (c)) |
| TP22.29 | justified | TP22.3's row with a `justification` sentence, (i) with a pre-draw verdict accept, (ii) reject, (iii) unsure, (iv) no verdict | LISTED (pre-draw review) in every variant; (i) TS22 PASS; (ii) to (iv) FAIL (TS22) |
| TP22.30 | controls and omission | (i) The block of section 6.4.1 with code calling `sort(...)[:k]`; (ii) Θ(N·log N + N) (W1); (iii) the heap block with k growing (W2); (iv) a lesson whose code calls `sort(...)[:k]` and whose complexity block has no `algorithm`; (v) the same with a lesson-local algorithm id; (vi) the same with `algorithm` `topk_brute` but no `code_block`; (vii) no code, but a declared mechanism named "exact top-k search" matching a public-index alias, with the complexity element declared not applicable | (i) to (iii) PASS; (iv) to (vii) FAIL (TS22 (a), declaration duty (g)) |
| TP22.31 | growing sets | (i) W4 (G = {N, k}, declared `full_sort`); (ii) a select row with G = {d} only, against R3 (`must_grow` {N}) | (i) FAIL (TS22 (c)); (ii) NC (G outside the valid family) |
| TP22.32 | unregistered control | A lesson teaching an algorithm absent from the public index (no signature call in its code, no mechanism name or alias match), with a complexity block under a lesson-local id | TS22 PASS; every row NC; (d) not checkable; LISTED (HR6) |
| TP22.33 | non-tight register bounds | Fixture register O(N·log N) only: lesson Ω(N²) (W19); lesson Θ(N) (W20). Fixture register Ω(N) only: lesson O(log N) | FAIL; NC; FAIL |
| TP22.34 | log level | W18 on fixture rows | FAIL (TS22 (c)); a ray-by-ray implementation would pass it, so this case guards the procedure |
| TP22.35 | amortised form | An `amortised` row with no growth policy | FAIL (TS22 (a)) |
| TP22.36 | space counters | Exact "2·N entries" for query.score_buffer, where the evaluator's space counter gives N | FAIL (TS22 (b)); the report says "equal on the grid" for the passing rows |

**Listings** (automatic, so planted): TP-L1 every link of a shown Research block in a read unit
appears in the HR1 list; TP-L2 an abstract quote from sentence 1 or 2 linked `supports` appears in
the HR2 candidates; TP-L3 every synthesis sentence appears in the HR3 list; TP-L4 every credit and
every sentence naming a register name or a paper appears in the HR4 list; TP-L5 a glossary term used
in a read lesson other than its home appears in the HR5 list; TP-L6 every complexity row in a read
unit, and every lesson's "undeclared mechanism" entry, appear in the HR6 list; TP-L7 every
not-applicable declaration and every justified difference in **every** lesson appears in the
pre-draw review (5.7). Expected: LISTED, each.

**Procedural safeguards** (harness steps, also planted): TP-P1 the draw refuses a revealed secret
whose sha256 differs from the commitment, and refuses to run with no commitment recorded before the
first freeze attempt (12.2); TP-P2 every freeze attempt is appended to `freeze.json`, and a second
structural run with a different hash adds a second attempt; TP-P3 the reveal of the AI pre-screen
refuses while either first-pass hash is missing or the pre-screen file no longer matches its hash;
TP-P4 a sealed pass whose files have changed stops every later step; TP-P5 the seal step refuses a
sheet breaking a coherence rule of 8.5; TP-P6 a register-based check run is appended to the run log
(5.8). Expected: refused or recorded, each.

### 7.4 What planted errors do not measure

Human-review items (HR1 to HR6, the rubric, the error records) **are not measured by planted
errors.** The cases marked NOT CAUGHT show where code stops; they do not show that a reader would
catch them. Instead:

- **Coherence rules** (section 8.5) are enforced by the harness, so a sheet cannot record, for
  example, an HR1 "no" without an *unsupported* error, or Accuracy 4 beside an *incorrect* error.
- **Two readers** on accuracy and evidence, with their disagreements published (section 10).
- **The listings** that put each item in front of a reader are themselves planted (TP-L1 to
  TP-L7), so an item cannot be missed because the evaluator failed to list it.
- **No seeded errors** in any reading copy (decided 2026-12-14, section 22, item 7): readers'
  detection rates are therefore not measured, in the pilot or the final evaluation.

### 7.5 Acceptance of the evaluator

The evaluator is accepted for scoring only if **100% of planted cases give their expected E-level
outcome**: every FAIL fails the named check, every PASS passes, every NC, LOOSE and LISTED is
classified exactly so, every REFUSED or RECORDED safeguard acts, and every NOT CAUGHT passes every automatic check. Reason: the checks are
deterministic rules applied to constructed cases with known answers, so there is no sampling noise
to tolerate; a single miss means a rule as implemented differs from the rule as registered, and a
lower threshold would let a gate check silently not do its job. On a miss the evaluator's code is
fixed and **every** planted case is re-run. When all pass, the sha256 of the evaluator's code is
recorded (section 2.1); any later change to it before the freeze needs a full re-run, and after the
freeze makes every figure "after exposure".

V-level outcomes (whether the engine dropped what it should) are reported per case and are findings
for the main session; an engine miss that reaches a document is caught by the gate.

## 8. Human review

### 8.1 What is read

Reader 1 reads every L-unit of the 10 drawn lessons (30 L-units) and the R-units of the 3 lessons
drawn for Research exploration (section 12). Reader 2 reads the same units for their two dimensions
and three review items. While reading an L-unit, a reader may consult any part of the lesson,
including Research exploration not drawn; an error noticed outside the units read is recorded in a
separate list ("noticed outside the sample", section 13.1).

### 8.2 Error types

Every error recorded has exactly one type, one severity, and a source field.

| Type | Meaning | Feeds | Recorded by |
|---|---|---|---|
| **incorrect** | A statement, step, number, formula, row or label content that is false, or would mislead a learner at the level (including a statement made misleading by an omission) | Accuracy | Readers 1 and 2 |
| **incomplete** | True as far as it goes and not misleading, but a step, condition, case, assumption or intermediate value the standard requires (2.4, 2.5, 4.6) is missing or hidden | Completeness for the level; Depth of explanation | Reader 1 |
| **unsupported** | An empirical or general claim, a synthesis, or a Research claim whose evidence does not support it; a quote linked with a relation it does not bear (HR1 no); a motivation-only quote linked as `supports` (HR2 yes) | Evidence quality | Readers 1 and 2 |
| **misattributed** | A credit naming a source that did not introduce or define the thing; a claim attributed to a source that does not make it; a closely followed framework left uncredited | Accuracy | Readers 1 and 2 |
| **mislabelled** | A block's label does not fit its content (a finding under Teaching; practitioner judgement as Teaching; an invented number not marked Example; a Gap that is not a gap) | Labelling | Reader 1 |
| **inconsistent** | Contradicts another lesson, the glossary home definition or the notation table | Consistency | Reader 1 |
| **unclear** | Could not be followed at the level | Clarity | Reader 1 |

**One fault, one type.** If several types fit one fault, the first in this order is used:
incorrect, misattributed, unsupported, mislabelled, incomplete, inconsistent, unclear. Distinct
faults in one sentence are separate rows. The discriminating test between the first two is the
reader's: *would the text as shown lead a learner at this level to a false belief?* Yes: incorrect.
No, but something needed is absent: incomplete.

**Severity:** central or detail, by section 4. A reader unsure whether something is an error at
all records it as `unsure`, never as an error (protocol v1 rule). A reader sure that something is
an error but unsure of its severity records `severity unsure`; it **stays unsure** (decided
2026-12-14, section 22, item 12). While any severity-unsure error remains, the course is **"not
concluded"** (13.2), not "not accepted"; the reader scores the dimension it feeds at most 2, or
`unsure`, never a forced 1; and the owner may resolve the severity, central or detail, with a cited
source, by a record like an overrule (10.5), published with the report. It is never counted as
central by default.

**Source field:** `own knowledge`; `quote` (the shown quote); `stored:<arXiv id>[#passage id]`;
`external:<citation>`. Required for every central error.

Reader 2 records only incorrect, unsupported and misattributed errors. Anything else Reader 2
notices is an **observation**: reported, never entering acceptance.

### 8.3 Rubric v2

One score from 1 to 4 per dimension per unit, or `unsure`. Scores are whole numbers.

| Dimension | 4 | 3 | 2 | 1 |
|---|---|---|---|---|
| **Accuracy** | No incorrect or misattributed error, and no loose wording noted | No incorrect or misattributed error; only loose wording that would not mislead a learner at this level (noted as an observation) | At least one detail-severity incorrect or misattributed error; none central | At least one central incorrect or misattributed error, or a false statement presented as established |
| **Completeness for the level** | Every objective of the level is taught by the lesson; every mechanism has its duties and the level's required elements (or an accepted not-applicable); no incomplete error | No incomplete error; something a learner would find useful is absent, but every objective of the level can be met from the lesson | At least one detail-severity incomplete error (a required step, case, condition, assumption or intermediate value missing, though every objective can still be met); none central | At least one central incomplete error (an objective of the level cannot be met from the lesson, or a D2 step of a mechanism is missing or hidden), or the level does not do its job |
| **Clarity** | Readable in one pass at the level; every term and symbol defined before use | One passage needed rereading; no unclear error | At least one detail-severity unclear error, or a term or symbol used before it is defined | At least one central unclear error (a central point could not be followed at the level), or the unit as a whole could not be followed |
| **Evidence quality** | Every empirical or general claim is supported, referenced or labelled Rule of thumb; every quote bears on its links with the stated relation; every synthesis rests on its findings; no unsupported error | No unsupported error; a link's relation is weaker or broader than the best fit (`supports` where `illustrates` fits) without misleading | At least one detail-severity unsupported error; none central | At least one central unsupported error: broad claims rest on nothing, a central claim's quote does not support it, or a synthesis on a central point overreaches its findings |
| **Depth of explanation** | The reader could carry out the level's capability for each mechanism (Core: trace; Deeper: apply, compare, diagnose; Under the hood: derive, implement, analyse) on new inputs from the lesson alone | As 4, with at most one point needing a look at a prerequisite lesson; no incomplete error in a mechanism's steps, example or derivation | The mechanism is explained, but the reader could not carry out the capability on new inputs without outside help; or a detail-severity incomplete error in a mechanism's steps, example or derivation | Terms are named but not explained, or a central incomplete error in a mechanism |
| **Practical usefulness** | The reader could apply it to a real system and make a justified decision (a setting, a choice, a diagnosis) | Practical guidance is present, but a decision needs information the lesson does not give (no criterion for choosing) | Guidance is only generic ("it depends") with no criterion or worked decision | No practical guidance |
| **Consistency** | No contradiction with other lessons read, the glossary or the notation table; terms and symbols used as defined at their homes | No inconsistent error; a term or symbol used in a looser sense than its home definition, without contradiction | At least one detail-severity inconsistent error; none central | A central contradiction |
| **Labelling** | Every label fits | One borderline label, defensible either way | Exactly one mislabelled error, of detail severity | More than one mislabelled error, or one of central severity |

**Applicability.** All eight dimensions apply to L-units. R-units are scored on Accuracy,
Completeness (every part R1 to R9 present where the stored literature supports it, else a warranted
Gap), Clarity, Evidence quality, Consistency and Labelling; Depth and Practical usefulness are
`not applicable` there. Reader 2 scores only Accuracy and Evidence quality, on every unit read.

### 8.4 Review items HR1 to HR6

Each item is listed by code (section 7.3, listings) and judged per entry. `unsure` is allowed for
every verdict and stays unsure.

| Item | Entries (listed by code, per unit read) | Question | Verdicts | Readers |
|---|---|---|---|---|
| **HR1 Quote support** | Every (shown Research, finding or disagreement block, link) | Does the quote bear on the linked sentence with the stated relation? CS4 says only that it matches | yes / no / unsure | 1 and 2 |
| **HR2 Motivation-only quotes** | Candidates: every quote linked `supports` that (i) is an abstract quote starting in the abstract's first or second sentence (sentences split by `split_v1`), or (ii) contains no number token and none of CS5's comparative words | Is the quote only a statement of why the field or problem matters? | yes (motivation only) / no / unsure | 1 |
| **HR3 Synthesis** | Every shown synthesis sentence, with its linked findings | Does it follow from its findings? **supported**: asserts nothing the findings do not jointly state; **overreaches**: broader scope, stronger certainty, a causal reading of a correlation, or a generalisation beyond the findings' setups; **unsupported**: the findings do not bear on it, or contradict it | supported / overreaches / unsupported / unsure | 1 and 2 |
| **HR4 Attribution** | Every credit; every sentence that attributes a claim to a named source (a register name with a credit, a paper's title or short name); one entry per lesson: "is a closely followed framework left uncredited?" | Does the credit name the introducing or defining source? Is the attributed claim in that source? | correct / wrong / missing / unsure | 1 and 2 |
| **HR5 Consistency** | Per (glossary term, read lesson other than its home): the home definition and every sentence of the lesson using the term; per TS7 listing entry | Consistent with the home definition and the notation table? | consistent / contradiction (central) / contradiction (detail) / unsure | 1 |
| **HR6 Complexity and completeness** | Every complexity row in a read unit (all rows, not only listed ones), with loose, not-comparable and not-checkable rows marked as such; every block whose (d) was not checkable; one entry per sampled lesson: "undeclared mechanism" (does an objective require a process the lesson does not declare as a mechanism?). Waivers and justified differences are judged course-wide in the pre-draw review (5.7), not here | Is the row correct and complete (no missing term, case, assumption or unit)? Is a process required but undeclared? | accept / reject / unsure; for the lesson entry: none / undeclared (which) / unsure | 1 |

Readers also record errors they find anywhere in the units read, whether or not an entry lists them.

### 8.5 Coherence rules (enforced by the harness before a sheet can be sealed)

1. **Scores and errors.** For each unit and each dimension a reader scores, with E the errors of
   the types feeding it (for Depth of explanation, only *incomplete* errors on blocks tagged with a
   mechanism): any central error in E requires a score of 1; any detail error
   in E requires a score of at most 2. A score of 1 or 2 for Accuracy, Evidence quality,
   Consistency or Labelling requires at least one error in E; for Completeness, Clarity and Depth it
   requires an error in E or a note stating the anchor's other condition ("the level does not do its
   job", "the unit could not be followed", "could not be carried out without outside help");
   Practical usefulness has no error type and needs a note at 1 or 2. Labelling: one detail
   mislabel requires 2; two or more, or one central, require 1. **`unsure` cannot satisfy this
   rule when E holds a central or detail error:** the reader must give the number the anchors
   require. When E holds only severity-unsure errors, the score is at most 2 or `unsure` (8.2). An `unsure` score in a unit leaves rule 3 (a) (no score of 1) **unverified**
   for that unit and dimension; the report lists such units, and 13.2's 20% limit applies.
2. **Verdicts and errors.** HR1 `no` and HR2 `yes` each require an *unsupported* error on that
   block; HR3 `overreaches` or `unsupported` requires an *unsupported* error on that sentence; HR4
   `wrong` or `missing` requires a *misattributed* error; HR5 `contradiction` requires an
   *inconsistent* or *incorrect* error of the same severity; HR6 `reject` requires an *incorrect* or
   *incomplete* error on that row; an HR6 "undeclared" requires a **central** *incomplete* error
   in the lesson's Completeness for the level where the objective sits. Reader 2's couplings use
   only their three types.
3. **References.** Every error names a unit read and a block or sentence id that exists in it (or
   the unit, for an omission); every central error has a source field.
4. **Completeness of the sheet.** Every unit has a score or `unsure` for every dimension the reader
   scores; every listed HR entry has a verdict.

These rules make the rubric's anchors definitional: a score cannot disagree with the reader's own
error records.

## 9. Objective demonstration

### 9.1 Items

- **Written by the evaluator** from the frozen outline's objectives only (CR19), before the lessons
  are written, never from a lesson's own practice. 1 or 2 items per objective. At least one transfer
  item per level per lesson, each with its case markers.
- **Forms (all marked by key, no judgement):** single choice (4 options, one key); multiple select
  (an exact key set); numeric (value, unit and absolute tolerance); ordering (an exact permutation).
  Objectives such as "derive", "implement" or "critique" are tested by items of these forms (which
  step is invalid; what this code returns for this input; which critique the setup supports). No
  item is marked by a person or a model.
- **Sealed.** Items and keys are stored under `data/eval/courses/v2/items/` (gitignored), one file
  per lesson. A manifest of their sha256, with the outline's sha256, is committed in
  `eval/courses_v2/sealed.sha256`. The main session, lesson writers and Reader 2 never open them.

### 9.2 Procedure (Reader 1)

1. Before reading each drawn lesson (in reading order, section 12.3), Reader 1 answers its items.
   The answers file is sealed (sha256 recorded) before the lesson's reading copy is opened. No
   score, key or feedback is shown.
2. Reader 1 reads the lesson's three levels and does its practice (and its R-unit, if drawn).
3. Reader 1 answers the same items again. The post-reading answers are sealed with the first pass
   (section 10.3).
4. Marking by key happens only after the first pass is sealed.

### 9.3 Denominator and outcome

- **The unit is an objective.** The denominator for a level is **every objective of that level in
  the 10 drawn lessons**, with nothing excluded. The overall denominator is the sum over the three
  levels.
- **Demonstrated:** every item of the objective answered correctly after reading. **Partly:** at
  least one but not all correct; counts as not demonstrated. **Not attempted:** no item of the
  objective answered after reading; counts as not demonstrated and is also reported separately.
  An item left blank is incorrect.
- **Already demonstrated before reading:** every item correct before reading; reported (the
  familiarity effect), never subtracted.
- **Core transfer:** every Core transfer item, answered after reading.
- **Transfer integrity:** after the freeze, the evaluator searches the drawn lessons' shown text for
  each transfer item's case markers (whole phrase, case-insensitive). A hit is reported as
  "transfer case mentioned in the lesson"; the item still counts as registered, since the count is
  fixed before results.

### 9.4 Thresholds (exact fractions, no rounding)

With d_L demonstrated of n_L objectives at level L: d_L ≥ 0.70·n_L for each of Core, Deeper and
Under the hood, and Σ d_L ≥ 0.80·Σ n_L overall; and every Core transfer item correct.

### 9.5 Reported, per level and overall

Objectives in the denominator; demonstrated; partly; not demonstrated; not attempted; share
demonstrated; item scores before and after reading; objectives already demonstrated before reading;
Core transfer items, count and correct; transfer cases mentioned in lessons; errata (9.6) and the
figures both ways.

### 9.6 Errata for defective items (pre-registered)

- **Precondition.** The outline sha256 recorded when the items were sealed equals the outline
  sha256 the frozen course was built from (CR19). If not, the items may not fit the lessons, and
  demonstration (rule 4) is **not concluded**.
- **A wrong key** may be corrected only with a cited source (a stored passage, a paper with its
  location, or a published reference) showing the sealed key is wrong. **An item with no correct
  option, or more than one where one was keyed,** may be voided with the same kind of source.
- **When.** Where possible before the draw: after the freeze, the evaluator re-checks every sealed
  item of the whole course against its own key, without opening any lesson, and records errata
  then. An erratum found later (for example by Reader 1 after marking) is allowed with the same
  rule and is marked "after reading".
- **Effect.** A corrected key is used for marking. A voided item is removed from its objective,
  which is then judged on its remaining items; if none remains, the objective stays in the
  denominator and counts as **not demonstrated**, so voiding can never raise the share. A voided
  Core transfer item is reported, and the Core-transfer rule then covers the remaining ones.
- **Records.** Every erratum (item id, old and new key or "voided", source, date, before or after
  reading) is sealed in `data/eval/courses/v2/final/item_errata.csv` and published. Every
  demonstration figure is reported **both ways**, with the sealed keys and with errata; acceptance
  uses the figures with errata.

## 10. Readers, passes, hashing and disagreements

### 10.1 The readers

- **Reader 1, the owner** (role `owner`). Scores every dimension of every unit read, records every
  error type, judges HR1 to HR6, takes the demonstration items.
- **Reader 2**, one technically competent human reader **chosen by the owner** (decision B7),
  never assumed or invented, recorded by role only (`reader2`) with a consent statement, a
  self-reported familiarity (none, some, working, expert) and any relationship to the project, all
  recorded before reading. Scores Accuracy and Evidence quality on every unit read, records
  incorrect, unsupported and misattributed errors, judges HR1, HR3 and HR4. Optional for the pilot;
  **required for the final evaluation, which cannot conclude without Reader 2's sealed sheet.**
- Each reader is given: the reading copy (CR20; its fidelity to the frozen document is checked by
  the evaluator first: every shown sentence appears with its ids and label, nothing else appears),
  a blank sheet generated from the draw with every listed entry, this protocol's sections 8 to 10
  and the error-type and rubric tables. Neither reader is shown automatic verdicts, register content
  or the verification log during the first pass.

### 10.2 Blinding

Neither reader sees the other's sheet, notes or scores until **both first passes are sealed** and,
if there is an AI pre-screen, both second passes too (10.4). **The main session never opens Reader
2's files before the reveal** (10.4, step 3), and Reader 2's files do not pass through it before
then (10.3). Readers do not discuss the lessons with each other before that point.

### 10.3 Sealing a pass (the hash)

- A reader's pass is the set of files in their directory
  (`data/eval/courses/v2/final/reader1/` or `.../reader2/`): the score sheet, the error sheet, the
  HR sheet and, for Reader 1, the post-reading demonstration answers.
- **The seal step** is a small standalone script supplied with the blank sheet (standard library
  only, no network). It applies the coherence rules (8.5) and refuses an incoherent or incomplete
  sheet. It then writes a manifest: one line per file, sorted by path,
  `<sha256 of the file's bytes>  <path relative to the reader's directory>`, and prints the pass
  hash = sha256 of the manifest's UTF-8 bytes.
- **Each reader runs it on their own files**, when they declare the pass complete. A reader who
  cannot run it sends their files directly to the owner (never to the main session), and the owner
  runs it. Reader 1, the owner, seals their own.
- **The hash goes directly to the owner**, the same day, with the reader role, the pass name
  (`first` or `second`) and the UTC time. The owner records it, and it is **committed** the same
  day in `eval/courses_v2/passes.sha256` (append-only; written by the eval-engineer from the
  owner's message, committed by the main session with approval; it holds hashes only). The local
  copy is `data/eval/courses/v2/final/passes.json`.
- **Reader 2 keeps their files** until the reveal (10.4, step 3), then delivers them; the harness
  checks them against the committed hash and refuses to use files that differ.
- From then on every harness step re-hashes the files and refuses to continue if any differs.
- Pre-reading demonstration answers are sealed per lesson the same way, by Reader 1, before that
  lesson is read, and their hashes committed the same way.

### 10.4 Order of passes

1. Both readers complete and seal their **first pass**.
2. If an AI pre-screen exists (section 11), it is revealed to each reader. Each reader may then make
   a **second pass**: adding errors tagged `found_after_ai_list`, changing a verdict or score (each
   change with a reason), or withdrawing a first-pass error (only with a cited source). The second
   pass is sealed the same way. Without a pre-screen there is no second pass; the first pass is
   final.
3. Only then are the sheets shown side by side, the owner may record overrules (10.5), and the
   register content and automatic verdicts are shown for the reader's information (they change no
   recorded score).

The report shows the first-pass and final figures side by side, so any effect of the AI list is
visible. Acceptance uses the final passes.

### 10.5 Disagreements and overrules

- Both readers' sheets are reported side by side, **never averaged or pooled**.
- A central error recorded by either reader (within their types) counts toward acceptance rule 2,
  unless the owner records an **overrule**: the error id, the reader, why it is not an error, and a
  cited source (a stored passage, a paper with its location, or a published reference). "Own
  knowledge" is not a source for an overrule. Overrules are sealed in
  `data/eval/courses/v2/final/overrules.csv` and **published in full with the report**.
- **An overrule lifts the coupled floor** (decided 2026-12-14, section 22, item 8). No one ever
  edits a reader's recorded scores; the rule says only how acceptance reads them. If the overruled
  error was the only error that required that score under 8.5 (rule 1), that unit and dimension is
  excluded for that reader from rule 3 (a), (b) and (c); otherwise the score stands. Acceptance is
  computed this way, and the report also gives every rule-3 figure without the exclusion, side by
  side, with whether the outcome differs. (The rejected alternative, an overrule that removes the
  error from rule 2 only, would have let a score of 1 forced by a disproved error still fail the
  course.)
- An overrule may also resolve a severity-unsure error to central or detail with a cited source
  (8.2).

### 10.6 Agreement

Reported only for categories with **at least 20 jointly judged items** (both readers gave a
non-`unsure` verdict or score): HR1 links, HR3 sentences, HR4 entries, Accuracy scores, Evidence
quality scores, and "unit has a central error" per unit. Statistics: exact agreement share; Cohen's
κ (unweighted for verdicts, linearly weighted for 1 to 4 scores); a 95% percentile interval from a
lesson-level bootstrap (10,000 resamples, seed `"20261214:v2-agreement"`). Below 20: the
cross-tabulated counts only.

## 11. The AI pre-screen

Allowed only under all of these conditions (decision B8); otherwise **deferred**:

1. **Deferred unless its marginal cost is zero.** Produced inside a development session with no
   paid API call, no `ANTHROPIC_API_KEY` and no spend that would not have happened without it. If
   that cannot be assured, it is deferred, never paid for.
2. **A separate producer.** A development session that is **not the main session** and not the
   eval-engineer, that has never seen the sealed registers or the demonstration items, and that is
   given only the reading copy. It writes its output to the file below; **the main session does not
   read that file before the reveal**, and the producer's handback to the main session carries only
   the file's path and sha256, never its content.
3. **Before reading.** Generated from the frozen course's reading copy after the draw and before
   either reader is given anything; stored as `data/eval/courses/v2/final/prescreen.json` (per unit:
   block or sentence id, kind (possible incorrect, unsupported, missing credit, contradiction,
   other), and a short reason); its sha256 sealed in `passes.json` and committed with the pass
   hashes (10.3).
4. **Revealed only after both readers' first passes are sealed.** The harness's reveal step refuses
   otherwise, and checks the file still matches its hash.
5. **Second-pass findings are tagged** `found_after_ai_list`.
6. **Flags never count automatically.** A flag counts only when a reader records it as an error
   with a reason. The report gives: flags listed; flags a reader recorded as errors, by type and
   severity; first-pass errors with no flag; errors found after the list that match no flag.
7. **Non-independence stated.** The report says the pre-screen was produced by an AI assistant of
   the same vendor as the one that drafted the lessons, in a development session of the same
   project, so it is not independent of the writing.

The evaluator's code stores, seals and reveals the pre-screen and counts its flags. It never uses
the pre-screen's content in any figure other than those counts. Whoever produced the pre-screen does
not talk to the readers about the lessons.

## 12. The sample

### 12.1 The frame

The frame is the lessons of the frozen course's outline, excluding: lessons whose every block is
labelled About (protocol v1 Appendix B, item 5); unwritten lessons (CS18; listed); and **lessons
whose key is a pilot lesson key or was split from one** (section 15.3; section 22, item 4). L is the
frame's size.

### 12.2 The draw (after the freeze only)

**Owner entropy, so the writer cannot choose the draw.** H alone is computable by the writer, who
could build candidate versions and re-freeze until the draw looked favourable. So:

1. **Commitment.** Before the first freeze attempt of the evaluated course, the owner chooses a
   secret string s of at least 32 random hexadecimal characters, keeps it to themself, and gives
   only c = sha256(s) (hex, of the UTF-8 bytes of s). c is committed the same day in
   `eval/courses_v2/draw_commitment.sha256` (written by the eval-engineer from the owner's message;
   committed by the main session with approval). The harness refuses to draw with no commitment
   committed before the first recorded freeze attempt (TP-P1).
2. **Freeze attempts.** Every structural run that produces a candidate freeze hash and runs the
   gate is appended to `data/eval/courses/v2/final/freeze.json` with the hash, the UTC time and the
   gate outcome. The report gives the number of attempts and lists them.
3. **Reveal.** After the gate (with the pre-draw review, 5.7) has passed and H is recorded as the
   frozen hash, the owner reveals s. The harness checks sha256(s) = c and refuses otherwise.
4. **The draw** then runs once, with Python's `random.Random` (Python version in the system
   record):

```
rng = random.Random("20261214:v2-sample:" + H + ":" + s)
F   = sorted(frame lesson keys)                       # as strings
M   = [k for k in F if mechanism_heavy(k)]            # section 4; recorded
S1  = rng.sample(M, min(3, len(M)))
R   = [k for k in F if k not in S1]
S2  = rng.sample(R, min(10 - len(S1), len(R)))
S   = S1 + S2                                          # the drawn lessons
E   = [k for k in sorted(S) if has_research_exploration(k)]
X   = rng.sample(E, min(3, len(E)))                    # R-units read in full
```

`has_research_exploration(k)`: the lesson's Research exploration has at least one shown block that
is not a Gap. If |M| < 3 or |E| < 3, every member is drawn and the shortfall is reported. The draw,
H, s, M, S, X and the frame's exclusions are written to `data/eval/courses/v2/final/draw.json`
before anyone is given anything. Since s is unknown to the writer until after the freeze, no lesson
can be written for, or re-frozen towards, the sample. If the owner loses s, a new commitment is
made and logged in section 25 with the reason, and the attempts already made are reported.

### 12.3 Reading order

Drawn lessons are read in outline order, every level of each (Core, Deeper, Under the hood, then
the R-unit if drawn), with the demonstration procedure of 9.2 around each lesson.

### 12.4 Size and time

10 lessons, 30 L-units, 3 R-units (Frozen). Estimate (standard 5.7): Reader 1 about 10 to 14
hours, Reader 2 about 5 to 8 hours. The owner may choose fewer lessons before the draw (a dated row);
the bound widens and the report says so.

## 13. Acceptance rule

### 13.1 The rule

A v2 course is **accepted** only if every one of these holds, on the final sealed passes:

1. **Gate.** Every gate check of 5.5, the pre-draw review included, passes on the frozen course,
   with any register errors the owner recorded after the freeze applied (6.5). The exclusions of
   D-11 are reported not measured beside it; a recorded fail of any of them fails acceptance.
2. **No central error** of type **incorrect, incomplete** (decision B2), **unsupported,
   misattributed or mislabelled**, recorded by either reader within the types they record (Reader 2:
   incorrect, unsupported, misattributed), in the units read **or noticed outside the sample**
   (8.1), and not overruled under 10.5. Severity-unsure errors are not counted here: they make the
   course "not concluded" (8.2, 13.2) until resolved. A detail-level incomplete
   error acts only through rules 3 and 4.
3. **Rubric floors**, per reader and never pooled, with the overrule exclusions of 10.5:
   (a) no unit scores 1 on any dimension the reader scores;
   (b) for each dimension, the mean over the units where it applies and the reader gave a score is
   at least 3.0; for Accuracy and Evidence quality, both readers' means are at least 3.0;
   (c) Depth of explanation (Reader 1) and Evidence quality (both readers) are at least 3 in every
   Under the hood L-unit read.
4. **Objective demonstration** (Reader 1): at least 80% of the sampled objectives demonstrated
   overall and at least 70% at each of Core, Deeper and Under the hood (9.4); every Core transfer
   item answered correctly after reading; figures with errata (9.6).
5. **No central contradiction:** no HR5 verdict "contradiction (central)" and no central
   *inconsistent* error, not overruled.

### 13.2 Accepted, not accepted, not concluded

- **Not accepted** if any rule fails.
- **Not concluded** (never a pass) if no rule fails but any of these holds: Reader 2's sealed sheet
  is absent; a rule depends on an `unsure` it cannot be decided without, namely an `unsure` Depth or
  Evidence score in an Under the hood L-unit (rule 3 (c)), or more than 20% of the units where a
  dimension applies scored `unsure` by a reader (rule 3 (b) for that dimension, Frozen; the
  `unsure` units, up to that limit, leave rule 3 (a) unverified for them, and the report lists
  them); a severity-unsure error remains unresolved (8.2); a precondition
  failed (the registers or the demonstration items were not sealed before the lessons they cover
  were written; the outline sha256 at sealing differs from the one the course was built from,
  9.6; the evaluator was not accepted under 7.5 before the freeze; the draw commitment was not
  committed before the first freeze attempt, 12.2).
- **Accepted** otherwise.

The decision is the owner's, made on the report under this rule (standard 7.2, V2-8). A course
"not concluded" is reported as not accepted in this evaluation, with the reason.

### 13.3 After the result

Errors found are fixed in development as a new course version; the version read is never
re-scored by this sample. A new evaluation of a new version needs a new freeze and a new draw (seed
string as 12.2 with the new hash), new sealed items for any new objectives, and is reported
separately with the first kept.

## 14. Reporting

### 14.1 Every result by level

Every table is given for Core, Deeper, Under the hood, Research exploration (R-units) where
applicable, and overall. Sample sizes appear with every figure.

### 14.2 Tables

1. **System record and evidence levels** (2.1, 1.1).
2. **Gate:** per check, per lesson, verdict; not-measured checks with their D-11 reason; the
   pre-draw review's entries and verdicts (5.7); listed items, judged (sample) and not judged
   (outside the sample), by lesson; freeze attempts (12.2) and pre-freeze register-based runs
   (5.8), counted and listed; register changes and the owner's register-error records, with
   verdicts both ways (6.5).
3. **Planted errors:** per case, E-level and V-level outcomes; the 7.5 result.
4. **Errors by type and severity**, per reader, per level: count, with units read and sentences
   read. Zero is written "0 found in n units (s sentences)", never "error-free". Severity-unsure,
   observations, errors noticed outside the sample, errors found after the AI list, withdrawn errors
   and overrules in separate rows.
5. **Rubric means** per dimension, per reader, per level and overall, each with the number of units
   scored and the number `unsure`; the count of scores of 1 and 2.
6. **HR verdict counts** per item, per reader, per level.
7. **Demonstration** (9.5), with errata and figures both ways (9.6).
8. **Agreement** (10.6), only where allowed.
9. **AI pre-screen** counts (11), or "deferred".
10. **Registers:** the change log; the published sealed content; TS22 and TS15 automatic verdicts
    beside the reader's HR6 and HR4 verdicts for the same rows (a cross-tabulation, diagnostic).
11. **Diagnostics** TM1 to TM5, TS16.
12. **Acceptance** (13): each rule's figure, threshold and outcome; accepted, not accepted or not
    concluded.

### 14.3 Wording

"Quotes matched" (CS4) and "quotes judged to support their links" (HR1) are separate rows. Figures
are described as "in a sample of 10 lessons read by the owner and one other reader". No figure is
called verified.

### 14.4 The one stated extrapolation

With x the number of drawn lessons holding at least one central error (rule 2's errors plus central
contradictions, by either reader, after overrules, **in the units read**; errors noticed outside the
sample are not counted here), the exact one-sided 95% upper bound U on the number of such lessons
in the frame of L lessons, **as judged by these readers**, for the stratified draw of 12.2:

- With m = min(3, a), for a hypothesised total D split as D_M in M (size a) and D_O = D − D_M in
  the rest, the probability of observing at most x is P(X ≤ x | D_M, D_O), where the first stage
  draws m from M (hypergeometric in a, D_M, m; when a ≤ 3 it takes all of M, so X₁ = D_M) and the
  second draws 10 − m from the remaining L − m lessons (hypergeometric in L − m, the remaining
  D − X₁, and 10 − m). If L ≤ 10 every frame lesson is read and U = x.
- D is excluded only if P(X ≤ x | D_M, D − D_M) < 0.05 for **every** admissible split; U is the
  largest D not excluded. Taking the most favourable split makes the bound valid whatever the split.

**Estimate, computed on 2026-12-14** (script output; to be recomputed with the real L and a):

| Design | x = 0 | x = 1 | x = 2 | x = 3 |
|---|---|---|---|---|
| Stratified, L = 27, a = 10 (30 lessons minus 3 pilot keys) | 7 | 11 | 14 | 17 |
| Stratified, L = 30, a = 10 | 8 | 12 | 16 | 19 |
| Simple random, L = 30, n = 10 (for comparison only) | 6 | 10 | 13 | 16 |

The bound for a = 6 and a = 15 with L = 27 is the same as for a = 10 at x = 0 to 2. With fewer
than 3 mechanism-heavy lessons and L = 27: a = 2 gives 6, 10, 13, 16; a = 1 gives 6, 9, 12, 15;
a = 0 gives 5, 9, 12, 14 (the simple random draw of 10 from 27). The same
method reproduces protocol v1's figures (L = 36, n = 6: 13, 19, 25). A 10-lesson sample says little
about the other lessons; the report says so. The bound covers only the frame, and for 7 of the 10
lessons it covers the levels but not the Research exploration.

### 14.5 Caveats, in every report

- **Small sample:** 10 lessons and two readers give weak bounds (14.4).
- **Readers:** one is the owner, who commissioned the system, approved the standard and the
  outline, and read the pilot; the other is one person chosen by the owner, reading two dimensions.
  Errors both readers share are invisible.
- **Familiarity effect:** a reader familiar with RAG inflates the pre-reading scores; it is shown,
  never subtracted. Reader 1 also saw the course's waivers and justified differences in the
  pre-draw review (5.7).
- **Not independent of the author:** the lessons are drafted in development sessions with an AI
  assistant; the evaluator, its registers and items, and any AI pre-screen come from the same
  vendor and may share blind spots.
- **Development only:** every figure describes one course drafted in development sessions, not the
  A8 generation pipeline and not other topics.

## 15. The pilot (V2-5 and V2-6)

### 15.1 Status

The pilot (`vectors-and-similarity`, `embeddings`, `vector-indexes-hnsw`) is **development
material, never the acceptance sample.** The acceptance rule of section 13 is never applied to it
and no accepted or not-accepted verdict is computed for it. Its figures may be shown beside the
final thresholds for the owner's review, headed "PILOT, development material: not an acceptance
result".

### 15.2 What applies

| Part | In the pilot |
|---|---|
| Registers frozen before the lessons (6.5); evaluator accepted (7.5) | Yes: preconditions of V2-5 |
| Demonstration items written and sealed from the pilot objectives before the lessons (9) | Yes |
| Gate (5.5), pre-draw review (5.7) included | Yes: all checks pass before the reading copy is made (standard V2-5) |
| Draw (12), owner commitment and freeze-attempt record | No draw: all three lessons, every level and every R-unit, are read. Freeze attempts are still recorded |
| Item errata (9.6) | Yes |
| Reader 1: rubric, errors, HR1 to HR6, demonstration (8, 9) | Yes |
| Reader 2 (10) | Optional (decision B7) |
| Passes sealed, blinding, overrules (10.2 to 10.5) | Yes, as for the final evaluation |
| AI pre-screen (11) | Optional, under the same conditions |
| Agreement (10.6) | Only if at least 20 items are jointly judged |
| Bound (14.4) | No (no draw) |
| Evidence level | Reviewed sample, development (one reader, or two if Reader 2 takes part) |

Pilot files live under `data/eval/courses/v2/pilot/`, separate from the final evaluation's.

### 15.3 What the pilot changes, and when

- Findings feed **standard v2.1** (standard 7.2, V2-6) and, where they concern this protocol, dated
  rows in section 25 with their reason. Every such row is made **before the evaluator seals the
  final demonstration items** (start of V2-8), and in any case before any final scoring; a row
  changing section 13's thresholds needs the owner's decision.
- Pilot demonstration items are never reused in the final evaluation.
- Pilot lesson keys, and any key split from one, are **excluded from the final draw frame**
  (12.1): the owner has read and shaped them, so drawing them would score lessons tuned on the
  reader's own judgement (confirmed by the owner 2026-12-14, section 22, item 4).
- No acceptance figure of the final evaluation is computed on pilot lessons or pilot versions.

## 16. The v1 baseline (descriptive comparison only)

The owner scores the frozen six-lesson A5 sample under protocol v1 section 9.2, on its existing
sheet; nothing in this protocol changes that. When both reports exist, a single table may set v1
and v2 figures side by side (error counts, mapping v1's "factual error in Teaching" to *incorrect*
and "omission" to *incomplete*; units read; demonstration versus v1 quizzes), headed: **"Not a
controlled comparison: the standard, rubric (4 dimensions against 8), lessons, sample design,
number of readers and assessment items all differ."** No test statistic, difference or interval is
computed between them.

## 17. Intervals and seeds

- Seed strings (Frozen): `"20261214:v2-sample:" + H + ":" + s` (draw; s the owner's revealed
  secret, 12.2), `"20261214:v2-grid:" + ...` (register
  grid inputs), `"20261214:v2-planted:" + case id` (fixtures), `"20261214:v2-agreement"` (bootstrap).
  All through Python's `random.Random`, which seeds deterministically from a string.
- Bootstrap: 10,000 resamples, percentile 95% intervals, the lesson as unit (agreement only).
- No interval for rubric means, error counts or demonstration shares (two readers, 10 lessons);
  their sample sizes are always given. The only extrapolation is 14.4.

## 18. Independence rules

- **Who writes what.** The eval-engineer writes `eval/**`, its tests, this protocol's deviation log,
  the registers and the demonstration items. **The main session never edits `eval/**`.** The
  implementer (the main session or `synthesis-engineer`) writes `backend/app/**`, `contract_v2` and
  the lessons, and never edits the evaluator's files.
- **Code independence.** The evaluator implements every check, the expression grammar's parser and
  comparison, its own `compute_v2` with counters, the credit generator, the sampler and the harness
  from this protocol and `contract_v2` text, and does not read `backend/app/learn/**`, the course
  stages or their tests (protocol v1 section 14 and its exposure record continue).
- **Sealed material.** The main session, lesson writers and Reader 2 never open the sealed register
  content or the demonstration items; Reader 1 sees items only as 9.2 prescribes. The draw is not
  run before the freeze and the owner's reveal (12.2). Neither reader sees the other's sheet before
  10.4 allows it; the main session never opens Reader 2's files before then (10.3). Nobody sees the
  AI pre-screen before both first passes are sealed, and its producer is a separate session (11).
- **What crosses between sessions.** The eval-engineer's reports and handbacks to the main session
  never contain sealed content: no register expression, accepted paper or credit status beyond the
  public index, no item text, option or key, no pre-draw review verdict before the draw. They carry
  hashes, counts, check ids and verdict classes only. Main-session briefs to the eval-engineer never
  paste lesson text (lesson ids and hashes only). Any breach, in either direction, is recorded in the
  exposure record with its date, what was seen and which figures it may affect.
- **Register-based checks** are run only by the eval-engineer, and logged (5.8).
- **What the writers see:** this protocol, `contract_v2`, the public register index, the standard,
  and gate failure messages limited as 6.5 states.
- **Held-out data.** No v2 work opens `data/eval/runs/test-1/` or `data/eval/phase6/`.
- **The evaluator is an AI assistant** from the same vendor as the lesson-drafting assistant; its
  registers, items and checks may share blind spots. Stated in the report.
- **Exposure record.** Any sight of material these rules keep from the evaluator is recorded with
  its date. For v2 the record is **this protocol's own** (section 25, as dated rows marked
  "exposure"); protocol v1 and its exposure record are never edited for v2 work.
- **Exposure, 2026-12-14 (recorded now).** While drafting the first version of this protocol the
  evaluator read the standard's section 6, an illustrative draft lesson on the `embeddings` topic
  that is in effect a pilot lesson, and the first version drew a register example and a planted
  case from it (removed in this revision). Consequences: section 6 is **forbidden as a source** for
  the registers (6.3), for the demonstration items and for planted cases; the pilot's `embeddings`
  items are written from the outline's objectives only; the pilot report states this exposure and
  that the pilot lesson's demonstration figures may be affected by it.

## 19. Frozen constants

Fixed at pre-registration unless stated; never changed because of a result. A change before its
freeze needs a logged reason not drawn from results; after it, figures are "after exposure".

| Constant | Value | Frozen at |
|---|---|---|
| Base seed and seed strings | 20261214; the strings of section 17; the draw also needs the owner's committed secret (12.2) | now (commitment before the first freeze attempt) |
| Sample | 10 lessons, every level; ≥ 3 mechanism-heavy; R-units for 3; stratified draw of 12.2; frame exclusions of 12.1 | now |
| Mechanism-heavy definition | section 4 | now |
| Acceptance rule | section 13, including "not concluded", the 20% unsure limit, overrules lifting the coupled floor (10.5) and severity-unsure as not concluded (8.2) | now (owner's decisions of 2026-12-14) |
| Pre-draw review | every waiver and justified difference, course-wide, Reader 1; anything not accepted refuses the gate (5.7) | now |
| Item errata rule | 9.6 | now |
| Overrule and register-error records | cited source required (10.5, 6.5) | now |
| Demonstration thresholds | ≥ 80% overall, ≥ 70% per level, every Core transfer item correct, exact fractions | now |
| Items | 1 or 2 per objective; ≥ 1 transfer item per level per lesson; four key-marked forms | now |
| Rubric | 8 dimensions, anchors and applicability of 8.3; coherence rules of 8.5 | now |
| Error types, precedence, severity rule | section 8.2 | now |
| HR items, entries and verdict scales | section 8.4 | now |
| Agreement minimum | 20 jointly judged items per category | now |
| Bound | exact one-sided 95%, stratified, worst split (14.4) | now |
| Evaluator acceptance | 100% of planted cases as expected (7.5) | now |
| TS22 semantics and procedure | section 5.4, including valid growing sets, the declaration duty (g) and the non-tight rows of 5.4.6 | now |
| Input grid | section 6.2.4 | now |
| Duty waivers | D4 only; Core duty-mirroring elements unwaivable; "undeclared mechanism" HR6 entry (TS4, TS5) | now (owner's decision of 2026-12-14) |
| Credit targets | stored arXiv papers and metadata-only records (CR14); fallback as CR14 states if the V2-3 change is refused | now; the fallback, if needed, by a dated row before the registers are frozen |
| Seeded errors | none, pilot or final | now |
| Lab sandbox limits | 60 s wall clock, 1 GiB memory, no network, run twice | now |
| Computed-number tolerance | half a unit of the last decimal shown (from v1) | now |
| Lexicons, verb lists, standard function list | as pinned in `contract_v2` (sha256) | V2-3 |
| Quote caps | 3 per paper per lesson, 12 per paper per course, abstracts exempt (CR18) | now; reopened only by a dated row before final scoring |
| Registers | sealed manifest sha256 | V2-4c (pilot scope and expected RAG scope); additions only, before any V2-8 lesson |
| Evaluator code | sha256 at acceptance (7.5) | V2-4c, before the pilot |

## 20. Known limits

- **No held-out set.** Every figure is development-only: one RAG course drafted in development
  sessions (protocol v1 CD3 unchanged).
- **Two readers, one of them the owner;** Reader 2 judges two dimensions and three items only.
  Shared blind spots are invisible.
- **The registers are the evaluator's reading.** A register error and a lesson error that agree are
  invisible to TS15 and TS22; a register error that disagrees with a correct lesson fails the gate
  until corrected under the change-log rule, or, after the freeze, until the owner records it (6.5).
- **The draw relies on the owner's secret** staying private until the reveal; the writer can still
  re-freeze before the reveal, which is why every attempt is recorded and reported (12.2).
- **The pre-draw review shows Reader 1 parts of lessons before the draw** (5.7).
- **Metadata-only credits are weaker evidence:** with no stored text, TS15 (c) can check the name
  only against a title or abstract, and is otherwise not checkable (listed for HR4).
- **No seeded errors,** so the readers' detection rate is unknown.
- **Register-based gate messages can still be probed** by repeated runs; the run log (5.8) makes
  this visible but does not prevent it.
- **TS22's comparison covers only the log-polynomial grammar** with chain constraints; anything
  else is not comparable and goes to HR6. "Not comparable" and loose rows in lessons outside the
  sample are never judged (justified differences are, course-wide, in 5.7). A pass of an exact
  row means "equal on the input grid", not proved for every input.
- **The declaration duty (g) depends on signatures and names.** An algorithm written without any
  signature call and taught under a name not in the public index escapes TS22 and is caught only
  by Reader 1's "undeclared mechanism" entry, in sampled lessons only.
- **Tags decide what code can see.** Content not tagged with a mechanism, objective, duty or
  glossary term escapes TS2, TS4, TS17 and TS18; readers' completeness and clarity scores are the
  only check on it.
- **Code cannot judge** whether a quote supports its link, whether a synthesis follows, whether a
  credited paper makes an attributed claim, whether a derivation's steps are valid, whether a Gap is
  warranted, or whether an `explanation` is really empirical. These go to named human items or
  dimensions; in unread lessons they are not measured.
- **Lab tests check only what they test.**
- **Transfer items** were written without the lessons; a lesson may mention a transfer case by
  accident (reported, 9.3).
- **Research exploration** is read for 3 of the 10 lessons only.
- **Demonstration** is one reader's answers to the same items twice (a testing effect), by a reader
  who knows the topic.
- **Hedge and reporting lexicons** match words, so they both over-match ("most likely") and miss
  paraphrases; the gate follows the pinned lexicon exactly, never a wider reading.
- **Not measured:** correctness beyond the units read; teaching effectiveness beyond one reader;
  model-written courses; other topics; usefulness to learners at large.

## 21. Decisions

| Id | Decision | Date |
|---|---|---|
| V2D1 | Three kinds of evidence kept apart and all required: automatic checks, sealed registers, two human readers (B7, B9) | 2026-12-14 |
| V2D2 | Matching (CS4, CS5, TS13) and support (HR1) are separate checks and separate report rows | 2026-12-14 |
| V2D3 | The thresholds of section 13 are the owner's (A3, B2, B3) made precise: per reader, never pooled; exact fractions; "not concluded" is never a pass | 2026-12-14 |
| V2D4 | The demonstration denominator is every objective of the drawn lessons; not attempted counts as not demonstrated; items key-marked only | 2026-12-14 |
| V2D5 | TS22's semantics: "all growing variables large", held variables at any admissible value; the decision procedure of 5.4.4 is the operational definition; undecided means not comparable | 2026-12-14 |
| V2D6 | Registers sealed from lesson writers, with a public index; written before any v2 lesson; additions only after the pilot; change log with stages | 2026-12-14 |
| V2D7 | Revised 2026-12-14 after review: justified TS22 differences and every waiver are judged by Reader 1 course-wide before the draw (5.7); a reject, unsure or unjudged entry refuses the gate (owner, section 22, item 11) | 2026-12-14 |
| V2D8 | Evaluator accepted only at 100% of planted cases as expected | 2026-12-14 |
| V2D9 | Pilot keys excluded from the final draw frame | 2026-12-14 |
| V2D10 | Stratified draw with an exact worst-split hypergeometric bound | 2026-12-14 |
| V2D11 | AI pre-screen only under section 11; never a judge; D4, CD2 and CD14 unchanged | 2026-12-14 |
| V2D12 | Only D4 may be declared not applicable, with the "undeclared mechanism" HR6 entry and unwaivable duty-mirroring Core elements as safeguards (reopened after review, then decided by the owner, section 22, item 10) | 2026-12-14 |
| V2D13 | A lesson whose code infers a registered variant, or whose mechanism matches an index name, must declare it in a complexity block (5.4.5 (g)), so TS22 cannot be avoided by omission | 2026-12-14 |
| V2D14 | Asymptotic register rows declare their valid growing sets; comparison only within them (5.4.1, 5.4.5 (c)) | 2026-12-14 |
| V2D15 | The draw seed includes an owner secret committed before the first freeze attempt; every freeze attempt is recorded and counted (12.2) | 2026-12-14 |
| V2D16 | Readers seal their own passes and send hashes to the owner, committed the same day; the main session never handles Reader 2's files before the reveal (10.3) | 2026-12-14 |
| V2D17 | Item errata, register-error records and overrules all need a cited source and are reported both ways (9.6, 6.5, 10.5) | 2026-12-14 |
| V2D18 | Owner's decisions on section 22: quote caps 3 and 12 kept; pilot keys outside the frame; credits may name metadata-only records (fallback: an owner-approved generic list); no seeded errors; overrules lift the coupled floor; only D4 waivable; a non-accepted pre-draw entry refuses the gate; severity-unsure makes the course not concluded | 2026-12-14 |

Considered and not used: an AI judge of any kind (D4, CD2, CD14); averaging the two readers (the
owner asked for both sheets side by side); judging asymptotic rows by fitting counters (finite
counts cannot establish a bound, standard 4.6); free-text demonstration answers marked by a person
or model (judgement in marking would contaminate the denominator); drawing pilot keys (tuned on the
reader); seeded errors in the final reading copy (it would no longer be the frozen course).

## 22. Owner decisions

### 22.1 Decided 2026-12-14 (the owner accepted every recommended option)

Recorded before any scoring, before `contract_v2`, and before any v2 register, item or lesson
existed (section 25). The body of the protocol states only the decided rule.

3. **Quote caps** (CR18): **(a)**, `docs/SOURCES_POLICY.md` 4.1 unchanged, 3 quotes per paper per
   lesson and 12 per paper per course, abstracts exempt. The pilot may reopen this only through a
   dated row in section 25 made before final scoring.
4. **Pilot keys outside the draw frame** (12.1, 15.3): **confirmed**.
5. **Names whose introducing work is not on arXiv** (CR14, 6.1, TS15): **(b)**, credits may name a
   metadata-only record (for example OpenAlex); the register marks such names `metadata_only`. This
   needs a `contract_v2` and sources-policy change, which the main session proposes at V2-3. If
   that change is refused, the fallback is **(c)**: a short owner-approved list of such names
   treated as `generic`, the rest `uncreditable`, recorded by a dated row before the registers are
   frozen.
7. **Seeded errors in the pilot reading copy:** **not done** (7.4).
8. **Overrules** (10.5): **(b)**, an overrule lifts the coupled floor, with both figures reported.
   Also confirmed: errors noticed outside the sample count for rule 2; `unsure` cannot satisfy
   coherence rule 1 when the unit holds an error; `unsure` scores leave rule 3 (a) unverified for
   those units, which the report lists.
10. **Duty waivers** (TS4, TS5): **(a)**, only D4, with both safeguards (the "undeclared mechanism"
    HR6 entry, and the duty-mirroring Core elements unwaivable).
11. **Pre-draw review** (5.7): **(a)**, a rejected, unsure or unjudged entry refuses the gate.
12. **Severity unsure** (8.2): **(b)**, it stays unsure; the course is "not concluded" while one
    remains; the dimension is scored at most 2 or `unsure`; the owner may resolve the severity with
    a cited source.

### 22.2 Still open

1. **Approval of this protocol for commit**, with its sha256 recorded (pre-registration), and the
   standard's sha256 filled into the header at commit.
2. **Reader 2:** name the reader before the final evaluation (and, if wanted, for the pilot);
   consent recorded by role only. The final evaluation cannot conclude without Reader 2.
6. **The AI pre-screen:** whether to produce one for the pilot and the final evaluation under
   section 11, and in which development session (never the main session). No option is
   recommended; it stays **deferred** until the owner decides, and is deferred in any case unless
   its marginal cost is zero.
9. **The owner's time** (information): about 10 to 14 hours for the final sample and 4 to 6 for
   the pilot (Estimates, standard 9.1), plus the pre-draw review (5.7) and the demonstration items.

## 23. Order of work

| Checkpoint | Work under this protocol | Spend |
|---|---|---|
| **V2-2** | This protocol; invariant review; the owner's decisions on section 22; the owner's approval; commit with sha256 (pre-registration) | none |
| **V2-3** | `contract_v2` written against CR1 to CR20; the evaluator reviews it for coverage (read-only) and reports any unmet requirement; deviation rows here for unmet CRs and retired v1 rows, before any scored step; the sources-policy rows (library references, quote caps) | none |
| V2-4a | Engine (not read by the evaluator) | none |
| V2-4b | Library-paper fetch, separately approved (the registers need these papers) | none (free arXiv) |
| **V2-4c** | The evaluator: public register index and sealed registers frozen (pilot scope and the RAG course's expected scope); TS1 to TS22 and the re-read v1 gate implemented; planted cases; acceptance at 100% (7.5); code sha256 recorded; harness for sealing, reading copies, sheets, passes and draw | none |
| V2-4d | Lab sandbox (platform-engineer); TS11 becomes measurable | none |
| **V2-5** | Pilot objectives written into the outline → the evaluator seals pilot items (the `embeddings` items from the outline only, section 18) → pilot lessons written → gate and pre-draw review pass → pilot freeze hash → reading copy checked for fidelity | none |
| **V2-6** | Pilot reading under section 15 (Reader 2 optional; pre-screen optional); pilot report; v2.1 and dated protocol rows | none |
| **V2-7** | 30-lesson outline approved → register additions (flagged) frozen → the evaluator seals the final items | none |
| **V2-8** | The owner's draw commitment committed (12.2) → lessons written and built → gate on the structural run (each attempt recorded) → pre-draw review (5.7) → freeze hash → item re-check and errata (9.6) → the owner reveals the secret → draw (12.2) → pre-screen sealed (if any) → reading copy checked → first passes sealed → reveal → second passes sealed → sheets exchanged → overrules → report (section 14) → the owner's acceptance decision under section 13 | none |

Every harness step prints its plan and does nothing without `--yes`. Nothing in this protocol
spends money or calls a model API. Command names are fixed at V2-4c and recorded in
`docs/EVALUATION.md`.

## 24. Changes from the proposal

Every place where this protocol makes a proposal item more precise or decides something it left
open, with the reason.

1. **Severity unsure** (the proposal is silent): it stays unsure and makes the course "not
   concluded" (owner's decision, section 22, item 12). Changed after review from "counts as
   central".
2. **"Not concluded"** as a third outcome, with a 20% limit on `unsure` scores per dimension and an
   `unsure` Under the hood floor blocking (proposal silent). Reason: means over a few scored units,
   or a floor never shown to hold, cannot support "accepted".
3. **Only D4 may be waived** (standard revision 3 marked it pending; the owner decided, section
   22, item 10), with Reader 1's "undeclared mechanism" entry and unwaivable Core elements as
   safeguards.
4. **TS1 rules made checkable:** verb ids with leading words, Core "Explain why" excluded, one
   sentence, equality with the outline; joined verbs listed, not failed.
5. **TS14 (b): empirical claim class** must satisfy E2 even without a hedge marker. Reason: E2 is
   the standard's rule; the lexicon is only a detector.
6. **Exact grammar** must include subtraction, division by a constant, floor, ceiling and explicit
   log bases (CR10). Reason: standard 4.5's grammar cannot write N − 1 or N·(N − 1)/2.
7. **TS22 key** adds the `expected` distribution, the amortised sequence and the `entries` shape,
   and treats the growing set explicitly; form is handled by deriving Θ from exact register rows.
   Reason: different distributions or shapes are different quantities; the proposal's key would
   compare them.
8. **TS22 semantics and procedure** (5.4.3, 5.4.4): the proposal says only "constants dropped,
   dominated terms removed", which is undefined with several variables. The per-ray shortcut is
   shown to be insufficient (N·d against N^1.5 + d^1.5).
9. **Justified differences** (standard 5.2, revision 3, leaves the rule to this protocol): judged
   by Reader 1 course-wide in the pre-draw review (5.7), with every waiver; nothing passes the gate
   on a justification alone. Changed after review from "referred to HR6 in the sample".
10. **Register timing:** frozen before the pilot for the expected RAG scope; additions only, flagged,
    after the 30-lesson outline. Reason: the proposal requires the registers before any v2 lesson,
    but the 30-lesson scope exists only after the pilot (V2-7).
11. **Register example corrected:** `topk_brute` `full_sort` adds the sorted copy (N entries), the
    result (k entries) and the sort's auxiliary space, under a stated `sort` semantics; the heap
    variant's selection is Θ(N + N·log k), not Θ(N·log k). Reason: the code `sort(...)[:k]`
    materialises those structures, and N·log k is 0 at k = 1.
12. **Complete accounting requires comparable rows,** and steps marked `required` cannot be
    declared not applicable. Reason: otherwise a lesson could pass by choosing a unit or a waiver no
    one checks.
13. **Register visibility** (proposal silent): public index, sealed content, limited failure
    messages (6.5).
14. **R2 link target** left to the contract (CR7): the standard requires links on every Research
    block but R2 quotes may be motivation only and no relation fits.
15. **Credit scope** (CR14 default: first occurrence per lesson) and TS15 (d), comparison with the
    register's accepted set, added so that incorrect attribution is caught automatically where the
    register can see it.
16. **Overrules** (10.5): no one edits another reader's scores; an overrule lifts the coupled
    floor in acceptance, with both figures reported (owner's decision, section 22, item 8).
17. **Second pass** (10.4): may add, change or (with a source) withdraw; readers see each other's
    sheets only after both final passes; acceptance uses the final passes.
18. **Research exploration units** are scored on six dimensions (not Depth or Practical
    usefulness), which do not fit them.
19. **Demonstration items are key-marked only** (four forms). Reason: no person or model judges an
    answer, so the denominator involves no judgement.
20. **Mechanism-heavy** defined (section 4) and the **draw algorithm** fixed (12.2), with the
    **bound** computed for the stratified design (14.4), which the proposal's "hypergeometric
    statement of protocol 9.2.6" does not cover exactly.
21. **Pilot keys excluded** from the final frame (15.3).
22. **Quote caps** decided by the owner rather than set here (section 22, item 3: 3 and 12 kept).
    Reason: they
    are a sources-policy rule with licence reasons, not an evaluation choice.
23. **Errors noticed outside the sample** count for rule 2 but not for the bound (8.1, 14.4).
    Reason: a known central error is never ignored, but it is not a random-sample observation.
24. **Declaration duty** for TS22 (5.4.5 (g)) and **valid growing sets** for register rows (5.4.1),
    added after review so that TS22 cannot be avoided by omission or misapplied by holding a
    variable the row's bound needs.
25. **Non-tight register rows** (5.4.6): a lesson claim the register proves false fails even when
    the register's bound is not tight.
26. **Owner entropy in the draw** and a record of every freeze attempt (12.2).
27. **Item errata** (9.6), **register-error records** (6.5), reader-run sealing (10.3), a separate
    pre-screen producer (11), and hash-only handbacks (18).
28. **Metadata-only credits** (CR14, 6.1, TS15): the standard credits stored arXiv papers only; the
    owner's decision (section 22, item 5) adds metadata-only records, so TS15 (a), (b), (c) and (f),
    the register's statuses and the planted cases TP15.5, TP15.9 to TP15.11 are extended.

## 25. Deviation log

| Date | Change | Reason | Decided by |
|---|---|---|---|
| 2026-12-14 | Protocol created (V2-2), as a draft for pre-registration. **Pre-registration date 2026-12-14, pending the owner's approval**; the sha256 of the committed file is recorded in the commit message and `docs/EVALUATION.md` | Checkpoint V2-2 of Teaching Standard v2 (standard revision 3, decisions A1 to A8 and B1 to B9), written before `contract_v2`, any v2 engine or evaluator code, and any v2 lesson | eval-engineer (draft); owner's approval pending |
| 2026-12-14 | Revised the same day after the invariant review, still before pre-registration and before any v2 contract, code, register, item or lesson exists: blocking findings B1 to B5, important findings I1 to I9 and minor findings 1 to 8 addressed (see the change list of section 24, items 1, 3, 9, 16 and 24 to 27); decisions V2D7 and V2D12 reopened as owner items | Review findings on the protocol's text; no result exists to be influenced | eval-engineer; owner's decisions on section 22 pending |
| 2026-12-14 | **Exposure:** the evaluator read the standard's section 6 (an illustrative `embeddings` lesson) while drafting the first version; the register example and planted case drawn from it were removed (section 18) | Recorded as the independence rules require | eval-engineer |
| 2026-12-14 | **Owner accepted the recommended options of section 22** (items 3, 4, 5, 7, 8, 10, 11, 12); the options were collapsed to the decided rules in CR14, CR18, TS4, TS5, TS15, 5.7, 6.1, 7.3, 7.4, 8.2, 8.5, 10.5, 13, 19, 20, 21 (V2D7, V2D12, V2D18), 22 and 24. Item 5 (b) adds the `metadata_only` credit status and extends TS15 (a), (b), (c) and (f), with planted cases TP15.9 to TP15.11 | The owner's decisions, made before any scoring and before `contract_v2` or any v2 register, item or lesson exists | owner; recorded by eval-engineer |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-1. v1 deviation rows for format 3.** D-1, D-2, D-3, D-4, D-7, D-9, D-11 and D-13 hold, read for the format 3 files. D-5 holds for copied wording and the support check and is retired for the move. D-6: C1, C2, C4 and C6 to C9 hold. **Conditional on the owner approving `contract_v2` V3D4 (condition met: V3D4 approved 2026-12-15):** `check` answers, now Practice, leave the support check, the CS10 share and CS6 items 3 to 5 (replaced by `contract_v2` 6.4, DR-4 PR-3); if V3D4 is refused they stay under all three, as in v1. In either case C3 and C5 are retired. D-8 is retired (planner only). D-10: C17 (a), (c) and (d) are replaced by `contract_v2` 1.2, 1.3 and 12; (b), (g) and (h) hold; (e) holds for `check_v1` and for locating a quote; (f) holds with `split_v1` (HR2 uses it) and without `moved_to`, and a `research_in_teaching` entry records no candidates. D-12: CP11's outcome is a drop under any rule. Under D-11, CS15 injects its fatal error during checking only, and CS16 gains `InvalidGlossary` and the format 3 load refusals | Section 5.1 asks for retired rows at V2-3. `contract_v2` has no planner, no writer and no move. Dropping is stricter than moving. **Effect on strength:** the `check` change is weaker than v1 for those answers: no support check, no place in the CS10 share, and a number rule in place of CS6 items 3 to 5. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-2. RC3 retired.** RC3 checked that a moved sentence's Research block is the one `moved_to` names. It leaves the gate of 5.5, the acceptance rule of 13.1 and the structural statement of section 1, and is reported "retired", not "not measured". RC1, RC2 (partial) and RC5 stay in the gate where computed; RC1 reads course-paper lists from `copied_wording` entries only | The move no longer exists (`contract_v2` 5.1). Left in the gate, RC3 could only read "not measured", and the gate would always refuse. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-3. Carried planted cases (7.2).** CP10 to CP14 expect a drop, never a move. CP16 is served as files: a cycle is refused (`InvalidLessonFile`, or `InvalidLibrary` for the concept graph). CP17: a prerequisite placed later in the outline is refused (`InvalidLessonFile`), never reordered. CP18 expects `InvalidLessonFile`. CP23: the link half is served through a `check_v1` reply; the new-block-type half is retired (no writer reply). CP28 and CP29 are served through the support check: after a transport or budget failure the sentences stay "not checked"; after a fatal error the job fails and nothing is stored. CP25's fixture credits BM25 to its record, so that it still tests a fluent false sentence and not TS15 (e); if policy row P-4 is refused (it was approved 2026-12-15, so this fallback does not apply), BM25 is on the owner's generic list (CR14's fallback) and the fixture needs no credit. Every carried Research fixture has a link. The other CPs keep v1's expectations | Required by 7.2 for rules that do not survive. The cases that still have a subject are re-served instead of retired, so no safety test is lost. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-4. Readings of `contract_v2` section 16 accepted (PR-1 to PR-3, PR-5 to PR-8, PR-12 to PR-14).** **PR-1:** a sentence has a list `credits`. **PR-2:** CS6 (i) also exempts the authors and title of a source credited in that same sentence; a name match must lie inside an occurrence of a name in that sentence's own credits, case-sensitive. **PR-3:** in Practice, CS6 items 3 to 5 are replaced by `contract_v2` 6.4, and CS7 and CR9 accept a recorded `given` (also in the question or prompt) or `distractor` (only in a wrong option's text); a number matching item 3, 4 or 5 may never share a practice item with a credited name or a match of items 6 to 9, computed or not, with no exception. CS6 checks this on the document. Every `given` matching items 3 to 5 is listed, report-only, for Reader 1 (Labelling). **PR-5:** a bibliographic record's R9 year is its stored `year`. **PR-6:** in TS14 (a) only a sentence-level `supports` link from a `research` block, or a `finding` of a role other than `question`, counts. **PR-7:** TS12 covers R6 comparisons, and their links enter the HR1 list. **PR-8:** the hedge lexicon is read with the fourteen excluded phrases and the matching rule of `contract_v2` 9. **PR-12:** a step left with no row is found by TS22 (d). **PR-13:** TS15 (c) applies to `follows` credits. **PR-14:** CS18's fixed sentence is the one of `contract_v2` 5.7. **Header strings and R6 text:** the lesson title, mechanism names, objective texts and not-applicable reasons (with their credits in `header.credits`), and the record cells, header and row labels of an R6 comparison (with their sentence's `credits`), are read like Teaching sentences by CS6, TS14 (a), TS15 (e) and (f), TS20 (b) and TS21 (b), except that R6 text is held to CS6 items 1, 2 and 6 to 9 only, its numbers being held to its quotes or records; none of them has a route past a hedge or reporting marker. TS15 (a) to (d) and TS21 (a), (c) and (d) cover every credit of the document, wherever it is shown, and each enters the HR4 list. The first occurrence of a name may therefore be in the header. An unwritten lesson's header strings are not checked for items 6 to 9 or for credits. The other strings of `contract_v2` 2.4 and Example, Computed and About sentences are held to these text rules by the engine only, not by a gate check Also: a `finding` of role `question` satisfies R2 in TS19 | Settles what the contract made precise. **Effect on strength:** PR-5 to PR-7 and PR-13 are equal or stricter. PR-3 is slightly weaker than CS6 read literally: a made-up figure with no name beside it can be a `given`, which is why it is listed. The header and R6 reading is stricter. PR-8 removes fourteen fixed phrases from standard E3's list and adds hyphenated forms. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-5. TS9 (PR-4, and one addition).** A helper may also be defined at the top level of an earlier `code` block of the same lesson. TS9 also fails on any **name read** in a block that is not defined, bound, on the standard list or defined in such a block or a prerequisite's, whether or not it is called, and on any node outside the dialect of `contract_v2` 4.1 | The first part lets a long algorithm be split and the helper is still visible earlier in the lesson. The addition is stricter: TS9 as written misses a hidden helper passed as an argument (`sort(xs, key=score)`). Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-6. The declaration duty, TS22 (g) (PR-9). CONDITIONAL: in force only if the owner approves `contract_v2` V3D10; if not, 5.4.5 (g) stands as registered. Condition met: V3D10 approved 2026-12-15, so this row is in force.** When a function (the module body counts as one) infers a registered variant, its `implements` entry may be `{none: reason}`, or name another registered algorithm and variant whose own signature its calls also meet. A `none` enters the pre-draw review (5.7), course-wide; anything but **accept** refuses the gate. It lifts (g) (i) only. A function that a `complexity` block names in `code_block` may not declare `none`: the build refuses the file, and the evaluator fails TS22 (a). Any other mismatch, or a missing entry with no matching `complexity` block, fails TS22 (a) as registered. When another registered algorithm is named, (g) and (e) apply to that algorithm. (g) (ii), the rule on mechanism names, does not change and no `none` lifts it. Planted cases added: TP22.37, a rank-fusion function calling `sort` with `none`, LISTED (pre-draw review), then PASS on accept and FAIL on reject, unsure or no verdict; TP22.38, `sort(...)[:k]` used for top-k with no entry and no `topk_brute` block, FAIL (TS22 (a)); TP22.39, a function named by a `complexity` block that declares `none`, and a `none` beside a mechanism matching an index name with no `complexity` block, FAIL (TS22 (a)), each | Under the closed code dialect every call of `sort` infers `topk_brute`, and any code with a `heappush` helper infers its `heap` variant, so lessons would have to declare an algorithm they do not teach. **This replaces an automatic failure with Reader 1's judgement**, so it is the owner's decision. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-7. TS22 (d), "no accepted bound" (PR-10). CONDITIONAL: in force only if the owner approves `contract_v2` V3D13; if not, 5.4.5 (d) stands as registered. Condition met: V3D13 approved 2026-12-15, so this row is in force.** A required step whose only register rows for the variant are `no accepted bound` is satisfied by a lesson row with that key. The row stays not comparable and is listed for HR6. A missing row still fails as incomplete accounting | 5.4.5 (d) asked for a comparable row, which such a step can never have, so no HNSW lesson could pass and TP22.27's expected outcome (TS22 not failed) was impossible. A defect of this protocol, found in the coverage review. **Effect on strength: weaker.** A wrong bound on such a step is judged only in a sampled lesson (HR6); outside the sample it is listed, not judged. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-8. Public index and row keys (PR-11).** The public index (6.5) also lists each variant's variables with their ranges, the `entries` shapes, and ids for amortised sequences (operation sequence, initial state and growth policy together). TS22 (a) also fails when a block for an indexed algorithm does not declare exactly the index's variables and bounds. A row with `distribution` or `sequence` set to `other` is not comparable. `<operation>.total` steps are exempt from the index's step check. Where the Θ-equality of a total or a converted row is undecided by 5.4.4, the row is listed for HR6, not failed; a total of which any row is O is stated as O | Without fixed symbols and ranges a lesson's `n` cannot be matched to the register's `N`, and (b) and (c) could not be computed; free-text sequences could never be compared. The index still reveals no expression, case or accepted paper. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-9. Worked register entries (6.4.1, 6.4.2).** Assumption A3: the sort's auxiliary buffer holds N entries and is always allocated (`contract_v2` 4.4, 6.2.2). **R6** becomes exact, N, unit entries(score, id). Under the heap variant these rows are added: `query.result`, overhead, entries(score, id), exact, k, required; `query.order_copy` and `query.order_auxiliary`, overhead, entries(score, id), exact, k each, optional (like H4, only if the code orders the results). The fixtures of TP22.17 and TP22.30 (i) and (iii) use the changed rows. **Correction to the last sentence of 6.4.2:** an ascending input is the worst case of the replacement step, so it is the worst order when k is small beside N; at k = N nothing is replaced and the worst inputs are those whose pushes sift furthest (an ascending input then costs N − 1 comparisons). H2's bound Θ(N + N·log k) is unchanged: it holds for the maximum over all inputs | A3 says the rows change by a dated entry if the contract declares another `sort`. R6 had no shape and only an upper bound, so a true Θ(N) row would have been not comparable and (d) would have failed. The heap variant's final sort materialises a copy and a buffer that 6.4.2 did not list. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-10. Planted fixtures and V-level outcomes.** **E-level only:** the build refuses the file, or code computes the value, so the violation cannot reach a document through a lesson file; V-level is reported "refused" or "not expressible": TP1.1 to TP1.7, TP2.1, TP2.4, TP4.2, TP4.4, TP4.5, TP5.4, TP5.5, TP10.1 to TP10.4, TP12.2, TP12.3, TP13.4, TP18.1, TP18.2, TP19.2, TP19.4, TP21.1, TP21.3, TP21.4, TP22.9, TP22.30 (iv), and the first case of TP22.39 (DR-6). Every E-level expectation is unchanged. **Fixtures made precise:** TP0.1's sentences also contain the credited name (a credit attaches to a name's occurrence); TP0.2 declares 0.82 as a constant of the block and shows 1.536 GB through an instance's `show_as`; TP15.9 and TP15.11 use a name on the record's reviewed entry, and TP15.11's line ends "(name not checked)" | `contract_v2` 1.4, 2.6, 3.7, 6.1 and 8 fix what a file can express. 7.5 rests on E-level outcomes only, so the evaluator's acceptance bar does not move. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-11. Unwritten lessons and the gate.** An unwritten lesson (CS18) in the frozen course fails every TS check that needs its content (TS2 to TS5 at least), so the gate refuses a course with one. The pilot is not refused by this: its outline lists only the pilot's lessons. No exemption is added; the course must be completed, or its outline changed before the final items are sealed. CS18 still checks the marking, with `contract_v2` 5.7's sentence. Section 12.1's exclusion of unwritten lessons stays as written but then never applies | The protocol was silent: 5 says every lesson must pass, while 12.1 allowed for unwritten lessons in the frame. The stricter reading is taken. The alternative, gating written lessons only, would let an incomplete course be accepted. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-12. Two contract completeness rules enter the gate.** TS5 also fails when no shown `research` or `finding` block outside part R2 links to a Deeper sentence or block, and Deeper has no `gap` block with `evidence: true` and a non-empty `missing` (standard 2.4; `contract_v2` 5.8, `deeper_evidence_missing`). Whether such a Gap is warranted is the reader's Labelling judgement, as for TS19. TS18 also fails when a glossary term whose home is a written lesson of the course has no shown defining sentence there (`term_undefined`). Planted cases added: TP5.6, Deeper with (i) no link and no Gap, (ii) only an R2 link, (iii) a Gap without `evidence: true`, (iv) an evidence Gap with an empty `missing`, FAIL (TS5) each, and (v) a complete evidence Gap, PASS; TP18.3, a home lesson with no defining sentence, FAIL (TS18) | `contract_v2` 5.8 relies on this row to refuse such lessons: no registered check covered these two rules. Stricter only. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
| 2026-12-15 | Drafted at V2-3; approved (owner, "Approve and commit", 2026-12-15, relayed by the main session). **DR-13. Outline precondition, library outline per entry (9.6, 13.2, CR19).** The **course** outline's whole-file sha256 must still equal the one recorded when the items were sealed, as registered. Only the **library** outline is compared per entry: for every library lesson the course outline listed at sealing, `outline_entry_sha256` must equal the recorded value. Any difference in either makes demonstration not concluded. A library whole-file difference with all those entries equal is reported and does not block | The library outline is shared between courses: adding another course's lesson would change the whole file's hash while every sealed objective is unchanged. The items depend only on their own lesson's entry. The course outline stays compared as a whole, so that removing, adding or reordering lessons after sealing is still caught. Made before any scored step and before any v2 register, item or lesson exists; not because of a result | eval-engineer (draft); approved by the owner, "Approve and commit", 2026-12-15, relayed by the main session |
