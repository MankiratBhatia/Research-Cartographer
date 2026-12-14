# Teaching Standard v2: proposal (revision 3, for the owner's approval)

Status: **PROPOSAL, revision 3.**
- **Revision 2** was approved by the owner on 2026-12-14 **for V2-2, the protocol, only**.
- **Revision 3**, the same day, records the owner's second set of decisions (section 0, part B)
  and makes the complexity specification precise (4.1, 4.6, TS22 and 6.3).
- **Not approved for implementation.** Nothing here is implemented. The A4 contract (`contract_v1`), the evaluation
protocol, the frozen A5 course (hash `386c2338…148e206f`), the drawn sample, the score sheet, the
evaluation results and `data/app.db` are unchanged by this document.

Revision 1 (2026-12-13) was written in a development session with an AI assistant, who also
wrote the v1 lessons it criticises. Revision 2 (2026-12-14) incorporates the owner's decisions of
2026-12-14 (section 0). The owner's reading, not this document, decides.

Contents:

0. The owner's decisions of 2026-12-14, and where each is applied
1. Why v2
2. The revised standard
3. Comparison with v1
4. Proposed contract changes (`contract_v2`)
5. Proposed evaluator changes (protocol v2)
6. Example: the embeddings lesson under v2
7. Execution order, checkpoints and the v1 baseline
8. Sources: the paper fetch and textbook candidates
9. Effort, dependencies and the decisions still open

---

## 0. The owner's decisions of 2026-12-14

**A. First set, 2026-12-14 (on revision 1).**

| # | Decision | Applied in |
|---|---|---|
| 1 | **Architecture approved in principle:** Core, Deeper and Under the hood; a Practice track at all three; Research exploration as a separate dimension, not a fourth level; observable objectives; the six duties; worked examples; evidence, attribution and consistency rules. The goal is understanding and independent application, not length | 2 (unchanged in substance) |
| 2 | **Narrower first release:** about 30 RAG lessons covering the complete essential journey. Before that: the standard and evaluator, the three-lesson pilot, the owner's review and a refinement. The 30-lesson course is planned only after the pilot. The architecture must still support 60–80 lessons later | 2.2, 7 |
| 3 | **Thresholds provisionally approved:** no central error; no rubric score of 1; every dimension mean ≥ 3.0; Under the hood depth and evidence quality ≥ 3; ≥ 80% of sampled objectives demonstrated; every Core transfer item correct; no central contradiction | 5.5 |
| 3a | Clarify the objective-demonstration denominator, and report every result by level | 5.4 |
| 3b | Distinguish **incorrect** from **incomplete** explanations in the rubric and the report | 5.3 |
| 3c | **One additional human reader**, who independently assesses accuracy and evidence quality. AI may help find potential issues but is never the final judge | 5.6 |
| 4 | **Evaluator amendments**, before implementation: | 5.2 and 5.3 |
| | • TS20 (motivation-only quotes) becomes a human review, not a CI check | |
| | • exact quote matching stays separate from judging whether the quote supports its claim | |
| | • complexity is checked for correctness and completeness, not just presence | |
| | • the evaluator can identify unsupported research synthesis and incorrect attribution | |
| | • the protocol is written and pre-registered before implementation | |
| 5 | **Sources:** fetching the eight missing foundational papers through the free arXiv route is approved. Before running it, the exact identifiers are shown and zero spend is confirmed. Textbook references may be considered: exact sources and licences are proposed before anything is added | 8 |
| 6 | **The v1 baseline:** the owner scores the frozen six-lesson A5 sample now. Nothing about the frozen course, sample, hash, score sheet, database, results or scoring protocol changes | 7.1 |
| 7 | **Execution order** (ten steps, below). In-browser code execution is deferred: no new dependency and no CSP change for it | 7 |
| 8 | **Restrictions:** no change to production code, the existing contract, evaluator, database or course files, and no commit, push, merge or deploy, without explicit approval. Development Mode and zero spend throughout | everywhere |

**B. Second set, 2026-12-14 (on revision 2).**

| # | Decision | Applied in |
|---|---|---|
| B1 | Revision 2 approved for V2-2 (protocol preparation) only; no production implementation | status |
| B2 | A **central incomplete** explanation fails acceptance outright, like a central incorrect one. Detail-level omissions act through completeness, depth and demonstration | 5.5 |
| B3 | Demonstration: **80% overall** and **at least 70% at each of Core, Deeper and Under the hood**; all figures by level | 5.4, 5.5 |
| B4 | Shared **library-reference** policy approved: outside topic caps, at most 30 papers, existing source and licence restrictions kept | 8.1 |
| B5 | **Add 1807.03748** to the fetch list and dry run, verifying title, authors, licence and full-text availability; **do not run the fetch yet**. **2010.06467 deferred** | 8.1 |
| B6 | **No textbook** added or stored now. D2L and the Hugging Face course may be considered later; any textbook needs its own review and approval | 8.2 |
| B7 | **Reader 2** is chosen by the owner, never assumed. Optional for the pilot, **required** for the final acceptance evaluation | 5.6 |
| B8 | **AI pre-screen** only under the sealed process of 5.6: both readers complete and hash their first pass first, flags never count automatically, and no paid API call or spending. If that is impossible at zero spend, the pre-screen is deferred | 5.6 |
| B9 | Make the complexity specification mathematically precise: exact counts, asymptotic bounds, algorithmic work and data-structure overhead kept apart; no comparison across operation models; planted errors for incorrect and incomplete complexity | 4.6, TS22, planted errors, 6.3 |

