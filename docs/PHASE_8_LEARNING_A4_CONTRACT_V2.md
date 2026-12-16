# Course scoring contract, version 2 (`contract_v2`)

Date: 2026-12-15. Checkpoint: V2-3 of Teaching Standard v2. Status: **fixed on 2026-12-15** (owner,
"Approve and commit"), with choices V3D1 to V3D15 of section 18. A later change is a dated row in the
protocol's deviation log. No engine, evaluator, lesson, paper fetch or database change has been made from
it yet; each needs its own approval.

**What this is.** The rules a format 3 course is built and checked by. The evaluator implements
every check of `docs/EVALUATION_PROTOCOL_COURSES_V2.md` ("the protocol") from that protocol and
this text alone, never from engine code. It was written against protocol section 3 (CR1 to CR20);
section 17 maps each requirement to its rule. The source of the rules is the Teaching Standard v2,
revision 3 ("the standard").

**What it does not change.** `docs/PHASE_8_LEARNING_A4_CONTRACT.md` (`contract_v1`) is not edited.
It keeps loading format 2, so the frozen A5 course stays readable and its hash reproducible.

**How to read it.**

- "v1" means `contract_v1` with its clarifications C1 to C18. A v1 rule is in force for format 3
  **only where this document says so**, by its v1 number.
- "The file" is a lesson file as written. "The document" is what the build stores and shows.
- **Engine** rules are applied by the build. Rules only the evaluator can apply (the sealed
  registers, TS15 (d) to (f), TS22 (b) to (e) and (g)) are not repeated here.
- Choices this document makes that the standard or the protocol left open are listed in section 18,
  approved by the owner on 2026-12-15.

---

## 1. Stage, files and requests (CR1, CR19)

### 1.1 Entry

```
build_course(topic, session, *, settings, client_factory, embedder, now,
             contract: "contract_v1" | "contract_v2" = "contract_v1") -> CourseBuildReport
```

- As v1 section 1, with `contract="contract_v2"` building format 3. The default stays v1.
- **No planner and no writer.** Format 3 courses are written in development sessions only. The only
  model call site is the support check, with `check_v1` (v1 C17 (e)). With `client_factory=None`
  or a refusing provider, no request is sent and no Teaching sentence is checked. A checker transport or budget failure leaves its sentences
  "not checked"; a fatal provider error fails the job with nothing stored, as v1. `plan_v1` and
  `lesson_v1` are format 2 only; model-written v2 lessons (A8) need a new prompt version and a
  dated row here.
- **Requests** (CC7): as v1 section 8 for the purpose `check`. A zero-spend build has none.
- **Reload** (CC6): as v1 section 7. The output file is `<data_dir>/out/<slug>.course3.json`.

### 1.2 Files

Every root comes from `settings.data_dir`. Format 3 files sit beside the v1 files and never replace
them.

| File | Path |
|---|---|
| Concept library (shared with v1) | `curriculum/concepts.yaml` (v1 C17 (b)) |
| Library outline | `curriculum/outline_v2.yaml` |
| Library glossary, notation | `curriculum/glossary_v2.yaml`, `curriculum/notation_v2.yaml` |
| Library lesson | `curriculum/lessons_v2/<concept slug>.yaml`, key `library/<slug>` |
| Course outline | `courses/<topic slug>/outline_v2.yaml` |
| Course glossary, notation (optional) | `courses/<topic slug>/glossary_v2.yaml`, `notation_v2.yaml` |
| Topic lesson | `courses/<topic slug>/lessons_v2/<id>.yaml`, key `<topic slug>/<id>` |
| Lab | a folder `labs_v2/<lesson id or slug>/<lab id>/` beside the lesson folder |
| Reference list | `reference_sources.yaml` (v1 C10, C17) |
| Library-reference papers | `curriculum/reference_papers.yaml` (section 8.5) |
| Bibliographic records | `curriculum/credit_records.yaml` (section 8.4) |

Key forms, the reserved slug `library` (C16), library prerequisites (C12) and the strict loading
rule (an unknown key is an error) are as v1. The sha256 of every file read is in the re-run key.

### 1.3 Outline

The outline is **fixed before its lessons are written**. A library outline holds the entries of
library lessons; a course outline holds the spine and the entries of topic lessons.

```yaml
# course outline (library outline: no `topic` and no `parts`)
topic: rag
parts: {p01: [rag/what-is-rag], p02: [library/vectors-and-similarity]}
lessons:
  rag/what-is-rag:
    title: ...
    objectives:
      - {id: o1, level: core, verb: trace, text: "Trace one question through ...", mechanisms: [m1]}
    mechanisms:
      - {id: m1, name: "..."}
    split_from: null        # or the lesson key this lesson was split from
```

- `parts` is as v1 C17 (c). Every key under `parts` needs an entry in the course outline (topic
  lessons) or the library outline (library lessons); an entry with no lesson file is an unwritten
  lesson.
- **Ids:** objectives `o<digits>`, mechanisms `m<digits>`, unique in the lesson.
- **Objectives:** 2 to 5 per level; `verb` is an id of that level (section 9.3); the text is one
  sentence, plain text, that starts with the verb's leading words; no banned verb; `mechanisms`
  names declared ids (it may be empty). A Core `explain_plain` text does not start with "Explain
  why". When the outline loads, objective texts and mechanism
  names are held to plain text, 5.3, 5.4 and 5.1 items 1 to 5. Items 6 to 9 and 8.3 are checked with the lesson file, which holds the credits (2.4).
- **Mechanisms:** 1 to 3; `name` is plain text.
- Any breach is `InvalidOutline`, raised before any job, row or file.
- **Hashes.** The course document stores `outline_sha256: {library, course}`: the sha256 of the two
  files' bytes. The evaluator compares them with the hashes recorded when it sealed the
  demonstration items. A lesson file cannot restate an objective's text: code copies it from the
  outline, so the two are always equal. Each lesson document also stores `outline_entry_sha256`, of the canonical
  JSON (1.5) of its own entry, so adding entries to the library outline later can be told apart from changing a sealed one.

### 1.4 Not-ready errors

v1's errors (section 2, C10, C11, C12, C16, C18) hold for format 3, with `InvalidOutline` and `InvalidLessonFile` read for the format 3 files. A missing course outline is `NoOutline`. C14 and C15 do not apply (no planner). One error is
added, raised like the others before any job, row or file:

| Error | When |
|---|---|
| `InvalidGlossary` | A glossary or notation file fails to load, or breaks a rule of section 10 |

`InvalidLessonFile` also covers: sections out of order (2.1); a tag naming an undeclared mechanism
or objective, or a duty, element or part outside its closed set; a missing `claim_class`; a block
kind in a section or with a label that 2.3 does not allow; one credited name with two sources in the
course (8.1); a header string that breaks a rule of 2.4, or names something with no credit or whose credit fails (8.3); a prerequisite
placed later in the outline than its dependant, or a cycle (C11: a written file is never reordered); an unknown relation, `sid` or
link target; a lab file that is missing.

### 1.5 Canonical form and hash

As v1 section 5.9, with two changes:

- `C` holds the fields of 2.5 and `L` the lesson documents of 2.6;
- compute-record outputs, trace states and counters are canonical content. Floats are rounded to
  their declared precision before assembly; counters are integers.

## 2. Document shape (CR2 to CR6)

### 2.1 Sections, levels, parts

- **`section`** of a block, exactly one of, in this order in the lesson: `header`, `core`,
  `deeper`, `under_the_hood`, `research_exploration`, `summary`. A block out of order is
  `InvalidLessonFile`. It replaces v1's `layer`.
- **Shown names:** Core (Beginner), Deeper (Intermediate), Under the hood (Advanced), Research
  exploration, Summary.
- **`level`** ∈ {`core`, `deeper`, `under_the_hood`}. In a level's section it equals the section
  and is filled by code. In `summary` it is required on every block: the level a recap or a
  closing item serves. In `header` and `research_exploration` it is absent.
- **`part`** ∈ {`R1`, …, `R9`}: required on every block of `research_exploration`, absent elsewhere.
- **`closing: true`** on every practice item of `summary`, and nowhere else. A closing item is a
  `quiz`.
- **Recap:** the summary has exactly one `prose` block with `recap: true` for each level.

### 2.2 Labels

One per block, from this closed set:

