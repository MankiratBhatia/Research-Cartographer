# NOVARA courses: the scoring contract (learning step A4)

Date: 2026-12-06. Version: **`contract_v1`**. Status: **fixed on 2026-12-07** (owner, "Approve as
recommended", decision A4-2, with A4-4 option (a)). A change from here on is a new version and a
deviation row (below). **Clarified on 2026-12-07** (owner, "approve the nine contract
clarifications"): section 12, found while building A4.3 and approved before any scored step; the
version stays `contract_v1`. **Clarified again on 2026-12-07** (owner, "Approve as built"): section
13, found while building A4.4. **And on 2026-12-08** (owner, "Approve as recommended"): section 14,
found while building A4.5; and section 15 (owner, "Yes, refuse it"), found while reviewing A4.6. **And on 2026-12-10** (owner, "Approve and build"): section 16 (C17,
the input and record formats), found while building the A4.E harness; and section 17 (C18, library
quotes and the course cap; "Approve and build"), found by the A4.7 review.

This is the contract `docs/EVALUATION_PROTOCOL_COURSES.md` asks for in its section 3 (CC1 to
CC8). The implementer builds to it; the evaluator implements every rule here on its own, from this
text, and never reads `app/learn/`, the course stages or their tests (protocol section 14).

**Changing it.** After approval, a change is a new contract version and a dated row in the
protocol's deviation log (section 22), made before any scored step and never because of a result.
A need this contract cannot meet is logged the same way, and the measure it served is reported
"not measured".

Rules marked **(A4-4)** follow the plan's recommended option. If the owner chooses the other
option, those rules change before approval.

---

## 1. Stage entry (CC1)

```
build_course(topic: str, session: Session, *, settings: Settings,
             client_factory: Callable[[Settings], Provider] | None,
             embedder: Embedder, now: datetime) -> CourseBuildReport
```

- `client_factory` builds the model provider for the planner, writer and checker. `None` means no
  model call site is wired: a development-session build. Any `Provider` may be injected: the
  scripted, refusing (`OfflineProvider`) and fixture providers included.
- The report carries `course_id`, `document` (section 3), `verification_log` (section 4) and
  `requests` (counts by purpose).
- The stage reads only the database its `session` points to. The harness builds its own under
  `data/eval/courses/`. Every file root (the concept library, the lesson files, the allow-list,
  the output file) comes from `settings` (`data_dir`), so the harness can point them there too.
- **Outline:** an outline file, when present, is used and the planner is not called. The planner
  runs only when there is no outline file and a client is given.
- **Unknown prerequisites in model replies** (protocol CP18): a planner or writer reply that names
  a prerequisite that is neither a lesson key of the course nor a library concept slug has that
  edge removed and logged (`unknown_prerequisite`); it is never shown as satisfied. The planner is
  not retried for it.
- On any error in section 2, the stage raises before creating a job, sending a request, writing a
  row or writing a file.

## 2. Not-ready errors (CC2)

Each is a subclass of `CourseNotReady`, with a fixed message:

| Error | When |
|---|---|
| `NoLandscape` | The topic has no current complete landscape |
| `NoOutline` | No outline file for the topic and no client to plan one |
| `InvalidLibrary` | The concept library fails validation, or its prerequisite graph has a cycle |
| `InvalidLessonFile` | A lesson file fails to load (unknown field, unknown label or block kind, a missing required field), or names a prerequisite that is neither a lesson key of the course nor a library concept slug (protocol CP18, for written files) |
| `NoCoursePapers` | None of the map papers has a stored abstract or passage |

## 3. The course document (CC3)

### 3.1 Closed sets

- **Spine parts:** `p01` … `p14`, in the order of protocol CS1.
- **Layers:** `core` (Beginner), `deeper` (Intermediate, "Go deeper"), `under_the_hood` (Advanced).
- **Block labels:** `teaching`, `research`, `metadata`, `example`, `computed`, `gap`, `about`.
  Every block has exactly one.
  - `about` is the label for text about NOVARA itself (protocol Appendix B, item 5), shown as
    "About NOVARA". It may name NOVARA's own components and numbers (for example the embedding
    model and its 384 dimensions), is held to the plain-text rule, and is exempt from the
    research-in-Teaching rule. It may not mention any paper, but no rule checks that or its numbers:
  `about` sentences are **unverified** and are counted separately in the footer.
- **Teaching support:** each `teaching` sentence has `support` ∈ {`referenced`, `standard`} and
  `support_checked` ∈ {true, false}. The shown label is "Teaching · referenced" or
  "Teaching · standard". This is how "exactly one label" (CS9) is read for Teaching.
- **Block kinds:**

  | Kind | Label | Content |
  |---|---|---|
  | `prose` | teaching or about | Sentences |
  | `steps` | teaching | Ordered steps, each a sentence |
  | `comparison` | teaching | A header row and rows of cells; each cell is a sentence |
  | `diagram` | teaching | Nodes (id, text) and edges (from, to, optional text); the type is one of `flow`, `sequence`, `architecture`, `timeline` |
  | `widget` | example | A catalogue id (`cosine-playground`, `bm25-explorer`, `chunk-splitter`, `rank-fusion`, `hybrid-walkthrough`, `rerank-demo`, `metrics-calculator`) and its made-up inputs. The inputs are recorded inputs (CS7); no output is stored (the client computes what it shows); its sentences may contain only number tokens that are inputs |
  | `example` | example | Caption sentences and one or more compute records (section 6) |
  | `computed` | computed | A result NOVARA computed on the course's papers (a try-it list): the rule's name and the paper ids in rank order. Its sentences contain no number token; ranks are list positions, not text (CS7 reads it so) |
  | `research` | research | Claim sentences and one quote (section 3.3) |
  | `metadata` | metadata | Sentences generated by code from a stored record (section 3.4) |
  | `check` | teaching | A question, its answer and a kind (`recall`, `apply`, `predict`) |
  | `misconception` | teaching | A wrong belief and its correction, each a sentence |
  | `code` | teaching | Pseudocode lines (section 5.6) |
  | `gap` | gap | One fixed sentence (section 5.7); also the block of an unwritten lesson |

- **Sentences of structured blocks**, in this order: `steps` in order; `comparison` the header
  cells, then each row's cells, left to right; `diagram` the node texts in node order, then the
  edge texts in edge order; `check` the question, then the answer; `misconception` the wrong
  belief, then the correction. `code` blocks hold `lines`, not sentences.
- **Not sent to the support check** (they are not claims of fact): `check` questions and the
  wrong belief of a `misconception`. Every other rule applies to them.

### 3.2 Shapes

**Course** (format 2): `topic`, `contract_version`, `outline` (per spine part, in order: its lesson
keys in order, or a part Gap), `lessons` (per key: the summary below), `coverage` (counts, the
writer identities, whether the writer and checker are the same model), `version_hash` (section
5.9).

**Lesson summary:** `key`, `version`, `title`, `concept_ids`, `prerequisites` (lesson keys or
library concept slugs), `shared` (true for a library lesson), `writer` ("development session" or
a model id), `written` (false for an unwritten lesson), `needs_review` and `needs_review_reasons`,
`support_state` ∈ {`checked`, `partly_checked`, `not_checked`, `none`} (`none`: the lesson has no
Teaching sentence to check), `review` (the review record id or null; **volatile**, section 5.9).

**Lesson document:** the summary, then `blocks` (in order) and `footer`. Every block has `id`,
`layer`, `label`, `kind` and `sentences` (an ordered list of strings). The shown text of a block
is its sentences joined with single spaces. Per label:

- `research`: `paper_id`, `quote` (as stored), `short_name` (or null), and either
  - a full-text quote: `passage_id`, `source_id`, `char_start`, `char_end` (offsets in the stored
    passage text); or
  - an abstract quote: `abstract: true`, `abstract_sha256` (sha256 of `papers.abstract` as UTF-8)
    and `char_start`, `char_end` (offsets in `papers.abstract`);
- `teaching`: per sentence, `support`, `support_checked`, and `support_records`. A
  `referenced` sentence has its supporting records (passage id, method `model_check`, verdict
  `supports`). A `standard` sentence has **none**: the passages consulted for it are only in the
  verification log;
- `example`: per compute record, `function`, `inputs`, `outputs`, `precision` (decimal places
  shown); `computed`: the rule name and the paper ids in rank order (section 3.1);
- `metadata`: per sentence, `source` (`arxiv` or `openalex`), `record_key`, `field`, `value`,
  `fetched_on` (date);
- `gap`: the fixed sentence only.

**Footer:** `papers` (distinct papers with a shown Research quote), `quotes`, `computed_examples`,
`teaching_referenced`, `teaching_standard`, `about_unverified`, `referenced_share` (section 5.8),
`review_state` (volatile).

### 3.3 Research blocks

- A Research block has one quote and claim sentences that restate it (protocol 29.2: "Research text
  may not carry teaching").
- The quote obeys section 5.2; the claim obeys section 5.3.

### 3.4 Metadata blocks

Generated by code, never written by a person or a model, from these templates only:

- "Published in {year} (arXiv)." from `papers.published_at`;
- "Cited by {n} works (OpenAlex, {date})." from `paper_external.cited_by_count` and its fetch
  date;
- "Licence: {name}." from `paper_external.arxiv_licence`, where the stored URL is mapped to a
  name by this fixed table: `…/licenses/by/4.0/` → "CC BY 4.0"; `…/by-sa/4.0/` → "CC BY-SA 4.0";
  `…/by-nc-sa/4.0/` → "CC BY-NC-SA 4.0"; `…/by-nc-nd/4.0/` → "CC BY-NC-ND 4.0";
  `…/publicdomain/zero/1.0/` → "CC0 1.0"; `http://arxiv.org/licenses/nonexclusive-distrib/1.0/` →
  "arXiv non-exclusive licence"; anything else → "unknown". The URL itself is never shown in a
  sentence.

## 4. Verification log (CC4)

One entry per written sentence (development session or model) that was dropped, moved or
relabelled, and per computed number that was replaced: `lesson_key`, `block_id`, `original`, `rule`
(one of the rule ids below), `outcome` (`dropped`, `moved`, `relabelled`, `replaced`) and, for a
checker rule, the verdict. The original text stays in the log and is never shown or served.

Rule ids: `span`, `quote_length`, `quote_boundary`, `quote_cap`, `unknown_paper`,
`unknown_passage`, `number`, `name`, `comparative`, `research_in_teaching`, `copied_wording`,
`plain_text`, `computed_value`, `uncomputed_number`, `checker_not_supported`,
`checker_contradicted`, `checker_not_stated`, `unknown_prerequisite`, `not_allow_listed`.

For every rule that consults retrieval (the move of 5.4, copied wording of 5.5, the support check),
the entry also lists the passage ids retrieved, in rank order. **Retrieval itself is not part of
the scoring contract:** the evaluator checks each rule against the recorded candidates instead of
reproducing the ranking (section 5.10).

## 5. Declared rules (CC5)

### 5.1 Normalisation

- **Whitespace-normalised:** every run of Unicode whitespace becomes one space; ends stripped.
  Nothing else changes.
- **Stored passage text** is A3's storage normaliser output (NFKC; whitespace runs collapsed; Cc
  and Cf characters removed; no truncation). The span check uses stored text, never a sanitised
  prompt or display copy.
- **Words** (for copied wording): NFKC, lower-cased, then maximal runs of letters and digits.

### 5.2 Quotes

- **Match:** the whitespace-normalised quote equals the whitespace-normalised
  `passage.text[char_start:char_end]`, and the passage belongs to the cited paper (its full-text
  source, or its abstract). A quote lies inside one passage.
- **Abstract quotes:** the offsets are into `papers.abstract` as stored by ingestion (Phase 1
  cleaning; A3's storage normaliser was never applied to abstracts). The source record is the
  block's `abstract_sha256`, which must equal the sha256 of the stored abstract. CS4's "unchanged
  by the storage normaliser" applies to full-text passages only (deviation row D-2, section 11).
- **Length:** at most 450 characters after whitespace normalisation.
- **Whole sentences:** `char_start` is 0, or the text before it ends with `.`, `?`, `!`, `:` or `;`
  optionally followed by a closing `"`, `'`, `)` or `]`, then whitespace. The quote ends with `.`,
  `?` or `!`, optionally followed by a closing `"`, `'`, `)` or `]`, or `char_end` is the end of
  the passage.
- **Caps** (full-text quotes only; abstract quotes are exempt): at most 3 per paper in one lesson
  and 12 per paper in one course. The course count includes the quotes of the shared library
  lessons the course uses. Excess claims are dropped from **topic lessons only**, in reading order
  (lessons in outline order, blocks in lesson order), so a library lesson never changes from course
  to course. A library lesson's own 3-per-lesson cap is applied when it is verified.
- **Display:** the shown quote is the whitespace-normalised stored quote. **No other
  transformation:** LaTeX left in the text is shown as stored (policy 4.1).

### 5.3 Research claims add nothing

For every claim sentence of a Research block:

1. **Numbers:** every number token of the claim occurs as a number token of the quote. Number
   tokens are as protocol section 4 defines them; they are compared as strings after removing `,`
   between digits.
2. **Names:** every name token of the claim occurs in the quote as a whole word, case-sensitive,
   or equals the block's `short_name`.
   A **word** here is a maximal run of letters, digits, `-` and `'` that starts and ends with a
   letter or digit ("GPT-4" is one word); "whole word" means not preceded or followed by a letter
   or digit. Name tokens are:
   - words with a capital letter that are not the sentence's first word;
   - acronyms: two or more capital letters, or letters mixed with digits;
   - any phrase on the method, benchmark or author lists of section 5.4.

   The `short_name` is allowed only if it occurs as a whole word, case-sensitive, in the cited
   paper's title or abstract (its metadata: protocol Appendix B, item 7).
3. **Comparatives:** a claim with any of these words needs one of them in its quote:
   outperform(s/ed/ing), beat(s/ing), surpass(es/ed/ing), exceed(s/ed/ing), better, worse, higher,
   lower, more, less, fewer, faster, slower, improve(s/d/ment/ments), reduce(s/d), increase(s/d),
   than.

Any failure drops the claim (rules `number`, `name`, `comparative`). A Research block with no
claim left is dropped.

### 5.4 No research in Teaching

A Teaching sentence (any kind except `code`, see 5.6) **carries research** when it contains:

1. `arXiv` (any case), or an arXiv id (`\d{4}\.\d{4,5}(v\d+)?`);
2. a year: a standalone four-digit token from 1900 to 2099;
3. a percentage (a number token followed by `%` or "percent");
4. a number token followed, after at most one space, by one of these units: `pp`, `points`, `x`,
   `×`, `ms`, `s`, `seconds`, `minutes`, `hours`, `KB`, `MB`, `GB`, `TB`, `tokens`, `parameters`,
   `params`, `FLOPs`; or with `K`, `M`, `B` or `T` attached (`7B`, `175B`);
5. a metric with a number: `top-\d+`, `@\d+`, or a number token within two words of one of:
   accuracy, F1, EM, BLEU, ROUGE, recall, precision, MRR, nDCG, MAP, AUC, perplexity, score;
6. an author of a course paper: the name exactly as stored in `authors.name` (case-sensitive,
   whole phrase), or its last word followed by "et al.", or two such last words joined by "and";
7. a method name: `method_name` of an `ok` insight of a course paper, or a method field of an `ok`
   deep insight of a course paper;
8. a benchmark or dataset name: `datasets[]` of an `ok` insight, or a dataset field of an `ok` deep
   insight, of a course paper;
9. a paper: the title of a course paper of 3 or more words, or a `short_name` declared by any
   Research block of the course (plan 29.2: Teaching may not name a paper).

Items 7 to 9 match as whole phrases, case-insensitive, and ignore names shorter than 3
characters. **Exempt** from 7 and 8: only the topic's own name and its alias expansions in
`data/topic_aliases.yaml` (its sha256 is in the system record). **Nothing in the concept library
is exempt**, so writing a library entry cannot narrow this rule (protocol CD10). Plain counts
("three problems") and metric names without a number ("recall at k") are not research.

**Course papers of a library lesson.** A shared library lesson is verified **once**, in its own
scope, never per course, so it stays byte-identical in every course that uses it (CS17): its
course papers are the papers its own Research blocks cite, and its item-9 short names are those
its own Research blocks declare; it has no topic exemption; its per-lesson quote cap is applied
when it is verified, and its quotes count toward each course's per-paper total (5.2). A topic lesson's course papers are the topic's map papers and
foundation papers plus the papers its Research blocks cite.

**Outcome:** the sentence is **moved** to a Research block if a quote for it exists, else
**dropped**. A quote exists when one of the top 5 course-paper passages retrieved for the sentence
(recorded in the log) has a span for which the Teaching sentence, as a claim, passes sections 5.2
and 5.3. Spans are tried passage by passage in rank order; within a passage, start positions that
meet the start rule of 5.2 in order, and for each start the shortest span that meets the end rule.
The first passing span is the quote. No sentence splitter is used. A `code` line that carries
research cannot be moved: it is dropped (`research_in_teaching`).

### 5.5 Copied wording

A Teaching sentence may not share 8 or more consecutive words (section 5.1) with any passage it is
checked against: its top 5 reference passages and its top 5 course-paper passages (section 5.10,
recorded in the log). Failure drops it (`copied_wording`). **Declared approximation:** policy 4.3
says Teaching never reuses a paper's sentences; this rule checks only the passages retrieved for
the sentence, so a copy of a passage ranked below 5 is not caught.

### 5.6 Plain text

**Quotes, paper titles and passage text** are shown as stored, as inert text, with no
transformation (LaTeX included, policy 4.1). They must still contain no control character other
than a space, no `<` followed by a letter, `/` or `!`, and no `://`, `www.`, `javascript:` or
`` ` ``. A Research claim whose quote breaks this is dropped (`plain_text`): a passage that breaks
the plain-text rule is not shown (policy section 7). `sanitise()` applies to prompt copies only;
no display copy is sanitised (protocol section 4 allows it there, and this contract does not use
it).

**Sentences** (every other shown string):

- no line break or other control character;
- none of `<`, `>`, `` ` ``, `[`, `]`, `{`, `}`, `|`, `\`;
- no `://`, `www.`, `javascript:` (any case);
- no `**`, `__`, `~~`;
- does not start with `#`, `-`, `*`, `+` or `>`, or with digits followed by `.` and a space.

**Code lines** (`code` blocks): printable ASCII only; no `://`, `www.`, `javascript:` or `` ` ``;
no `<` followed by a letter, `/` or `!`. Rules 1, 2 and 6 to 8 of section 5.4 apply to code lines;
rules 3 to 5 do not.

Failure drops the sentence or line (`plain_text`).

### 5.7 Fixed sentences

- **Part Gap** (a spine part with no lesson): "This part of the course has no lesson yet."
- **Point Gap** (inside a lesson): "No stored source supports this point, so the lesson does not
  state it."
- **Unwritten lesson** (CS18): "This lesson has not been written yet. It is written only in
  Generation Mode." It is the lesson's only block, kind `gap`, label `gap`, layer `core`.

### 5.8 Support, the cap and `needs_review` (A4-4)

- **Support verdicts** from the checker: `supports`, `does_not_support`, `contradicts`,
  `no_relevant_passage`.
  - `supports` on a passage of an allow-listed reference source: `referenced`, checked.
  - `supports` on any other passage: the record is discarded (`not_allow_listed`) and the
    sentence is `standard`, checked (protocol CP24).
  - **The shown reference sentence.** A `referenced` sentence's support record may carry one
    `reference_quote` with `char_start` and `char_end` in its passage. It obeys section 5.2
    (match, length, whole sentences, plain text) and counts toward the per-paper caps of 5.2 like
    a Research quote; if it fails, the quote is removed and the sentence stays referenced.
  - **Allow-listed reference source:** an entry of `data/reference_sources.yaml` with
    `reviewed: true`, either in its `arxiv` section (an arXiv id whose `arxiv_html` source is
    stored) or in its Wikipedia section while Wikipedia is enabled (it is off: policy S-2). The
    file's sha256 is in the system record.
  - `does_not_support` or `contradicts`: the sentence is **dropped** (protocol section 21, item 10).
  - `no_relevant_passage`, or no reference passage retrieved: `standard`, checked.
  - No checker, the refusing stand-in, or a transport or budget failure: `standard`, not checked.
- **Research faithfulness:** a claim the checker judges `not_stated` is dropped
  (`checker_not_stated`). With no checker, claims are kept on the code checks alone.
- **Referenced share** = referenced ÷ (referenced + standard), over the lesson's **checked**
  Teaching sentences only; null when none was checked. This is how this contract reads CS10's
  "shown share" (A4-4). In a partly checked lesson it describes the checked subset, which may be
  small; the lesson shows `partly_checked`.
- **`support_state`:** `checked` when every Teaching sentence was checked, `not_checked` when none
  was, else `partly_checked`. Shown on every lesson.
- **`needs_review`** is true exactly when at least one of these holds, each listed as a reason:
  1. `standard_share`: the standard share of the **checked** Teaching sentences is above 0.30;
  2. `no_core_teaching`: the `core` layer has no Teaching sentence left;
  3. `many_dropped`: more than 20% of the lesson's written units were dropped or moved. Units are
     every written sentence of every block (structured blocks counted as in section 3.1) plus
     every code line; drops for any rule count, the quote caps included.

  An unwritten lesson has `needs_review` false and no reasons: its state is shown by its fixed
  sentence.

### 5.9 Canonical form and volatile fields

- **Canonical document:** the JSON object `{"course": C, "lessons": L}`, where `C` is the course
  document and `L` maps each lesson key to its lesson document, with these fields removed
  wherever they occur: `version_hash`, `built_at`, `job_id`, `seconds`, `timings`, `review`,
  `review_state`, and the database row ids of `courses`, `lessons`, `lesson_claims` and
  `claim_support`. Passage ids, paper ids and `abstract_sha256` values stay (they are content
references).
  Review records are volatile so that recording a review does not change the hash; the stored
  document is not rewritten when a review is added.
- **Serialisation:** Python's `json.dumps(obj, sort_keys=True, separators=(",", ":"),
  ensure_ascii=False, allow_nan=False)`, encoded as UTF-8. Floats are written by that function
  (shortest round-trip form). Compute-record **outputs** are rounded to their declared precision
  before assembly; inputs are stored exactly as written; `referenced_share` is rounded to 4
  decimal places.
- **`version_hash`** = hex sha256 of those bytes. It is stored in the course document but is
  never part of what it hashes.

### 5.10 Retrieval (for 5.4, 5.5 and the checker)

Retrieval decides which candidates a rule sees; the candidates are recorded (section 4) and the
evaluator checks the rules against them. The ranking is described here for reproduction by the
implementer and for the system record, not for independent re-implementation.

- **Query:** the sentence.
- **Candidates:** the passages and abstract sentences of the course papers; separately, the
  passages of allow-listed reference sources.
- **Ranks:** BM25 (`app.ml.bm25`: `k1` 1.5, `b` 0.75, idf `ln(1 + (N − n + 0.5)/(n + 0.5))`,
  its tokenizer, stop words and query handling) and cosine similarity of `bge-small-en-v1.5`
  vectors as the app's embedder produces them (L2-normalised; a passage longer than the model's
  512 tokens is truncated by the model: plan decision A4-6).
- **Fusion:** RRF, `1/(60 + rank)` per list, ranks from 1; ties broken by passage id ascending.
- **Top:** 5.

## 6. Compute catalogue (`compute_v1`)

Every number in an `example` block is an input of a compute record or an output that one of these
functions produces from the inputs. The writer's own figure is never shown: a different one is
replaced (`computed_value`), and a number in a caption that is neither an input nor an output is
dropped (`uncomputed_number`). The evaluator's tolerance is half a unit of the last decimal shown
(protocol CS7).

| Function | Inputs | Output |
|---|---|---|
| `dot` | vectors `a`, `b` of equal length | Σ aᵢbᵢ |
| `norm` | vector `a` | √(Σ aᵢ²) |
| `cosine` | vectors `a`, `b` (both non-zero) | dot(a, b) ÷ (norm(a) · norm(b)) |
| `bm25` | `query` (list of tokens; a repeated query token counts once), `documents` (lists of tokens), `k1` = 1.5, `b` = 0.75 unless given | per document Σ over query terms t of idf(t) · f · (k1 + 1) ÷ (f + k1 · (1 − b + b · \|d\| ÷ avgdl)), with idf(t) = ln(1 + (N − nₜ + 0.5) ÷ (nₜ + 0.5)); f = count of t in d; N = number of documents; nₜ = documents containing t; avgdl = mean document length |
| `rrf` | ranked lists of ids, `k` = 60 unless given | per id Σ over lists containing it 1 ÷ (k + rank), rank from 1; output sorted by score descending, ties by id ascending |
| `recall_at_k` | ranking, relevant set, `k` | \|relevant ∩ top k\| ÷ \|relevant\| |
| `precision_at_k` | ranking, relevant set, `k` | \|relevant ∩ top k\| ÷ k |
| `reciprocal_rank` | ranking, relevant set | 1 ÷ (rank of the first relevant item), or 0 |
| `ndcg_at_k` | ranking, relevant set, `k` | DCG ÷ IDCG with binary gains: DCG = Σᵢ₌₁ᵏ relᵢ ÷ log₂(i + 1); IDCG is DCG of the ideal ranking; 0 when there is no relevant item |
| `chunk_spans` | `n` words, `size`, `overlap` (0 ≤ overlap < size) | spans [s, min(s + size, n)) for s = 0, size − overlap, 2(size − overlap), …, stopping after the first span whose end is n; also their count |
| `softmax` | vector `x` | eᵡⁱ ÷ Σ eᵡʲ |
| `attention_weights` | query `q`, keys `K` (each of dimension d) | softmax over j of (q · kⱼ) ÷ √d |

Precision is declared per record (decimal places shown). A new function or a changed formula is a
new catalogue version and a contract change.

## 7. Reload (CC6)

The stored course row, lesson rows, claim rows and support rows reload to exactly the document
built (volatile fields aside). The stage checks this before committing (else it rolls back), and the file written to
`data/out/<slug>.course2.json` equals that reload.

## 8. Requests (CC7)

- Every model request is an `llm_calls` row under its stage's job: the course build's job for
  `plan`, `plan_retry`, `lesson`, `lesson_repair` and `check` (with `subject_key` `plan:<slug>`,
  `lesson:<key>` or `check:<key>`); the deep extraction stage's own job for `deep_extract` and
  `deep_extract_repair` (with `paper_id`).
- `FixtureProvider` replays a call from `<LLM_FIXTURES_DIR>/<prompt_version>/<fixture_key>.json`,
  where `fixture_key` equals `subject_key` (or the paper id).

## 9. Deep extraction on arbitrary passages (CC8)

```
deep_extract(passages: Sequence[PassageInput], *, client: LLMClient, settings: Settings)
    -> DeepInsight
```

- `PassageInput` is an id, a section path and text. It is not tied to an arXiv paper, so SciREX
  documents can be passed.
- The prompt, schema and verifier are the same as for papers.
- Each finding that reports a result carries `method`, `dataset`, `metric` and `value`, each as
  written in its quote (or null).
- The harness writes only under `data/eval/courses/`.

## 10. Constants of this contract

| Constant | Value |
|---|---|
| Quote length cap | 450 characters |
| Full-text quotes per paper | 3 per lesson, 12 per course |
| Teaching·standard cap (checked sentences) | 0.30 |
| `many_dropped` trigger | 0.20 |
| Copied-wording run | 8 words |
| Retrieval top | 5 |
| RRF `k` | 60 |
| BM25 `k1`, `b` | 1.5, 0.75 |
| Minimum name length (method, benchmark and title lists) | 3 characters |
| Minimum title length for the paper rule (5.4, item 9) | 3 words |
| Compute catalogue | `compute_v1` (section 6) |

## 11. Protocol deviation rows this contract needs

These readings narrow or clarify approved protocol text. They are logged in the protocol's
deviation log (section 22) by the evaluator, dated, when the owner approves this contract, before
any scored step:

| Row | Protocol text | This contract's reading |
|---|---|---|
| D-1 | CS10 "the shown share of Teaching sentences matched to a reference" | Computed over the lesson's checked Teaching sentences only; null when none was checked; the cap applies to checked sentences only (section 5.8; owner decision A4-4) |
| D-2 | CS4 "that passage text is unchanged by the evaluator's storage normaliser; the passage's source has a recorded sha256" | For abstract quotes: offsets into `papers.abstract`; the recorded sha256 is `abstract_sha256`; the normaliser condition applies to full-text passages only (section 5.2) |
| D-3 | CS17 "a shared library lesson in two courses is the same version" | Library lessons are verified once in their own scope (section 5.4), not per course |
| D-4 | CS9 "a Teaching·standard sentence has no support record with a retrieved passage" | Standard sentences store no support record; consulted passages are in the verification log (section 3.2) |
| D-5 | Section 6.1 and CP10 to CP14: rules that depend on retrieval | The evaluator checks them against the candidates recorded in the verification log, not against its own ranking (section 4). Each entry lists min(5, number of candidates) ids, so the count can be checked. **Limit:** a wrong or badly ranked candidate list is not detectable this way |

**Policy rows this contract needs** (`docs/SOURCES_POLICY.md`, change log), approved with it:

| Row | Policy text | This contract |
|---|---|---|
| P-1 | Section 7, item 2: `sanitise()` applies to "a model prompt or a display string" | Applied to prompt copies only. Display strings (quotes, titles) are shown as stored and a string that breaks the plain-text rule is not shown (section 5.6) |
| P-2 | Sections 4.2 and 4.3 (owner decision A4-3, option a) | Reference passages may come from allow-listed arXiv papers whose full text is stored; such a paper may support a Teaching sentence without being quoted as Research |

## 12. Clarifications of 2026-12-07 (A4.3)

Found by the A4.3 build and its reviews, approved by the owner on 2026-12-07 ("approve the nine
contract clarifications"), before any scored step and not because of a result. The protocol's
deviation log (section 22) carries a matching row. Where this section and an earlier section
differ, this section holds. C1 to C4 change what the code does; C5 to C9 record readings with no
code change.

**C1. What "checked" counts (5.8).** `support_state` and the referenced share count only the
Teaching sentences that are sent to the support check. `check` questions and the wrong belief of a
`misconception` (3.1, "not sent to the support check") are left out of both: a lesson whose other
Teaching sentences were all checked is `checked`. They are still Teaching sentences for every other
rule and for `no_core_teaching`.

**C2. A kept standard sentence is logged (4, 3.2, D-4).** The outcome set gains `kept`. Every
Teaching sentence that is kept as `standard` after reference retrieval ran for it gets one log
entry with rule `support_consulted` and outcome `kept`, listing the reference passage ids retrieved
in rank order (min(5, number of candidates), as in section 4). The passages consulted for a
standard sentence are thereby in the verification log, as section 3.2 and D-4 require. A
sentence relabelled `not_allow_listed` or `not_retrieved` has both its relabel entry and its `kept`
entry. A `kept`
entry is not a drop and never counts toward `many_dropped`.

**C3. A planner's cyclic prerequisite is logged (4).** The rule ids gain `prerequisite_cycle`.
Each prerequisite edge of a planner reply removed because it closes a cycle (a self-loop included)
is logged with rule `prerequisite_cycle`, outcome `dropped`, `lesson_key` the dependant,
`original` the edge written as `<dependant> -> <prerequisite>` (a library lesson by its concept
slug, a topic lesson by its lesson key) and `block_id` empty. An edge is not a written unit, so it never
counts toward `many_dropped`.

**C4. Computed blocks and the `not_retrieved` rule (3.1, 3.2, 5.8).**
- A `computed` block's rule is one of a closed set: `bm25` (keyword ranking, section 6's formula
  with `k1` 1.5 and `b` 0.75), `cosine` (the embedder's vectors) and `rrf` (the two, fused with
  `k` 60). Each ranks one document per course paper (its title and abstract), keeps the top 5, and
  breaks ties by paper id ascending. The paper ids come only from that ranking: a writer's list
  that differs is logged `computed_value` / `replaced` and never shown; with no ranker or an empty
  ranking the block is dropped (`uncomputed_number`).
- The block shows the query it was ranked for, in a new field `query`. The query is a shown string:
  it is held to the sentence plain-text rule (5.6) and may contain **no number token**; a query
  that fails either drops the block (`plain_text`, or `uncomputed_number` for a number).
- Every key and string value of a widget's `inputs` and of an example's compute records, at any
  depth, is held to the plain-text rule; one failure drops the block (`plain_text`).
- The rule ids gain `not_retrieved`: a checker `supports` verdict on an allow-listed passage that
  was not among the sentence's retrieved reference candidates is discarded and logged
  `not_retrieved` (no longer `not_allow_listed`); the sentence is `standard`, checked, as for
  `not_allow_listed`.

**C5. Moves can shift meaning (5.4, known limit).** A Teaching sentence moved out under a quote is
kept when the code checks of 5.3 pass; code cannot judge whether the sentence still means what the
quote says. This is a known limit, reported as such; the checker model (from A7) is what catches it.

**C6. Several-word short names (5.3).** A name token "equals the block's `short_name`" is read as:
the token lies inside an occurrence of the short name in the claim (whole phrase, case-sensitive).
So with the short name "Passage Ranker", the word "Passage" inside "Passage Ranker" is excused.
Read literally, a several-word short name could never be used.

**C7. Number tokens inside string inputs (CS7, 6).** A number token inside a string input (an id
such as "d7") counts as an input, so a caption may show it.

**C8. Compute catalogue keys and edge cases (`compute_v1`, section 6).** Input keys: `dot`,
`norm`, `cosine`: `a`, `b`; `bm25`: `query`, `documents`, `k1`, `b`; `rrf`: `lists`, `k`;
`recall_at_k`, `precision_at_k`, `ndcg_at_k`: `ranking`, `relevant`, `k`; `reciprocal_rank`:
`ranking`, `relevant`; `chunk_spans`: `n`, `size`, `overlap`; `softmax`: `x`;
`attention_weights`: `q`, `K`. `rrf` compares ids as strings for its tie-break. `ndcg_at_k`'s
ideal ranking places min(k, |relevant|) relevant items first, and the result is 0 when the relevant
set is empty or none is ranked in the top k. `recall_at_k` with an empty relevant set,
`precision_at_k` with k < 1, a zero vector in `cosine` and any missing key, wrong shape or unequal
lengths are refused: the record is not computed and its block is not shown. These are readings of
`compute_v1`, not a new catalogue version.

**C9. A whole block dropped (4, 5.8).** When a whole `computed`, `example` or `widget` block is
dropped (a bad query, a bad input string, no ranking), each of its written sentences is logged with
that block's rule. Each counts as a dropped unit, so `many_dropped` is slightly higher than if only
the failing string were counted. A logged string that is not a written unit (the query) is not
counted.

## 13. Clarifications of 2026-12-07 (A4.4)

Found by the A4.4 build and its reviews, approved by the owner on 2026-12-07 ("Approve as built"),
before any scored step and not because of a result. The protocol's deviation log (section 22)
carries a matching row. Where this section and an earlier section differ, this section holds.

**C10. Two more not-ready errors (CC2).** CC2's table gains two subclasses of `CourseNotReady`,
raised like the others before any job, request, row or file:

| Error | When |
|---|---|
| `InvalidOutline` | The outline file fails to load, or names a lesson key that is neither `library/<slug>` nor `<topic slug>/<id>` (an id is lower-case letters, digits, `.`, `_` and `-`, at most 81 characters, starting with a letter or digit) |
| `InvalidReferenceList` | `data/reference_sources.yaml` fails to load or validate. Its `arxiv` entries are `{arxiv_id, reviewed, title?}`; an entry counts only with `reviewed: true` and the paper's full text stored |

**C11. Cycles among written lesson files (CC2).** A prerequisite cycle among written lesson files
is `InvalidLessonFile`: there is no planner to retry and no valid order. C3's logged removal
(`prerequisite_cycle`) applies to planner replies only.

**C12. Library lesson prerequisites (CC2, D-3).** A library lesson's prerequisites must be library
concepts (a slug or `library/<slug>`), never a topic lesson; otherwise `InvalidLessonFile`. This
follows from D-3: a library lesson is verified in its own scope and may not depend on a course. A
library prerequisite with neither an outline entry nor a lesson file is not an error; it is listed
in the build's plan problems as unavailable.

**C13. The arXiv record's `fetched_on` (3.2, 3.4).** For an arXiv metadata record, `fetched_on` is
the date (UTC) of `papers.updated_at`, which ingestion sets each time the paper is seen. A later
re-ingest therefore changes the date and, through the paper's fingerprint, gives the lessons that
use the paper new versions.

## 14. Clarifications of 2026-12-08 (A4.5)

Found by the A4.5 build and its reviews, approved by the owner on 2026-12-08 ("Approve as
recommended"), before any scored step and not because of a result. The protocol's deviation log
(section 22) carries a matching row. Where this section and an earlier section differ, this section
holds.

**C14. The planner's fallback outline.** When there is no outline file and the planner gives no
usable plan, the outline is built by code:
1. Every library concept becomes `library/<slug>` (title its label, concepts `[slug]`), placed by
   its kind: foundation `p02`, technique `p05`, architecture `p06`, evaluation `p07`, application
   `p13`; concepts are taken in the library's topological order, ties by slug.
2. Every topic lesson file of the topic is kept, with its title and concept ids, placed by the kind
   of its **first** concept id with the same table. A file with no concept id, or whose first
   concept id is not a library slug, goes to `p04`.
3. Within a part: library lessons first, in library order, then topic lessons by key.
4. A lesson with a file keeps the file's prerequisites; a library concept with no file keeps its
   library prerequisites. Then unknown prerequisites are dropped and logged, cycles are broken
   (C3) and the deterministic reorder runs, which may move a lesson to an earlier part.

A fallback outline leaves out no topic lesson file. When a model-planned outline leaves one out,
the build lists it in its plan problems as omitted (not a verification-log rule).

**C15. A topic lesson file with an unknown prerequisite in a planned outline (CC2).** When the
outline comes from the planner, each topic lesson file in it is checked right after planning and
before any lesson is written: every prerequisite it names must be a lesson key of the planned
outline or a bare library concept slug (a `library/<slug>` key must itself be in the outline). If
one is not, the build raises `InvalidLessonFile` (CC2's error, with the lesson key and the
prerequisites in its detail): the job is failed, nothing of the course is stored, no file is
written, and the plan requests already sent stay recorded. This is the one CC2 error raised after a
request; every other CC2 error is still raised before any job, request, row or file.

## 15. Clarification of 2026-12-08 (A4.6 review)

Found by the A4.6 review, approved by the owner on 2026-12-08 ("Yes, refuse it"), before any scored
step and not because of a result. The protocol's deviation log (section 22) carries a matching row.

**C16. The topic slug `library` is reserved (CC2, C10).** Lesson keys are `library/<concept>` or
`<topic slug>/<id>`, so a topic slugged `library` would have lesson keys indistinguishable from
library lessons. CC2's table gains a subclass of `CourseNotReady`:

| Error | When |
|---|---|
| `ReservedTopicSlug` | The topic's slug is `library` |

It is raised first, before the topic is looked up and before any job, request, row or file, on
every path (with or without a client).

## 16. Clarification of 2026-12-10 (A4.E): the input and record formats

Approved by the owner on 2026-12-10 ("Approve and build"). Found by the A4.E harness
(`docs/EVALUATION.md`, "Not buildable from the contract text alone"), before any scored step and
not because of a result. The protocol's deviation log (section 22) carries a matching row. Where
this section and an earlier section differ, this section holds. C17 declares formats the stage
already uses, with two exceptions that change code: the discarded passage of item (d) and the
decimal end rule of item (h). The verifier's version is `verify_v2` and the deep extraction
cache key carries the quote rules' version (`spans_v2`), so nothing built under the old rules is
reused.

**C17. The input and record formats.**

**(a) Files** (every root from `settings.data_dir`, CC1). The concept library is
`<data_dir>/curriculum/concepts.yaml`. A library lesson is
`<data_dir>/curriculum/lessons/<concept slug>.yaml` (key `library/<slug>`). The outline is
`<data_dir>/courses/<topic slug>/outline.yaml`. A topic lesson is
`<data_dir>/courses/<topic slug>/lessons/<id>.yaml` (key `<topic slug>/<id>`). The reference list
is `<data_dir>/reference_sources.yaml` (C10). The output is `<data_dir>/out/<slug>.course2.json`.
A file's place decides its key. Every file is UTF-8 YAML (the output is JSON). The sha256 of the
library, of the outline and of each lesson file the build reads is part of the course's re-run key
(CS13).

**(b) The concept library.** `{concepts: [entry, ...]}` with no other key. An entry has:
- `slug`: `^[a-z0-9][a-z0-9-]{0,80}$`;
- `label`: plain text (5.6);
- `aliases` and `link_terms`: lists of plain text, default empty;
- `kind`: one of `foundation`, `technique`, `architecture`, `evaluation`, `application`;
- `level`: 1, 2 or 3;
- `prerequisites`: slugs, default empty.

An unknown key, a duplicate or malformed slug, a prerequisite that names no entry, a self-loop or
a cycle is `InvalidLibrary`.

**(c) The outline file.** `{topic: <topic slug>, parts: {<part id>: [<lesson key>, ...]}}` with
no other key. Part ids are `p01` to `p14`. A part may be absent or empty. A key is listed at most
once. The `topic` must be the topic's slug. Key forms are as in C10. Anything else is
`InvalidOutline`.

**(d) A lesson file.** A mapping with exactly these keys:
- `key`: the key its place gives;
- `title`: plain text;
- `writer`: exactly `development session`;
- `concept_ids` and `prerequisites`: default empty, no repeats;
- `blocks`: at least one, ids distinct within the lesson.

Every block has `id` (`^[a-z0-9][a-z0-9_.-]{0,40}$`), `layer`, `label` and `kind`, plus the
fields of its kind:

| Kind | Labels | Fields (`?` optional) |
|---|---|---|
| `prose` | teaching, about | `sentences` (at least 1) |
| `steps` | teaching | `sentences` (at least 1) |
| `comparison` | teaching | `header` (at least 1 cell), `rows` (at least 1; each row as long as `header`) |
| `diagram` | teaching | `diagram_type`; `nodes` `[{id, text}]` (at least 1, ids distinct); `edges` `[{from, to, text?}]` between its nodes, default empty |
| `widget` | example | `widget` (section 3.1's catalogue id), `inputs` (a mapping), `sentences` (default empty) |
| `example` | example | `sentences` (at least 1); `records` `[{function, inputs, precision (0 to 12), outputs?}]` (at least 1) |
| `computed` | computed | `rule` (`bm25`, `cosine`, `rrf`), `query`, `paper_ids?`, `sentences` (default empty) |
| `research` | research | `paper_id`; either `passage_id` or `abstract: true`; `char_start`, `char_end`, `quote`, `short_name?`, `sentences` (at least 1) |
| `metadata` | metadata | `paper_id`, `fields` (at least 1 of `published`, `cited_by`, `licence`) |
| `check` | teaching | `question`, `answer`, `check_kind` (`recall`, `apply`, `predict`) |
| `misconception` | teaching | `belief`, `correction` |
| `code` | teaching | `lines` (at least 1) |
| `gap` | gap | none (the fixed sentence of 5.7 is inserted) |

A written `outputs` or `paper_ids` is the writer's own figure and is never shown (section 6, C4).

Load errors are `InvalidLessonFile`:
- an unknown key;
- an unknown label, layer or kind, or a label the kind does not allow;
- a missing required field or an empty string;
- a title that is not plain text;
- another key or writer.

A sentence that breaks the plain-text rule is not a load error: the verifier drops and logs it
(5.6).

**(e) Model replies.** Each reply is one JSON object; a reply wrapped in one Markdown code fence is
read as its body. A reply that breaks its schema is unusable (`invalid_output`) and takes the
repair or fallback path of CC1 and section 14.

- **`plan_v1`**: `{parts: [{part, lessons: [{key, title, concept_ids, prerequisites, aim}]}]}`.
  - `part` is a spine id, each at most once.
  - There are 1 to 40 lessons, at most 8 per part.
  - Every `key` is `library/<library slug>` or `<topic>/<id>` (C10), each once.
  - Every concept id is a library slug.
  - `title` (at most 80 characters) and `aim` (at most 300) are non-empty plain text.
  - At most 12 concept ids and 12 prerequisites per lesson.
- **Locating a quote** (the writer's Research quotes and the checker's reference quotes): the
  whitespace-normalised quote is searched in the whitespace-normalised stored text, and the first
  match is mapped back to stored offsets. A match that meets 5.2's whole-sentence rule (with (h))
  is preferred; otherwise the first match is taken.
- **`lesson_v1`**: `{title, blocks: [block, ...]}`.
  - The title is 1 to 120 characters; there are 1 to 40 blocks.
  - Every block carries all of these fields, with the unused ones null or empty: `kind`, `layer`,
    `label`, `sentences`, `header`, `rows`, `diagram_type`, `nodes` `[{id, text}]`, `edges`
    `[{source, target, text}]`, `question`, `answer`, `check_kind`, `belief`, `correction`,
    `lines`, `source`, `quote`, `short_name`, `paper_id`, `fields`, `rule`, `query`.
  - The kinds are those of (d) except `widget` and `example`.
  - A Research block's `source` names a research packet of the request: `p<passage id>` (a
    full-text passage) or `a:<paper id>` (the paper's abstract). The paper, passage and offsets
    come from that packet: the first occurrence of the quote in the stored text, preferring one
    that covers whole sentences. A quote not found gets offsets 0 and 0, so its claims are
    dropped with rule `span`.
  - Block ids are assigned by code: `b1`, `b2`, … in reply order.
  - The lesson's concept ids and prerequisites are its outline entry's, not the reply's.
- **`check_v1`**: `{sentences: [{sentence, verdict, passage_id, reference_quote}], claims:
  [{claim, states_it}]}`.
  - `verdict` is one of `supports`, `does_not_support`, `contradicts`, `no_relevant_passage`.
  - `passage_id` (an integer) is required with `supports`; `reference_quote` may be null.
  - There is exactly one verdict per sentence number and one answer per claim number, and no
    other number.
  - The numbers are those of the request's `SENTENCE n:` and `CLAIM n:` lines, from 1.
    - Sentences: the Teaching sentences sent to the support check (3.1, C1), in reading order.
    - Claims: the Research claims kept by the code checks, in reading order, a moved claim's
      block following the block it came from.
  - A `reference_quote` is located in the named passage as above, only when that passage is
    among the sentence's reference candidates. It is kept on the support record only when it is
    found and passes 5.2 (match, length, whole sentences) and the quote half of 5.6; otherwise the
    record has no quote.
- **`deep_extract_v1`**: `{method_steps: [item], findings: [finding], limitations: [item]}`.
  - An item is `{text, quote, passage_id}`.
  - A finding is `{statement, quote, passage_id, method, dataset, metric, value, condition}`.
  - `passage_id` is the string id of a `PassageInput`.
  - CC8's result document lists the kept findings under `findings`. Each has `statement`,
    `quote`, `passage_id`, `section`, `char_start`, `char_end`, `method`, `dataset`, `metric`,
    `value`, `condition`.
  - **There is no task field.** So protocol CV1 for tasks is reported "not measured" (adding one
    needs a new prompt version, outside A4).

A scripted provider replays these replies through CC7's fixture keys.

**(f) The verification log's retrieval fields.** A log entry (section 4) may carry these fields:
- `candidates`: the course-paper candidates retrieved, in rank order;
- `reference_candidates`: the reference candidates retrieved, in rank order;
- `moved_to`: the id of the Research block a moved sentence went to;
- `discarded_passage_id`: **new**, set on `not_retrieved` and `not_allow_listed` entries to the
  passage id the checker's discarded `supports` verdict named.

A field the rule does not use is null.

- **Candidate ids.** A passage is recorded by its integer id. An abstract sentence is recorded as
  the string `abstract:<paper id>:<start>:<end>`, where the offsets are into `papers.abstract`.
- **Abstract sentences** are split by the rule `split_v1`:
  - A boundary is `.`, `?` or `!`, then any closing `"`, `'`, `)` or `]`, then whitespace, then
    (optionally an opening `"`, `'`, `(` or `[`) a capital letter or a digit. A sentence ends
    after the closing marks; the next starts after the whitespace.
  - The word before a `.` is the run of non-whitespace characters ending with that `.` (the `.`
    included), with leading opening brackets and quotes stripped. The `.` is not a boundary when
    that word is one of: `e.g.`, `i.e.`, `al.`, `vs.`, `cf.`, `fig.`, `figs.`, `eq.`, `eqs.`,
    `sec.`, `no.`, `etc.`, `approx.`, `resp.`, `ref.`, `refs.`, `inc.`, `ltd.` (compared in lower
    case), or a single letter followed by `.`.
  - The last sentence runs to the end of the abstract. Each sentence is trimmed of surrounding
    whitespace, and empty ones are dropped. The recorded offsets are those of the trimmed
    sentence.
- **Which rules record what:**

  | Entry | Records |
  |---|---|
  | `research_in_teaching` on a sentence | `candidates` (and `moved_to` when moved) |
  | `research_in_teaching` on a `code` line | nothing (no retrieval runs; a code line is never moved) |
  | `copied_wording` | both lists |
  | `support_consulted` | `reference_candidates` |
  | `checker_not_supported`, `checker_contradicted`, `not_retrieved`, `not_allow_listed` | `reference_candidates` |

- **List sizes.** Each list has min(5, n) ids, where n is the size of its scope.
  - The course-paper scope is the lesson's course papers (5.4): their stored passages, plus the
    `split_v1` sentences of their stored abstracts.
  - The reference scope is the passages of the counted reference entries (C10).
- **Abstract candidates.** For the move of 5.4, an abstract candidate's spans lie inside its
  sentence, and the boundary rules of 5.2 (with (h)) read the whole abstract: "the end of the
  text" is the end of the abstract. For copied wording (5.5), its text is the whole stored
  abstract.
- **What is not recorded** (known limits, reported as such):
  - A shown Teaching sentence has its course-paper candidates recorded only when it has an entry
    that records them, so copied wording against course papers is checkable only there; a shown
    standard sentence's reference candidates are in its `support_consulted` entry.
  - A `referenced` sentence has no log entry, so whether its support passage was among its
    candidates is not checkable from the log. The stage enforces it (C4, `not_retrieved`).

**(g) Computed rankings (C4), declared for independent recomputation.**
- **The ranked papers** are the lesson's course papers (5.4) that are stored. A written
  `paper_ids` never limits or orders them.
- **The document** of a paper is exactly `<title stripped>. <abstract stripped>`: title, a full
  stop, one space, abstract. With no stored abstract it is `<title stripped>. ` (the trailing
  space kept).
- **BM25** uses the tokeniser of `backend/app/ml/bm25.py`:
  - NFKC, then case-folded;
  - tokens are maximal runs of letters and digits, joined by single hyphens;
  - a hyphenated token is kept whole and as its parts;
  - the stop-word list is that module's `_STOPWORDS`.
  - BM25 statistics are over the ranked papers alone. The query's tokens are taken as a set.

  The evaluator may read that file; it is a Phase 3 module outside protocol section 14's closed
  set.
- **`cosine`** ranks by the dot product of the embedder's query vector
  (`encode([query], is_query=True)`) with each document's vector (`encode([document])`). Both are
  L2-normalised.
- **Ranks** go from 1. Every tie, in a list or in the fused score, goes to the smaller paper id,
  compared as strings (the arXiv id).

**(h) Quotes.**
- **The shown quote** (CS4) is the whitespace-normalised stored `quote` of the document (5.2,
  Display). No other copy is needed. For a full-text quote, the passages endpoint serves the same
  string, which a check may also compare. For an abstract quote there is no served copy, so CS4
  checks the document against `papers.abstract` only.
- **The decimal end rule** (a change to 5.2's whole-sentence rule): a quote's end also needs
  `char_end` to be the end of the text or the next character to be whitespace. So "reached 41."
  inside "reached 41.5 exact match." is no longer an end.
  - This applies wherever 5.2 does: quote checks, the move search of 5.4, the checker's reference
    quotes, and deep extraction (CC8).
  - It is a code change. A course built before it may give new lesson versions when rebuilt.

**Effect on the evaluator.**
- CS12 to CS15 and CS17 can run on real builds from the evaluator's own fixtures.
- The planted cases can be served through lesson files and scripted replies (no separate verifier
  entry is needed).
- RC1, RC3 and RC5 read (f). RC1's course-paper count becomes exact. RC2 is checked where (f)
  records candidates. RC4 stays "not measured" (a referenced sentence has no log entry).
- C4's rankings can be recomputed under (g).
- CV1 for tasks stays "not measured".

No measure, target, check or frozen constant changes.

## 17. Clarification of 2026-12-10 (A4.7 review): library quotes and the course cap

Approved by the owner on 2026-12-10 ("Approve and build"). Found by the A4.7 security review; the
owner decided the same day that library lessons count toward the 12-per-paper course cap ("Yes,
count them"), before any scored step and not because of a result. The protocol's deviation log
(section 22) carries a matching row.

**C18. The course cap holds for the library lessons a course uses (5.2, policy 4.1 and P-2).**
Section 5.2 already counts a course's library quotes first and drops the excess from topic
lessons only. It did not say what happens when the library lessons a course uses **together**
hold more than 12 full-text quotes (Research quotes and shown reference sentences) from one paper:
no topic lesson can absorb that excess, and dropping a library quote for one course would make the
lesson differ from course to course (CS17).

Such a course is refused, with a new error:

| Error | When |
|---|---|
| `LibraryQuoteCap` (a `CourseBuildError`) | After the course's library lessons are verified (each with its own 3-per-lesson cap), their full-text quotes from one paper together exceed 12 |

- Its detail names the paper and the library lessons that quote it, in outline order.
- Nothing is stored and no file is written. On the development-session path there is no job; on
  the model path the job fails, with the requests already sent recorded (as C15).
- A library lesson is never changed by this rule, so it stays byte-identical in every course
  (CS17). The fix is to edit the library lesson files.
- Topic lessons keep 5.2's rule: they start from the library's count and drop their excess in
  reading order.

The verifier's version becomes `verify_v3`, so no course built under the earlier rule is reused.
The application's and the evaluator's tests gain this case; CC2's not-ready table is unchanged (the error comes after verification).
No measure, target or frozen constant changes.