**C. Third set, 2026-12-14 (on protocol v2's section 22).** The owner accepted every recommended
option. The protocol (`docs/EVALUATION_PROTOCOL_COURSES_V2.md`) records the full wording.

| # | Decision | Applied in |
|---|---|---|
| C1 | Quote caps stay as in SOURCES_POLICY 4.1 (3 per paper per lesson, 12 per course) | 8.1; contract_v2 |
| C2 | Pilot lessons are outside the final draw frame | protocol 12 |
| C3 | Names whose introducing work is not on arXiv (BM25, TF-IDF, the dual encoder, product quantisation) may be credited to a **metadata-only record** (for example OpenAlex). This needs a contract_v2 and sources-policy change, proposed at V2-3; if refused, a short owner-approved list of generic names | E4; V2-3 |
| C4 | No errors are seeded into the pilot reading copy | protocol 15 |
| C5 | An owner overrule with a cited source also lifts the coupled score floor; both figures reported | 5.6; protocol 10.5 |
| C6 | Only D4 (the visual) may be declared not applicable, with two safeguards: Reader 1's "undeclared mechanism" check, and Core duty elements unwaivable | 5.13, TS4 |
| C7 | Before the draw, Reader 1 judges every waiver and justified complexity difference in the course; any not accepted refuses the gate | 5.2; protocol 5.7 |
| C8 | An error of unsure severity stays unsure: the course is "not concluded" while one remains | 5.3; protocol 8.2 |

Still open: protocol approval and commit; naming Reader 2; whether to produce the AI pre-screen.

## 1. Why v2

The six sampled A5 lessons are clear introductions, not deep teaching (assessment of 2026-12-13):

- **Advanced is a paragraph.** "Under the hood" holds 0–124 words per lesson; no sampled lesson
  has a formula, a derivation, a complexity statement or a number from a paper.
- **Mechanisms are named, not taught.** HNSW is described but never walked through, and its key
  setting is hidden in pseudocode. Byte-pair encoding appears as one sentence with no example.
  Contrastive training gets four sentences.
- **Research is decorative.** Most quotes are motivation sentences from abstracts. They restate
  why a field exists; none shows evidence for the teaching beside it.
- **Broad claims carry no evidence or credit.** Examples: "usually", "most widely used", "far
  smaller", a published failure taxonomy without credit, and a research finding ("Lost in the
  Middle", which is stored) presented as Teaching.
- **The checks cannot see any of this.** Every structural check passed. They confirm quotes
  match and labels are safe, not that a lesson teaches.

Three v1 rules pushed the writing this way, and v2 must change them, not just ask for better
writing:

- **Teaching may carry no numbers, names or credits** (contract 5.4). Naming HNSW or its authors
  in Teaching gets the sentence moved or dropped.
- **Sentences ban `[ ] { } | \ < >`** (5.6), so no formula can be written.
- **Worked numbers come only from a 13-function calculator** (section 6). Only mechanisms with a
  function got a worked example.

## 2. The revised standard

### 2.1 Principles

- **P1. Understanding, not vocabulary.** A level is deeper when the learner can *do* more:
  explain why, compute, derive, implement, diagnose, critique. A level that adds terms without
  adding a capability fails the standard. Length is never a goal: a longer lesson that adds no
  capability is worse, not better.
- **P2. Every mechanism is taught in full.** The learner sees why it exists and how it works,
  follows a concrete example, sees where it breaks and is tested on it.
- **P3. Evidence is proportional to the claim.**
  - A definition needs nothing.
  - An explanation of how something works must be correct.
  - An empirical or general claim needs evidence, or it is labelled a rule of thumb, or it is
    cut.
- **P4. Research is taught, not quoted.** A quote is shown only when it supports, qualifies or
  contradicts a specific teaching claim, or reports a result the lesson discusses. That a quote
  *matches* its paper (code) and that it *supports* its claim (a person) are separate questions,
  checked separately.
- **P5. Practice proves the objectives.** Every objective has at least one activity whose correct
  completion demonstrates it.
- **P6. Labels stay honest.** Teaching, Rule of thumb, Research, Example, Computed, Metadata,
  Practice, Gap and About remain visibly distinct. Nothing is credited to a source that did not
  say it.
- **P7. Relevance over ritual.** Maths, code and research items are required "where relevant". A
  mechanism may declare one *not applicable* with a reason the reader reviews, so nothing is
  forced in.

### 2.2 Lesson anatomy and granularity

Every lesson has, in order:

1. **Header:** title, prerequisites, estimated reading and practice time, and **learning
   objectives per level** (2.3).
2. **Core, Deeper, Under the hood:** the three reading levels (2.4). Each level is built from
   **mechanism units** (2.5) plus connective teaching.
3. **Practice track:** activities attached to each level (2.6).
4. **Research exploration:** a separate dimension (2.7). It is not a fourth reading level; it is
   where the lesson teaches what the papers did.
5. **Summary and objective check:** one short recap per level, and a closing quiz that covers
   every objective.

**Granularity rule.** A lesson teaches at most **3 major mechanisms**; a concept that needs more
is split.

**First release about 30 lessons; designed for 60–80.**

- **First release:** about 30 RAG lessons that cover the essential journey from first principles
  to building, evaluating and debugging a system. It is planned only after the pilot (7, step
  7).
- **Later topics:** advanced topics (graph-based, multimodal, agentic retrieval and others) come
  in later releases.
- **Room to grow:**
  - lesson keys are stable;
  - a split lesson keeps its key, and its parts get new keys with a recorded mapping;
  - the outline format allows a part to hold any number of lessons;
  - objectives and term homes are per lesson, so adding lessons never rewrites existing ones.

### 2.3 Learning objectives

- **Form.** Each objective is one sentence: an observable verb, an object and a condition. For
  example: "Compute the cosine similarity of two given vectors by hand."
- **Allowed verbs by level:**
  - **Core:** describe, identify, explain in plain words, trace, compute with given numbers,
    choose between two options.
  - **Deeper:** explain why, compare, apply to a new case, diagnose, predict, configure.
  - **Under the hood:** derive, prove a stated property, analyse complexity, implement, critique
    a result, design an experiment.
- **Count:** 2–5 objectives per level.
- **Coverage.** Each objective is tagged with the mechanism unit(s) that teach it and the practice
  item(s) that test it, so coverage can be checked (5.2, TS2 and TS3).
- **Banned verbs:** "understand", "know", "be familiar with" (not observable).
- **Fixed before writing.** Objectives are written into the outline before the lesson is
  written, so the evaluator can write sealed demonstration items from them first (5.4).

### 2.4 The three levels: what each must do

| | **Core** (Beginner) | **Deeper** (Intermediate) | **Under the hood** (Advanced) |
|---|---|---|---|
| Learner leaves able to | Explain what it is, why it exists, and trace it on a small example | Apply it to new cases, compare alternatives, diagnose failures, choose settings | Derive it, implement it completely, analyse cost, and read the key results critically |
| Required per mechanism unit | Purpose, plain step-by-step, one worked example, one visual, one failure, one check | The mechanism's internals and settings, a second worked example on a harder case, trade-offs, a comparison, a diagnosis exercise | The formulation with every symbol defined, a derivation where one exists, complexity (4.1), complete pseudocode or code, an algorithm walkthrough, and quantitative results with their setup |
| Maths | Arithmetic only, on shown numbers | Formulas introduced in words and symbols, each symbol defined | Full notation and derivations, where relevant (P7) |
| Evidence | Definitions and explanations; any empirical claim is linked to Research or labelled a rule of thumb | As Core, plus at least one research finding connected to a teaching claim | Numbers from papers with dataset, metric and comparison |
| Practice | Predict-and-check, a quiz with explanations, one worked exercise | Problem-solving, a practical application, a coding exercise where relevant | Derivation exercise, implementation exercise with tests, critique of a result |

**Floors, not targets.** Word counts are reported (TS16) but are never a pass rule.

### 2.5 Mechanism units (the six duties)

A **major mechanism** is any process the lesson's objectives ask the learner to explain, apply or
implement. For example, in embeddings: pooling, similarity scoring and contrastive training. Each
is declared in the lesson header, and each must have:

| Duty | Content | Allowed forms |
|---|---|---|
| D1 Why it exists | The problem it solves and what came before | Teaching prose, credited history |
| D2 How it works, step by step | Ordered steps with nothing hidden; any helper named is explained here or in a prerequisite | `steps`, `code`, `derivation` |
| D3 Concrete worked example | Specific inputs, every intermediate value, the output; numbers computed by the engine | `example` with compute records, or a `trace` (4.1) |
| D4 Visual | A diagram, plot or stepper that shows the mechanism, or a declared *not applicable* with a reason | `diagram`, `plot`, `graph`, `matrix` |
| D5 Failure case or limitation | A concrete input where it breaks or misleads, and why | Teaching, `example`, Research (preferred when a paper reports it) |
| D6 Knowledge check | At least one item that cannot be answered by recalling a sentence of the lesson | `check` of kind predict / apply / diagnose / derive, or `quiz` |

### 2.6 Practice track

Each level carries its own activities. Required per lesson:

| Activity | Core | Deeper | Under the hood | Rule |
|---|---|---|---|---|
| Worked example (shown solution) | ≥ 1 per mechanism | ≥ 1 per mechanism | where relevant | Numbers engine-computed |
| Predict-and-check | ≥ 1 | ≥ 1 | — | Learner commits to an answer before the reveal; the answer explains why |
| Quiz with explanations | ≥ 3 items | ≥ 3 items | ≥ 2 items | Every option has a one-sentence explanation of why it is right or wrong; at most a third of items are recall |
| Problem-solving | — | ≥ 1 multi-step | ≥ 1 | Needs combining two ideas, not reading one back |
| Practical application | — | ≥ 1 | — | A realistic scenario with a decision and its justification |
| Coding exercise | where relevant | where relevant | where relevant (implementation) | Starter code, a reference solution and tests that a solution must pass |
| Derivation exercise | — | — | where relevant | Steps with a checkable final form |

- **Distractors are real misconceptions.** Each quiz distractor comes with the explanation of why
  it is wrong.
- **Coding exercises ship as files with tests**, which the learner runs locally. In-browser code
  execution is **deferred** (decision 7): no new dependency and no CSP change.

### 2.7 Research exploration

A separate dimension per lesson, built from these parts. Each part is required where the stored
literature supports it; otherwise a Gap says what is missing.

| Part | Content | Evidence rule |
|---|---|---|
| R1 Foundational papers | The papers that introduced or defined the mechanisms, with what each contributed | Credit generated from stored records (4.2, 5.15); a foundational paper that is not stored is fetched (section 8) or shown as a Gap |
| R2 What was investigated | The question each key paper asked | Quote of the paper's own statement of its question |
| R3 Method and data | Setup: model, training data, datasets, metrics | Quotes; each dataset or metric named appears in a quote |
| R4 Results | Quantitative findings with their comparison | A `finding` block: every number in the claim is in the quote, and the comparison and metric are named |
| R5 Ablations | What changed when a component was varied | `finding` blocks with the role `ablation` |
| R6 Comparisons | Approaches side by side | A comparison table whose every cell is backed by a quote or a computed value |
| R7 Disagreements | Results or claims that conflict, and a synthesis of why | ≥ 2 quotes from different papers, plus a synthesis sentence (E7) |
| R8 Limitations and open questions | What remains unresolved | Quotes or Gap |
| R9 Evolution | How the field moved, dated | Dates from metadata records only |

**Link rule (P4).** Every Research block declares `links`: the teaching block(s) it bears on and
the relation (`supports`, `qualifies`, `contradicts`, `illustrates`, `result_discussed`). A
Research block with no link is not shown.

**Matching and support are separate.** Code checks only that the quote is an exact span of the
stored text and that the claim adds nothing to it. Whether the quote really bears on its linked
claim with the stated relation is a human judgement (5.3, HR1), never inferred from the match.

**Motivation-only quotes cannot support a claim.** A quote that only restates why a field
matters may appear only as R2. Whether a quote is motivation-only is a human judgement (HR2).

### 2.8 Evidence and attribution

- **E1. Claim classes.** Every Teaching sentence is one of:
  - **definition** (no evidence needed);
  - **explanation** (must be correct; evidence optional);
  - **empirical or general claim**: any statement about how often, how much, what usually
    happens, what works better, or what is widely used.
- **E2. Empirical claims** must be one of:
  - (a) **linked** to a Research block that supports it;
  - (b) **Teaching·referenced** (checked against an allow-listed reference);
  - (c) labelled **Rule of thumb** (a new label), shown as practitioner judgement and kept
    visually distinct;
  - (d) removed.
- **E3. Hedge lexicon.** A Teaching sentence containing a generality marker must satisfy E2. The
  markers are: usually, often, typically, most, many, commonly, widely, generally, rarely,
  always, never, far, much better, dominant, standard, state of the art, best.
- **E4. Credit.**
  - **Named things need a credit.** A named algorithm, framework, taxonomy or dataset in Teaching
    carries a `credit` to a stored paper.
  - **Credit lines are generated, never written.** Code builds the line from stored records, for
    example "HNSW, Malkov and Yashunin (2016), arXiv:1603.09320".
  - **Following counts as using.** A framework the lesson closely follows is credited even when
    it is not named.
  - **No credit, no name.** An uncreditable name is not used.
- **E5. Labels** (closed set): Teaching·referenced, Teaching·standard, **Rule of thumb** (new),
  Research, Example, Computed, Metadata, **Practice** (new), Gap, About. Practice items are
  unverified as fact, and their answers follow the same evidence rules as Teaching.
- **E6. Synthesis is marked.** When a lesson reconciles conflicting research (R7), the
  reconciling sentence is Teaching, marked `synthesis`, so the reader knows it is the lesson's
  interpretation.
- **E7. Synthesis must rest on its findings.** A `synthesis` sentence links to the findings it
  reconciles (at least two). It may not introduce a claim about what research shows that none of
  them states. A Teaching sentence that reports research without being Research or a linked
  synthesis is not allowed. Examples: "studies show", "later work found", "researchers report".
  This is enforced by code (5.16) and judged by the reader (HR3).
- **E8. Attribution must be correct.** A credit must name the paper that introduced or defined
  the thing credited, not merely one that uses it. A claim attributed to a paper must be one that
  paper makes. Checked by code where possible (5.15, TS15, TS21) and by the reader (HR4).

### 2.9 Consistency across lessons

- **C1. One definition per term.** Each term is defined in exactly one lesson, its *home* (the
  concept library or the course glossary). Other lessons link to it rather than redefining it.
- **C2. Defined before use.** A term is used only after its home lesson in reading order, or
  where it is defined (automatic, TS17).
- **C3. Contradiction review.** The evaluator lists pairs of lessons whose sentences use the same
  term, for the reader to judge (HR5). A worked example may not contradict another lesson's
  claim, as v1's lesson 5.1 and the embeddings lesson did over vocabulary mismatch.
- **C4. Shared notation.** The same symbol means the same thing across a course, using one
  notation table per course.

## 3. Comparison with v1

| Area | v1 (contract_v1, A5) | v2 (proposed) |
|---|---|---|
| Levels | Core / Go deeper / Under the hood, defined by audience only | Same three, each defined by capabilities, required elements and allowed objective verbs |
| Objectives | None (the outline lists lesson ids) | 2–5 per level per lesson, fixed before writing, each mapped to teaching and to practice |
| Mechanisms | No requirement | Six duties per major mechanism; at most 3 per lesson |
| Worked examples | Only where one of 13 calculator functions applies | Required per mechanism; calculator extended (4.3) plus step traces |
| Maths | Impossible in sentences (5.6 bans brackets and bars) | `formula` and `derivation` blocks with symbol tables, rendered as MathML |
| Complexity | Not required | A `complexity` block in a closed grammar, checked for correctness and completeness |
| Pseudocode | Allowed; hidden helpers allowed | Complete: every called helper is defined, standard, or from a prerequisite |
| Practice | 2 checks per lesson with the answer shown | Practice track per level: quizzes with explanations, predict-and-check, problems, applications, coding and derivation exercises |
| Research | Claim plus quote; any verifiable span qualifies | Research exploration (R1–R9); each block linked to a claim; matching checked by code, support judged by a person |
| Numbers in Teaching | Forbidden | Still forbidden in prose; allowed in formula, derivation, complexity and example blocks (computed or symbolic) |
| Names and credit | Naming a method or author in Teaching moves or drops the sentence | Allowed with a code-generated credit to the defining paper |
| Broad claims | Unchecked | Hedge lexicon: evidence, Rule of thumb, or removal |
| Synthesis | Not distinguished | Marked, linked to ≥ 2 findings, and judged by the reader |
| Labels | 7 (+ referenced/standard) | 9: adds Rule of thumb and Practice; synthesis is marked |
| Consistency | None | Term homes, defined-before-use, contradiction review, notation table |
| Evaluation | 19 structural checks; one reader; rubric of 4 dimensions | Structural checks kept; 22 new automatic checks; 6 human-review items; rubric of 8 dimensions; incorrect and incomplete kept apart; a second reader for accuracy and evidence; objective demonstration per level |
| Pass rule | All gate checks, plus no central error in the sample | 5.5 |
| First release | 37 lessons | About 30, planned after the pilot; designed for 60–80 |

**Kept from v1, unchanged:**

- exact quote spans and the "research adds nothing" rule;
- the plain-text rule for sentences;
- engine-computed numbers;
- drop-don't-soften;
- the writer label "drafted with an AI assistant";
- deterministic, reloadable builds;
- zero spend in Development Mode.

## 4. Proposed contract changes (`contract_v2`)

`contract_v2` would be a new document, `docs/PHASE_8_LEARNING_A4_CONTRACT_V2.md`, with its own
deviation rows. It is written after protocol v2 is pre-registered (7, steps 2–3).

- **v1 stays loadable.** `contract_v1` stays as written and keeps loading v1 courses (format 2),
  so the frozen A5 course stays readable and its hash reproducible.
- **v2 courses get format 3.**

### 4.1 Closed sets

- **Labels:** add `rule_of_thumb` and `practice`. Teaching sentences gain `claim_class` ∈
  {`definition`, `explanation`, `empirical`} and an optional `synthesis` (with `links`).
- **Lesson header:**
  - `objectives` (per layer: id, verb, text, `mechanisms`, `assessed_by`);
  - `mechanisms` (id, name, `credit` or null, `not_applicable` duties with reasons);
  - `time_estimate`.
- **New block kinds:**

| Kind | Label | Content |
|---|---|---|
| `formula` | teaching | `expression` in a restricted MathML-producing grammar (4.5), `symbols` (each with meaning and units), sentences in words |
| `derivation` | teaching | Ordered steps, each an `expression` plus a justification sentence; final form named |
| `complexity` | teaching | See below |
| `trace` | example | A step-by-step execution of a calculator function, every intermediate state stored and computed by the engine |
| `plot` / `graph` / `matrix` | example or teaching | Visuals backed by compute records: 2-D points, a node-link graph with layers, a heatmap |
| `quiz` | practice | Question, 3–5 options each with `correct` and `why`, the objective tested, the item type (`recall`, `apply`, `predict`, `diagnose`, `derive`) |
| `exercise` | practice | Prompt, hints, worked solution; type `problem`, `application`, `derivation` |
| `lab` | practice | Starter, solution and test file paths in the course folder, plus the objective |
| `finding` | research | Research with structured `investigated`, `setup` (datasets, metric, compared systems), `result`, and a role ∈ {result, ablation, comparison, limitation, question, method} |
| `disagreement` | research | Two or more `finding` references plus one `synthesis` sentence |
| `evolution` | metadata | A dated sequence generated from stored records |

- **`complexity` block** (made precise on 2026-12-14 at the owner's request; 4.6 has the
  definitions). It has:
  - `variables`: each symbol with its meaning and range (for example 1 ≤ k ≤ N);
  - `assumptions`: what is held fixed or excluded (for example "feed-forward width is a constant
    multiple of w; tokenisation not counted");
  - optional `algorithm` and `variant`: the compute-catalogue function and the variant described
    (for example `topk_brute`, `full_sort` or `heap`). The optional `code_block` names the
    lesson's pseudocode for it;
  - one row per **step** of each operation (`build`, `query`, `insert`, `delete`), and one per
    **space component**. Each row has:
    - `component` ∈ {`work`, `auxiliary_work`, `payload`, `overhead`};
    - `unit` from the closed set of 4.6;
    - `form` ∈ {`exact`, `asymptotic`};
    - for an asymptotic row: `case` ∈ {`all_inputs`, `worst`, `expected`, `amortised`}, plus the `growing`
      variables, and the distribution an `expected` case assumes;
    - `expression`, or `not_applicable` with a reason;
  - optional `instance`: an exact row evaluated at stated values through a compute record.
    Asymptotic rows have no numeric instance.
- **Research blocks** gain `links`. A block with no link is dropped (`unlinked_research`).

### 4.2 Rule changes

- **5.4 (no research in Teaching)** stays for prose, steps, comparison, misconception and check
  sentences, with two exemptions:
  - **Credited names.** A method, dataset or author name is allowed when the sentence carries a
    `credit` to the stored paper that defines it. The credit line is code-generated.
  - **Symbolic and computed blocks.** `formula`, `derivation` and `complexity` blocks are exempt
    from 5.4 items 3–5. Any number in them is symbolic, a computed instance, or a constant from
    the symbol table.
- **New 5.11 hedge rule.** A Teaching sentence with a hedge-lexicon marker (E3) that has no
  support link, no `referenced` support and no `rule_of_thumb` label is dropped
  (`unsupported_general`). The lexicon is part of the contract and pinned by sha256.
- **New 5.12 link rule.** Each Research `links` target exists in the same lesson, and the
  relation is from the closed set.
- **New 5.13 completeness rules**, checked by code:
  - every declared mechanism has D1–D6; only D4 (the visual) may instead be declared
    `not_applicable`, with a reason (2.5, P2);
  - every objective has ≥ 1 teaching block and ≥ 1 practice item;
  - every quiz option has a `why`.
- **New 5.14 pseudocode closure.** Every function called in a `code` block is defined in that
  block, is in a declared standard list (`len`, `sort`, `exp`, `log`, `sqrt`, `max`, `min`,
  `sum`, `range`, `zip`), or is defined in a `code` block of a prerequisite lesson.
- **New 5.15 credit.**
  - A `credit` names a stored paper, and the shown credit (authors, year, arXiv id) is generated
    from `papers` and `authors`. A writer-written credit string is rejected.
  - The credited name must occur in that paper's title, abstract or stored full text. Otherwise
    the credit is rejected (`credit_name_absent`), which catches crediting the wrong paper for a
    name.
- **New 5.16 research-reporting rule.** A Teaching sentence that reports research is dropped
  (`unattributed_research`) unless it is a `synthesis` linked to ≥ 2 findings. Reporting is
  detected by a pinned lexicon: shows, showed, found, finds, reports, reported, demonstrated,
  studies, a study, papers, researchers, later work, prior work, the literature, evidence
  suggests.
- **New 5.17 complexity form.** Every complexity row obeys 4.6:
  - an `exact` row contains no `O`, `Θ` or `Ω`;
  - an `asymptotic` row has exactly one outer bound symbol, a case and its growing variables;
  - every symbol is a declared variable;
  - every row has exactly one unit, and no expression combines two units.

  Failure drops the row (`complexity_invalid`). A step left with no row fails the completeness
  rule.
- **5.6 plain text** is unchanged for sentences. `expression` fields have their own grammar. The
  `why` explanations, hints and solutions are sentences.
- **5.2 quote caps** are revisited, since a foundational paper must be able to support several
  findings. Proposal: a cap per `finding` role rather than per lesson, with the number settled in
  protocol v2 before any v2 lesson is written.

### 4.3 Compute catalogue `compute_v2`

Added functions, each deterministic, with a stated formula and **operation counters** (TS22):

| Function | Output | Used for |
|---|---|---|
| `mean_pool`, `l2_normalize`, `l2_distance` | vectors, distance | how text becomes a vector; cosine and L2 equivalence |
| `info_nce` | per-row softmax, loss, gradient wrt scores, given temperature | contrastive training |
| `bpe_train_trace`, `bpe_encode` | merge sequence with pair counts per step; token sequence | tokenizer lessons |
| `hnsw_build_trace`, `hnsw_search_trace` | per-insertion level and links; per-hop visited, candidates, `ef` list (seeded); distance evaluations counted | vector indexes |
| `ivf_assign`, `pq_encode` | list assignment; codes and reconstruction error | other index families |
| `attention_cost` | score-matrix entries and memory for a given sequence length, width and precision | context lessons |
| `memory_bytes` | N × d × bytes | index sizing |
| `bm25_terms` | per-term contributions | BM25 depth |
| `topk_brute` | exact top-k with every score; distance evaluations counted | brute-force baseline |

- **Seeding.** Every randomised function takes an explicit seed recorded in its inputs, so builds
  stay deterministic (CS12).
- **Counters.** They report what the function did, for example the distance evaluations of a
  search. They are recorded with the outputs and used only by TS22.

### 4.4 Credit and foundation papers

Credits need stored papers. The fetch is described in section 8.1. Its papers are **library
references**, shared by every course like a library lesson, not papers of the RAG topic. The
reason: RAG's map papers and stored foundations already take 53 of its 60 full-text places
(checked in the freeze snapshot). This needs one dated row in `docs/SOURCES_POLICY.md`
(section 8.1).

### 4.5 Grammars and rendering constraints

- **Formula grammar.** It allows symbols, sub- and superscripts, fractions, sums and products
  with bounds, norms, transposes, named functions, and the comparison and arrow operators. It is
  rendered to **MathML** in React with no inline styles, because the strict CSP
  (`style-src 'self'`) blocks KaTeX's inline styles.
- **Big-O grammar** (complexity):
  - `O(·)`, `Θ(·)` and `Ω(·)` over products, sums, powers and `log` of declared variables and
    numeric constants;
  - `min`/`max` of such terms;
  - nothing else.
  Two expressions can be compared after normalisation: constants dropped, and terms dominated
  under the declared variable ranges removed. TS22 compares two expressions only when everything
  else about the rows is equal (4.6).
- **Visuals.** `plot`, `graph`, `matrix` and `trace` render as SVG from data, never HTML strings,
  with no new dependency.

### 4.6 Complexity: definitions (added 2026-12-14)

The owner asked for four things to be kept mathematically distinct. Two independent axes do it:
the *form* of a quantity, and the *component* it accounts for.

**Form.**

- **Exact operation count.** A closed-form expression in the declared variables, with no
  asymptotic symbol. It equals the number of operations of the stated unit performed by the
  stated variant for **every** input that meets the stated ranges. It is checkable by counting.
  - *Example:* scoring N passages by dot product costs exactly N·d multiply-adds, where one
    multiply-add is one scalar multiplication plus one scalar addition into an accumulator that
    starts at 0.
- **Asymptotic complexity.** One bound, Θ(f), O(f) or Ω(f), on a count of the stated unit, as
  the stated variables grow, for a stated case:
  - `all_inputs`: the count is the same function for every input of a given size;
  - `worst`: the maximum over inputs of that size;
  - `expected`: the mean under a stated distribution of inputs or random choices;
  - `amortised`: the worst-case total over any sequence of m operations, divided by m, under
    a stated growth policy (for example "capacity doubles when full").

  It is checked by comparison with a register, never by fitting counts. It never has a numeric
  instance, because "Θ(N log N) at N = 10⁶" is not a number of operations.

**Component.**

- **Algorithmic work** (`work`): the operations that compute the result. *Example:* the
  similarity scores.
- **Auxiliary work** (`auxiliary_work`): the operations that organise it. *Examples:* selecting
  or sorting candidates, heap operations, visited-set updates, link maintenance.
- **Payload space** (`payload`): the stored data the method is about. *Example:* the vectors.
- **Data-structure overhead** (`overhead`): everything else that is stored or held during the
  operation. *Examples:* ids, pointers, graph links, heaps, score buffers.

**Units** (closed set):

- `multiply_adds`;
- `scalar_comparisons`;
- `distance_evaluations`, each costing a stated number of multiply-adds (for example d for a dot
  product);
- `node_visits`;
- `scalar_writes`;
- `bytes`;
- `entries`, stored records of a stated shape.

**Rules.**

- **One unit per row.** A row has exactly one unit, and quantities in different units are never
  added, compared or merged into one expression. "N·d multiply-adds plus N log k comparisons" is
  two rows.
- **Converting units.** A conversion between units is allowed only as an explicit declared
  factor, for example "1 distance evaluation = d multiply-adds", and the converted row is a new
  row.
- **Totals.** A total is stated only within one unit and component, either as an exact sum or
  as an asymptotic bound of the sum. Otherwise the block lists the rows and may state, in words,
  which dominates in a named unit.
- **Complete accounting.**
  - Every step of the described variant has a row in each unit the register requires for that
    step.
  - Every stored structure has a `payload` or `overhead` space row.
  - Working memory of a query is an `overhead` row of that query.
  - A missing row is *incomplete accounting*.
- **Consistency with the code.** The declared variant must be the one the lesson's own
  pseudocode implements. For example, `sort(...)[:k]` is the `full_sort` variant, whose
  selection costs Θ(N log N) scalar comparisons in the worst case. It is not the `heap`
  variant's Θ(N + N log k), which is Θ(N) when k = 1.

## 5. Proposed evaluator changes (protocol v2)

**Independence and pre-registration.**

- **Who writes it.** The eval-engineer writes protocol v2 from this standard, never from
  lessons or engine code.
- **Before any implementation.** The owner reviews protocol v2, and it is committed (with
  approval) with its sha256 recorded before contract_v2 is written and before any engine or
  evaluator code. Writing the evaluator first keeps it independent of the implementation.
- **Changes after that.** A later change needs a dated row in its deviation log made before any
  v2 scoring, and never because of results.
- **Who implements it.** The eval-engineer implements the automatic checks from the protocol
  alone; the main session does not edit `eval/**`.

### 5.1 Kept

- **Structural checks:** CS1–CS19 and RC1–RC5, re-read for format 3. CS4 (exact quote span)
  stays a **matching** check only.
- **Planted errors.**
- **The freeze, the seeded sample and the no-central-error acceptance.**

### 5.2 Automatic checks (zero spend, CI-able)

| Check | Tests |
|---|---|
| TS1 Objectives present | 2–5 per level; banned verbs absent; verbs from the level's allowed list |
| TS2 Objective coverage | Every objective maps to ≥ 1 teaching block and ≥ 1 practice item that exist |
| TS3 Practice coverage | Every objective has ≥ 1 assessing item that is not recall |
| TS4 Mechanism duties | D1–D6 present per mechanism; only D4 may instead be `not_applicable`, with a non-empty reason (each reason listed for the reader, HR6) |
| TS5 Level requirements | The per-level required elements of 2.4 present, or declared not applicable |
| TS6 Quiz integrity | Exactly one correct option (or a declared multi-select); every option has `why`; ≤ 1/3 recall items per lesson |
| TS7 Formula symbols | Every symbol in every `expression` appears in its `symbols` table or the course notation table |
| TS8 Derivation chain | Each step parses; the final form equals the named formula (structural equality after normalisation) |
| TS9 Pseudocode closure | Rule 5.14 |
| TS10 Traces recompute | Every `trace` and visual recomputes to the stored states (extends CS7) |
| TS11 Lab tests | Each lab's reference solution passes its tests and the starter fails at least one (offline, sandboxed, no network) |
| TS12 Research links | Every shown Research block links to an existing teaching block, with a relation from the closed set |
| TS13 Finding fields | Every number in a `finding` claim is in its quote; every named dataset and metric is in a quote |
| TS14 Hedge rule | No shown Teaching sentence with a hedge marker lacks a link, a reference or the Rule of thumb label |
| TS15 Credit resolution | Every credit resolves to a stored paper; the credited name occurs in that paper (5.15); every name in the evaluator's attribution register (below) that appears in Teaching is credited |
| TS16 Depth profile (reported, no pass rule) | Words, mechanisms, formulas, derivations, worked examples and practice items per level |
| TS17 Defined before use | No glossary term used before its home lesson in reading order |
| TS18 Single definition | No term defined in two lessons |
| TS19 Research exploration parts | R1–R9 present, or a Gap naming what is missing |
| TS20 Synthesis structure | Every `synthesis` sentence links to ≥ 2 findings of its `disagreement`; no shown Teaching sentence matches the research-reporting lexicon unless it is such a synthesis (5.16) |
| TS21 Attribution consistency | Credit years and authors equal the stored records; a Research claim that names a paper (title or short name) cites that paper's quote; no two credits give the same name to different papers in one course |
| TS22 Complexity | (a) Form (5.17 and 4.6): one unit per row, the form matches its symbols, case and growing variables present, variables declared. (b) Exact rows of a catalogue algorithm: the function's counter for that unit equals the expression on the register's input grid, edge cases included (for example k = 1, k = N, N = 1). (c) Asymptotic rows: compared with the register row of the **same** algorithm, variant, step, component, unit, form and case. A Θ claim must equal the register's Θ after normalisation. An O claim must not be below the register's tight bound (wrong); one above it is *loose* (listed for HR6, not an automatic failure). Ω mirrors O. With no register row under the same key the row is **not comparable**: it is listed for HR6 and is neither passed nor compared across units. Counter scaling over sizes is reported as a diagnostic only, never as evidence for or against an asymptotic claim. (d) Complete accounting: every step and space component the register lists for the variant has a row, or a `not_applicable` reason accepted in HR6. (e) The declared variant matches the selection or structure call used in the linked `code_block`. (f) Every exact `instance` recomputes |

**The registers, written by the evaluator before any v2 lesson exists:**

- **Attribution register:** the named methods, frameworks, taxonomies and datasets of the course
  scope, each with the paper that introduced it. Built from stored papers and the evaluator's
  own reading, never from lessons.
- **Complexity register:** for each catalogue algorithm and variant, and the other standard
  mechanisms the course covers, it lists:
  - every step and space component;
  - for each, the unit, component, form, case, assumptions and accepted expression, with the
    evaluator's source;
  - the input grid for exact checks.

  For example, `topk_brute` in the `full_sort` variant:
  - **score:** N·d `multiply_adds`, exact, work;
  - **select:** Θ(N log N) `scalar_comparisons`, worst, auxiliary work;
  - **score buffer:** N `entries`, exact, overhead;
  - **vectors:** 4·N·d `bytes` for 32-bit floats, exact, payload;
  - **ids:** N `entries`, exact, overhead.

  Where the literature gives only an empirical or conditional cost, for example HNSW search,
  the register records that bound with its paper's assumptions, or records "no accepted bound"
  so lesson rows go to HR6.

A lesson expression that differs from the register fails TS22. If the lesson states a written
justification for the difference, the row is referred to the reader (HR6) instead, because the
gate is decided before the draw (protocol v2 settles the exact rule).

**Planted errors** are added for each automatic rule. Examples:

- an unlinked research block;
- a hedge without support;
- a missing `why`;
- a hidden helper in pseudocode;
- a wrong trace state;
- an undefined formula symbol;
- a writer-written credit;
- a credit to a paper that does not contain the name;
- a synthesis with one link;
- a "studies show" sentence in Teaching;
- **complexity, incorrect:**
  - an exact count off by one term (N·(d+1));
  - an exact row written with O( );
  - O(log N) for brute-force scoring;
  - Θ(N log k) selection declared for code that calls `sort`;
  - an expected case with no stated distribution;
  - an undeclared variable;
  - an asymptotic row with a numeric instance;
  - a wrong exact instance;
- **complexity, incomplete accounting:**
  - no selection row;
  - no working-memory row;
  - ids or graph links missing from space;
  - an operation with no row;
- **complexity, mixed units:**
  - multiply-adds and comparisons added in one row;
  - a row in `distance_evaluations` compared with a register row in `multiply_adds` with no
    declared factor (expected: *not comparable*, never pass);
  - a loose O bound (expected: listed for HR6, not an automatic failure);
- a lab whose solution fails its test;
- a quiz with two correct options.

### 5.3 Human review: rubric v2 and review items

**Error types, with incorrect and incomplete kept apart.** Every error the reader records has
exactly one type:

| Type | Meaning | Example |
|---|---|---|
| **incorrect** | A statement, step, number or label that is false, or misleading at the level | "Shared-weight models are not bi-encoders" |
| **incomplete** | True as far as it goes, but a step, condition or case needed to meet an objective is missing or hidden | HNSW search shown without its candidate list |
| unsupported | An empirical claim, synthesis or Research claim whose evidence does not support it | A quote linked as `supports` that is only motivation |
| misattributed | A credit or attributed claim that names the wrong source, or a followed framework left uncredited | An uncredited published failure taxonomy |
| mislabelled | A block's label does not fit its content | A research finding shown as Teaching |
| inconsistent | Contradicts another lesson or the notation table | Lesson 5.1 against the embeddings lesson |
| unclear | Could not be followed at the level | — |

Each error also gets:

- a **severity**: central or detail (protocol section 4);
- whether a source was checked, and which.

**The rubric (1–4 per unit, lesson@level, with fixed anchors).**

| Dimension | 4 (anchor) | 1 (anchor) | Fed by |
|---|---|---|---|
| Accuracy | No incorrect statement found | A central incorrect statement, or a false statement presented as established | incorrect, misattributed |
| Completeness for the level | Every objective of the level taught; every mechanism has its duties | The level does not do its job | incomplete |
| Clarity | Readable in one pass; every term defined before use | The reader could not follow it | unclear |
| Evidence quality | Every empirical claim supported or labelled a rule of thumb; quotes bear on their links; syntheses rest on their findings | Broad claims rest on nothing, or quotes do not support what they are linked to | unsupported |
| Depth of explanation | The reader could reproduce the mechanism on new inputs from the lesson alone | Terms are named but not explained | incomplete |
| Practical usefulness | The reader could apply it to a real system and make a justified decision | No practical guidance | — |
| Consistency | No contradiction with other lessons read; notation and terms match | A central contradiction | inconsistent |
| Labelling | Every label fits | More than one clear mislabel | mislabelled |

"Unsure" is allowed for any score or verdict, and stays unsure.

**Human review items** (recorded per item, never automated):

| Item | Judged | Verdicts |
|---|---|---|
| HR1 Quote support | For every shown Research block: does the quote bear on each linked claim with the stated relation? (CS4 only checks that it matches) | yes / no / unsure per link |
| HR2 Motivation-only quotes (TS20 of revision 1) | Is a quote linked as `supports` only a statement of motivation? The evaluator pre-lists candidates, for example an abstract's first two sentences; the reader decides | yes / no / unsure |
| HR3 Synthesis | Does each synthesis sentence follow from its linked findings? | supported / overreaches / unsupported / unsure |
| HR4 Attribution | Does each credit name the introducing or defining source, and does each attributed claim appear in that source? Is any followed framework left uncredited? | correct / wrong / missing / unsure |
| HR5 Consistency | The evaluator's list of same-term pairs across lessons read | consistent / contradiction (central or detail) / unsure |
| HR6 Justifications | Each `not_applicable` reason, each complexity justification, and whether each complexity row is correct and complete (no missing term, case or assumption) | accept / reject / unsure |

### 5.4 Objective demonstration (extends protocol section 10)

**Items.**

- **Who writes them, and when.** The evaluator writes the items from the frozen outline's
  objectives **only**, before the lessons are written. They are new items, never taken from a
  lesson's own practice.
- **How many.** 1–2 per objective.
- **Transfer items.** At least one per level per lesson applies the idea to a case the lesson
  does not mention. Every Core objective that has a transfer item counts toward the Core-transfer
  rule.
- **Sealing.** Only their sha256 is committed, and the main session and the writers do not open
  them.

**Procedure.** The reader takes each sampled lesson's items before reading it, and again after
reading it and doing its practice.

**Denominator, defined.**

- **The unit is an objective, not an item.**
- **The denominator** for a level is every objective of that level in the lessons of the drawn
  sample. Every objective has items by construction. Nothing is removed from the denominator: an
  objective whose items the reader did not attempt counts as **not demonstrated** and is also
  reported separately as "not attempted".
- **The overall denominator** is the sum over the three levels.

**Demonstrated:** an objective is demonstrated when **all** of its items are answered correctly
after reading. One correct item out of two is recorded as **partly** and counts as not
demonstrated.

**Reported per level** (Core, Deeper, Under the hood) **and overall:**

- objectives in the denominator, demonstrated, partly, not demonstrated, not attempted;
- the share demonstrated;
- pre-reading and post-reading item scores;
- the objectives already demonstrated before reading (a familiarity effect, shown, never
  subtracted);
- Core transfer items: count and correct.

**Thresholds.**

- **Overall:** the 80% threshold applies to the overall share, as approved.
- **Per level (B3):** each of Core, Deeper and Under the hood must reach **at least 70%**, and
  each level's share is reported beside the overall one.

### 5.5 Acceptance rule for a v2 course (provisionally approved 2026-12-14)

A v2 course is accepted only if all of these hold:

1. **Structural:** every gate check passes. That is the v1 gate re-read for format 3, plus
   TS1–TS15 and TS17–TS22; TS16 is report-only.
2. **No central error.** Any error of central severity fails: *incorrect*, **incomplete** (B2),
   *unsupported*, *misattributed* or *mislabelled*, recorded by either reader within their
   dimensions (5.6). A detail-level *incomplete* acts only through the completeness, depth and
   demonstration rules.
3. **Rubric floors:**
   - no unit scores 1 on any dimension;
   - the mean of each dimension is ≥ 3.0 over the units read, computed per reader and never
     pooled; for accuracy and evidence quality both readers' means must reach 3.0;
   - Depth and Evidence quality are ≥ 3 for every Under the hood unit read.
4. **Objective demonstration:**
   - ≥ 80% of the sampled objectives are demonstrated overall, and ≥ 70% at each level (5.4);
   - **every Core transfer item** is answered correctly.
5. **Consistency:** no central contradiction (HR5).

**Every result is reported by level** (Core, Deeper, Under the hood): error counts by type and
severity, rubric means, HR verdict counts and demonstration figures.

**Caveats that stay in every report:**

- **Small sample:** two readers and about 10 lessons give weak bounds (the hypergeometric
  statement of protocol 9.2.6 still applies).
- **Familiarity effect:** a reader already familiar with RAG inflates the pre-score.
- **Not independent of the author:** the lessons are drafted with an AI assistant, and any AI
  pre-screen is not independent of it.

### 5.6 Readers and AI assistance

- **Reader 1, the owner.** Scores all eight dimensions, HR1–HR6 and the demonstration items.
- **Reader 2**, one additional, independent, technically competent human reader, **chosen by
  the owner** (B7). Never assumed or invented. Recorded by role only, with consent. Optional for
  the pilot; **required** for the final acceptance evaluation, which cannot conclude without
  Reader 2's completed sheet.
  - Independently scores **Accuracy** and **Evidence quality** and records errors of the types
    *incorrect*, *unsupported* and *misattributed*. They may record other observations, which
    are reported but do not enter acceptance.
  - Also judges HR1, HR3 and HR4 on the same units.
  - Reads the same sampled units as Reader 1, without seeing Reader 1's scores or notes, and
    vice versa until both sheets are complete.
- **Disagreements.**
  - Both sheets are reported side by side, never averaged.
  - A central error recorded by either reader counts toward rule 2 unless the owner, with a
    cited source, records why it is not an error. That record is published with the report.
  - No agreement statistic is reported below 20 jointly judged items.
- **AI assistance (never the final judge).**
  - **Pre-screen, kept sealed.** An AI-assisted pre-screen may list *potential* issues per unit:
    possible incorrect statements, unsupported claims, missing credits, contradictions.
  - **Shown only after the first pass.** Each reader sees the list only after completing and
    hashing their first, independent pass.
  - **Second pass recorded separately.** The reader may add findings tagged "found after the AI
    list". The report shows both passes, so the AI's contribution is visible.
  - **AI flags are not errors.** A flag counts only when a reader records it with a reason.
  - **Zero spend (B8).** The pre-screen runs only inside a development session, at zero spend,
    with no paid API call. If that is not possible, the pre-screen is **deferred**, not paid
    for. It is not independent of the writing session, and the report says so.

### 5.7 The sample

- **Size:** 10 lessons from the first release of about 30, stratified so every level is read and
  at least 3 mechanism-heavy lessons are included.
- **Research exploration:** read in full for 3 of them.
- **Time:** about 10–14 hours for Reader 1, and about 5–8 hours for Reader 2 (two dimensions and
  three review items).
- **Fewer lessons:** the owner may choose fewer; the bound widens and the report says so.

## 6. Example: the embeddings lesson under v2

This is an **illustration**, written to show the standard's shape and depth. It is not a lesson
file, not a course version, and has not been verified by the engine.

**About the numbers and quotes:**

- **Numbers:** every number in a worked example was computed for this proposal (they would be
  engine-computed in a real lesson).
- **Quotes:** every quote is copied from passages stored in the snapshot (passage ids given). The
  self-check in section 6.7 lists how they were verified.
- **Missing papers:** papers marked *not stored* would be Gaps until fetched.

Notation is abbreviated here. A real lesson would hold `formula` blocks rendered as MathML.

### 6.0 Header

- **Prerequisites:** vectors-and-similarity, language-models, tokens-and-context.
- **Time:** about 45 min reading plus 60 min practice (all three levels).
- **Mechanisms:**
  - M1 *from text to one vector* (tokenise, encode, pool, normalise);
  - M2 *similarity scoring* (dot product, cosine, L2);
  - M3 *contrastive training with in-batch negatives* (credit: DPR, 2004.04906, stored; the
    InfoNCE name, 1807.03748, added to the fetch by decision B5; a Gap until that fetch runs).
- **Objectives:**

| Level | Objective |
|---|---|
| Core | O1 Trace how a passage becomes one vector, naming each stage. |
| Core | O2 Compute the cosine similarity of a question with each of two given passages. |
| Core | O3 Explain in plain words why a question and its passages must be embedded by the same model. |
| Deeper | O4 Predict which passage dot-product scoring and cosine scoring each rank first, for passages of different lengths. |
| Deeper | O5 Explain how in-batch contrastive training turns question–passage pairs into a useful geometry, and why hard negatives matter. |
| Deeper | O6 Diagnose a retrieval failure as a known weakness of dense embeddings and choose a remedy. |
| Under the hood | O7 Derive that for unit vectors ranking by L2 distance equals ranking by cosine. |
| Under the hood | O8 Derive the gradient of the in-batch contrastive loss, with temperature, with respect to the scores. |
| Under the hood | O9 Analyse the complexity of exact search over N vectors, in each unit separately. |
| Under the hood | O11 Implement mean pooling and exact search so that the provided tests pass. |
| Under the hood | O10 Critique DPR's headline comparison with BM25, using its own setup and its SQuAD exception. |

### 6.1 Core

**M1, D1 Why (Teaching).** Keyword search matches words. When a question and its answer use
different words, it misses. An embedding model maps any text to a list of numbers, a vector,
placed so that texts that answer each other end up close together. Retrieval then becomes:
find the stored vectors nearest the question's vector.

**M1, D2 How (steps, Teaching).**

1. The tokenizer cuts the text into tokens (lesson tokens-and-context).
2. A transformer turns each token into a vector that depends on the whole text around it.
3. **Pooling** combines the token vectors into one vector for the whole text: either the average
   of all of them (*mean pooling*) or the vector of a special first token.
4. Some models then scale the vector to length one (*normalisation*), so that only its direction
   matters. Whether to do this is a design choice, revisited in Deeper.

**M1, D3 Worked example (Example; engine-computed).** A three-token passage "refund my order"
with made-up 3-number token vectors (0.9, 0.1, 0.0), (0.6, 0.5, 0.1) and (0.3, 0.3, 0.6).

- **Mean pooling:** (0.6, 0.3, 0.233).
- **Length:** 0.710.
- **Normalised:** (0.845, 0.422, 0.329).
- **First-token pooling instead:** normalised (0.994, 0.110, 0.000). It is a different vector for
  the same text, which is why the pooling method is part of a model's definition.

**M1, D4 Visual.**

- **Pipeline diagram:** text → tokens → token vectors → pooled vector → unit vector, with the
  example's numbers on each arrow (`flow`, values from the compute record).
- **Widget `embedding-space` (new, 9.2; rendered in A6):** about 40 short sentences on four subjects, embedded by
  NOVARA's own model (About label: bge-small, 384 numbers) and projected to 2-D. The learner
  types a question and sees its nearest neighbours.

**M2, D2–D3 (Example).**

- **Vectors:** question q = (0.8, 0.3, 0.1); refund passage a = (0.7, 0.4, 0.2); shipping
  passage b = (0.1, 0.2, 0.9).
- **Cosine:** cos(q, a) = 0.70 ÷ (0.860 × 0.831) = **0.98**, and cos(q, b) = **0.29**.
- **Result:** the refund passage is retrieved. The formula and its geometry are in the
  prerequisite lesson, which is linked, not repeated (C1).

**M1, D5 Failure (Teaching, linked to Research F6 and F7).** A question that hinges on one rare
code or name can fail: the vector summarises the whole text, and the model may have no useful
meaning learned for that string. Findings F5–F7 of the Research exploration bear on this.

**O3 Misconception (Teaching).** *"Any two embedding models can be mixed."* Each model places
meaning in its own space, so the coordinates of two models are not comparable.

**Practice, Core:**

- **Predict-and-check (O2).** A third passage c = (1.4, 0.8, 0.4). Predict its cosine with q
  before computing. *Answer: 0.98, the same as a, because c is a doubled, so it has the same
  direction.*
- **Quiz (O3).** "Passages were embedded with model A; questions are now embedded with model B,
  which has the same vector length. What happens?"
  - (A) Retrieval works, since the lengths match. *Wrong: equal length does not make the spaces
    match; the axes mean different things.*
  - (B) Similarities become meaningless and results look random or stale. *Right.*
  - (C) Only cosine breaks; dot product still works. *Wrong: both compare coordinates that mean
    different things.*
- **Quiz (O1), an ordering item.** "Order the stages: normalise, tokenise, pool, encode."
  - Each wrong ordering has a `why`. For example, "pool before encode" is wrong because pooling
    needs the vectors the encoder produces.
- **Worked exercise (O2).** Given two new passages, compute both cosines and choose. The solution
  is shown step by step.

### 6.2 Deeper

**M2, D2 Internals: dot product versus cosine.**

- **Dot product** grows with a vector's length; **cosine** ignores length.
- **Example (engine-computed):**
  - Passage a = (0.7, 0.4, 0.2) and passage d = (1.5, 1.5, 1.5), a long "covers everything" text.
  - Dot product: q·a = 0.70, q·d = 1.80, so **d wins**.
  - Cosine: cos(q, a) = 0.98, cos(q, d) = 0.81, so **a wins**.
  - The two scores disagree whenever the candidates have different lengths.

**Research link (supports, then qualifies).** DPR scores with the plain dot product, and its
ablation found cosine worse:

> "We define the similarity between the question and the passage using the dot product of their
> vectors: $\displaystyle\mathrm{sim}(q,p)=E_{Q}(q)^{\intercal}E_{P}(p).$" (2004.04906, passage
> 4157)
>
> "We test these alternatives and find that L2 performs comparable to dot product, and both of
> them are superior to cosine." (2004.04906, passage 4189)

**Teaching (explanation).** For a model trained with the dot product, a passage vector's length
is part of what training shaped, so removing it changes the model's scores.

**Rule of thumb.** Score with the function the model was trained with. (The lesson does not claim
that one score is better in general; the quoted result is from one model family and one
benchmark set.)

**M3, D1–D2 Contrastive training.**

- **Why:** a model trained only to predict text does not place questions near their answers.
  Training on (question, relevant passage) pairs teaches it to.
- **How:** take a batch of B pairs, embed all questions and passages, and score every question
  against every passage. That gives a B × B table whose diagonal holds the true pairs. Training
  raises each diagonal score relative to the rest of its row, so each question's own passage
  becomes its highest-probability match. The other passages in the batch serve as wrong answers
  (*in-batch negatives*) at no extra encoding cost.

> "Any ($q_{i}$, $p_{j}$) pair is a positive example when $i=j$, and negative otherwise." /
> "This creates $B$ training instances in each batch, where there are $B-1$ negative passages for
> each question." (2004.04906, passage 4163; **supports** the steps above)

**M3, D3 Worked example (`info_nce`, engine-computed).** B = 3, with score table rows
(0.9, 0.3, 0.2), (0.4, 0.8, 0.5), (0.1, 0.6, 0.7) and temperature 1.

- **Row probabilities of the true passage:** 0.489, 0.415, 0.408.
- **Losses:** 0.716, 0.880, 0.898; mean 0.831.
- **Reading the result:** row 3 is hardest because its wrong passage 2 scores 0.6, close to the
  true 0.7. That is a *hard negative*.

**M3, D4 Visual.** `matrix` heatmap of the score table before and after a few steps (widget
`contrastive-batch`, new). Diagonal cells brighten and off-diagonal cells fade.

**M3, D5 Failure (Research, qualifies).** What the negatives are matters less than the teaching
of hard negatives suggests, in one setup:

> "We find that the choice of negatives — random, BM25 or gold passages (positive passages from
> other questions) — does not impact the top-$k$ accuracy much in this setting when $k\geq 20$."
> (2004.04906, passage 4184)