| Label | Shown as |
|---|---|
| `teaching` | "Teaching · referenced" or "Teaching · standard", per sentence |
| `rule_of_thumb` | "Rule of thumb": practitioner judgement, not evidence |
| `research` | "Research" |
| `example` | "Example" (made-up inputs, computed results) |
| `computed` | "Computed" (on the course's papers) |
| `metadata` | "Metadata" |
| `practice` | "Practice": made-up or computed numbers; not verified as fact |
| `gap` | "Gap" |
| `about` | "About NOVARA" |

**One sentence-level exception.** The synthesis sentence of a `disagreement` block (label
`research`) is a Teaching sentence and is shown as "Teaching · standard · synthesis" (standard E6).

**Evidence rules by label.** Teaching, Rule of thumb and Practice sentences are all held to the
research-in-Teaching rule (5.1), copied wording (5.2), the hedge rule (5.3), the
research-reporting rule (5.4) and the credit rules (8). Practice is exempt from 5.1 items 3 to 5
only, because its numbers are held to 6.4 instead. **Example, Computed and About** sentences are held to 5.1 items 1, 2 and
6 to 9, to 5.3 and to 5.4, with no exemption for credited names in About; an About sentence mentions no paper. Research claims are held to
their quotes instead (7).

### 2.3 Block kinds

Sections: H header, L the three level sections, X research exploration, S summary.

| Kind | Labels | Sections | Content (section) |
|---|---|---|---|
| `prose` | teaching, rule_of_thumb, about | H, L, X, S | Sentences |
| `steps` | teaching, rule_of_thumb | L | Ordered steps, each one sentence |
| `comparison` | teaching, rule_of_thumb; research only with part R6 | L; X | Header, rows (2.4, 7.4) |
| `diagram` | teaching | L | As v1 |
| `misconception` | teaching | L | As v1 |
| `code` | teaching | L | Python-subset lines, and `implements` (4) |
| `formula` | teaching | L | Expression and symbols (3.4) |
| `derivation` | teaching | L | Steps to a named final form (3.5) |
| `complexity` | teaching | L | Rows (3.6) |
| `example` | example | L | Caption and compute records (6) |
| `trace` | example | L | Every state of one compute function (6.3) |
| `plot`, `graph`, `matrix` | example | L | Visuals drawn from compute records (6.5) |
| `widget` | example | L | As v1 |
| `computed` | computed | L | As v1 C4, C17 (g) |
| `research` | research | L, X | Claims and one quote (7) |
| `finding` | research | L, X | Structured claims and quotes (7.2) |
| `disagreement` | research | X (R7) | Findings and one synthesis sentence (7.3) |
| `metadata` | metadata | H, X | Generated lines (7.5) |
| `evolution` | metadata | X (R9) | Generated dated lines (7.5) |
| `check` | practice | L | Question and answer (6.4) |
| `quiz` | practice | L, S | Question and options (6.4) |
| `exercise` | practice | L | Prompt, hints, worked solution (6.4) |
| `lab` | practice | L | Files with tests (6.6) |
| `gap` | gap | L, X | Fixed sentence, and what is missing (5.7) |

`check` moves from v1's `teaching` label to `practice`: it is an assessing item with a level. Its
answer stays under every evidence rule of 2.2 but is not sent to the support check.

### 2.4 Sentences

Every block stores **one flat list, `sentences`**, of sentence objects in the order below. A sentence's address is
**(block id, index)**, from 0. Structural fields hold **indices into that list**, never a second copy of the text: for
example a quiz stores `options: [{text: 1, why: 2, correct: true}, ...]`, a comparison `header: [0, 1]` and
`rows: [{label: 2, cells: [3]}]`, a derivation step `{expression, justification: 0}`, a finding `investigated: 0, result: 1`.

| Kind | Order |
|---|---|
| `prose`, `steps`, `example`, `trace`, `plot`, `graph`, `matrix`, `widget`, `computed`, `research`, `metadata`, `evolution`, `formula`, `gap` | As listed |
| `comparison` | Header cells; then per row: the row label if any, then its cells |
| `diagram` | Node texts in node order, then edge texts in edge order |
| `misconception` | Belief, correction |
| `derivation` | Each step's justification in order, then `sentences` |
| `complexity` | `sentences`, then `assumptions`, then row texts in row order (a row's justification, or its not-applicable reason) |
| `finding` | `investigated`, `result`, then the claim sentences |
| `disagreement` | The synthesis sentence |
| `check` | Question, answer |
| `quiz` | Question; then per option its text, then its `why` |
| `exercise` | Prompt sentences, then hints, then each solution step's sentence |
| `lab` | Prompt sentences |

**Indices are assigned after verification**, so a document's addresses are contiguous. A file refers
to a sentence by an optional `sid` (`^[a-z0-9][a-z0-9-]{0,20}$`, unique in the block); code turns
it into the index. The log keeps the sentence's position in the file.

**Fields of a sentence** in the document (null where they do not apply):

| Field | On | Meaning |
|---|---|---|
| `text` | all | Plain text (5.6) |
| `claim_class` | Teaching | `definition`, `explanation` or `empirical` (standard E1) |
| `defines` | Teaching, class `definition` | The glossary term it defines; the term or a declared variant occurs in the sentence |
| `support`, `support_checked`, `support_records` | Teaching | As v1 3.2 and 5.8 |
| `synthesis`, `links` | Teaching | `synthesis: true` with the ids of the `finding` blocks it rests on |
| `credits` | Every label 8.2 scans | Filled by code (8.2) |

- In a file a sentence is a mapping with `text` and the fields above, or a plain string when it
  needs none. A Teaching block gives a default `claim_class`; a sentence may override it. A
  Teaching sentence with neither is `InvalidLessonFile`.
- A Rule of thumb, Practice, Example or Research sentence has no `claim_class`.

**Strings that are not sentences.** These are shown but have no sentence address:

| Group | Strings | If one fails |
|---|---|---|
| Header | Lesson title, mechanism names, objective texts, `not_applicable` reasons | `InvalidOutline` for plain text, 5.3, 5.4 and 5.1 items 1 to 5 in an outline string; otherwise `InvalidLessonFile`. Items 6 to 9 are not checked for an unwritten lesson |
| Notation | Meanings and units of the notation table | `InvalidGlossary` |
| Query and inputs | A `computed` block's `query`, a widget's input strings | The block is dropped (v1 C4) |
| Symbolic | Symbol, variable and constant meanings; `distribution_text`; the texts of an amortised row | The block is dropped (a row's own string: the row) |
| Visual | Plot, axis, series, point, row and column labels | The block is dropped |
| Research | `setup` values, a Gap's `missing` | The block is dropped (a Gap: `InvalidLessonFile`) |
| Code | Code lines | Section 4 |

Except for code lines and `setup` values (7.2), every string passes the plain-text rule (5.6), 5.3, 5.4 and **all** items of 5.1, with
these number rules in place of items 3 to 5: 3.7 in symbolic blocks; in visual labels, every number token is an input,
output or state of a record of the block; in `missing`, no number token. A string that names a credited thing is
covered by its block's `credits`, and a header string by `header.credits` (8.2). Strings are checked in 5.11 step 4, before the sentences of their block.

### 2.5 Course document

`topic`, `format` (3), `contract_version` (`contract_v2`), `verifier_version` (`verify_v5`),
`compute_version` (`compute_v2`), `lexicons_sha256` (9), `outline` (as v1), `outline_sha256` (1.3),
`lessons` (summaries), `glossary`, `notation` (10), `records` (the bibliographic records the course
credits, 8.4), `coverage` (as v1), `version_hash`.

### 2.6 Lesson document

- **Summary:** as v1 3.2, plus `split_from`. `writer` is `development session`, always shown with
  "drafted with an AI assistant".
- **`header`:**
  - `objectives`: `id`, `level`, `verb`, `text`, `mechanisms` (from the outline); `taught_by` and
    `assessed_by` (block ids in reading order, computed by code from block tags, so the two
    directions always agree);
  - `mechanisms`: `id`, `name` (from the outline); `credit` (a credited name of 8.1, or null) and
    `not_applicable` (list of `{target, reason}`, `target` a duty or element id) from the file;
    - `credits`: those of the header strings (8.2);
  - `time_estimate`: `{reading_minutes, practice_minutes}`, computed by code, shown as "estimate":
    - reading = ceil(W ÷ 180), where W counts the words (v1 5.1) of every shown sentence and quote
      outside practice items;
    - practice = 1 per `check`, 1 per `quiz`, 10 per `exercise`, 30 per `lab`.
- **`blocks`:** in order.
- **`footer`:** v1's fields, plus `rule_of_thumb` (sentences), `findings`, `credits` (distinct
  credited names), `record_credits` (those credited to a bibliographic record), `practice_items`,
  `gaps`. `papers` and `quotes` count `research` and `finding` quotes. `computed_examples`
  counts blocks of kind `example`, `trace`, `plot`, `graph` and `matrix`. `teaching_standard` includes synthesis sentences.
  All are of the shown document.
- **`completeness`:** the list of 5.8, empty when nothing is missing.

**Stored claim rows** (CC6): one per shown sentence of any label, with its address and label. Expressions, strings and code lines are
in the lesson document only.

### 2.7 Block tags (CR4)

Every block has `mechanisms`, `objectives` (lists, default empty), `duty` and `element` (each null
or a list of ids).

- A practice item has exactly one entry in `objectives`, repeated as its `objective`. Its objective
  has the item's level.
- A `duty` or `element` tag needs at least one mechanism; it counts for **each** mechanism listed.
- Tags on a block with a level are read at that level.

**Duties and their forms:**

| Duty | Satisfied by a shown block of kind |
|---|---|
| `D1` Why it exists | `prose` (teaching, with or without credits) |
| `D2` How it works | `steps` (teaching), `code`, `derivation` |
| `D3` Worked example | `example`, `trace` |
| `D4` Visual | `diagram`, `plot`, `graph`, `matrix` |
| `D5` Failure or limitation | `prose`, `steps`, `misconception`, `comparison` (each teaching), `example`, `trace`, `research`, `finding` |
| `D6` Knowledge check | `check` or `quiz` whose kind is not `recall` |

**Elements and their forms:**

| Level | Element id | Satisfied by | May be not applicable |
|---|---|---|---|
| core | `purpose` | as D1 | no |
| core | `plain_steps` | `steps` (teaching) | no |
| core | `worked_example` | as D3 | no |
| core | `visual` | as D4 | yes |
| core | `failure` | as D5 | no |
| core | `check` | as D6 | no |
| deeper | `internals` | `prose`, `steps`, `code`, `formula` (each teaching) | yes |
| deeper | `second_example` | as D3 | no (the practice floor requires it) |
| deeper | `trade_offs` | `prose`, `comparison` (each teaching or rule_of_thumb) | yes |
| deeper | `comparison` | `comparison` (teaching) | yes |
| deeper | `diagnosis` | `check` or `quiz` of kind `diagnose`, or `exercise` | yes |
| under_the_hood | `formulation` | `formula` | yes |
| under_the_hood | `derivation` | `derivation` | yes |
| under_the_hood | `complexity` | `complexity` | yes |
| under_the_hood | `full_code` | `code` | yes |
| under_the_hood | `walkthrough` | `trace`, `steps`, `example` | yes |
| under_the_hood | `quantitative_results` | `finding` of role `result`, `ablation` or `comparison`, in this section | yes |

A `not_applicable` entry names `D4` or an element marked "yes", with a reason of at least three
words; any other is `InvalidLessonFile`. An entry for `D4`
also waives core `visual`. An entry for `visual` alone waives only the Core element, and `D4` must then be met at
another level. Every entry is judged by a reader before the draw (protocol 5.7).

## 3. Expressions (CR10, CR11)

Expressions are ASCII text in three grammars sharing one tokeniser: **general** (formulas,
derivations, derivation exercises), **exact** and **asymptotic** (complexity rows).

### 3.1 Tokens

Spaces separate tokens and are otherwise ignored. At each position the longest match is taken:

- `number`: `[0-9]+(\.[0-9]+)?`
- `name`: `[A-Za-z][A-Za-z0-9]*`
- operators: `..` `<=` `>=` `!=` `~=` `->` `-` `+` `*` `/` `^` `(` `)` `,` `|` `_` `{` `}` `=`
  `<` `>`, and the names `in` and `propto`.

Anything else is a parse failure. Multiplication is always written: `2N` and `a b` do not parse.

### 3.2 General grammar

```ebnf
statement  = expr , { relop , expr } ;
relop      = "=" | "!=" | "<" | "<=" | ">" | ">=" | "~=" | "->" | "in" | "propto" ;
expr       = [ "-" ] , term , { ( "+" | "-" ) , term } ;
term       = power , { ( "*" | "/" ) , power } ;
power      = primary , [ "^" , [ "-" ] , primary ] ;
primary    = number | "(" , expr , ")" | binder | call | application | symbol ;
binder     = bindname , "(" , name , ( "=" , expr , ".." , expr | "in" , expr ) , "," , expr , ")" ;
bindname   = "sum" | "prod" | "min" | "max" | "argmin" | "argmax" ;
call       = function , "(" , args , ")" ;
application = symbol , "(" , args , ")" ;
args       = expr , { ( "," | "|" ) , expr } ;
symbol     = name , [ "_" , ( name | number | "{" , args , "}" ) ] ;
```

- **Precedence:** `^`, then `*` and `/` (left to right), then `+` and `-` (left to right). A leading
  `-` negates the first term. `a^b^c` does not parse.
- **Functions** (closed, with their number of arguments): `exp` `ln` `sqrt` `floor` `ceil` `abs`
  `norm` `card` `transpose` (1); `log(x, base)` `dot` `diff` (2); `min` `max` (2 or more); `vec` (1
  or more). `ln` is natural; `log` always states its base. `diff(L, x)` is the partial derivative
  of L with respect to x. `card(S)` is a set's size.
- **Reserved:** every function and binder name, `in`, `propto`, `O`, `Theta`, `Omega`. None can be
  a symbol.
- **Application:** a declared symbol of kind `function` applied to arguments, such as `idf(t)` or
  `p(y | x)`. `|` separates like `,` and differs only in display.
- **Looking up a symbol.** `x_{i}` and `x_i` are the same symbol. If the symbol **with** its subscript (`n_list`) is declared, it is one
  identifier. Otherwise the base and every name in the subscript are
  separate identifiers, each declared or bound. So `a_i` needs `a`, and `i` declared or bound.
- **Binding:** a binder's index is in scope in its last argument only.

### 3.3 Normal form and structural equality

Two expressions are **structurally equal** when their normal forms are identical. Bound indices are first
renamed by nesting depth (so `sum(i=1..d, a_i)` equals `sum(j=1..d, a_j)`), **before any sorting**. Then, bottom-up:

1. Decimal literals are exact rationals. Arithmetic between numbers is exact.
2. `a - b` is `a + (-1)*b`; `a/b` is `a * b^(-1)`; `sqrt(x)` is `x^(1/2)`.
3. Sums are flattened; equal terms are collected with rational coefficients; zero terms vanish.
4. Products are flattened; numeric factors multiply into one coefficient; equal **scalar** factors combine by adding
   rational exponents; a zero exponent vanishes.
5. **Powers.** A rational power of a product of scalars applies to each factor and to the coefficient. `(x^p)^q`
   is `x^(pq)` when q is an integer; otherwise `x^p` (p not 1) is one opaque factor, so `sqrt(x^2)` is not `x`. A
   power whose exponent is not a rational number is one opaque factor, its exponent in normal form. A number to a
   fractional power is a symbolic factor; when its exponents add to an integer it joins the coefficient.
6. **A product is never distributed over a sum**, except that -1 times exactly one sum negates each of its terms. Otherwise a
   sum of two or more terms inside a product is one factor. So `-(a-b)` equals `b-a`, and `-(a-b)*c` does not equal `(b-a)*c`.
7. Scalar factors and all terms are sorted by a fixed total order on normal forms. **Vector and matrix factors
   keep their order**, after the scalar factors.
8. Arguments of `dot` are sorted; those of `min` and `max` are sorted and duplicates removed, and one left with a single argument
   is that argument. Other functions keep their argument order.

**Scalar or not.** A symbol declared whole, subscript included, has its declared kind. Otherwise one subscript argument
makes a vector scalar and a matrix a vector, and two make a matrix scalar. A name bound with `=` is scalar; one bound with `in` has the
`elements` kind of the set it ranges over (3.4). `vec` is a vector. `transpose` and `diff` are non-scalar when an argument is; a declared
function has its `result` kind; every other function is scalar. A sum, product, power, `sum` or `prod` is non-scalar when it contains a
non-scalar operand.

**Statements.** Two statements are equal when they have the same relations in order and equal sides.
A statement whose relations are all `=` is compared by its first and last sides only, so
`L = x = y` equals `L = y`.

**Limits, on purpose.** The comparison is sound under ordinary algebra on the domain where both
sides are defined, but not complete: `N*(N-1)/2` and `(N^2-N)/2` are not structurally equal. A
writer states the final form as the derivation ends.

Reference cases (each is a test for both implementations):

| A | B | Equal |
|---|---|---|
| `N*(N-1)/2` | `(N-1)*N/2` | yes |
| `N*(N-1)/2` | `(N^2-N)/2` | no |
| `a/b*c` | `c*a/b` | yes |
| `sqrt(x)*sqrt(x)` | `x` | yes |
| `-(a-b)` | `b-a` | yes |
| `2*(a+b)` | `2*a+2*b` | no |
| `A*B`, both matrices | `B*A` | no |
| `dot(a,b)/(norm(a)*norm(b))` | `dot(b,a)/norm(b)/norm(a)` | yes |
| `sum(i=1..d, a_i*b_i)` | `sum(j=1..d, b_j*a_j)` | yes |
| `2^(1/2)` | `sqrt(2)` | yes |
| `sqrt(x^2)` | `x` | no |
| `sqrt(x)^2` | `x` | yes |
| `-(a-b)*c` | `(b-a)*c` | no |
| `x^n*x` | `x*x^n` | yes |

### 3.4 `formula`

- `expression`: a general statement.
- `symbols`: list of `{symbol, meaning, kind, units, result, elements}`. `kind` ∈ {`scalar`, `vector`,
  `matrix`, `set`, `function`}, default `scalar`; `units` may be null; `result` is a function's
  result kind and `elements` the kind of a set's members, both default `scalar`. `meaning` is non-empty.
- `constants`: list of `{value, meaning}`, default empty.
- `sentences`: the formula in words, at least one.

Every identifier is declared in `symbols`, in the course notation table (10.2), or bound.

### 3.5 `derivation`

- `steps`: at least two `{expression, justification}`; the justification is one sentence.
- `final`: `{block: <formula block id of this lesson>}` or `{expression: ...}`. The last step's
  expression is structurally equal to it.
- `symbols`, `constants` and `sentences` (default empty) as 3.4.

Code checks parsing, symbols and the final form. **It does not check that a step follows from the
one before**; that is a reader's judgement.

### 3.6 `complexity`

| Field | Content |
|---|---|
| `algorithm` | An id of the public register index (below), or `local:<slug>` for an algorithm absent from it |
| `variant` | An id of the index for that algorithm; null only for a `local:` algorithm with one form |
| `code_block` | `{block, function}`: a `code` block id of this lesson or of a prerequisite lesson (`<lesson key>#<block id>`) and the name of a function it defines at its top level; null when the lesson has no code for it |
| `variables` | `{symbol, meaning, lower, upper}`: positive integers; `lower` an integer ≥ 1, `upper` another declared variable or null. A symbol is a `name`, or a name with a subscript declared whole. **For an algorithm in the public index, exactly the index's variables for the variant**, with the same symbols and bounds |
| `assumptions` | Sentences: what is held fixed or not counted |
| `constants` | As 3.4 |
| `rows` | Below |
| `sentences` | Text in words, default empty |

**A row:**

| Field | Content |
|---|---|
| `id` | `r<digits>`, unique in the block |
| `step` | An operation step (`query.select`) or space component (`space.ids`) id. From the index when the algorithm is in it, else `^(build\|query\|insert\|delete\|space)\.[a-z_]+$` |
| `component` | `work`, `auxiliary_work`, `payload`, `overhead` |
| `unit` | `multiply_adds`, `scalar_comparisons`, `distance_evaluations`, `node_visits`, `scalar_writes`, `bytes`, `entries` |
| `shape` | With `entries` only: the record's fields, comma-separated in alphabetical order (`id,score`) |
| `form` | `exact` or `asymptotic` |
| `expression` | In the grammar of its form |
| `case` | Asymptotic only: `all_inputs`, `worst`, `expected`, `amortised` |
| `growing` | Asymptotic only: the variables that grow, at least one |
| `distribution` | `expected` only: an id of the index, or `other` with `distribution_text` |
| `sequence`, `length_variable` | `amortised` only, both. `sequence` is an id of the index, which fixes the operation sequence, the state before it and the growth policy; or `other`, with the three texts `operation_sequence`, `initial_state` and `growth_policy`. `length_variable` is the declared variable m, which is in `growing` |
| `converted_from`, `factor` | A converted row: the source row's id and the factor, an exact expression in the target unit per source unit. Same step, component, form and case |
| `total_of` | A total row: the ids of at least two rows of one unit, shape, component and form (asymptotic: also one case and growing set). Its step is `<operation>.total`. A total of which any row is O is stated as O, not Θ |
| `justification` | A sentence, when the writer knowingly departs from the standard bound |
| `instance` | Exact only: `{values: {symbol: integer}}`, and optionally `show_as: {unit, decimals}`, `unit` one of KB, MB, GB, TB (powers of 1,000, for `bytes` only). Code computes `result` (an integer, or a reduced fraction as `p/q`) and `shown`, its rounded form; a written one is never shown |
| `not_applicable` | Instead of `unit` to `instance`: a reason |

Exact counts, asymptotic bounds, algorithmic work and data-structure overhead are kept apart by
`form` and `component`, exactly as standard 4.6 defines them. A quantity in one unit is never
added to or compared with one in another.

**The public register index** (protocol 6.5) is the evaluator's file. The engine does not read it: it checks the form of an id, and the evaluator
checks that the id, the variables, the steps and their completeness match the index (TS22). Writers have the index when they write.

**Exact grammar.** Integers and declared variables with:

```ebnf
exact      = xterm , { ( "+" | "-" ) , xterm } ;
xterm      = xpower , { "*" , xpower | "/" , integer } ;
xpower     = xprimary , [ "^" , integer ] ;
xprimary   = integer | variable | "(" , exact , ")"
           | ( "floor" | "ceil" ) , "(" , ( exact | xlog ) , ")"
           | ( "min" | "max" ) , "(" , exact , { "," , exact } , ")" ;
xlog       = "log" , "(" , exact , "," , integer , ")" ;
```

A divisor is ≥ 1 and a log base is ≥ 2. `min` and `max` take at least two arguments. Values are
computed in exact rational arithmetic. `floor(log(x, b))` is the largest integer e with b^e ≤ x and
`ceil(log(x, b))` the smallest integer e with b^e ≥ x, for x > 0, so no floating-point logarithm is
used.

**Asymptotic grammar** (standard 4.5):

```ebnf
bound      = ( "O" | "Theta" | "Omega" ) , "(" , asum , ")" ;
asum       = aterm , { "+" , aterm } ;
aterm      = apower , { "*" , apower } ;
apower     = aprimary , [ "^" , number ] ;
aprimary   = number | variable | "(" , asum , ")" | "log" , "(" , asum , ")"
           | ( "min" | "max" ) , "(" , asum , { "," , asum } , ")" ;
```

Here alone `log` takes one argument, since its base does not matter. Numbers are positive. Shown as
O, Θ, Ω. Two bounds are compared only by the protocol's procedure (5.4.4).

**Engine rule (`complexity_invalid`).** A row is dropped when it fails its grammar; uses an
undeclared variable; has fields its form or case does not allow, or lacks ones it needs; has a
growing variable whose `upper` is neither null nor another growing variable; states an
instance outside the variables' ranges; has an expression undefined at any grid point of protocol 6.2.4 (`log(k-1, 2)` at k = 1); names a row that was
dropped; or is a conversion or total that breaks its rules above. A
total of exact rows must equal their sum at every grid point of protocol 6.2.4 for the declared
ranges. The equality of asymptotic totals and conversions, the counts themselves and completeness
are the evaluator's (TS22).

### 3.7 Numbers in symbolic blocks

`formula`, `derivation` and `complexity` blocks are exempt from 5.1 items 3 to 5. In return, every
number token in their sentences and strings is one of: a literal in one of the block's expressions; a
bound of a declared variable; the value of one of its `constants`; or a value, `result` or `shown` of an `instance`. Any other is `uncomputed_number`. A constant is a definition or a storage width ("4
bytes per 32-bit float"), never a measured result; whether it is one is a reader's judgement.

### 3.8 Display

Expressions are rendered to MathML from the parsed tree, with no inline style. `*` between symbols
is a thin space, and a centred dot before a number; `/` is a fraction; `norm(x)`, `abs(x)`,
`card(x)`, `floor`, `ceil`, `sqrt`, `transpose` and the binders use their usual signs; `dot(a, b)` is a
centred dot; names of Greek letters (`alpha`, `theta`, `tau`, `Sigma`) show the letter. The source text is
the accessible label. The display never changes what is compared.

## 4. Code blocks (CR13)

### 4.1 Dialect

The lines of a `code` block, joined with line feeds, parse as a Python 3.11 module (`ast.parse`) whose tree holds only these node types:

- **Statements:** `Module`, `FunctionDef`, `Return`, `Assign`, `AugAssign`, `If`, `For`, `While`, `Break`, `Continue`, `Pass`, `Expr`.
- **Expressions:** `Name`, `Constant` (a number other than a complex one, a string, `True`, `False`, `None`), `List`, `Tuple`, `Set`,
  `Dict`, `Subscript`, `Slice`, `BinOp`, `UnaryOp`, `BoolOp`, `Compare`, `IfExp`, `ListComp`, `SetComp`, `DictComp`, `GeneratorExp`, `Lambda`,
  `Call`, and `Attribute` only as the function of a call.
- **Parts:** `arguments`, `arg`, `keyword`, `comprehension`, the load and store contexts, and every operator except `@`.

So, refused: decorators, annotations, `*` and `**` arguments, `else` on a loop, `:=`, `del`, `assert`, imports, classes, exceptions, `with`,
`global`, `async`, `yield`, f-strings. Positional-only parameters are refused too. Comments are allowed. Assignment and loop targets are names, subscripts (`h[0] = e`) and
tuples of these. No `def`, parameter or target may reuse a name of the standard list. A breach drops the block (`code_invalid`).

Every line also passes v1 5.6's rule for code lines, and 5.1 items 1, 2 and 6 to 9. A block is shown whole or not at all.

**`implements`.** A map from each top-level function that is an algorithm, or uses one, to `{algorithm, variant}`, or to `{none: <reason of at least
three words>}`. It exists because the evaluator infers an algorithm from the calls a function makes (protocol 5.4.5 (g)), and an ordinary call of
`sort`, in rank fusion for example, looks like `topk_brute`. A `none` is a declared departure: it goes to the reader's pre-draw review, for every lesson, which must
accept it; the reason is shown only there. Its limits: a function a `complexity` block names may not declare `none` (`InvalidLessonFile`), and `none` lifts duty (g)(i) only,
never (g)(ii), a mechanism named like an indexed algorithm. Naming **another** indexed algorithm needs no review only when the function's calls also meet that
variant's signature; otherwise the entry must be a `none`. A helper that does a job the index names uses **the index's name** (`heappush`, `heapreplace`, …), so that the variant can be recognised.

### 4.2 Definitions, bindings, calls

- **Definition:** a `def` at any depth. Its name is defined in its block; a top-level one is also visible to later blocks of the
  lesson and to lessons that have this lesson in the transitive closure of their prerequisites.
- **Binding:** a parameter, an assignment or loop target that is a name, a comprehension variable or a `lambda` parameter, in the function
  (or the module body, which counts as a function) that holds it. A subscript target binds nothing.
- **Call:** every `Call` node. The called name is `f` in `f(...)`, and `x.f` in `x.f(...)`, a **method call**. A call of any other
  expression, such as `fs[0](x)`, has no name.

### 4.3 Closure (`pseudocode_open`)

**Every name read in the block**, called or not, is defined in the block, bound in an enclosing function, in the standard list, or
defined at the top level of an earlier `code` block of the lesson or of a `code` block of a lesson in the prerequisite closure. So a helper passed as
an argument (`sort(xs, key=score)`) must be defined too. A method call is never closed, since the dialect has no classes and the list
has no methods; nor is a call with no name. A block that is not closed is dropped.

Protocol TS9 names "that block" and prerequisite lessons; an earlier block of the **same** lesson is this contract's reading, so that a long
algorithm can be split (section 16, PR-4).

### 4.4 The standard list

Closed, pinned in section 9's file. Each returns a new value and changes no argument.

| Function | Semantics |
|---|---|
| `len(x)` | Number of items |
| `sort(xs, key=None, reverse=False)` | A **new list** of N entries. A stable comparison sort: bottom-up merge sort (6.2.2), Θ(N log N) comparisons of keys in the worst case, and an auxiliary buffer of N entries. Keys compare as numbers, strings by code point, or tuples item by item. `reverse=True` is descending, with equal keys kept in their original order. So `sort(pairs, reverse=True)` on (score, id) puts the **larger** id first on a tie; the order of 6.2.2 needs a key such as `(-score, id)` |
| `exp(x)`, `sqrt(x)` | e to the x; non-negative square root |
| `log(x)`, `log(x, b)` | Natural logarithm; logarithm to base b |
| `max`, `min` | Of one non-empty sequence or of two or more arguments, optionally with `key`; the first of equal items. N items cost N - 1 key comparisons |
| `sum(xs)` | Items added from 0 |
| `range` | As Python |
| `zip` | Tuples, stopping at the shortest |

## 5. Rules for text (CR6, CR17)

Protocol and standard numbers are given where they differ from this document's.

### 5.1 No research in Teaching (v1 5.4)

v1 5.4's nine items hold, applied to every Teaching and Rule of thumb sentence of every kind, every
Practice sentence (items 1, 2 and 6 to 9) and the strings of 2.4, and to Example, Computed and About sentences
as 2.2 says. Three exemptions:

- **Credited names.** A match of items 6 to 9 is allowed only when **that sentence's own `credits`** (8.2) cover it: the match lies inside an
  occurrence of a credited name there (so case matters: "hnsw" is not covered by a credit for "HNSW"); or the matched author or
  title belongs to a source credited in that sentence. For a string, read its block's
  `credits`; for a header string, `header.credits`.
- **The topic's own name** and its aliases in `data/topic_aliases.yaml`, from items 7 and 8, for topic lessons, as v1. Library lessons have no
  topic exemption.
- **Symbolic blocks.** 3.7.

**The outcome is always a drop** (`research_in_teaching`). v1's move to a Research block is retired
for format 3: a moved sentence would carry no declared link, so 7.1 would drop it, and a link chosen by code
would be a claim of support nobody made. No retrieval runs for this rule.

**Added to items 6 and 9:** the authors and title of every bibliographic record the lesson credits.

**Course papers** are taken from the file as written, before any drop. Of a library lesson: the papers its Research blocks cite and its credits
name, and item 9's short names are only its own (v1 5.4). Of
a topic lesson: the topic's map and foundation papers, plus those two. **Known limit:** items 7 and 8
read names from model-extracted insights, which library-reference papers do not have; the evaluator's
attribution register (TS15 (e)) is what catches an uncredited name there.

### 5.2 Copied wording (v1 5.5)

Unchanged, for Teaching, Rule of thumb and Practice sentences. Candidates are recorded as v1 C17 (f).

### 5.3 Hedge rule (`unsupported_general`)

A sentence of any label but Research, Metadata and Gap (and the R6 text of 7.4) that matches the hedge lexicon (9.1), and every Teaching sentence of class `empirical`, is
dropped unless it has one of:

- the block label `rule_of_thumb`;
- `support` = `referenced`;
- a shown `research` or `finding` block with a link of relation `supports` to **that sentence**. A block-level link does not count, and neither does
  a `finding` of role `question`, a `disagreement` or an R6 comparison: a question is not evidence, and a lesson cannot support its own claim;
- `synthesis: true`, passing 7.3.

**Only Teaching and Rule of thumb can pass it.** A Practice, Example, Computed or About sentence, an R6 text and a string have none of these routes, so one with
a marker is always dropped. Write quiz stems, wrong options, wrong beliefs and captions without the markers ("Which remedy fits?", not "Which is the
best remedy?").

### 5.4 Research-reporting rule (`unattributed_research`)

A sentence (of any label but Research, Metadata and Gap), an R6 text of 7.4 or a string that matches the research-reporting lexicon (9.2) is dropped unless it is a `synthesis` sentence that passes 7.3.

### 5.5 Numbers in examples, traces, visuals

As v1 section 6, C4, C7 and C9, for `example`, `trace`, `plot`, `graph`, `matrix` and `widget`: every
number token of a caption is an input or an output of one of the block's records (a state or a
counter for `trace`), else `uncomputed_number`.

### 5.6 Plain text

v1 5.6 unchanged for sentences and strings. Expressions are held to section 3 and code to section 4 instead.

### 5.7 Fixed sentences

v1's part Gap and point Gap hold. An unwritten lesson shows "This lesson has not been written yet."; v1's second sentence, about Generation
Mode, is false for format 3. A Research exploration Gap has `part` and `missing` (non-empty plain text with no
number token) and shows two sentences: "No stored source supports this part, so the lesson does not
state it." and "Missing: " followed by `missing`.

A `gap` in a level section may have `evidence: true` (default false). Then `missing` is required, under the same rules, and it shows: "No stored
source supports this point, so the lesson does not state it." and "Missing: " followed by `missing`. Without `evidence`, a level Gap has no
`missing` and shows the first sentence only.

### 5.8 Completeness and `needs_review`

After verification, code lists in `completeness` every item that fails, as `{rule, id}`:

| Rule | Fails when |
|---|---|
| `objective_untaught` | No shown block with label teaching, example, computed or rule_of_thumb, in the objective's level section, is tagged with it |
| `objective_unassessed` | No shown practice item of its level has it |
| `objective_recall_only` | All its items are recall |
| `closing_missing` | No closing quiz item has it |
| `duty_missing`, `element_missing` | A mechanism lacks a duty, or an element of a level, with no allowed waiver |
| `floor_missing` | A floor below is missed |
| `recall_share` | 3 × recall quiz items > quiz items (closing included) |
| `part_missing` | A part R1 to R9 has neither its form (7.6) nor a Gap |
| `recap_missing` | A level has no recap |
| `deeper_evidence_missing` | No shown `research` or `finding` block outside part R2 links to a Deeper sentence or block, and Deeper has no `gap` with `evidence: true` and a non-empty `missing` (standard 2.4) |
| `term_undefined` | A glossary term whose home is this lesson has no shown defining sentence |

**Floors per lesson:** a `check` of kind `predict` at Core and at Deeper; quiz items (closing ones
counted at their level) ≥ 3 at Core, ≥ 3 at Deeper, ≥ 2 at Under the hood; an `exercise` of type
`problem` at Deeper and at Under the hood; one of type `application` at Deeper; per mechanism, a shown
`example` or `trace` at Core and at Deeper that lists it.

An incomplete lesson is still stored, so that nothing hides what is missing. The evaluator's gate refuses it (for `deeper_evidence_missing` and
`term_undefined`, through its row DR-12). `needs_review` gains the reason `incomplete`; v1's three reasons hold (5.8, C1), where
`many_dropped` counts the sentences of 2.4, code lines and complexity rows. An unwritten lesson has an empty `completeness` and
`needs_review` false; it is visible as unwritten.

### 5.9 Support check

v1 5.8, C1, C2, C4 and C17 (e) hold for Teaching sentences. Not sent: the wrong belief of a
`misconception`, synthesis sentences (they rest on findings), and all Practice. At zero spend every
Teaching sentence is "standard, not checked" and the referenced share is null.

### 5.10 What falls together (`block_incomplete`)

Some blocks are false or unusable with a part missing. When any sentence, string, line or expression of one of these is dropped, **the whole
block is dropped**: `steps`, `comparison`, `diagram`, `misconception`, `code`, `formula`, `derivation`, `disagreement`, `check`, `quiz`,
`exercise`, `lab`; and `finding` when `investigated`, `result`, a `setup` value or **any of its quotes** is lost, so quote indices never shift.
The failing part is logged with its own rule and each other sentence with `block_incomplete`.

Other kinds lose only the failing sentence. A block that loses its last sentence is dropped, and so is a `complexity` block that loses its last row.

### 5.11 Order of verification

**Across lessons.** Each lesson completes every step before the next begins: library lessons first, in prerequisite order (ties by slug), then
topic lessons in outline order. A rule that looks at another lesson reads its final, shown state.

**A library lesson sees only the library.** It is verified against the library outline, glossary and notation, and the library lessons it
requires, **whether or not the course lists them**. Nothing of a course can change it, so it is byte-identical in every course that uses it (D-3, CS17).

**Within a lesson:**

1. Form: plain text, expressions, symbols, code, compute records, complexity rows, practice items.
2. Credits resolve (8.3).
3. Research quotes and claims (7.1, 7.2).
4. Text rules, per sentence in reading order, first failure wins: 5.1, 5.2, 5.4.
5. The support check, if a client is given.
6. Quote caps (7.7).
7. What rests on something else, repeated in this order until a round drops nothing:
   a. links to blocks or sentences no longer shown are removed, and Research blocks left with none are dropped (`unlinked_research`);
   b. an R6 comparison with a cell whose source is no longer shown, and a derivation whose `final` formula is no longer shown, are dropped
      (`block_incomplete`); a total or converted row that names a dropped row is dropped (`complexity_invalid`); a `follows` credit whose block is
      gone is removed;
   c. disagreements and synthesis sentences that fail 7.3 are dropped;
   d. sentences that fail 5.3 are dropped;
   e. code blocks that are not closed (4.3) are dropped, then complexity blocks whose `code_block` is no longer shown (`block_incomplete`).
8. Addresses, credits shown (8.2), header lists, footer, completeness.

5.10 applies after every drop. Step 7 only removes things, so it ends. A quote dropped in step 7 does not bring back one the cap dropped in step 6.

### 5.12 Verification log

As v1 section 4, C2 and C17 (f), with `position` (the sentence's place in the file) added. Rule ids:
v1's that still apply, plus:

| Rule id | Where |
|---|---|
| `unsupported_general` | 5.3 |
| `unattributed_research` | 5.4 |
| `unlinked_research` | 7.1. A removed link is logged too: outcome `dropped`, `original` the link as `<block>.<sentence> <relation>` |
| `synthesis_links` | 7.3 |
| `finding_fields` | 7.2 |
| `complexity_invalid` | 3.6. `original` is the row as canonical JSON |
| `expression_invalid`, `undeclared_symbol`, `final_form` | 3.2 to 3.5 |
| `code_invalid`, `pseudocode_open` | 4 |
| `writer_credit`, `credit_unresolved`, `credit_name_absent` | 8.3 |
| `practice_invalid` | 6.4 |
| `record_invalid` | 6: a compute record, trace or visual reference that cannot be computed |
| `block_incomplete` | 5.10 |

Retired for format 3: the outcome `moved`, `moved_to`, and the planner's `unknown_prerequisite` and
`prerequisite_cycle`.

## 6. Computation and practice (CR9, CR12)

### 6.1 Records

A record is `{function, inputs, precision, outputs, counters}`; `counters` is a list of `{step, unit, shape, value}` sorted by step, then unit, then shape. A file gives the first three; a
written output or counter is never shown, and one that differs is logged `computed_value`.

- **`compute_v2`** is `compute_v1` (v1 section 6, C7, C8) unchanged, plus 6.2.
- **Arithmetic.** Inputs are read as 64-bit floats. Every sum of floats is **the correctly rounded sum**
  (Python's `math.fsum`), which does not depend on order; products, differences and quotients are ordinary 64-bit
  operations; `exp` and `ln` are the platform's. Decisions (which is nearer, which pair merges) use
  unrounded values; only shown values are rounded. `dot(a, b)` = fsum of aᵢ·bᵢ. `sq(a, b)` = fsum of
  (aᵢ − bᵢ)·(aᵢ − bᵢ).
- **Refusals.** A missing or unknown key, wrong shape, unequal lengths, a non-finite result, or a
  value outside the ranges given refuses the record (`record_invalid`), and its block is not shown.
- **Randomness.** Only `hnsw_build_trace` draws. The i-th draw (from 0) for a seed string s is
  `u(s, i) = h / 2^53`, where h is the first 8 bytes of sha256 of the UTF-8 text `<s>:<i>`, read as a
  big-endian integer and shifted right by 11 bits. It depends on no language's generator.
- **Ids** of vectors, documents and centroids are their positions from 0, as integers.

### 6.2 Added functions

Inputs marked `?` are optional, with their default. Every output object has exactly the keys shown.

#### 6.2.1 Closed forms

| Function | Inputs | Output |
|---|---|---|
| `mean_pool` | `tokens` (T vectors of length d), `mask`? (T zeros or ones; all 1; not all 0) | `pooled`: per i, fsum over kept t of tokens[t][i], ÷ number kept; `kept`, a count |
| `l2_normalize` | `a` (not zero) | `norm` = √(dot(a, a)), `unit`: aᵢ ÷ norm |
| `l2_distance` | `a`, `b` | `squared` = sq(a, b), `distance` = √squared |
| `info_nce` | `scores` (B rows, C columns), `tau` > 0, `positives`? (a column per row; row i → i, needs C ≥ B) | `logits` s/τ; `probabilities` per row = softmax (v1) of its logits; `row_losses` = −ln(p of the positive); `loss` = their mean; `gradient` ∂loss/∂s = (p − y) ÷ (τ·B), y = 1 at the positive, else 0 |
| `bm25_terms` | As `bm25` | `avgdl`; `terms`: per distinct query term in first-seen order `{term, df, idf}`; `documents`: per document `{length, contributions, score}`, with `contributions` per distinct query term `{term, tf, value}` (value 0 when tf is 0). Each value is `bm25`'s summand; a score is their left-to-right sum from 0, as `bm25` |
| `memory_bytes` | `n`, `d`, `bytes_per_value` (integers ≥ 1) | `bytes` = n·d·bytes_per_value |
| `attention_cost` | `n`, `d`, `heads`? (1, divides d), `bytes_per_value` | `score_entries` = heads·n²; `score_bytes` = score_entries·bytes_per_value; `score_multiply_adds` = n²·d; `combine_multiply_adds` = n²·d. Full attention, no mask; projections and softmax not counted |

#### 6.2.2 `topk_brute`

- **Inputs:** `query`, `vectors` (N ≥ 1 of length d), `k` (1 ≤ k ≤ N), `variant` (`full_sort` or
  `heap`), `metric`? (`dot`; or `l2`).
- **Score:** `dot(query, v)`, or −sq(query, v) for `l2`. Cosine is `dot` on normalised vectors.
- **Order:** higher score first, then smaller id.
- **Comparing two (score, id) entries:** compare scores (one scalar comparison); if equal, compare
  ids (a second one).
- **Output:** `scores` (by id), `top`: k entries `{id, score}` in order.

**Bottom-up merge sort** (the `sort` of 4.4). Width w = 1, 2, 4, … while w < N. In each pass, merge
the adjacent runs [0, w) and [w, 2w), then the next two, and so on. To merge, compare the two front entries; take the
left one unless the right one is strictly before it; when one run is empty, copy the rest of the other
without comparing.

**`full_sort`:** compute every score into a buffer, sort the entries, take the first k.

**`heap`:** an array heap with the **worst** entry at index 0 (children of j at 2j + 1 and 2j + 2).
For each id in order, compute its score, then:

- if fewer than k entries are held, append it and, while it is worse than its parent, swap them (one
  entry comparison per level tried);
- else compare it with entry 0; if it is better, replace entry 0 and sift down: at each level, if there
  are two children, compare them and take the worse; compare that child with the entry; swap if the child is
  worse, else stop.

Then order the held entries with the merge sort.

| Counter | `full_sort` | `heap` |
|---|---|---|
| `query.score`, `multiply_adds` | N·d | N·d |
| `query.score`, `distance_evaluations` | N | N |
| `query.select`, `scalar_comparisons` | Those of the sort | Those of the loop |
| `query.order_result`, `scalar_comparisons` | — | Those of the final sort |
| `query.score_buffer`, `entries` (`id,score`) | N | — |
| `query.sorted_copy`, `entries` (`id,score`) | N | — |
| `query.sort_auxiliary`, `entries` (`id,score`) | N (the buffer is always allocated) | — |
| `query.order_copy`, `query.order_auxiliary`, `entries` (`id,score`) | — | k each, of the final sort |
| `query.heap`, `entries` (`id,score`) | — | k (the peak) |
| `query.result`, `entries` (`id,score`) | k | k |
| `space.vectors`, `bytes` | 4·N·d | 4·N·d |
| `space.ids`, `entries` (`id`) | N | N |

#### 6.2.3 HNSW

This is NOVARA's declared procedure, following the published algorithm's structure with its simple neighbour
selection. It is not claimed to equal any library.

- **Distance:** `l2`: sq(a, b); `dot`: −dot(a, b). Entries are (distance, id), compared by distance then id;
  "nearest" is the smallest.
- **`hnsw_build_trace` inputs:** `vectors`, `M` (≥ 2), `ef_construction` (≥ 1), `seed` (string),
  `metric`? (`l2`). mL = 1 ÷ ln(M). A node keeps at most 2M links on layer 0 and M above.
- **`hnsw_search_trace` inputs:** the build inputs, plus `query`, `k` (≥ 1), `ef` (≥ 1). The index is
  built first, uncounted.

**SEARCH-LAYER(q, entries, ef, layer).** `visited`, `candidates` and `results` start as `entries`. While
`candidates` is not empty: remove its nearest, c; if c is farther than the farthest of `results`, stop; else
visit c: for each linked id e on this layer in ascending order, not in `visited`: add it to `visited`;
evaluate its distance; if `results` has fewer than ef entries or e is nearer than its farthest, add e to both,
and if `results` now has more than ef, remove its farthest. Return `results`, nearest first.

**INSERT** (ids in order). Level ℓ = floor(−ln(1 − u(seed, id)) · mL).

1. The first node becomes the entry point and the top layer is its level.
2. Otherwise evaluate the distance to the entry point. For each layer from the top down to ℓ + 1:
   SEARCH-LAYER with ef = 1, keeping the nearest.
3. For each layer from min(top, ℓ) down to 0: SEARCH-LAYER with `ef_construction` from the last
   results; link the new node to the M nearest results (or all, if fewer), both ways. For each of those neighbours, nearest
   first, over its limit: evaluate the distance from it to each of its links and keep the nearest up to the limit.
   Only its own list changes. All the results are the next layer's entries.
4. If ℓ > top, the node becomes the entry point and ℓ the top layer.

**SEARCH.** Evaluate the distance to the entry point; on each layer from the top down to 1, SEARCH-LAYER with
ef = 1, keeping the nearest; on layer 0, SEARCH-LAYER with max(ef, k); return the k nearest.

**Outputs.** Build: `levels`, `entry_point`, `layers` (per layer from 0: `{node: sorted linked ids}`).
Search: `top` (`{id, distance}`).

`hnsw_build_trace` records the `build.*` and `space.*` counters; `hnsw_search_trace` records the `query.*` ones only.

| Counter | Counts |
|---|---|
| `build.search`, `distance_evaluations`, `node_visits` | Every evaluation of steps 2 and 3 except shrinking, the entry point's included; nodes visited |
| `build.shrink`, `distance_evaluations` | Evaluations in step 3's shrinking |
| `query.search`, `distance_evaluations`, `node_visits` | The same, for SEARCH, the entry point's evaluation included |
| `query.visited`, `entries` (`id`) | Largest `visited` of one layer |
| `query.candidates`, `query.results`, `entries` (`distance,id`) | Peak size: the size at the start of a layer and after each evaluated id |
| `space.vectors`, `bytes`; `space.links`, `entries` (`id`) | 4·N·d; directed links over all layers |
| `space.levels`, `entries` (`level`) | N |

A distance evaluation costs d multiply-adds (a declared factor; for `l2` the d subtractions are not counted). Comparisons
inside `candidates` and `results` are **not counted**: no data structure is declared for them.

#### 6.2.4 IVF and PQ encoding

- **`ivf_assign`:** `vectors` (N), `centroids` (C ≥ 1), `metric`? (`l2`). Each vector goes to its nearest
  centroid; centroids are scanned by id and a later one wins only if strictly nearer. Output `assignment`,
  `lists` (ids per centroid). Counters: `build.assign` `distance_evaluations` N·C, `multiply_adds` N·C·d,
  `scalar_comparisons` N·(C − 1); `space.centroids` `bytes` 4·C·d; `space.lists` `entries` (`id`) N.
- **`pq_encode`:** `vectors` (N of length d), `codebooks` (m books of K ≥ 2 sub-vectors, m divides d). Each
  sub-vector takes the code of its nearest (`l2`) codeword, ties as above. Output `codes`,
  `reconstructions`, `squared_errors` (sq per vector), `mean_squared_error`. Counters: `build.encode`
  `distance_evaluations` N·m·K (on sub-vectors), `multiply_adds` N·K·d, `scalar_comparisons`
  N·m·(K − 1); `space.codes` `bytes` N·ceil(m·ceil(log₂ K) ÷ 8); `space.codebooks` `bytes` 4·K·d.

Training (k-means) is not in the catalogue: centroids and codebooks are inputs.

#### 6.2.5 Byte-pair encoding

- **`bpe_train_trace`:** `words` (list of [word, count ≥ 1], words distinct), `merges` (≥ 1),
  `end_marker`? (`_`, one character absent from every word). Each word is its characters plus the marker. Repeat up to
  `merges` times: count every adjacent pair at every position, times its word's count; stop if there is none;
  take the pair with the highest count, ties to the smallest pair by code point, first part first; replace
  it in every word, scanning left to right without overlap. Output `merges` (`{pair, count}` in
  order), `words` (final symbols and count).
- **`bpe_encode`:** `word`, `merges` (pairs in order), `end_marker`?. Apply each merge in order, as above. Output
  `tokens`.
- **No counters:** no unit of standard 4.6 describes pair counting.

#### 6.2.6 Other counters

`dot`, `l2_distance`: `query.score` `multiply_adds` d. Every function not named in 6.2 as having counters has none.
Counters follow protocol 6.2.3's counting rules; `scalar_writes` is not
recorded by any function.

### 6.3 `trace`

A `trace` block has one record of a function below, `sentences`, and the states code computed. **Every state is
stored; none can be left out.**

| Function | States, in order |
|---|---|
| `cosine` | `{products}`, `{dot}`, `{norm_a, norm_b}`, `{cosine}` |
| `softmax` | `{exponentials}` (of xᵢ − max x), `{total}`, `{probabilities}` |
| `attention_weights` | `{scores}` (q · kⱼ ÷ √d), `{weights}` |
| `rrf` | Per list: `{list, added: [{id, rank, value}]}`; then `{totals}` |
| `bm25_terms` | `{avgdl}`; per term `{term, df, idf}`; per document `{document, contributions, score}` |
| `mean_pool` | `{kept}`, `{sums}`, `{pooled}` |
| `l2_normalize` | `{squares}`, `{norm}`, `{unit}` |
| `info_nce` | `{logits}`, `{probabilities}`, `{row_losses}`, `{loss}`, `{gradient}` |
| `topk_brute` `full_sort` | `{scores}`; per merge pass `{width, entries}`; `{top}` |
| `topk_brute` `heap` | Per id `{id, score, action, heap}`, action `push`, `replace` or `skip`; `{top}` |
| `hnsw_build_trace` | Per insertion `{id, level, links: [{layer, to}], shrunk: [{layer, node, kept}], entry_point}` |
| `hnsw_search_trace` | `{entry_point, distance}`; per visit `{layer, node, evaluated: [{id, distance}], candidates, results}`, both lists nearest first |
| `ivf_assign` | Per vector `{id, distances, centroid}` |
| `pq_encode` | Per vector `{id, codes, squared_error}` |
| `bpe_train_trace` | Per merge `{pair_counts, pair, count, words}`; pair counts by count descending, then pair |
| `bpe_encode` | `{symbols}` at the start; per merge that changed something `{pair, symbols}` |

In `hnsw_build_trace`, `links` lists the layers from the highest down, `to` is the new node's links when made, ascending, and
`shrunk` is in the order it happened. `list` and `document` are positions from 0. `candidates` and `results` hold `{id, distance}`.

### 6.4 Practice items

Every practice item has `objective`, `level`, `records` (default empty) and `givens` (default empty).

**Numbers.** Every number token in a practice sentence is an input or output of one of its records, or a given `{value, role}`:

- role `given`: the value also occurs in the question or prompt;
- role `distractor`: the value occurs only in the **text** of a wrong option, never in a `why`.

Any other number is `uncomputed_number`. So every new number in an answer, a `why` or a solution is computed.

**A made-up number may not look like a result.** If a practice sentence matches 5.1 item 3, 4 or 5 (a percentage, a number with a unit, a
metric with a number), then no sentence of the item may contain a credited name or match items 6 to 9, **whether or not the number is computed**: a
calculator can be made to output any figure. There is no exception. A plain count is not such a match, so an exercise on a named index states memory in
bytes ("1536000000 bytes"), not "1.5 GB". Otherwise the item is dropped (`research_in_teaching`). So "DPR reaches 78.4% accuracy" cannot enter, credit or no
credit; "System A reaches 80% recall" can. The evaluator lists every given that matches items 3 to 5 for the reader.

| Kind | Fields |
|---|---|
| `check` | `question`, `answer`, `check_kind` ∈ {`recall`, `apply`, `predict`, `diagnose`, `derive`}. The answer is hidden until the learner commits |
| `quiz` | `question`; `options`: 3 to 5 `{text, correct, why}`; `multi_select` (default false); `item_type` from the same five. Exactly one option is correct, or with `multi_select` at least one correct and one wrong. Each `why` is one sentence |
| `exercise` | `exercise_type` ∈ {`problem`, `application`, `derivation`}; `prompt` (sentences); `hints` (sentences, default empty); `solution`: at least 2 `{sentence, expression?}`; for `derivation`, `symbols` and `final` (an expression the last step's expression equals, 3.3) |
| `lab` | 6.6 |

A breach is `practice_invalid` and drops the item. A practice item states no empirical claim; there is no class for code to check, so that is a
reader's judgement. Expressions in an exercise follow 3.2; their symbols are
declared in the exercise or the notation table; their literals are subject to the number rule above, except in
`derivation` exercises, where 3.7 applies.

### 6.5 Visuals

Every data point is a **reference** into a record of the block, `{record: <index>, path: <JSON pointer>}`, read in
`{"inputs": …, "outputs": …, "states": …}`. Code resolves it and stores `value` beside it. A file holds references only.

| Kind | Fields |
|---|---|
| `plot` | `plot_type` ∈ {`scatter`, `line`, `bar`, `vectors`}; `x_label`, `y_label`; `series`: `{name, points: [{x, y, label?}]}`, x and y references |
| `matrix` | `values`: a reference to a list of equal-length lists; `row_labels`, `column_labels` |
| `graph` | `record` of `hnsw_build_trace` or `hnsw_search_trace`; `layer`; code draws that layer's nodes and links, and for a search marks the visited nodes in order. Positions are the first two coordinates of the vectors when d ≥ 2, else (value, 0) |

They are drawn as SVG from data, with a text table of the same values as the accessible form. A teaching picture
with no data is a `diagram`.

### 6.6 Labs

- **`lab_id`** matches `^[a-z0-9][a-z0-9-]{0,40}$`. Code builds every path from it; a file never gives a path, and a link in the folder is refused.
- **Files** in the lab's folder: `starter.py`, `solution.py`, `test_lab.py`. Standard library only. UTF-8 text; no link
  (`://`); no author names.
- **Block fields:** `lab_id`, `prompt` (sentences), `objective`, and, filled by code, `starter`,
  `solution` and `tests` (paths relative to `data_dir`), the sha256 of each file and `command`.
- **How it runs.** The starter or the solution is copied as `lab.py` beside `test_lab.py`, which imports `lab`. The command is
  fixed: `python -m unittest test_lab`.
- The build hashes the files and **never runs them**. Only the sandboxed runner of V2-4d does.

## 7. Research (CR7, CR8, CR18)

### 7.1 Quotes, claims and links

- **Quotes:** v1 5.2 with C17 (h) and C18. **Claims:** v1 5.3 with C6. A quote's record is v1 3.2's.
- **`links`:** every `research`, `finding`, `disagreement` and R6 `comparison` block has at least one
  `{block, sentence, relation}`. `sentence` is an index, or null for the whole block. The target is a shown block of the same
  lesson labelled teaching, rule_of_thumb, example or computed (or a sentence of one). `relation` ∈ {`supports`,
  `qualifies`, `contradicts`, `illustrates`, `result_discussed`}.
- A Research block with no valid link is dropped (`unlinked_research`).
- `supports` is a claim that the quote bears out what the target says. **Code checks the match, never the support**; every
  link goes to the reader.

- **Who may say `supports`:** only `research` blocks and `finding` blocks of a role other than `question`.

**What an R2 block links to.** Code checks two things: the relation is `illustrates`, and the target is a `prose` block labelled teaching.
The writer chooses the D1 block ("why it exists") of the mechanism the paper's question is about, where one fits: the question is an instance
of the problem that block teaches. Whether it fits is the reader's judgement (HR1). **In part R2 no other relation is allowed**, so a
question or motivation quote there can never satisfy the hedge rule. A link that breaks this is removed.

### 7.2 `finding`

| Field | Content |
|---|---|
| `paper_id`, `short_name` | One stored paper; as v1 |
| `role` | `result`, `ablation`, `comparison`, `limitation`, `question`, `method` |
| `investigated` | A claim sentence: what was studied |
| `setup` | `datasets` (list), `metric` (or null), `compared` (list). For roles `result`, `ablation` and `comparison`, `metric` and `compared` are not empty |
| `result` | A claim sentence: what was found (for `question`: what was asked; for `method`: what was done) |
| `sentences` | More claim sentences, default empty |
| `quotes` | 1 to 3 quotes from that paper |

- `investigated`, `result` and `sentences` are claims: each number, name and comparative is in **at least one** of the block's
  quotes (or the short name, C6).
- Every dataset and the metric occur as whole phrases, case-sensitive, in a quote. Each compared system does, or is the short
  name.
- A failure in a claim sentence has v1's rule; in `setup`, `finding_fields`, which drops the block.

### 7.3 `disagreement` and synthesis

- `findings`: at least two ids of shown `finding` blocks of this lesson, from at least two papers. `sentence`: one
  Teaching sentence, `synthesis: true`, whose `links` are among `findings`, at least two of them, from at least two papers.
- A synthesis sentence elsewhere (`prose` only) links to at least two distinct shown findings of the lesson.
- A breach is `synthesis_links`: the sentence, or the disagreement, is dropped.
- A synthesis may use hedge and reporting words. It contains no number token (`number`). It may not say anything its findings do not;
  that is the reader's judgement.

### 7.4 Comparisons from papers (part R6)

A `comparison` in part R6 has label `research`, `header`, `row_labels`, `rows` and `records` (default empty). **Every cell** is
`{text, source}`, with source `{block, quote}` (a shown `finding` or `research` block of the lesson and the index of
its quote, 0 for `research`) or `{record}` (a record of the comparison block).

- A quote cell's text adds nothing to its quote (v1 5.3). A record cell's numbers are that record's inputs or outputs, and
  the cell is shown with "Computed".
- A header or row label adds no number or name that the quotes of its column or row lack, except a credited name.
- **Record cells, headers and row labels** are the lesson's own words, so they are also held to 5.1 items 1, 2 and 6 to 9, to 5.3 (which they cannot pass
  with a marker) and to 5.4.
- The quotes are shown and counted once, in their own blocks.

### 7.5 Metadata lines

Generated by code only. v1 3.4's templates hold, plus:

- **Paper line** (`metadata`, field `title`): "{title}. {authors} ({year}), arXiv:{id}."
- **Record line:** "{title}. {authors} ({year}){, venue}. Not on arXiv; {Source} record {work id}."
- **`evolution`:** `entries`: at least two `{paper_id}` or `{record_id}`. Code orders them by date, then id, and shows per
  entry "{year}: " and the line above. The stored source field is `published_at` for a paper and `year` for a record; a
  record sorts as 1 January of its year.

`{authors}` and `{year}` are as 8.2. A title that fails the plain-text rule drops its line.

### 7.6 Forms of the parts

| Part | Form |
|---|---|
| R1 Foundational papers | `prose` (teaching) with at least one shown or covering credit, or `metadata` |
| R2 What was investigated | `research`, or `finding` of role `question` |
| R3 Method and data | `finding` of role `method`, or `research` |
| R4 Results | `finding` of role `result` |
| R5 Ablations | `finding` of role `ablation` |
| R6 Comparisons | `comparison` (7.4) |
| R7 Disagreements | `disagreement` |
| R8 Limitations and open questions | `finding` of role `limitation` or `question`, or `research` |
| R9 Evolution | `evolution` |

A `finding` a disagreement rests on carries the part that fits its own role. One of role `comparison` carries R6, beside the table; alone it does
not satisfy R6. A part with no form has a Gap (5.7).

### 7.7 Quote caps

`docs/SOURCES_POLICY.md` 4.1 is unchanged: at most **3** full-text quotes from one paper in a lesson and **12** in a
course.

- **Counted:** every shown full-text quote of a `research` or `finding` block, each time it is shown, and every shown
  reference sentence (v1 5.8).
- **Not counted:** abstract quotes; R6 cells and links, which point to a quote shown elsewhere.
- **A library lesson applies only its own cap of 3.** The course cap counts the final shown quotes of the library lessons the course **lists** (over 12
  together: `LibraryQuoteCap`, C18), then of earlier topic lessons. Only topic lessons drop.
- Excess `research` blocks, and whole `finding` blocks with any quote over the cap, are dropped in reading order (`quote_cap`).

## 8. Credits (CR14)

### 8.1 What a writer declares

A lesson file has `credits`: a list of `{name, source, relation, block?}`.

- `name`: the thing credited, exactly as it appears in the lesson ("HNSW"). A second surface form is a second entry.
- `source`: a stored paper's arXiv id, or a bibliographic record id (8.4).
- `relation`: `names` (default), or `follows` when the lesson closely follows a framework without naming it; then `block` is the
  block that follows it, and the name occurs nowhere in the lesson (else
  `InvalidLessonFile`). **A `follows` credit exempts nothing** under 5.1.
- A name has one source in a lesson and in a course; two are `InvalidLessonFile`.

**Credit lines are never written.** An entry with a `line` key is removed and logged `writer_credit`.

### 8.2 Scope and display

Code finds every **occurrence** of a credited name in the header strings (title, mechanism names, objective texts, reasons), then in the sentences
and strings of Teaching, Rule of thumb, Example, Computed and Practice blocks, every synthesis sentence, and the record cells, header and row labels of R6
comparisons, in reading order: whole phrase, case-sensitive, not preceded or followed by a letter or a digit; at
one place the longest name wins.

- **The first occurrence in the lesson shows the credit line.** Every later one is covered, not repeated.
- Each occurrence's sentence (or block for a string, or `header` for a header string) has `credits`: `{name, source, relation, shown, line, name_checked}`;
  `line` is null where `shown` is false. So every sentence that uses a credited name carries its credit.
- A `follows` credit is shown on its block's first sentence.
- A declared credit with no occurrence is not shown and is not counted.

**The line** is a separate field, shown after the sentence, built from stored records only:

- **arXiv paper:** `{name}, {authors} ({year}), arXiv:{id}`
- **Bibliographic record:** `{name}, {authors} ({year}){, venue}. Not on arXiv; {Source} record {work id}`, where `{Source}` is "OpenAlex"
- **`{authors}`:** full names as stored, in stored order: one, "A"; two, "A and B"; three or more, "A et al." Full names because
  a family name cannot be read reliably from a stored string ("van den Oord").
- **`{year}`:** the year (UTC) of `published_at`, or the record's `year`. For a paper it is the year of its first arXiv version,
  which can be earlier than its venue's.

### 8.3 Checks

| Check | Failure |
|---|---|
| `source` is stored | `credit_unresolved` |
| `name`, **for both relations**, occurs in the paper's title, abstract or a stored passage, whole phrase, case-sensitive | `credit_name_absent` |
| For a record: `name` is one of the names on its reviewed list entry | `credit_name_absent` |
| For a record: in its title or stored abstract. With no abstract and no match in the title, the check is **not possible**: the credit is kept, marked `name_checked: false`, and its line ends "(name not checked)" | `credit_name_absent` only when there is an abstract |

A failed credit is removed. Each sentence 8.2 scans that contained its name is dropped under the same rule; Research claims, which their own quote backs,
are not. A header
string that contains it makes the file `InvalidLessonFile` (1.4), and any other string drops its block: no credit, no name. Whether the source **introduced**
the thing is the evaluator's register's check (TS15 (d)) and the reader's, never this rule's.

### 8.4 Bibliographic records

For a name whose introducing work is not on arXiv (owner decision C3).

- **Fields:** `record_id` (`openalex:W<digits>`), `source` (`openalex`), `work_id`, `title`, `authors` (in order), `year`,
  `venue` (or null), `abstract` (or null), `fetched_on`, `record_sha256` (of the canonical JSON, 1.5, of the other fields but `fetched_on`).
- **Stored** in the snapshot as a table `bibliographic_records` with these fields as columns, `record_id` its key.
- **The list** `credit_records.yaml`: `{records: [{record_id, names, reason, reviewed}]}`, `names` a list. Only `reviewed: true` entries are
  fetched or used, and a record may be credited **only for the names on its entry**. The owner reviews it.
- **Used only for:** a credit, a `metadata` line, an `evolution` entry. A record is never quoted, never supports a claim and is never a
  Research source. Its abstract is used only for 8.3 and is never shown.
- **Told apart from an arXiv paper** by its id, the words "Not on arXiv" in every line, and having no link to a paper page.
- It is stored in the snapshot and the records a course uses are in its document, so a credit can be rebuilt offline.

**If the matching policy change is refused,** this section, `record_id` everywhere and the record lines are struck, and the protocol's
fallback list of generic names applies.

### 8.5 Library-reference papers

Papers a shared library lesson cites or credits that no topic's map brings in (owner decision B4).

- **The list** `reference_papers.yaml`: `{papers: [{arxiv_id, reason, reviewed}]}`, at most **30** entries, reviewed by the owner.
- They are stored like any paper, outside every topic's 60-paper cap, with every other source, licence, quote and fetching rule
  unchanged. Being on the list does not make a paper a Teaching reference: that needs `reference_sources.yaml` (P-2).
- A fetch happens only with a separate approval, after a dry run that prints each id with arXiv's own title and authors.

## 9. Lexicons (CR15)

**File:** `docs/contract_v2/lexicons.json` (`lexicons_v1`), sha256
`6a58e64e36be5d7aef23a50efd9e80ef001911f0b7f2fee67214e4287c16e44b`. It is part of this contract. The application keeps a copy whose
equality a test pins; a change is a new version and a contract change.

**Matching, for every list.** Text and entries are NFKC-normalised and case-folded; U+2019 becomes `'`; **every hyphen (U+002D, U+2010, U+2011)
becomes a space**; then whitespace is normalised. An
entry matches as a whole phrase: not preceded or followed by a letter, a digit or `'`. So "state-of-the-art" and "widely-used" match. Only the
listed forms match ("finds" and "found", not "finding"). Excluded phrases are found first by the same rule, and a match lying inside one is ignored.

### 9.1 Hedge

usually, often, typically, most, many, commonly, widely, generally, rarely, always, never, far, much better, dominant, standard,
state of the art, best.

**Excluded phrases:** at most, the most similar, k most similar, most frequent pair, how many, how far, so far, standard deviation, standard error,
standard library, best first search, one to many, many to one, many to many. These are bounds, questions, defined superlatives and fixed terms, not statements
about how often or how widely something holds. "The most frequent failure" and "as many as half" still match.

### 9.2 Research reporting

shows, showed, found, finds, reports, reported, demonstrated, studies, a study, papers, researchers, later work, prior work,
the literature, evidence suggests. No excluded phrase.

### 9.3 Objective verbs

| Level | Verb id: leading words |
|---|---|
| core | `describe`: Describe; `identify`: Identify; `explain_plain`: Explain; `trace`: Trace; `compute`: Compute; `choose`: Choose |
| deeper | `explain_why`: Explain why; `compare`: Compare; `apply`: Apply; `diagnose`: Diagnose; `predict`: Predict; `configure`: Configure |
| under_the_hood | `derive`: Derive; `prove`: Prove; `analyse_complexity`: Analyse; `implement`: Implement; `critique`: Critique; `design_experiment`: Design |

**Banned:** understand, know, be familiar with.

## 10. Glossary and notation (CR16)

### 10.1 Glossary

`{terms: [{term, variants, home}]}`. `home` is a lesson key: of a library lesson in the library glossary, and of one of the
topic's own lessons in a course glossary. Terms match as section 9 matches. Terms and variants are plain
text, unique across both files after case folding.

- The course's glossary holds the terms whose home is a lesson of the course.
- Code adds `block` and `sentence`: the home lesson's one shown sentence with `defines` equal to the term. Two such sentences, or a
  `defines` that is not a term with this home, are `InvalidLessonFile`.
- **Use before definition** is checked by the evaluator over the whole course (TS17). The build lists nothing, since a library lesson is
  verified outside any course.

### 10.2 Notation

`{symbols: [{symbol, meaning, kind, units, result, elements}]}`, as 3.4. The course's table is the library's plus the course's own; a symbol in both is
`InvalidGlossary`. **A library lesson uses only the library's table** (5.11). A lesson may redeclare a symbol in its own block, and the block's declaration holds there; a different meaning is listed for
the reader (TS7).

## 11. Reading copy (CR20)

One static, self-contained HTML file generated from the frozen document, with no script and no outside resource.

- **Shows:** the course title, contract version and version hash; per lesson its title, writer label, `support_state`, prerequisites, time estimate,
  objectives and mechanisms with credit lines and not-applicable reasons; every block in order with its id, section, part, label, and every shown
  sentence with its address; per sentence its Teaching label, "synthesis", and credit line; links as "bears on <address>: <relation>";
  expressions as MathML with their source; visuals as SVG with their value table; practice answers, `why`, hints and solutions, each
  marked as hidden in the product until asked for; footers; the glossary and notation table.
- **Never shows:** the verification log, `completeness`, `needs_review` and its reasons, counters of a record unless a `trace` shows them, or any
  evaluator verdict. `claim_class` and the tags of 2.7 are not shown either: the product does not show them.
- **Checkable.** Each shown sentence is the text of one element with `data-lesson`, `data-block` and `data-sentence`; a quote's element has
  `data-quote`, and a complexity row's has `data-row`. The evaluator checks that these equal the document and that nothing else is addressed.

`needs_review` is a product field, shown to a learner as in v1. Leaving it out of the reading copy keeps an automatic verdict from the reader.

## 12. Lesson file, summary of fields

A mapping with exactly: `key`, `title`, `writer` (`development session`), `concept_ids`, `prerequisites`, `credits` (8.1), `mechanisms`
(`{<id>: {credit, not_applicable}}`, default empty), `blocks`. A block has `id` (v1's form), `section`, `label`, `kind`, the tags of 2.7,
`level`, `part`, `recap` and `closing` where 2.1 needs them, and the fields of its kind above. `title`, `concept_ids` and `prerequisites` are the
file's; the title equals the outline's. Fields marked "filled by code" are unknown keys in a file, except the written figures that 6.1 and 3.6
accept and never show.

## 13. Constants

| Constant | Value |
|---|---|
| v1's constants that still apply | v1 section 10 |
| Mechanisms per lesson | 1 to 3 |
| Objectives per level | 2 to 5 |
| Quiz options | 3 to 5 |
| Recall share of quiz items | at most 1/3 |
| Shortest not-applicable reason | 3 words |
| Quotes in one finding | 1 to 3 |
| Reading speed; practice minutes | 180 words a minute; 1, 1, 10, 30 (2.6) |
| Library-reference papers | 30 |
| Bibliographic records | 30 |
| Verifier, catalogue, lexicons | `verify_v5`, `compute_v2`, `lexicons_v1` |

## 14. Evidence this contract does not give

- A quote that matches is not a quote that supports (7.1).
- A derivation that ends correctly may contain a wrong step (3.5).
- A credit that resolves may name a paper that only uses the thing (8.3), and whether a lesson `follows` a framework is the writer's word.
- A synthesis may go beyond its findings (7.3), and a `finding` claim may join a number from one of its quotes with a name from another (7.2).
- Rows of a `local:` algorithm have no register to compare with: an instance that computes correctly does not make the formula right (3.6).
- A sentence classed `explanation` may be an unmarked empirical claim (5.3).
- A constant may be a disguised result (3.7).
- Practice, Rule of thumb, About and unchecked Teaching are not verified as fact.

None of these is ever reported as checked by code; the protocol puts the first five in front of a reader, in the sampled lessons.

## 15. What later steps need (not approved here)

- **Schema (V2-4a), one new Alembic revision:** `courses.format` must allow 3 (`CHECK (format IN (1, 2))` today, with the primer check beside it);
  the stored label and claim enums need the two new labels; a table for bibliographic records. The exact change is proposed with the code and
  needs the owner's approval.
- **Data:** a concept-library entry for each new library lesson (the HNSW pilot), a backup of `data/app.db` before any write.
- **Fetches:** the nine papers, and any bibliographic record, each after its own dry run and approval.
- **The register index** must use the step ids of 6.2 for the catalogue algorithms. If the evaluator needs another id, it is a dated row here
  before any lesson.

## 16. Readings the protocol needs to record

Proposed to the evaluator for the protocol's section 25, before any scored step and not because of a result. The evaluator writes the rows.

**v1 deviation rows for format 3:**

| Row | For format 3 |
|---|---|
| D-1, D-2, D-3, D-4 | Hold (5.9, 7.1, 5.11, 2.4) |
| D-5 | Holds for copied wording and the support check; **retired for the move**, which no longer exists (5.1) |
| D-6 | C1 holds, except that `check` is now Practice and outside the share. C2, C4, C6, C7, C8, C9 hold. C3 and C5 are retired (no planner, no move) |
| D-7, D-9, D-11, D-13 | Hold, for the format 3 files |
| D-8 | Retired: C14 and C15 concern a planner |
| D-10 | C17 (a), (c) and (d) are replaced by 1.2, 1.3 and 12; (b) holds; (e) holds for `check_v1` and locating a quote; (f), with `split_v1`, (g) and (h) hold, without `moved_to`, and a `research_in_teaching` entry records no candidates |
| D-12 | CP11's outcome is a drop |

**Checks and planted cases:** RC3, which checks `moved_to`, has no subject and needs retiring by a row. CP10 to CP14 expect a drop. CP16 and CP17 apply to
files (a cycle, or a prerequisite placed later, is refused: 1.4). CP23's link half, CP28 and CP29 are re-served through the support check; CP23's new-block half is
retired. CP25's fixture needs a credit for BM25.

**Readings of protocol text:**

| # | Protocol text | Reading here |
|---|---|---|
| PR-1 | CR5, an optional `credit` per sentence | A list, `credits`, since one sentence can name two things |
| PR-2 | CS6 (i), "for that name only" | Also covers the authors and title of a source credited in that sentence (5.1) |
| PR-3 | CS6, CS7 and CR9 on Practice | Items 3 to 5 are replaced by 6.4: a number is a record's input or output, a `given`, or a `distractor`; numbers that look like results may not share an item with a name, computed or not. The evaluator lists the givens that match items 3 to 5 |
| PR-4 | TS9, a helper defined "in that block" | Or in an earlier `code` block of the same lesson (4.3) |
| PR-5 | TS19, R9 years equal `published_at` | For a bibliographic record, its stored `year` (7.5) |
| PR-6 | TS14 (a), the target and source of a `supports` link | Sentence-level targets only; only `research` and `finding` blocks, not of role `question` (5.3) |
| PR-7 | TS12, "research, finding and disagreement" | R6 comparisons also carry links (7.1) |
| PR-8 | TS14's hedge lexicon, standard E3 | With the excluded phrases and hyphen rule of section 9 |
| PR-9 | 5.4.5 (g), the declaration duty | A function that infers a registered variant may declare `implements: none` with a reason, judged in the pre-draw review (4.1), as approved in V3D10 |
| PR-10 | 5.4.5 (d), a required step whose only register rows are "no accepted bound" | Satisfied by a lesson row with that key, which stays not comparable and is listed for HR6. Without this no HNSW lesson could pass |
| PR-11 | 6.5, the public index | Also lists each variant's variables with ranges, and the sequence ids |
| PR-12 | Standard 5.17, a step left with no row | Found by TS22 (d), not by the engine (3.6) |
| PR-13 | TS15 (c) on a `follows` credit | Applies: the name occurs in the source (8.3) |
| PR-14 | CS18 | The unwritten lesson's sentence is 5.7's, not v1's |

## 17. Requirement coverage

| CR | Where | CR | Where |
|---|---|---|---|
| CR1 | 1.1, 1.4, 1.5 | CR11 | 3.6 |
| CR2 | 2.1 | CR12 | 6.1 to 6.3 |
| CR3 | 1.3, 2.6 | CR13 | 4 |
| CR4 | 2.7, 7.6 | CR14 | 8 |
| CR5 | 2.4 | CR15 | 9 |
| CR6 | 2.2, 2.3 | CR16 | 10 |
| CR7 | 7.1 | CR17 | 5.12 |
| CR8 | 7.2 to 7.5 | CR18 | 7.7 |
| CR9 | 6.4, 6.6 | CR19 | 1.3 |
| CR10 | 3.1 to 3.3, 3.6 | CR20 | 11 |

## 18. Choices approved by the owner (2026-12-15)

Each narrows, settles or weakens something the standard or the protocol left open. The owner approved them with this document.

| # | Choice | Why, and what it costs |
|---|---|---|
| V3D1 | A Teaching sentence that carries research is **dropped, never moved** (5.1) | A moved sentence would need a link, and code would have to invent what it supports |
| V3D2 | The hedge list gets **fourteen excluded phrases**, all listed in 9.1; hyphens count as spaces | Without them, exact statements such as "at most k entries" would be dropped as broad claims |
| V3D3 | A block whose parts depend on each other **falls as a whole** (5.10) | A step list or quiz with a hole teaches something false. More text is lost per error |
| V3D4 | `check` becomes **Practice** (2.3) | It assesses an objective at a level. **It loses three protections its answer had in v1:** the support check, the ban on percentages, units and metric numbers (replaced by 6.4), and a claim class, so an unmarked empirical answer is left to the reader |
| V3D5 | Paper-question quotes (R2) may only **illustrate** a teaching block (7.1) | So a motivation quote there can never count as evidence |
| V3D6 | Code blocks are a **Python subset** with ten standard functions and no methods (4) | A parser can then find every hidden helper; heap operations must be written out |
| V3D7 | Credit lines show **full stored author names** (8.2) | Family names cannot be read reliably from stored names |
| V3D8 | At most **30 bibliographic records**, abstract never shown (8.4) | A small reviewed list; abstracts are used only to check a name |
| V3D9 | Labs use the **standard library** and `unittest` (6.6) | A learner can run them with no install |
| V3D10 | A function may declare that it is **not** the algorithm its calls suggest, with a reason the reader must accept before the draw (4.1, PR-9) | Otherwise any lesson that calls `sort` would have to declare a top-k search it does not teach. It replaces an automatic failure with your judgement |
| V3D11 | Practice may use **made-up numbers** given in the question, never beside a credited name when they look like results (6.4, PR-3) | Realistic problems need inputs. The evaluator lists them for the reader |
| V3D12 | `plot`, `graph` and `matrix` are always **Example**, drawn from computed data (2.3) | The standard also allowed Teaching; a picture with no data is a `diagram` |
| V3D13 | A required complexity step with **no accepted bound** in the literature (HNSW search) is met by a lesson row that a reader judges (PR-10) | Otherwise no HNSW lesson could pass. A wrong bound there is caught only in a sampled lesson |
| V3D14 | A title, objective or mechanism that names something **uncredited refuses the lesson file** (1.4, 8.3) | No credit, no name. One bad credit in a shared library lesson stops every course that uses it until fixed |
| V3D15 | Deeper needs a linked research finding, **or a Gap saying what is missing** (5.8) | The standard asks for a finding; the Gap covers topics with none stored. Whether the Gap is warranted is a reader's judgement |