**Research F4b (ablation, passage 4185; links: `qualifies` the hard-negative sentence above).**

> "We find that using a similar configuration (7 gold negative passages), in-batch negative
> training improves the results substantially." / "As a result, accuracy consistently improves
> as the batch size grows." (2004.04906, passage 4185)

**Teaching (explanation).** The hard-negative example above shows *how* the loss treats a close
wrong passage. How much that matters in practice is an empirical question, and the lesson
states no general claim about it beyond these two quotes.

**O6 Diagnosis, application (Practice).** A support search over product manuals misses queries
like "error E-4471". Learners pick a remedy from four options, each with a `why`:

- add keyword search and fuse the results (*right*; links to the rank-fusion lesson);
- switch cosine to dot product (*wrong*: it does not address rare strings);
- use a longer embedding (*wrong*: it does not teach the model an unseen code);
- shorten the chunks (*partly*: it reduces dilution but not the unseen-string problem).

**Practice, Deeper:**

- **Predict-and-check (O4).** Which of a and d wins under each score? Commit first; the answer is
  above.
- **Problem (O5).** Change row 3 of the table to (0.1, 0.2, 0.7) and predict whether its loss goes
  up or down, then compute it.
- **Coding exercise (O9), `lab_mean_pool`.** Implement `mean_pool(token_vectors)` and
  `l2_normalize(v)`. The tests compare against the worked example.

### 6.3 Under the hood

**M2, formula (`formula` block).**

- **Formula:** cos(q, p) = (q · p) ÷ (‖q‖ ‖p‖).
- **Symbols:** q, p are vectors of d real numbers; q · p = Σᵢ qᵢ pᵢ; ‖q‖ = √(Σᵢ qᵢ²); d is the
  embedding dimension.

**O7 derivation (`derivation` block).**

1. ‖q − p‖² = (q − p) · (q − p) — *definition of the squared length.*
2. = ‖q‖² + ‖p‖² − 2 q · p — *expand the product.*
3. = 2 − 2 q · p when ‖q‖ = ‖p‖ = 1 — *unit vectors.*
4. = 2 − 2 cos(q, p) — *for unit vectors the dot product is the cosine.*

∴ Smaller L2 distance ⇔ larger cosine: the rankings are identical.

**Check (computed):** for the unit versions of q and a, ‖q − a‖² = 0.0408 and 2 − 2 × 0.9796 =
0.0408.

**M3, formula.** For question i in a batch of B, with scores sᵢⱼ = sim(qᵢ, pⱼ) and temperature τ:

- pᵢⱼ = exp(sᵢⱼ/τ) ÷ Σₖ exp(sᵢₖ/τ)
- Lᵢ = −log pᵢᵢ

DPR's own form is the same with τ = 1 (Research F3).

**O8 derivation.**

- ∂Lᵢ/∂sᵢⱼ = (pᵢⱼ − 𝟙[i = j]) ÷ τ — *differentiate log-sum-exp.*
- Each wrong passage is pushed down in proportion to its probability. The true one is pulled up
  by 1 − pᵢᵢ.

**Computed example.** Row 1 at τ = 1:

- gradient (−0.511, 0.268, 0.243);
- at τ = 0.1, the row is already solved (0.997), so its gradient almost vanishes (−0.003, 0.003,
  0.001);
- row 3's hard negative still gets 0.269 of the push, against 0.0018 for its easy one.

**Effect of the temperature:** a low τ concentrates training on hard negatives.

**Complexity, block 1: the encoder** (under the definitions of 4.6; corrected twice on
2026-12-14). It has no catalogue algorithm.

- **Variables:** L tokens per passage; ℓ transformer layers; w model width; N passages.
- **Assumptions:**
  - feed-forward width is a constant multiple of w, and the number of attention heads divides w;
  - only multiply-adds are counted, so softmax exponentials, divisions, layer normalisation,
    pooling, normalisation and tokenisation are **not counted** (stated, not hidden).

| Step | Component | Unit | Form | Case (growing) | Expression |
|---|---|---|---|---|---|
| build: encode one passage | work | multiply_adds | asymptotic | all_inputs (L, w, ℓ) | Θ(ℓ · (L² · w + L · w²)) |
| build: encode N passages | work | multiply_adds | asymptotic | all_inputs (N, L, w, ℓ) | Θ(N · ℓ · (L² · w + L · w²)) |

**Complexity, block 2: exact search** (algorithm `topk_brute`, variant `full_sort`, code block
`exact_search`).

- **Variables:** N passages (N ≥ 1); d embedding dimensions; k results (1 ≤ k ≤ N).
- **Assumptions:**
  - vectors are 32-bit floats;
  - `sort` is a stable comparison sort with worst-case O(N log N) comparisons that returns a new
    list, as Python's does;
  - the keys are (score, id) pairs, and comparing two keys costs one or two scalar comparisons
    (two only when the scores tie);
  - the index is a dynamic array whose capacity doubles when full.

| Step | Component | Unit | Form | Case (growing) | Expression |
|---|---|---|---|---|---|
| query: score every passage | work | multiply_adds | exact | — | N · d |
| query: sort the scored list | auxiliary_work | scalar_comparisons | asymptotic | worst (N) | Θ(N · log N) |
| query: score list | overhead | entries (score, id) | exact | — | N |
| query: sorted copy | overhead | entries (score, id) | exact | — | N |
| query: sort's working space | overhead | entries | asymptotic | worst (N) | O(N) |
| query: result | overhead | entries (score, id) | exact | — | k |
| space: vectors | payload | bytes | exact | — | 4 · N · d |
| space: ids | overhead | entries (id) | exact | — | N |
| insert: append the vector | auxiliary_work | scalar_writes | asymptotic | amortised (sequence of inserts, doubling) | Θ(d) |
| delete | — | — | — | — | not applicable: the lesson's index is append-only (reason for HR6) |

- **No total is stated.** Multiply-adds and comparisons are different units. In multiply-adds,
  scoring is the whole query cost.
- **Why the sort row is a worst case.** On some inputs, for example already sorted lists, a
  stable sort uses about N comparisons; Θ(N log N) bounds the worst case, which is what the row
  claims.
- **The heap variant.** A size-k heap makes selection cost Θ(N + N · log k) comparisons in the
  worst case (still Θ(N) when k = 1), and its working memory is k entries. It is a different
  variant and needs different code; the Deeper practice asks the learner to write it.

**Computed instances (exact rows only, through `topk_brute`'s counters and `memory_bytes`):**
N = 1,000,000 and d = 384 give:
- 384,000,000 multiply-adds per query;
- 1,536,000,000 bytes (1.536 GB) of vectors;
- 1,000,000 id entries.

The sort row is asymptotic, so it has no instance. The approximate indexes of the next lesson
exist because of the scoring row.

**Complete pseudocode (`code`, closed under rule 5.14).**

```
def mean_pool(vectors):
    d = len(vectors[0])
    return [sum(v[i] for v in vectors) / len(vectors) for i in range(d)]

def l2_normalize(v):
    n = sqrt(sum(x * x for x in v))
    return [x / n for x in v]

def exact_search(q, index, k):
    scores = [(sum(a * b for a, b in zip(q, p)), pid) for pid, p in index]
    return sort(scores, reverse=True)[:k]

def info_nce(S, tau):
    loss = 0
    for i in range(len(S)):
        z = sum(exp(s / tau) for s in S[i])
        loss = loss - log(exp(S[i][i] / tau) / z)
    return loss / len(S)
```

**Lab (O9), `lab_exact_search`.** Implement `exact_search` over 1,000 provided vectors. The tests
compare against `topk_brute` and time the query. A stretch task estimates when exact search
becomes too slow for a stated latency budget.

**Practice, Under the hood:**

- **Derivation exercise (O7).** Show the equivalence for the inner product of unit vectors.
- **Derivation exercise (O8).** Derive ∂Lᵢ/∂sᵢᵢ and check the computed row-2 value (−0.585).
- **Critique (O10).** Using F1, F2 and F5 below, write three sentences: what DPR's comparison
  shows, under what setup, and what its SQuAD exception warns about.

### 6.4 Research exploration

**R1 Foundational papers.**

- **DPR**, Karpukhin et al. (2020), arXiv:2004.04906 (stored; credit from stored records). Its
  question is quoted in R2 and its main results are F1 and F2.
- **Dual-encoder architecture:** DPR credits it to Bromley et al. (1994) in passage 4153. That
  paper is not on arXiv, so no stored record can generate its credit; it may be mentioned only
  inside a quote of DPR's sentence.
- **Not stored yet** (Gaps until the approved fetch of section 8.1 runs, unless marked
  otherwise):
  - Sentence-BERT (1908.10084), for pooled sentence embeddings;
  - InfoNCE (1807.03748), for the loss's name and origin (added by decision B5);
  - BEIR (2104.08663), for out-of-domain evaluation;
  - Contriever (2112.09118) and E5 (2212.03533), for later training without labelled pairs.

**R2 What DPR investigated.**

> "In this paper, we address the question: can we train a better dense embedding model using only
> pairs of questions and passages (or answers), without additional pretraining?" (2004.04906,
> passage 4153)

**R3 and R4 Setup and results (`finding` blocks).**

- **F1 (result).** Setup: five open-domain QA datasets; top-k passage retrieval accuracy; DPR vs
  BM25.
  > "With the exception of SQuAD, DPR performs consistently better than BM25 on all datasets." /
  > "The gap is especially large when $k$ is small (e.g., 78.4% vs. 59.1% for top-20 accuracy on
  > Natural Questions)." (passage 4179)
- **F2 (result, data efficiency).**
  > "As is shown, a dense passage retriever trained using only 1,000 examples already outperforms
  > BM25." (passage 4183)

**R5 Ablations.**

- **F3 (method).** DPR's loss, the formula of Under the hood with τ = 1 (links: `supports` the M3
  formula):
  > "We optimize the loss function as the negative log likelihood of the positive passage: $\displaystyle L(q_{i},p^{+}_{i},p^{-}_{i,1},\cdots,p^{-}_{i,n})$ $\displaystyle=$ $\displaystyle-\log\frac{e^{\mathrm{sim}(q_{i},p_{i}^{+})}}{e^{\mathrm{sim}(q_{i},p_{i}^{+})}+\sum_{j=1}^{n}{e^{\mathrm{sim}(q_{i},p^{-}_{i,j})}}}.$" (passage 4161)
- **F4 (ablation).** The choice of negatives (passage 4184), in-batch training (passage 4185) and
  similarity functions (passage 4189), all quoted in Deeper.
- **Speed (passage 4192):**
  > "With the help of FAISS in-memory index for real-valued vectors, DPR can be made incredibly
  > efficient, processing 995.0 questions per second, returning top 100 passages per question."
- **Index build cost (passage 4193):**
  > "However, building the FAISS index on 21-million vectors on a single server takes 8.5 hours."
- **Link:** both bear on the complexity block (`result_discussed`). The computed instance of
  21,000,000 × 768 × 4 bytes is 64.5 GB.

**R6 Comparison (dense vs keyword, each cell quoted).**

> "Methods like BM25 are sensitive to highly selective keywords and phrases, but cannot capture
> lexical variations or semantic relationships well." (2004.04906, passage 4211)

**R7 Disagreement.**

- **F5 (limitation, DPR's own explanation of its exception):**
  > "First, the annotators wrote questions after seeing the passage. As a result, there is a high
  > lexical overlap between passages and questions, which gives BM25 a clear advantage." (passage
  > 4180)
- **F6 (a later paper):**
  > "Despite their recent popularity and well-known advantages, dense retrievers still lag behind
  > sparse methods such as BM25 in their ability to reliably match salient phrases and rare
  > entities in the query and to generalize to out-of-domain data." (2110.06918, abstract)
- **F7 (a later paper):**
  > "Further, recent studies show that such dense retrievers underperform BM25 in various
  > settings." (2210.05156, abstract)
- **Teaching·synthesis.** These do not contradict DPR's measurements. They disagree on how far
  those measurements generalise: DPR's wins come from in-domain training data, while later work
  reports losses on rare entities and on other domains. Which one applies depends on how close a
  system's queries are to its training data.
- **Link:** this qualifies the Core claim "texts that answer each other end up close together".

**R8 Limitations and open questions.**

- DPR itself suggests combining methods:
  > "Results can be improved further in some cases by combining DPR with BM25 in both single- and
  > multi-dataset settings." (passage 4179)
- The rank-fusion lesson takes this up.
- **Open (Gap until sources are stored):** how training without labelled pairs (Contriever, E5)
  changes the out-of-domain picture.

**R9 Evolution (`evolution`, dates from metadata records).**

- sparse retrieval (BM25);
- DPR, 2020;
- SPAR, 2021 (the salient-phrase paper, 2110.06918);
- task-aware specialisation, 2022 (2210.05156).

### 6.5 Closing objective check

An 11-item quiz, one item per objective. Each option has a `why`. At least 4 items are transfer
items set on a domain the lesson does not use.

### 6.6 What this example shows against v1

| | v1 embeddings (A5) | v2 example |
|---|---|---|
| Objectives | none | 11 (3 / 3 / 5) |
| Worked examples | 1 (cosine) | 6 (pooling, cosine, dot vs cosine, contrastive loss, gradient, sizing) |
| Formulas and derivations | 0 | 2 formulas, 2 derivations |
| Complexity | none | a table plus a computed instance |
| Pseudocode | 5-line loop with a hidden `update` | complete and closed |
| Practice | 2 checks | 3 quizzes, 4 predict-and-check or problem items, 2 derivations, 2 labs, 1 critique, a closing quiz |
| Research | 2 quotes (one illustration, one abstract claim) | 17 quotes, each linked to a claim, including a disagreement |
| Errors from the assessment | dual-encoder mislabel; "usually normalised" unqualified; unconditional "matches meaning" | fixed: shared or separate encoders are not a definition; normalisation is a choice, with DPR's counter-evidence; the strength is qualified by F5–F7 |

### 6.7 Self-check of this example

- **Numbers:** recomputed in a script on 2026-12-13 (the complexity rows were rewritten on
  2026-12-14 to the grammar of 4.5; their computed instances are unchanged) (cosines, pooling, L2 identity, `info_nce`
  losses and gradients at τ = 1 and 0.1, memory sizes). In a real lesson the engine computes
  them.
- **Quotes:** all 17 were checked by script as exact substrings of the stored passage or abstract
  they name, in the freeze snapshot (read-only).
- **Not verified:** the example has not been through the verifier (no v2 verifier exists), and
  the R9 years match the stored `published_at` of each paper but are not yet generated as
  metadata blocks.


## 7. Execution order, checkpoints and the v1 baseline

### 7.1 The v1 baseline (now, in parallel with step 1)

- **Scoring.** The owner scores the frozen six-lesson A5 sample under the **existing** protocol
  9.2, on the existing sheet `data/eval/courses/sample/scores.csv`. The reading copy is
  `data/eval/courses/sample-reading/reading.html`.
- **What stays fixed.** No v2 rule, rubric or error type is applied to it. Nothing about the
  frozen course, sample, hash, sheet, database or results changes. No replacement sample is
  drawn.
- **Incorrect versus incomplete already fits.** The v1 sheet's error types already separate
  them: "factual error in Teaching" is an incorrect statement and "omission" is an incomplete
  one. The baseline report can therefore give both counts without changing the sheet.
- **After the reading.** When the owner declares the sheet complete,
  `python -m eval.course_run complete-sheet` runs once to record its sha256. Then the 9.2.5
  report is written (with approval to commit).
- **How it is compared.** The baseline is compared with v2 only descriptively. The rubrics,
  lessons and readers differ, so it is not a controlled comparison, and the report says so.

### 7.2 The order (decision 7) and its checkpoints

Each checkpoint ends with the owner's approval. Any commit, push or merge on the way needs its
own explicit approval. Everything is zero spend.

| Step | Checkpoint | Work | Writes | Gate |
|---|---|---|---|---|
| 1 | **V2-1** Finalise the proposal | This revision; any further comments | this document only | The owner approves revision 2 for implementation |
| 2 | **V2-2** Protocol v2 | The eval-engineer writes `docs/EVALUATION_PROTOCOL_COURSES_V2.md` (5.1–5.7: checks, register rules, rubric, error types, HR items, demonstration and denominator, readers, AI pre-screen, acceptance, sample, planted types). The invariant reviewer checks it | protocol document | The owner approves; committed with approval; sha256 recorded (**pre-registration**) |
| 3 | **V2-3** contract_v2 | `docs/PHASE_8_LEARNING_A4_CONTRACT_V2.md` (section 4), plus deviation rows. One `docs/SOURCES_POLICY.md` row for library references (8.1) | contract and policy documents | The owner approves |
| 4a | **V2-4a** Engine | Format 3 loader and canonical form; new block kinds; rules 5.11–5.17; credit generation; `compute_v2` with counters; `verify_v5`. Backend only, no frontend | `backend/app/learn/**`, tests | `make check-all`; both reviewers; PR merged by the owner |
| 4b | **V2-4b** Library-paper fetch | A small by-id fetch command (8.1). **Dry run shown to the owner** with ids, returned titles, request count and "model requests 0, spend INR 0"; then a backup of `data/app.db`; then the run | command, tests; then `data/app.db` | The owner approves the code, then separately the run |
| 4c | **V2-4c** Evaluator v2 | The eval-engineer implements TS1–TS22, the planted errors, the attribution and complexity registers (written before any v2 lesson), the sealed-item workflow and the two-reader sheets, from the protocol only | `eval/**`, eval tests | Planted run reported; PR merged by the owner |
| 4d | **V2-4d** Lab runner | Offline, sandboxed test runner for TS11 (no network, time and memory limits) | runner, tests | Reviewed; PR merged by the owner |
| 5 | **V2-5** Pilot | Objectives for the three pilot lessons are written into the library outline first; the evaluator writes and seals their demonstration items; then the lessons are written: `vectors-and-similarity`, `embeddings`, and a new HNSW lesson (`vector-indexes-hnsw`). They are built at zero spend, all structural and TS checks pass, and a static reading copy is generated (MathML and SVG in one HTML file, since A6 comes later) | lesson files; new version rows after a backup | Checks pass; reading copy delivered |
| 6 | **V2-6** Owner review | The owner reads the pilot (Reader 2 optional, 9.3) under the rubric, HR items and demonstration items. The findings become standard **v2.1**, with dated rows. The pilot is development material, never the acceptance sample | review sheet; revised documents | The owner approves v2.1 |
| 7 | **V2-7** 30-lesson plan | The outline for the first release, about 30 lessons covering the essential journey and every spine part, with objectives per level; key mapping from v1; what is deferred to later releases | outline proposal | The owner approves the plan |
| 8 | **V2-8** Course, freeze, evaluation | The evaluator seals the demonstration items from the approved outline; the lessons are written and built; then the freeze, the draw of 10, both readers, the AI second pass if allowed, and the report by level | new course version; `data/eval/courses/v2/**` | Acceptance under 5.5, decided by the owner |
| 9 | **A6** | The frontend renders format 3: MathML, SVG visuals, the practice UI, then the widgets in priority order (9.2). **Only after acceptance** | `frontend/` | Its own checkpoints |
| 10 | **A8** | Model-written lessons, with prompts written against the accepted standard. **Blocked until v2 is accepted on RAG** | — | — |

**Other topics.** Their shared library lessons move to v2 with the library (pilot, then the first
release). Their own lessons wait for A8.

**Data.** Every v2 lesson is a new version row; no v1 row is ever edited. A backup of
`data/app.db` is taken before the fetch and before the first v2 build, and both are recorded in
`docs/DEVELOPMENT_MODE.md`.

## 8. Sources

### 8.1 The library-paper fetch (approved in principle; not run)

**The eight papers.** Titles and authors are written from memory, so they are not yet verified;
the dry run prints arXiv's own titles before anything is stored.

| arXiv id | Expected title (unverified) | Expected authors | Used for |
|---|---|---|---|
| 1603.09320 | Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs | Malkov, Yashunin | HNSW (pilot) |
| 1908.10084 | Sentence-BERT: Sentence Embeddings using Siamese BERT-Networks | Reimers, Gurevych | pooled sentence embeddings (pilot) |
| 1508.07909 | Neural Machine Translation of Rare Words with Subword Units | Sennrich, Haddow, Birch | byte-pair encoding |
| 1702.08734 | Billion-scale similarity search with GPUs | Johnson, Douze, Jégou | FAISS, index families (pilot) |
| 2104.08663 | BEIR: A Heterogeneous Benchmark for Zero-shot Evaluation of Information Retrieval Models | Thakur et al. | out-of-domain retrieval (pilot) |
| 2112.09118 | Unsupervised Dense Information Retrieval with Contrastive Learning | Izacard et al. | Contriever (pilot) |
| 2212.03533 | Text Embeddings by Weakly-Supervised Contrastive Pre-training | Wang et al. | E5 (pilot) |
| 2401.05856 | Seven Failure Points When Engineering a Retrieval Augmented Generation System | Barnett et al. | the failure taxonomy (RAG debugging) |

**What the fetch does, and what it never does.**

- **Requests, all free and public.** Every request goes through the existing arXiv limiter: one
  request every 3 s, one connection, and only the hosts `export.arxiv.org` and
  `oaipmh.arxiv.org`.
  - **Metadata:** one `id_list` query to the arXiv API, through the existing
    `ArxivClient.fetch_ids`.
  - **Full text:** for each paper, its HTML at the stored version from `export.arxiv.org/html`.
  - **Licence:** for each paper, its licence from OAI-PMH.
  - **Count:** about 17 requests, under a minute of waiting.
- **Local work only after that.** Passages are cut by the existing parser and embedded with the
  local model, offline, on this machine.
- **No model request.**
  - No provider is constructed, and no Anthropic key is read or needed.
  - The `llm_calls` table is counted before and after, and the run fails if it changes.
- **No other service.** No OpenAlex call, no paid service, and no spending of any kind.
- **Writes, all to `data/app.db`, after a recorded backup:** `papers`, `authors`, `sources`,
  `passages`, `passage_embeddings` and `paper_external` (licence). The frozen snapshot, the
  frozen course and the sample are separate files and are not touched.

**Why it needs a small new command.**

- **No existing command fetches a given list of ids.** `make foundations` chooses its own papers
  by a citation rule, and `make references` handles Wikipedia only.
- **The command.** In V2-4b it reads a reviewed list, `data/curriculum/reference_papers.yaml`
  (id and reason per paper), and reuses `fetch_ids` and the full-text pipeline. Its tests never
  touch the network.
- **Its safeguards.** It prints its plan and does nothing without `--yes`, and a re-run sends
  nothing.

**Policy row needed** (`docs/SOURCES_POLICY.md`).

- **What it allows.** "Library reference papers": papers a shared library lesson cites, stored
  for every course, outside any topic's 60-paper cap.
- **Proposed cap:** 30.
- **Why.** RAG's map and stored foundations already use 53 of its 60 places.

**Known risks.**

- **No HTML version.** The older papers (1508, 1603, 1702) may have no arXiv HTML. Policy then
  stores them abstract-only, and a PDF fallback is a separate, later decision. An abstract-only
  paper can be credited and quoted from its abstract, but its results tables cannot be quoted.
- **Licence limits.** Under the default arXiv licence only quotes are shown (policy 4.1).

**Added by decision B5: a ninth paper.**

- **1807.03748**, expected title *Representation Learning with Contrastive Predictive Coding*,
  expected authors van den Oord, Li and Vinyals (unverified). It names the InfoNCE loss.
- The dry run must show its actual title, authors, licence and whether arXiv HTML full text
  exists, as for the other eight.
- **The fetch is not run** until separately approved. The total becomes 9 papers and about 19
  requests.

**Deferred by B5:** 2010.06467.

**Not obtainable through this route:** product quantisation (Jégou, Douze, Schmid, 2011) is not
on arXiv. It can only be metadata-only (OpenAlex) or a Gap.

### 8.2 Textbook candidates (decision B6: none added now)

**Decision B6.** No textbook is added or stored now. D2L and the Hugging Face course may be
considered for licence verification later. No textbook enters the allow-list without its own
review and approval. The table below is kept for that later review only.

**These licence notes are not verified.** They are my understanding, not checked against the
sources. Verifying each means reading its licence file at a pinned release (a free network read),
which happens only with approval and before anything is added to `data/reference_sources.yaml`.

| Tier | Source | Exact form | Licence (to confirm) | Conditions if added | Teaches |
|---|---|---|---|---|---|
| A | *Dive into Deep Learning* (Zhang, Lipton, Li, Smola) | The `d2l-ai/d2l-en` repository at one pinned release tag (to be chosen); text only | Text CC BY-SA 4.0; code under an MIT-style licence (repository `LICENSE`, `LICENSE-SAMPLECODE`); already named in policy as "not yet allowed" | Attribution with title, authors, licence and release on every shown passage. ShareAlike: shown passages are quotes with attribution; Teaching is never an adaptation of its text (the 8-word rule stays). Stored at the pinned release; never crawled | softmax, attention, transformers, word and subword embeddings, BPE |
| A | *Hugging Face LLM Course* (formerly the NLP Course) | The `huggingface/course` repository at one pinned commit; English chapters only | Apache-2.0 (to confirm, including whether it covers the text and not only the code) | Attribution and the licence's NOTICE terms; pinned commit | tokenizer algorithms (BPE, WordPiece, Unigram) with worked examples; semantic search |
| B | *Pretrained Transformers for Text Ranking: BERT and Beyond* (Lin, Nogueira, Yates), arXiv 2010.06467 | An arXiv paper through the existing arXiv reference route (`reviewed: true`) | Its arXiv licence, read from OAI-PMH; probably the default (quotes only) | As for any arXiv paper; it would be a ninth fetch, needing approval | dense retrieval, rerankers, evaluation (book-length survey) |
| C | *Introduction to Information Retrieval* (Manning, Raghavan, Schütze); *Speech and Language Processing*, 3rd ed. draft (Jurafsky, Martin); *Mathematics for Machine Learning* (Deisenroth, Faisal, Ong) | Free to read online | Copyright of the publisher or authors; free reading is not an open licence | **Never stored or quoted.** At most a "Further reading" entry (title, authors, edition), which needs a contract addition, since sentences may not carry links | IR foundations, NLP, the maths |

## 9. Effort, dependencies and open decisions

### 9.1 Effort (estimates, in development sessions of a few hours)

| Step | Who | Estimate | Depends on |
|---|---|---|---|
| V2-1 Finalise the proposal | main | done, or 1 more | owner review |
| v1 baseline report (after the owner's scoring) | main | 0.5 | owner's sheet |
| V2-2 Protocol v2 | eval-engineer + main | 2–4 | V2-1 |
| V2-3 contract_v2 and the policy row | main | 1–2 | V2-2 |
| V2-4a Engine (format 3, kinds, rules, credit, grammars) | main / synthesis-engineer | 5–7 | V2-3 |
| V2-4a `compute_v2` with counters | main | 3–4 | V2-3 |
| V2-4b By-id fetch command and the run | main | 1 | V2-3 (policy row) |
| V2-4c Evaluator v2, registers, planted errors | eval-engineer | 5–7 | V2-2, V2-4a, V2-4b (registers need the papers) |
| V2-4d Lab runner | platform-engineer | 1–2 | V2-3 |
| V2-5 Pilot (3 lessons, sealed items, reading copy) | main + eval-engineer | 4–6 | V2-4 |
| V2-6 Owner review and v2.1 | owner, then main | owner about 4–6 hours; main 1–2 | V2-5 |
| V2-7 30-lesson plan | main | 1–2 | V2-6 |
| V2-8 Write and build about 30 lessons | main | 15–25 | V2-7 |
| V2-8 Freeze, draw, readers, report | owner, Reader 2, main | owner about 10–14 hours; Reader 2 about 5–8 hours; main 1–2 | course built |

**Totals.**

- **Before A6:** about 40–60 development sessions, plus the owner's reading (about 15–20 hours
  in all) and Reader 2's time.
- **Spend:** zero, in Development Mode.
- **Later:** A8 generation will cost roughly 5–10× more per lesson than v1. That is a budget
  question for after acceptance.

### 9.2 Dependencies and supporting capabilities

**Hard dependencies:**

- **Order of the documents:** protocol v2 → contract_v2 → engine.
- **The registers:** the attribution and complexity registers need the fetched papers. They are
  frozen before the pilot for the expected RAG scope. After the V2-7 outline, entries may only be
  added, each flagged in the change log (protocol v2).
- **Sealed items:** they need the objectives fixed in the outline before the lessons are written.
- **The pilot's HNSW lesson** needs 1603.09320, and its quotes need that paper's HTML. If it has
  none, the lesson leans on the abstract and FAISS, and says so.
- **A6** needs acceptance.

**Capabilities, by educational value** (the backend parts are built in V2-4a; the rendering waits
for A6):

| Priority | Capability | Teaches | Needs |
|---|---|---|---|
| P1 | Formula and derivation rendering (MathML) | every Under the hood | expression grammar now; renderer in A6; no CSP change |
| P1 | Trace stepper (generic) | HNSW, BPE, IVF, contrastive steps | `trace` kind; SVG |
| P1 | HNSW build and search walkthrough | vector indexes | `hnsw_*_trace` |
| P1 | Tokenizer merge visualisation | tokens | `bpe_train_trace` |
| P1 | Quiz with explanations; predict-and-check reveal | all | practice UI |
| P2 | Embedding-space explorer (precomputed 2-D projection) | embeddings, similarity | offline projection by NOVARA's model; About label |
| P2 | Contrastive batch heatmap | training | `info_nce`, `matrix` |
| P2 | Attention cost chart | context windows | `attention_cost`, `plot` |
| P2 | Cosine playground (in the catalogue already) | similarity | — |
| P3 | IVF and PQ visualiser | index families | `ivf_assign`, `pq_encode` |
| Deferred | In-browser code execution | labs | **Deferred by decision 7.** No new dependency, no CSP change. Labs are files with tests, run locally |

### 9.3 Decisions

All eight decisions of revision 2 were settled on 2026-12-14 (section 0, part B). Still open:

1. **Protocol v2 approval** (end of V2-2), and its commit with approval. Its section 22
   decisions were settled on 2026-12-14 (section 0, part C).
2. **The AI pre-screen:** whether to produce one (no recommendation; deferred until decided).
3. **Reader 2:** the owner names the reader before the final evaluation (and optionally for the
   pilot).
4. **The fetch run** (V2-4b), after the dry run is shown.
