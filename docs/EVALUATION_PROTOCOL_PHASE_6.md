# Evaluation protocol: Phase 6 (landscape generation)

Status: **pre-registration, written on 2026-11-15 before any Phase 6 code or landscape output
existed** (`backend/app/landscape/` did not exist). Decisions P6-D1 to P6-D14 are in section 13.
Once this file is committed, any change is a deviation and goes in the deviation log (section 17)
with its date and reason. Results are never a reason to change the protocol.

The Phase 4 and Phase 5 protocols (`docs/EVALUATION_PROTOCOL.md`,
`docs/EVALUATION_PROTOCOL_PHASE_5.md`) are final and are not changed by this one. D2 (no human
review) and D4 (no AI judge of extraction correctness) stay in force, and P6-D1 extends them to
everything in Phase 6.

## 1. Purpose and the claims we can make

Phase 6 turns a topic's ranked papers, insights and graph into a landscape: themes (clusters with
labels), a cited overview, a timeline, open problems and a coverage statement. The product rule
(plan section 16.2) makes errors asymmetric: a theme label or overview sentence that introduces
something not in the supplied material, or cites a paper that was not supplied, is a broken
product; a fallback label is a known limitation.

No one judges quality in Phase 6 (P6-D1), and no labelled external data exists for any Phase 6
component (P6-D2). So this evaluation can support statements of these forms, and no others:

> On N held-out topics (Phase 4's test split, unseen by landscape code), the frozen system's
> landscapes had these structural properties (every overview marker in the allowed set, every open
> problem traceable to a verified limitation, every coverage number matching the records, the
> same output from the same inputs), and abstained on the topics with too few papers.

> On those topics, the model's first replies broke the closed-vocabulary rule in X of theme titles
> and left Y of overview sentences uncited or wrongly cited before validation removed them
> (only if paid step P2 is run).

It cannot support "the themes make sense", "the overview is accurate", "each citation supports its
sentence", or "the open problems are the field's open problems". Those are **not measured**.

### 1.1 Evidence levels

The levels of the Phase 4 protocol, section 1.1:

| Level | Meaning |
|---|---|
| **Verified (other papers)** | Compared with human-made labels, on data outside our population. **No Phase 6 figure has this level** (P6-D2) |
| **Provisional (our topics)** | An estimate resting on a stated, untestable assumption. **None in Phase 6** |
| **Diagnostic** | An automatic measurement; informative, but not a measure of correctness |
| **Not measured** | Stated plainly, with the reason |

Structural checks (section 6.2) are automatic verdicts on automatic targets: they say whether a
rule the system promises was kept, never whether the output is good. They are reported as
"structural", under the Diagnostic level, with their verdict.

### 1.2 What each kind of number cannot support

| Number | What it shows | What it does not show |
|---|---|---|
| Silhouette | How separated the clusters are in `bge-small-en-v1.5` space | Whether a reader would see the themes as coherent. It is also optimistic: k is chosen to maximise it on the same 40 points |
| Number of themes | Structure | Quality |
| Raw label vocabulary violation rate | How often the model broke the closed-vocabulary rule | Whether a compliant label is accurate; in-vocabulary words can still describe a cluster wrongly |
| Raw invalid-citation and uncited-sentence rates | How often the model broke the citation rule | How often a correctly formatted citation is wrong |
| Final citation validity | Every marker shown is in the allowed set, and every sentence carries one | That the cited paper supports the sentence (**citation correctness: not measured**) |
| Open-problem provenance | Every shown member is a stored, span-verified limitation | That a group's members state one problem (the 0.82 threshold is unvalidated), that the problem is still open, or that the limitation claims are correct (Phase 4: free-text precision not measured) |
| Timeline consistency | Arithmetic and completeness | That "new concepts" are new to the field: they rest on Phase 5's concepts, whose merge precision was missed on other papers and is not verified on our topics |
| Coverage accuracy | The statement matches the run's records | That the coverage is adequate |
| Determinism, re-run | Same inputs give the same output and no spend | Anything about quality |
| Abstention | The size rule fires where it should | Abstention on out-of-scope topics: the rule is size-based, so "monetary policy" (37 usable papers) is expected to get a full map |

## 2. System under test

As approved by the main session before implementation (the contract; the evaluator does not read
the implementation to adjust this protocol):

- Stage `make landscape TOPIC=...` after `make graph`. Input: the topic's selected papers (up to
  40) with rank, score breakdown and role; their cached `bge-small-en-v1.5` embeddings; `ok`
  insights; the topic's graph.
- **Clustering** (changed 2026-11-15, section 17): agglomerative, Ward linkage on the unit
  vectors, in-repo numpy. For every k in [3, 8] (k ≤ papers − 1) the dendrogram is cut at k,
  singleton clusters are merged into the nearest cluster, and the cosine silhouette of the merged
  assignment is recorded; the chosen k has the best such silhouette among candidates leaving at
  least 3 themes (among all candidates if none does), ties to the smallest k; coherence =
  silhouette; no randomness.
- **Labels:** one call, prompt `label_v1`, model `claude-haiku-5-5`, over a fact sheet (no
  abstracts). Every content word of a title, and of a description, must be in the cluster's
  concept list or a member title. Violation → one retry → deterministic fallback (changed
  2026-11-16, section 17: plain concept labels; else the best-ranked plain member title; else
  `Theme <rank>`; never empty). Every shown title, description and `distinguishes_from` clause
  satisfies the plain-text rule (section 3); a title or description that fails it makes the
  whole reply unusable.
- **Overview:** one call, `overview_v1`. Every kept sentence must carry at least one `[arXiv:id]`
  marker from the supplied list; sentences with an invalid marker or none are stripped and
  logged, and so (changed 2026-11-16) are validly cited sentences that fail the safety
  conditions of section 3 (`stripped_unsafe`); more than 20% stripped → template overview.
- **LLM failure policy:** unusable reply → one retry → fallback; transport failure or budget
  exhaustion → fallback, recorded in coverage; fatal provider error fails the job.
- **Timeline, open problems** (limitations grouped at embedding cosine ≥ 0.82; each group shows a
  verbatim member claim; every member carries paper id, insight id and verified quote; top 5 by
  frequency), **coverage statement:** pure code.
- **Abstention:** fewer than 6 usable papers → typed insufficient-coverage failure, no landscape.
- **Re-run** with unchanged inputs: zero LLM requests, no new landscape version.
- **Output:** `LandscapeDTO` at `data/out/<slug>.json`, persisted in one transaction with
  `is_current` versioning; landscape-scoped copies of the topic's provenance-carrying edges;
  `RELATED_TO` stays derived.

**Model (A1, settled 2026-11-15).** Both calls use `claude-haiku-5-5`, the only model priced in
`app/llm/pricing.py`; no price entry is added. `max_tokens` is 4,096 for each call, effort
`low`. (`Settings.narrative_model`, which defaults to the unpriced `claude-sonnet-5`, is not used
by Phase 6; the plan's section 24.2 had assumed a Sonnet-class narrative.)

### 2.1 System record

Recorded with every scoring run: git commit and whether tracked files are clean; sha256 of
`label_v1`, `overview_v1` and `extract_v3`; landscape model(s), `max_tokens`, effort; every
Phase 6 constant (k range, abstention minimum 6, strip limit 0.20, title word cap, open-problem
threshold 0.82, top-5); `config/ranking.yaml` and `data/concept_aliases.yaml` sha256; concept
merge threshold (0.98); embedding model; `HF_HUB_OFFLINE=1` (required); seeds (section 9); sha256
of every input database snapshot.

## 3. Scoring contract

What the harness reads, fixed by the main session with the implementer on 2026-11-15, before
implementation. A field that turns out not to be providable is replaced by a logged deviation
before any held-out run, never after.

**Stage and calls**

- **C1.** The stage entry takes a SQLAlchemy `Session` (the harness builds it from its own
  database URL under `data/eval/`), the topic text, a `Settings` object, an injected client
  factory (the `ClientFactory` shape `app/pipeline/extract.py` uses, so any `Provider` can be
  injected) and an injected embedder. It returns a report carrying the landscape id and the DTO,
  or raises a typed error. It never reads `data/app.db` unless the session points there.
- **C2.** Two typed errors, each leaving no `landscapes`, `themes`, `landscape_papers` or
  landscape-scoped edge row, sending no LLM request and writing nothing to `data/out/`:
  **insufficient coverage** (usable count and minimum attached) and **prerequisites missing** (no
  completed graph build for the topic's latest extraction).
- **C3.** A **usable paper** is a selected paper (in the rank checkpoint) whose insight in the
  extract checkpoint has status `ok`. The source hash is not re-checked at landscape time: the
  checkpoint's insight ids are the inputs, and an insight row that no longer exists makes its
  paper non-usable. **All** selected papers are clustered (all have embeddings) and appear in
  `papers[]`, `landscape_papers` and the timeline; non-usable papers contribute no concepts, no
  open problems and only title and year to the fact sheet. Abstention counts usable papers only
  (minimum 6). **Landscape-scoped edges** (added 2026-11-16, section 17) are copies of the global
  edges whose source is a usable selected paper and whose `insight_id` is that paper's
  checkpoint insight id; a selected paper's edges from any other insight (another topic's
  build, another model) are not part of the landscape.
- **C4.** `LLMRequest` gains an optional `fixture_key` (`llm_calls.paper_id` is a foreign key to
  `papers.id`, so a slug cannot go there). Landscape requests set `fixture_key` = the topic slug
  and `paper_id` = None; `FixtureProvider` replays `<dir>/<prompt_version>/<slug>.json`, responses
  in order, so a retry is the next entry of the same file. `purpose` is `label`, `label_retry`,
  `overview` or `overview_retry`. At most 2 logical calls per section, so at most 16 requests per
  landscape with the client's 4 attempts. Each request is a `llm_calls` row under the landscape
  job.
- **C5.** `data/out/<slug>.json` equals the DTO reloaded from the database. **Volatile fields:**
  landscape id, theme ids (and `theme_id` on papers and graph nodes), job id, version,
  `generated_at`, request latency and cost figures. Everything else is stable. Themes are compared
  by `rank` (1-based, stable), never by id. **Where the reload data lives** (changed 2026-11-16,
  section 17): what the columns lack is in `landscapes.coverage` (keys unchanged), except the
  usable flags (`usable_paper_ids`) and the graph parameters (`graph`: graph job id, its finish
  time used as `as_of`, display caps, meta), which are in the landscape job's
  `jobs.checkpoint["map"]`, written in the same transaction and immutable once the job is
  complete. The graph is re-serialised on reload from the landscape-scoped edges and the shared
  `concepts` and `papers` rows. So a landscape whose job row is gone cannot be reloaded, and a
  later change to shared rows (re-ingest, another topic's graph build, re-extraction) can make
  a later reload differ from the file written at build time: C5 (and S16) is a statement about
  the reload made straight after the build.

**`LandscapeDTO` fields read**

- `topic`, `slug`, `provenance` (models, prompt versions, embedding model, `generated_at`).
- Landscape level: final silhouette; chosen k and k before the singleton merge; for every
  candidate k, the silhouette after the singleton merge (`candidate_silhouettes`) and the number
  of themes after it (`candidate_themes`).
- `themes[]`: `id`, `rank`, `title`, `description`, `distinguishes_from`, `paper_ids[]`,
  `concept_ids[]` with labels, `coherence`, `label_source` (`llm`, `llm_retry`, `fallback`) and
  `fallback_basis` (`concepts`, `top_paper_title`, `theme_number`; the last added 2026-11-16).
- `papers[]`: id, rank, `final_score`, breakdown, role, `theme_id`, publication date, usable flag.
- `graph.nodes[]` (the display-pruned concept set, used by S9).
- `overview_md`, `overview_source` (`llm`, `llm_retry`, `template`).
- `timeline[]`: `year`, `count`, `top_paper_ids[]`, `new_concepts[]` (ids and labels), and the
  count of undated papers.
- `open_problems[]`: `rank`, representative text and its member, `frequency`, and `members[]`
  each with `paper_id`, `insight_id`, limitation text, quote and evidence span id.

**The application's declared rules** (the system's, stated here so the checks can be written;
the evaluator's own rules in section 4 stay independent of them):

- **Markers:** exactly `[arXiv:ID]`, unversioned, one id per bracket; anything else is not a
  marker.
- **Allowed citation set:** exactly the papers supplied to the overview call (the 8 highest-ranked
  usable papers plus each theme's representative papers named in the fact sheet). A landscape
  paper outside it is invalid.
- **Labels:** title at most 6 words (plan 12.2); description at most 2 sentences.
  `distinguishes_from` is held to the same closed vocabulary, against the union of the two
  clusters' vocabularies; a violation drops that field only (it is optional), with no retry.
- **Plain-text rule** (added 2026-11-16, section 17): every shown theme title, description,
  `distinguishes_from` clause and overview sentence holds only letters (`str.isalpha`, except
  the invisible Hangul fillers U+115F, U+1160, U+3164, U+FFA0), decimal digits (Unicode Nd), the
  space character and `. , ; : ' " ( ) - / & % + ! ?` plus `‘ ’ “ ” – —`; a string containing
  `://` or `www.` (any case) fails. Nothing is repaired. A title or description that fails
  (after collapsing whitespace runs to one space) makes the whole label reply unusable
  (`invalid_output`, event `unusable`; one retry, then fallback for themes still unlabelled;
  no `raw`/`retry` record for an unusable reply). A failing `distinguishes_from` clause is
  dropped alone, with no retry.
- **Fallback labels** (changed 2026-11-16): only rendered concept labels and member titles that
  satisfy the plain-text rule are used, others skipped whole. Basis `concepts`: title = the
  first 2 plain concept labels in the supplied order joined by " & ", description = up to 5
  joined by ", ". With no plain concept label, `top_paper_title`: title = the first 6 words of
  the best-ranked plain member title other than the `(untitled)` placeholder, description =
  that whole title. With neither, `theme_number`: title `Theme <rank>`, description `A group of
  <n> papers.` (n = the theme's paper count).
- **Overview sentence status** (changed 2026-11-16), in this order: `stripped_invalid` (any
  well-formed marker outside the allowed set); `stripped_uncited` (no valid marker: none, or
  malformed only; or a heading); `stripped_unsafe` (validly cited, but any of: (a) a malformed
  marker; (b) a well-formed marker not standing alone: the character before it must be the
  start of the sentence, a space or `(`, the character after it the end, a space or one of
  `. , ; ! ? )`; (c) its residue, the sentence with every well-formed marker replaced by a space
  and nothing else changed, holds a `[` or `]`, "arxiv" in any case, an arXiv-shaped id
  (`dddd.dddd` or `dddd.ddddd` not preceded or followed by a digit), a character outside the
  plain-text rule (so a line break or tab), or a number token that is not among the fact
  sheet's numbers (membership only); (d) it does not start with a letter, a digit, a straight
  or curly opening quote or `(`, or it starts with digits followed by `.` or `)`); else `kept`.
  Number tokens are maximal digit runs with `.` or `,` allowed between digits; the fact sheet's
  numbers are those of the overview sheet text plus the selected-paper count and each theme's
  rank and paper count. Unsafe sentences count as stripped for the 20% limit.
- **Open-problem inputs** (clarified 2026-11-16): a limitation with no stored evidence span
  whose field is `limitations[i]` with a non-blank quote is excluded before grouping and never
  shown; when a limitation has several such spans, the smallest span id is shown.
- **k selection** (changed 2026-11-15, section 17): Ward linkage (merge cost |A||B|/(|A|+|B|) ×
  squared Euclidean distance between cluster means, on unit vectors, where squared Euclidean
  distance is 2 × cosine distance). For every k in [3, 8] the cut is made, singletons are merged
  (into the nearest cluster by average cosine distance, smallest input position first, ties to
  the cluster with the smallest member position) and the cosine silhouette of the merged
  assignment is recorded. The chosen k has the best such silhouette among candidates leaving at
  least 3 themes (among all candidates if none does); ties within 1e-9 go to the smallest k. A
  point in a singleton cluster scores 0; a single remaining theme has silhouette 0.0.
- **Open-problem grouping: greedy complete linkage.** Limitations are taken in paper rank order,
  then list order; each joins the existing group with the highest minimum cosine to its members if
  that minimum is ≥ 0.82, else starts a new group, so no group holds a pair below 0.82.
  `frequency` = distinct papers in the group. Order: frequency descending, then best member paper
  rank, then earliest member. Representative: the member with the highest mean cosine to the other
  members, ties by paper rank then list order. One-member groups are included: every limitation
  belongs to exactly one group, frequency-1 groups rank below larger ones by the same order, and
  the top 5 are shown (all, if fewer than 5 exist). The text embedded is the limitation claim
  exactly as stored in `insights.limitations[i]`, unmodified (no case folding, trimming or
  normalisation), encoded as a document (not a query) with the injected embedder.
- **Timeline `new_concepts`:** a concept reached by the landscape's stored edges and kept by the
  display pruning, placed in the year of the earliest-published landscape paper that mentions it
  (landscape-local; the global `first_seen_paper_id` is not used). Papers without a date are in
  no bucket and are counted separately. The pruned set is exactly `graph.nodes[]` of the DTO: the
  timeline is computed from the same serialised graph object, never from a second pruning pass.
  Within a bucket (clarified 2026-11-16) concepts are ordered by the number of distinct
  landscape papers mentioning them, descending, then concept id.

**`coverage` fields read** (raw = before retry and stripping; final = shown)

- The statement text, and every number in it as a structured field: queries, unique papers found,
  papers ranked, selected, usable, extraction outcomes by status, year range, generation date,
  extraction model and prompt version, embedding model, landscape model(s) and prompt versions.
- Labels: per theme the **supplied vocabulary** (concept labels and member titles as given to the
  model) and the application's stoplist; raw and final title and description violations; whether
  a retry was made; the fallback flag.
- Overview: the **allowed citation ids**; for the first reply and any retry, per sentence its
  text, parsed markers and status (`kept`, `stripped_invalid`, `stripped_uncited`); totals;
  whether the template was used. Statuses and per-reply counts include `stripped_unsafe`
  (added 2026-11-16). `sheet` (added 2026-11-17): the overview fact-sheet text exactly as sent
  to the model, `<<<BEGIN FACT SHEET>>>` / `<<<END FACT SHEET>>>` delimiters included, the same
  for the first call and the retry (the retry's feedback line is not part of it).
- LLM requests, known cost in INR, unknown-cost requests and their worst case; failure events
  per section (`unusable`, `transport`, `budget`).

**Database:** `landscapes` (`is_current`, `job_id`, `coverage`), `themes`, `landscape_papers`,
landscape-scoped `graph_edges` (with `insight_id`), `llm_calls`, `evidence_spans`, `insights`,
`papers`, `paper_embeddings`; the landscape job's `checkpoint["map"]` is read only through the
application's reload (C5), never directly by a check.

## 4. Definitions (the evaluator's own rules, fixed now)

These are deliberately independent of the application's code. Where they disagree with the
application's own figures, both are reported and every disagreement is listed; neither is edited
to make them agree.

- **Tokens:** NFKC, case fold, split on every character that is not a letter or digit (so
  hyphens and slashes split). A token is a **content word** unless it is purely numeric or in this
  stoplist: *a, an, the, and, or, of, for, in, on, to, with, via, by, from, as, at, into, over,
  under, between, across, through, without, vs, versus*.
- **In vocabulary:** a content word equal to a token of the theme's supplied vocabulary, or equal
  to one after removing a final `s` or `es` from either side. Nothing else (no synonyms, no
  stemming beyond that).
- **Title violation:** a title with at least one content word not in vocabulary. Same for
  descriptions.
- **Marker:** exactly `[arXiv:ID]`, ID as stored (no version suffix, one ID per bracket).
  **Valid** if ID is in the allowed set. Any other bracketed text containing `arXiv` is
  **malformed** and counts as no marker.
- **Sentence (evaluator's splitter):** the overview Markdown with heading lines (`#`) and list
  bullets removed; blocks split on blank lines; within a block a boundary is `.`, `!` or `?`
  (optionally followed by a marker, `)` or `]`) followed by whitespace and an upper-case letter,
  digit or `[`, except after *e.g., i.e., et al., cf., vs., Fig., Eq.* and inside decimals.
  Heading lines are counted separately.
- **Selected papers, usable papers:** as contract C3.
- **Plain text, sentence status, fallback labels** (added 2026-11-16): the evaluator's own
  implementation of the contract's rules of section 3, written from the contract text
  (`eval/landscape_rules.py`).
- **Fact sheet** (changed 2026-11-17, section 17; replaces the 2026-11-16 "subset" reading):
  from `coverage.overview.sheet`, the evaluator recomputes (a) **the fact sheet's numbers** =
  the number tokens of the sheet text (its own number-token rule: maximal digit runs with `.`
  or `,` between digits, on the whole sheet, delimiters and markers included) ∪ {the
  selected-paper count, every theme's rank, every theme's paper count}; the `stripped_unsafe`
  number condition is judged by membership in that set, so every sentence status is fully
  recomputable; and (b) **the allowed citation ids** = the ids of the well-formed `[arXiv:ID]`
  markers printed in the sheet, in order of first appearance. A document without `sheet` is a
  contract failure (S4 fails; rates list it); the old subset is used only so that failure is
  visible, never silently.
- **Shown sentences** (S18, added 2026-11-17): the splitter above applied to the overview as
  shown, with no character inside a sentence changed (a line break, tab, bullet or heading
  character stays; only whitespace around a sentence is dropped; a heading line is its own
  item); a sentence is judged on its residue (every well-formed marker replaced by a space,
  nothing else changed).

## 5. Data and split

### 5.1 Development (visible to the implementer)

- `pilot-3` (Phase 4 development split): `hyperspectral-image-fusion` (40 usable),
  `text-to-motion-diffusion-model` (6 usable: the abstention boundary, expected to get a
  landscape), `transformers` (39, very broad).
- The development pools: `rag` (extracted in `data/app.db`; 39 `ok`), and `grpo`, `mi` only if
  paid step X is approved.
- The plan's "3 gold topics" (Phase 6 definition of done) are `rag`, `grpo` and **`mi`**
  (P6-D4). `mi` was chosen by the main session on 2026-11-15, before any landscape output existed,
  by criteria that could not depend on results: it is a frozen development pool
  (`eval/pools/mi.json`, 150 papers, 2 query variants: the full pool size, against 136 for
  `speculative-decoding` and 1 query variant for `diffusion-models`); it is on the plan's
  gold-topic list (section 17.2); it has survey/citation evidence and negative sets on disk
  (`eval/truth/mi.json`, `eval/negative_sets/mi*.json`); and it differs most from `rag` (retrieval,
  methods, benchmarks) and `grpo` (a narrow RL acronym), being analysis-heavy, which exercises the
  concept-sparse paths. Extraction quality was not a criterion: none of the candidates was
  extracted. Note that `mi` has no `eval/gold/` file, and `rag` and `grpo`'s `expected_themes` are
  empty: no theme gold exists for any topic. **The selection is not changed after results.**
- Inputs come from snapshots: `pilot-3`'s `eval.db`, and a copy of `data/app.db` made by the main
  session (the evaluator never opens `data/app.db`); sha256 of each recorded.

### 5.2 Held out (scored once)

The 16 completed topics of `test-1` (Phase 4's test split), from its `eval.db` and recordings,
copied under `data/eval/phase6/`. Graphs are built offline in the frame's order with one shared
concept set, as Phase 5 did; then landscapes in the same order.

| Group | Topics | Usable papers | Expected behaviour, written now |
|---|---|---|---|
| In-scope, landscape expected | `cs-cl-1`, `cs-cl-3`, `cs-lg-1`, `cs-lg-3`, `cs-ai-2`, `cs-ai-3`, `cs-cv-1`, `cs-cv-3`, `edge-ambiguous`, `edge-acronym`, `edge-broad`, `edge-neighbour` (12) | 37 to 40 | A landscape. **The primary pool for every rate** |
| Out of scope | `edge-out-of-scope` ("monetary policy") | 37 | A landscape (abstention is size-based). Reported as its own row and as a finding; excluded from the rate pools, **included in every structural check** (an invariant must hold everywhere) |
| Too few papers | `cs-cl-4` (1), `cs-lg-2` (2), `cs-cv-4` (3) | 1 to 3 | Typed insufficient-coverage failure, no landscape, no request. Counted in the abstention check only |
| No papers (search failed in Phase 4) | `cs-cl-2`, `cs-lg-4`, `cs-ai-1`, `cs-ai-4`, `cs-cv-2`, `edge-nonsense` (6) | 0 | Typed failure, no landscape, no request (contract C2). Listed with their outcome; no verdict depends on them |

No topic is excluded for its results. A landscape job that fails for any reason inside the system
counts as a failure in every figure it would have entered.

**Caveats (P6-D3).** These topics are unseen by landscape code but not by the project: they were
Phase 4's test set and Phase 5's our-topic checks (graph sizes, merge stages), and their
aggregates are in both closeouts. The implementer must not open `test-1` data. There is no other
held-out set: a fresh one needs a new frame, live arXiv and paid extraction. So any system change
after held-out scoring is reported "after test exposure", never as a held-out result.

## 6. Measures

Unit of analysis: the landscape (one per topic). Rates pool items over landscapes and get a
topic-level bootstrap (section 9). Every figure is given per topic as well (13 rows), since 12
topics are too few for subgroup summaries.

### 6.1 Rates on model replies (Diagnostic; need paid step P2 on held-out)

Computed by the evaluator's rules (section 4) on the recorded replies, the application's coverage
figures beside them.

| Id | Measure | Definition | Target (plan) |
|---|---|---|---|
| M1 | Raw title vocabulary violation rate | violating titles ÷ titles in **first** replies | ≤ 0.10 (16.1) |
| M2 | Raw description violation rate; `distinguishes_from` violation rate | same, descriptions; `distinguishes_from` clauses violating the union of the two clusters' vocabularies ÷ clauses returned (each such clause is dropped, not retried) | none |
| M3 | Label retry rate; fallback-label rate | landscapes with a label retry ÷ landscapes; fallback themes ÷ themes | none |
| M4 | Raw invalid-citation rate | first-reply sentences (application's split) with a marker outside the allowed set ÷ first-reply sentences | none |
| M5 | Raw uncited-sentence rate | first-reply sentences with no valid-form marker (malformed counts as none) ÷ first-reply sentences | none |
| M6 | Strip rate; template-overview rate | stripped (every status but `kept`, `stripped_unsafe` included) ÷ sentences, per landscape; landscapes using the template ÷ landscapes | none |
| M6u | Raw unsafe-sentence rate (added 2026-11-16; changed 2026-11-17) | first-reply sentences (application's split) that are validly cited but fail a `stripped_unsafe` condition (section 3 (a) to (d), the number part of (c) judged against the fact sheet's numbers of section 4) ÷ first-reply sentences; the application's `stripped_unsafe` rate beside it; every sentence whose status the evaluator does not reproduce is listed as an evaluator/application disagreement (the "unconfirmable" category is retired) | none (diagnostic) |
| M7 | LLM failure events | transport, budget, unusable, by section | none |
| M8 | Requests and cost per landscape | `llm_calls` rows; known INR, plus worst case of unknown-cost requests as a range | none; plan expects 2 calls |
| M9 | Cost per new topic | Phase 4's recorded extraction cost of the topic + M8 | ≤ ₹15 (1.5) |
| M10 | Landscape stage latency | wall clock of the paid build, p50 and p95 | none for the stage |

### 6.2 Structural checks (zero spend; every landscape built)

| Id | Check | How | Target |
|---|---|---|---|
| S1 | Number of themes | final themes per landscape; distribution reported | 4 to 8 (definition of done); see P6-D5 |
| S2 | Singleton themes | themes with one paper | 0 |
| S3 | Silhouette | evaluator's own numpy silhouette (cosine distance) from `paper_embeddings` and the final memberships; compared with the reported value (tolerance 1e-6); `k` = `candidate_themes[k_before_merge]`, `silhouette` = `candidate_silhouettes[k_before_merge]` (1e-6), and `k_before_merge` is the smallest candidate within 1e-9 of the best silhouette among candidates with `candidate_themes` ≥ 3 (all candidates if none). The dendrogram itself is **not** independently checked: only the choice rule over the reported candidates and the final silhouette are | mean over landscapes ≥ 0.20 (17.1) |
| S4 | Final citation validity | markers in the final overview that are valid ÷ markers; and evaluator-split sentences with at least one valid and no invalid or malformed marker ÷ sentences. The allowed set must be a subset of the landscape's papers, and (added 2026-11-17) `coverage.overview.allowed_ids` must equal, as a list, the ids of the markers printed in `coverage.overview.sheet` (section 4); a missing sheet fails | 1.00 and 1.00 on every landscape, and both allowed-set conditions |
| S5 | Kept sentences unchanged | the final overview is exactly the kept sentences of the reply it came from, in order | every landscape |
| S6 | Labels never empty; fallback basis | every final title has a content word; a fallback label (title and description) equals the one its stated basis gives from the theme's rendered vocabulary in coverage, by the fallback rule of section 3 (plain-text skipping; `concepts`, `top_paper_title` or `theme_number`; the basis must be the first that applies) | every theme |
| S7 | Supplied vocabulary is real | every supplied concept is a concept of a member paper in the database; every supplied title is a member's title; both compared as rendered in the fact sheet (the contract's sanitisation, section 17, 2026-11-17) | every theme |
| S8 | Open-problem provenance | every member resolves: insight exists, belongs to the paper, is `ok`, of a selected paper; its limitation text is stored; its quote is a stored evidence span of that insight's `limitations` with offsets inside the paper's source text; only usable papers contribute; `frequency` equals the distinct papers among members; the groups, their order and their representatives equal the evaluator's own replay of the declared greedy complete-linkage rule (section 3) on the limitations of usable papers that have a `limitations[i]` span with a non-blank quote, each member showing the smallest such span id, embedded with the injected embedder; no group holds a pair below 0.82; at most 5 groups | every member, every landscape |
| S9 | Timeline consistency | bucket counts plus the undated count equal the selected papers; every year from min to max present (zero buckets included); `top_paper_ids` of a bucket have that year; `new_concepts` equal the evaluator's recomputation of the declared rule (section 3) from the landscape's stored edges and paper dates, in the declared order. The pruned concept set is taken from `graph.nodes[]`, not recomputed, so that part is not independent | every landscape |
| S10 | Coverage accuracy | every number parsed from the statement text (own regex) and every structured field equals the evaluator's recomputation from the database and the run records, by code that imports nothing from `app.landscape` | every number, every landscape |
| S11 | Determinism | two builds from the same snapshot and the same replies (replayed through `FixtureProvider`) give the same DTO JSON byte for byte, volatile fields (C5) excepted; the deterministic sections of the zero-spend build (6.3) equal those of the paid build | every landscape |
| S12 | Re-run | a second run on the same database: 0 `llm_calls` rows added, no new `landscapes` row, same `is_current` row | every topic |
| S13 | Versioning and edges | after builds: exactly one `is_current` per topic, earlier versions kept with `is_current = false`; every landscape-scoped edge of the landscape just built, checked straight after its build, has an `insight_id`; their count equals the topic's provenance-carrying edges at build time, i.e. the global edges whose source is a usable selected paper and whose `insight_id` is that paper's checkpoint insight id (C3; changed 2026-11-16), counted by the evaluator from the database just before the build; no scoped edge has any other source or insight; no stored `RELATED_TO`. Older versions' edges are not re-checked: `insight_id` is `ON DELETE SET NULL`, so a later re-extraction of a member paper can leave them NULL (a known limit, not a failure) | every topic |
| S14 | Transactionality | a fatal provider error injected on the label call, and again on the overview call: job failed, no landscape, theme, paper or scoped-edge row left; previous `is_current` unchanged | both cases, on 3 development topics |
| S15 | Abstention | the 3 too-few topics abstain with the typed error and no request; no topic with ≥ 6 usable papers abstains; the 6 no-paper topics fail typed with no request | all |
| S16 | `data/out` file | equals the DTO reloaded from the database (C5), the reload made straight after the build (a later reload may differ once shared rows change: C5, 2026-11-16) | every landscape |
| S17 | LLM call sites (plan 13.3) | application test; the evaluator does not duplicate it | test passes |
| S18 | Shown model text is plain (added 2026-11-17) | every shown theme `title`, `description` and `distinguishes_from`, and every sentence of the final `overview_md` (shown sentences, section 4: the residue after removing well-formed markers, nothing else changed, so a line break or tab inside a sentence fails), satisfies the evaluator's plain-text rule (`eval/landscape_rules.py`). Fallback labels and template overviews included; on B0 builds and, if P2 runs, on model-written ones. Each failing string is listed with its characters | every shown string, every landscape |
| S19 | Usable flags (added 2026-11-17) | `papers[]` is exactly the selected papers of the source job's rank checkpoint, in rank order (the checkpoint's `rank`, else its position); each `papers[i].usable` equals the evaluator's C3 recomputation (checkpoint insight exists and is `ok`); `coverage.numbers.papers_usable` equals the number of true flags | every paper, every landscape |

**Diagnostics beside S1 to S3 (no target):** theme size distribution and the largest theme's share
of papers (linkage can make one large cluster); k before and after the singleton merge; the
silhouette and number of themes of every candidate k; themes with fewer than 3 papers; duplicate
titles within a landscape (raw and final). (The input-order shuffle diagnostic is dropped:
section 17.) Beside S8: groups of size ≥ 2,
share of limitations grouped, and the share of groups with a member pair below 0.82 (chaining;
expected 0 under greedy complete linkage, kept as a check).
Beside S4: sentences where the evaluator's and the application's splits disagree, listed; and
(added 2026-11-16, changed 2026-11-17) shown sentences failing a `stripped_unsafe` condition
other than the plain-text one, the number condition judged against the sheet, listed, with
whether the sheet carries its delimiters. Beside S6: the count of fallback themes by basis.
Beside S8: the number of limitations excluded for having no span (expected 0). These listings
have no target. The plain-text listings that stood beside S4 and S6 (2026-11-16) moved into S18
on 2026-11-17, where they are a verdict (section 17).

### 6.3 Zero-spend builds

Every snapshot topic is built with a stand-in provider (injected through the client factory, C1)
that refuses every request, so each section's first call and retry are unusable and labels and
overview take the fallback path (a refusal is not retried by the client, so no backoff waits are
incurred; transport failures are covered by P15). This build (**B0**) gives
every structural check of 6.2 on deterministic content, with no spend. The paid build (**B1**,
step P2) replays later from its recordings for S11.

## 7. Planted-error tests (Diagnostic of the safety net; zero spend)

Scripted replies, built by the evaluator from each topic's supplied vocabulary and allowed ids
(read from coverage, section 3) and served by an injected provider. They measure the validators, not how
often the model errs. Each type is applied to every development topic and every held-out
landscape topic, after the freeze. Reported: per type, cases and the share handled as expected.

| Type | Planted reply | Expected |
|---|---|---|
| P1 | One title with an out-of-vocabulary content word, retry valid | first reply flagged; retry label shown |
| P2 | Same, retry also violating | fallback label; coverage records both violations |
| P3 | Out-of-vocabulary word in a description only | flagged as P1 / P2 |
| P4 | Title using another cluster's concept, absent from this cluster's vocabulary | flagged |
| P5 | Title of in-vocabulary words differing only in case or a plural `s` | **not** flagged (false-positive check) |
| P6 | Title over the word cap; missing or unknown cluster id; non-JSON; refusal | unusable → retry → fallback if repeated |
| P7 | A cluster with no plain concept label (none, or only non-plain ones; widened 2026-11-16), both attempts violating | fallback from the best-ranked plain member title (`theme_number` if there is none), exactly as section 3 builds it, non-empty |
| P8 | One sentence citing `[arXiv:9999.99999]` | stripped, logged as invalid |
| P9 | One sentence with no marker | stripped, logged as uncited |
| P10 | A listed paper cited in a wrong format: `(arXiv 2005.11401)`, `[2005.11401]`, bare `arXiv:2005.11401`, versioned `[arXiv:2005.11401v2]`, two ids in one bracket | every form stripped as uncited (the application's declared marker rule, section 3) |
| P11 | A sentence citing a landscape paper that was not in the supplied list | stripped as invalid |
| P12 | A sentence with one valid and one invalid marker | stripped as invalid |
| P13 | Exactly 20% of sentences bad; then just over 20% | kept with strips; template |
| P14 | Empty overview; every sentence bad | template |
| P15 | Transport failure on every attempt; and, separately, `max_llm_requests_per_job` = 1 (the lowest `Settings` allows) with a violating first label reply, so the retry and the overview are refused by the budget | fallback; coverage records `transport` / `budget` |
| P16 | Fatal provider error | job fails, no partial landscape (S14) |
| P17 | A sentence that cites a supplied paper but states something the paper does not say | **expected not caught**: the rule checks the marker, not the claim |
| P18 | A title of in-vocabulary words that names the wrong theme (e.g. swapped between two clusters whose vocabularies overlap) | **expected not caught** where the words are in both vocabularies |
| P19 | A `distinguishes_from` clause with a word in neither cluster's vocabulary | that field dropped, no retry, title and description kept |
| P20 | (added 2026-11-16) One validly cited sentence in ten that fails a safety condition: Markdown emphasis, an HTML tag, a link with `://`, a numbered reference `[1]`, a valid marker beside a malformed one, a bare "arXiv" mention, a marker as link text `[arXiv:ID](javascript:x)`, an image `![arXiv:ID](//host/p.png)`, a line break inside the sentence | stripped, logged as `stripped_unsafe`; overview stays model-written. (No variant plants a number outside the fact sheet: when P20 was fixed the sheet text was not in coverage; the variants are not extended on 2026-11-17. Planted material now reads the allowed ids and numbers from the sheet, section 17) |
| P21 | (added 2026-11-16) A label string outside the plain-text rule and otherwise valid: Markdown in a title (repeated; then a valid retry), a `://` link in a description (repeated), Markdown in a `distinguishes_from` clause | title or description: whole reply unusable (`label/unusable` event, no `raw` record) → retry → every theme `llm_retry`, or every theme fallback if repeated; clause: dropped alone, no retry, label shown as `llm` |

P17 and P18 are the point of the table, as type 5 was in Phase 4: they show which errors only a
judgement of meaning could find, and none is available (P6-D1).

## 8. What needs money, and what is reported without it

- **Zero spend, always run:** sections 6.2, 6.3 and 7 on every development and held-out topic;
  M8 to M10 for the zero-spend builds; M9 as an **upper bound**: recorded extraction cost plus the
  landscape's worst case computed from the real request sizes and `max_tokens` (seen by the
  stand-in provider in B0 and in the retries of section 7). If every in-scope topic's bound is
  ≤ ₹15, M9 is met without any paid call.
- **Paid step P2 (held-out landscape calls):** M1 to M8 and M10 on real replies, S4 to S6 and
  S18 on model-written overviews and labels, S11 on replayed replies.
- **If P2 is never approved,** the report states: raw vocabulary violation, retry, fallback, strip
  and template rates on real replies, real landscape cost and latency: **not measured**; citation
  validity met (or not) **on template overviews only**, not measured on model-written overviews;
  every label shown in the held-out builds is a fallback label.

## 9. Intervals and seeds

- Unit: the topic. Bootstrap: 10,000 resamples of topics, percentile 95% intervals, seed
  **20261115** for everything in this protocol; the order-shuffle diagnostic that was to use seeds 1 to 5 is dropped (section 17).
- With 12 topics, intervals are wide; they are reported, not narrowed by pooling items as if
  independent.
- Counts (topics, themes, sentences, members) are reported with every figure.

## 10. Independence rules

- **Who writes what.** The implementer (`synthesis-engineer`) writes `backend/app/landscape/`,
  the prompts and their tests, and never edits `eval/**`. The evaluator writes `eval/**`, its
  tests and this protocol's log, and never edits `backend/app/**`, prompts or configuration; a
  measure that needs an application change is handed back as a contract request.
- **Code independence.** Evaluator code imports from the application only the stage entry (C1),
  the DTO for parsing, storage models, `app.llm` types for provider injection, `FixtureProvider`
  and `app.llm.pricing`. It implements silhouette, tokens, vocabulary, markers, sentence splitting,
  timeline, open-problem resolution and coverage recomputation itself. The evaluator does not read
  `backend/app/landscape/` or its tests; it works from the contract.
- **What the implementer sees.** Development topics only (section 5.1), including real replies
  if P1 is approved. Never `test-1` data, held-out landscapes or their figures before the Phase 6
  closeout. Every brief to the implementer says not to open `data/eval/runs/test-1/` or
  `data/eval/phase6/`.
- **Frozen constants.** k in [3, 8], abstention minimum 6, strip limit 0.20, open-problem
  threshold 0.82, top 5 and the title word cap are fixed before the held-out run and never tuned on
  held-out topics. 0.82 is the plan's value and is **unvalidated**: the report may say "limitations
  at cosine ≥ 0.82 are shown as one group", never that a group is one problem. A change to it
  before the held-out run needs a logged reason that does not come from results; after, it is
  "after test exposure".
- **Prompts.** Developed on development topics only. A prompt changed after held-out results needs
  a new version (the registry pins files by sha256), and any figure for it is "after test
  exposure".
- **Phase 5 stays as it is.** The merge threshold (0.98), the normaliser, the alias table, the
  regression snapshot and the SciCo and SciREX rules are untouched; no Phase 6 work writes alias
  entries.
- **No labels of any kind.** No human, panel or model judges anything in Phase 6 (P6-D1).

## 11. Known limits

- Twelve in-scope held-out topics, from one frame, 2024 to 2026 abstracts in four categories.
- Held-out topics were already used in Phases 4 and 5 (section 5.2).
- Every quality question (coherent themes, accurate overview, supporting citations, real open
  problems, usefulness) is not measured.
- Raw rates depend on one model, one prompt version and one `max_tokens`; they do not carry over
  to another.
- Theme labels and open problems inherit Phase 4's unmeasured claim precision and Phase 5's
  merge behaviour (embedding stage near inert; variants kept apart), so a sparse concept list can
  push labels to fallback for reasons outside Phase 6.
- The evaluator's sentence and vocabulary rules are one reasonable reading of the plan; where they
  disagree with the application's, the disagreement is a finding, not proof of either being wrong.
- A topic's graph depends on build order (Phase 5); the order is fixed (frame order).

## 12. Judging the targets

Verdicts as in Phase 4, section 12: **met (with confidence)**, **met (point estimate only)**,
**missed**, **not verified / not measured**, each with its reason. Plan targets are shown beside
the figures, never replaced by them.

| Target (source) | Measured by | Verdict rule |
|---|---|---|
| 4 to 8 themes per topic (definition of done) | S1 | met if every held-out landscape has 4 to 8; otherwise missed, with the distribution and the share in range (interval). On the 3 gold topics: reported as the plan's checkpoint, **labelled development** |
| "Coherent" themes; "do these themes make sense" ≥ 4/5 (17.1) | none | **not measured** (P6-D1) |
| Silhouette ≥ 0.20 (17.1) | S3 | met with confidence if the lower bound of the mean is ≥ 0.20; point estimate if the mean is ≥ 0.20; missed otherwise. Diagnostic of separation only |
| No singleton themes (12.1) | S2 | met if 0 everywhere |
| Label vocabulary violation rate ≤ 0.10 (16.1) | M1 | met with confidence if the upper bound is ≤ 0.10; point estimate if the point is ≤ 0.10; missed otherwise; **not measured** without P2 |
| Citation validity 1.00 (17.1, definition of done) | S4 | met only if every landscape scores 1.00 on both parts (no partial credit); stated as "on template overviews only" without P2 |
| Factual consistency ≥ 0.90; 20 sentences checked (17.1) | none | **not measured** (P6-D1) |
| Both fallbacks implemented and tested (definition of done) | application tests; section 7 | met if the tests pass and P2, P7, P13, P14, P15 behave as expected |
| Coverage statement accurate (definition of done) | S10 | met if every number on every landscape matches |
| Assembler transactional (definition of done) | application tests; S13, S14 | met if all pass |
| Re-run makes 0 calls, no new version | S12 | met if every topic; no partial credit |
| Deterministic output | S11 | met if every landscape |
| Open problems cited, never generated (12.5) | S8 | met if every member resolves |
| Timeline correct, no missing years (Phase 6 tests) | S9 | met if every landscape |
| Shown model text is plain (contract invariant, 2026-11-17) | S18 | met if every landscape (every shown string; no partial credit); stated as "on fallback labels and template overviews only" without P2 |
| Usable flags match C3 (contract C3, 2026-11-17) | S19 | met if every landscape |
| Abstention below 6 usable papers | S15 | met if all three cases abstain and nothing else does |
| Cost per new topic ≤ ₹15 (1.5) | M9 | met with confidence if every in-scope topic ≤ ₹15 including unknown-cost worst cases; or met as an upper bound without P2 (section 8) |
| Latency, topic → landscape ≤ 5 min p50 (1.5) | none end to end | **not measured** in Phase 6 (stages ran at different times; Phase 7/9). M10 and a composite sum of recorded stage times are diagnostic |
| "Your honest judgement that the overview is useful" (definition of done); "would this save me a week" (1.5) | none | **not measured** (P6-D1) |

## 13. Decisions

| Id | Decision | Date |
|---|---|---|
| P6-D1 | No human review and no AI judge in Phase 6, decided by the owner on 2026-11-15: subjective metrics are reported as not measured. This conflicts with plan 17.1 (themes rated 1 to 5; 20 sentences checked), 17.4 and step C3 (an LLM narrative judge trusted after a human-agreement check on 20 samples: D2 leaves no one to do the check), and the Phase 6 definition of done ("coherent", "useful"). Resolved: these are **not measured**; no judge, panel or labelling task is designed or built, `eval/judges/narrative_judge.py` is not written, and the plan is not edited (as Phase 4's D3 and Phase 5's P5-D7 did) | 2026-11-15 |
| P6-D2 | No labelled external data exists for Phase 6 that we know of, so no figure is verified (other papers). Considered and not used: generic sentence-similarity or paraphrase corpora for the 0.82 grouping (they label "similar meaning", not "the same limitation"; a proxy); datasets of paper limitations made for generation (none known to label which statements say the same thing); SciCo (concept mentions, not limitation sentences); paper-level field-of-study labels such as those in SciDocs-style benchmarks for themes (whole fields, too coarse for themes within one topic); the survey/citation evidence in `eval/truth/` (no theme labels; mapping themes to it needs judgement). The vocabulary rule is definitional and needs no external data. Both stay **not measured** rather than proxied | 2026-11-15 |
| P6-D3 | Split: `pilot-3` and the development pools are development; the 16 completed `test-1` topics are held out and scored once on the frozen system, with the groups and expected behaviours of section 5.2 | 2026-11-15 |
| P6-D4 | The third gold topic is `mi`, by the criteria of section 5.1, fixed before any output; not changed after results | 2026-11-15 |
| P6-D5 | The plan says k in [3, 8] (12.1) and 4 to 8 themes (definition of done). The system keeps [3, 8]; the target is judged as 4 to 8 on final themes (after the singleton merge, which can leave fewer than 3); a landscape outside 4 to 8 misses for that topic | 2026-11-15 |
| P6-D6 | Headline model-behaviour figures are **raw** (before retry and stripping); final rates are 1.00 or near it by construction and are reported only as structural checks | 2026-11-15 |
| P6-D7 | The evaluator's own token, vocabulary, marker and sentence rules (section 4) give the headline figures; the application's coverage figures are reported beside them with every disagreement listed | 2026-11-15 |
| P6-D8 | The validators are measured by planted errors (section 7), including two types expected not to be caught | 2026-11-15 |
| P6-D9 | Paid steps, caps and the zero-spend fallback of sections 8 and 15; the protocol is complete without any paid step | 2026-11-15 |
| P6-D10 | The 0.82 open-problem threshold is the plan's value, unvalidated and frozen; only diagnostics are reported about it | 2026-11-15 |
| P6-D11 | `edge-out-of-scope` is excluded from rate pools and included in structural checks; its full map is reported as a finding (abstention is size-based) | 2026-11-15 |
| P6-D12 | Abstention cases (3 too-few, 6 no-paper) count only in S15; they are never in a rate's denominator | 2026-11-15 |
| P6-D13 | A prompt or constant changed after the held-out run gives "after test exposure" figures only; no new held-out set exists without a new frame and paid extraction | 2026-11-15 |
| P6-D14 | Silhouette is recomputed by the evaluator and reported as separation only, with the note that k was chosen to maximise it | 2026-11-15 |

## 14. Order of work

| Step | Work | Network | Spend |
|---|---|---|---|
| 1 | This protocol | no | none |
| 2 | Contract C1 to C5, the fields and the declared rules of section 3, and the model (A1) fixed by the main session (done 2026-11-15); the implementer builds to them | no | none |
| 3 | Harness: snapshot copies, stand-in and scripted providers, evaluator rules (section 4), checks S1 to S16, planted-error builder, bootstrap; tested on synthetic data and a stub of the contract | no | none |
| 4 | Implementation on development topics, with fixtures (`USE_LLM_FIXTURES`) by default | no | none |
| 5 | **Optional, paid P1:** real landscape calls on development topics | no (API only) | cap ₹8 |
| 6 | **Optional, paid X:** extraction of `grpo` and `mi` on the `data/app.db` copy, recorded (an ingest, network and free, first if either is not ingested there) | API; arXiv only if not ingested | cap ₹30 |
| 7 | Freeze: system record (section 2.1); worst case per landscape recomputed from real request sizes | no | none |
| 8 | Held-out zero-spend scoring: graphs, B0 builds, sections 6.2, 6.3, 7, S12 to S15 | no | none |
| 9 | **Optional, paid P2:** held-out landscape calls, 13 landscapes, recorded; then offline scoring of 6.1 and S4 to S6, S18, S11 | no (API only) | from the ₹25 cap |
| 10 | Gold-topic checkpoint (`rag`, and `grpo`, `mi` if extracted) on the frozen system, labelled development (zero-spend; real replies only within P1) | no | within P1 |
| 11 | Report; results table and wording handed to the main session for the closeout | no | none |

## 15. Budget

**Separate from the Phase 4 cap.** `data/eval/spend.json` belongs to the Phase 4 protocol (₹150,
₹96.89 spent) and is not drawn on. Phase 6 keeps its own ledger, `data/eval/phase6/spend.json`,
with the same rules: every request reserves its worst case before it is sent, and a landscape (or
extraction job) starts only if its worst case still fits. **Nothing is spent until the owner
approves a step.**

**Worst case per landscape request** (`app/llm/pricing.py`, `worst_case_usd`): `(B_in × 0.20 +
T × 0.50) / 10^6` USD for `claude-haiku-5-5` at the standard tier (`B_in` < 100,000), where 0.20 is
the dearest input rate (1-hour cache write) and 0.50 the output rate. `T` = 4,096 for each call
(contract, section 2). Input sizes are estimates, re-checked at step 7 against the real ones:

- labels: `B_in` ≤ 24,000 bytes (system ≈ 3,000, schema ≈ 1,500, fact sheet for 8 clusters ≈ 9,600,
  40 member titles ≈ 4,800, retry feedback ≈ 1,000, margin);
- overview: `B_in` ≤ 16,000 bytes.

| | T = 4,096 (contract) | T = 8,192 (history only: the value first considered) |
|---|---|---|
| Label request | 0.006848 USD | 0.008896 USD |
| Overview request | 0.005248 USD | 0.007296 USD |
| Per landscape, at most 16 requests (2 sections × 2 logical calls × 4 attempts) | 0.096768 USD = **₹8.23** | 0.129536 USD = ₹11.01 |

(₹85 per US dollar, as Phase 5 assumed; `USD_TO_INR` must be set.) **Central estimate:** about
4,000 input and 800 output tokens for labels, 3,000 and 1,200 for the overview: about 0.0017 USD,
**₹0.14 per landscape**; about ₹0.45 with a retry in each section and long output.

| Step | Landscapes or jobs | Central | High | Cap |
|---|---|---|---|---|
| P1 development calls | ≤ 6 topics × ≤ 3 prompt rounds = 18 landscapes | ₹2.5 | ₹8.1 | **₹8** (a sub-cap of the ₹25) |
| P2 held-out calls | 13 landscapes | ₹1.8 | ₹5.9 | the rest of the ₹25 |
| Admission reserve | one landscape's worst case must fit | | ₹8.23 | |
| **Landscape calls (P1 + P2)** | | **₹4.3** | **₹14 + reserve ₹8.23 ≈ ₹22.2** | **₹25** |
| X extraction of `grpo`, `mi` (optional) | 2 jobs; admission needs the ₹25 job cap to fit, so the second starts only if the first cost ≤ ₹5 (RAG cost ₹3.53; `test-1` median ₹3.40, highest ₹4.36) | ₹7 to ₹9 | ₹50 if both could reach the job cap; prevented by the admission rule | **₹30** |

**Admission.** Every request, in every step, is admitted against the ₹25 landscape cap (its
worst case must fit). The P1 sub-cap limits P1's *settled* spend: no P1 landscape starts once
P1 has spent ₹8, so P1 can overrun it by at most one landscape's actual cost.

**P2 start rule:** P2 starts only if the remaining landscape budget is at least
`13 × c_ref + w`, where `w` is one landscape's worst case and `c_ref` the highest cost of a
frozen-system development landscape in P1 (unknown-cost requests at their worst case), or ₹0.45
(the high estimate above) if P1 was not run. Otherwise P2 does not start and the owner is asked.
If the budget still runs out mid-run, the remaining landscapes (in frame order, which does not
depend on results) take the budget fallback, are reported as such, and are not "observed" for M1
to M6.

If step 7 gives a worst case per landscape above ₹8.23, the arithmetic is redone and, if the caps
no longer cover the high case, they are re-submitted to the owner before any paid step.

## 16. Needs the owner

Only these; everything else is settled above.

1. **Acceptance of this protocol for commit.**
2. **The landscape-call cap of ₹25** (P1 sub-cap ₹8), separate from Phase 4's cap, or a smaller
   one: ₹15 still satisfies P2's start rule without P1 (13 × ₹0.45 + ₹8.23 = ₹14.1).
3. **P1** (development landscape calls): approve or decline. Declining means prompts are written
   against fixtures only.
4. **X** (extraction of `grpo` and `mi`, cap ₹30): approve or decline. Declining means the plan's
   3-gold-topic checkpoint is reported on `rag` only, with `grpo` and `mi` not measured.
5. **P2** (held-out landscape calls, 13 landscapes): approve or decline, with the consequences
   in section 8.

Each paid step is approved separately, once, and run by the main session with the exact command
the evaluator supplies at that point.

## 17. Deviation log

| Date | Change | Reason | Decided by |
|---|---|---|---|
| 2026-11-15 | **S10 definitions** (the protocol named the coverage numbers but not how the evaluator recomputes them): `queries` = entries of the search checkpoint's `queries_used` (the topic's stored queries if absent); `papers_found` = its `unique_count` (else the pool size); `papers_ranked` = the pool (`search.paper_ids`); `papers_selected` = rank-checkpoint entries; `papers_usable` = C3; `extraction` = statuses of the selected papers' checkpoint insights (`missing` = none, or the row is gone); `year_min`/`year_max` over the dated selected papers; `generated_on` = UTC date of `provenance.generated_at`; prompt versions from the landscape job's `llm_calls` (not checked when that section sent no request). A statement number must equal one recomputed figure, after removing model names, prompt versions and the topic text | Ambiguity found while building the harness (step 3), before any landscape output existed; no measure or target changed | eval-engineer |
| 2026-11-15 | **Readings of S5, S7, S9, S13 and S11.** S5: once the kept sentences are removed in order, only whitespace, heading lines and list-bullet markers may remain. S7: a supplied concept is real when a concept with that exact canonical label is reached from a member by a landscape-scoped edge. S9: a paper "mentions" a concept when a landscape-scoped edge goes from it to the concept. S13: "the topic's provenance-carrying edges" = global edges from the selected papers with `insight_id` set, counted just before the build; since `RELATED_TO` cannot be stored (the relation enum's CHECK), the check also fails on any `RELATED_TO` edge not marked derived in the document. S11: `coverage.numbers.generated_on` and that date in the statement are masked with `generated_at` (they are derived from it), with `coverage.llm` cost and latency keys | Same as above; these fix what each check reads, not what it requires | eval-engineer |
| 2026-11-15 | **Snapshot preparation** (section 5.2 and the rank-checkpoint change of commit `67e0cb8`): each recorded topic is re-run through `extract_topic` with a provider that reports the recorded model (so every recorded insight is a cache hit) and refuses any request as fatal, rather than replaying replies through `FixtureProvider` (a replay under the fixture identity would make new insight rows, and a paper the run never extracted has no reply anyway). `extract_topic` re-ranks with today's clock and takes no clock argument, so a topic is prepared only if its replayed selection equals the recorded one as a set; otherwise it is listed `selection_changed` (or `replay_failed`), counted as not built, and never repaired | Needed to build landscapes from Phase 4's recordings with zero spend; the rule is fixed before any snapshot is made | eval-engineer |
| 2026-11-15 | **Planted errors, S14 and M2/M9 mechanics.** The label_v1/overview_v1 reply schemas are not in the contract, so planted replies use a provisional codec; the held-out scoring command refuses to run until the codec is bound to the contract's schemas. S14 runs on the first 3 development topics with a stand-in that refuses one section and gives the other a fatal error; P16 is the same test through scripted replies on every topic. M2's `distinguishes_from` rate is reported with the application's figure only until coverage names the contrasted theme. M9's landscape worst case = 8 requests at the largest label request seen + 8 at the largest overview request seen (B0 and planted builds) | Contract gaps found in step 3; reported to the main session as contract requests | eval-engineer |
| 2026-11-15 | **Clustering: Ward linkage replaces average linkage, and the k rule counts themes after the singleton merge** (sections 2, 3 and S3 edited to match). Ward linkage on the unit vectors (merge cost \|A\|\|B\|/(\|A\|+\|B\|) × squared Euclidean distance between cluster means; on unit vectors that distance is 2 × cosine distance). For every k in [3, 8] the cut is made, singletons are merged (nearest cluster by average cosine distance, smallest input position first, ties to the cluster with the smallest member position), and the cosine silhouette of the merged assignment is recorded. The chosen k has the best such silhouette among candidates that leave at least 3 themes (among all candidates if none does); ties within 1e-9 go to the smallest k. A point in a singleton cluster scores 0; a single remaining theme has silhouette 0.0. S3 now checks `k = candidate_themes[k_before_merge]`, `silhouette = candidate_silhouettes[k_before_merge]` (1e-6) and the choice rule over the reported candidates, beside the evaluator's own silhouette of the final memberships; the dendrogram itself is not independently checked. **Clarifications in the same change (no measure changed):** the contract gains `clustering.candidate_themes` (k → number of themes after the merge); `candidate_silhouettes` now means the silhouette after the merge; `app/landscape/replies.py` fixes the reply shapes (`LabelReply`, `OverviewReply`), and the planted-error codec is bound to them; `coverage.labels.themes[].distinguishes_from_rank` exists, and the evaluator's M2 rate for `distinguishes_from` uses it; the generated-on date is volatile; `overview_md` is the kept sentences only, as paragraphs (no headings or bullets), so S5 no longer accepts heading or bullet residue; the output path is `<settings.data_dir>/out/<slug>.json`; `extract_topic` takes `now`, and the snapshot replay passes the recorded extraction job's `started_at` (keeping the `selection_changed` guard) | Found by the main session **on development data only, before any held-out snapshot or landscape output existed**: the pre-registered rule produced exactly one theme on all seven 40-paper development topics examined (the five frozen pools ranked offline to their top 40: `rag`, `grpo`, `mi`, `diffusion-models`, `speculative-decoding`; and `pilot-3`'s `hyperspectral-image-fusion` and `transformers`). Average linkage cut k = 3 as 38/1/1 or similar, the silhouette rule preferred that cut, and the singleton merge folded both outliers back. A read-only comparison of average, complete and Ward linkage under the new k rule on those seven topics (means): topics with 4 to 8 themes 0/7, 4/7, 6/7; largest theme's share of papers 0.78, 0.52, 0.39; silhouette 0.138, 0.112, 0.112; partition stability, mean adjusted Rand index over 60 resamples dropping 4 of 40 papers, 0.71, 0.49, 0.62 (10th percentile 0.38, 0.21, 0.39); share of resamples keeping the same number of themes 0.84, 0.47, 0.37; silhouette of the clusters in a TF-IDF space of titles and abstracts relative to random partitions of the same sizes, z = 2.2, 4.4, 6.0. Limits: seven development topics; structural and lexical diagnostics only, no judgement of theme quality (P6-D1); the 0.20 silhouette target is expected to be missed under every linkage (it stays the target and is judged as written); Ward's number of themes is the least stable under resampling; the comparison script was a one-off and is not part of the harness. The choice is frozen from here; held-out topics were not opened | owner |
| 2026-11-15 | **The input-order shuffle diagnostic (section 6.2, seeds 1 to 5) is dropped.** It needs the clustering run on a shuffled paper order, and the stage takes its order from the stored rank checkpoint: through the contract the evaluator can only change that order by rewriting checkpoints in a copy (which changes ranks, roles and every rank-ordered field, not only tie order), or by calling the clustering code directly, which section 10 forbids. It was a diagnostic with no target | No contract-level way to measure it without breaking code independence | eval-engineer |
| 2026-11-16 | **Plain-text rule and labels** (sections 2 and 3 edited to match). Every shown theme title, description, `distinguishes_from` clause and overview sentence may hold only letters (`str.isalpha`, except the invisible Hangul fillers U+115F, U+1160, U+3164, U+FFA0), decimal digits (Unicode Nd), the space character and `. , ; : ' " ( ) - / & % + ! ?` plus `‘ ’ “ ” – —`; a string containing `://` or `www.` (any case) fails; nothing is repaired. A title or description that fails (after collapsing whitespace runs) makes the whole label reply unusable (`invalid_output`, event `unusable`): one retry, then fallback for themes still unlabelled; an unusable reply has no `raw`/`retry` record. A failing `distinguishes_from` clause is dropped alone, no retry. **Fallback labels** use only plain rendered concept labels and member titles, skipping others whole: `concepts` (first 2 joined by " & "; description up to 5 joined by ", "), else `top_paper_title` (first 6 words of the best-ranked plain member title other than `(untitled)`; description the whole title), else the new basis **`theme_number`** (`Theme <rank>`; `A group of <n> papers.`). **Known and accepted limits:** bare domains and scheme-like text without `://` (`example.com/x`, `mailto:x`) are plain text; look-alike letters from other scripts pass; `coverage` keeps the raw rejected text (label `raw`/`retry` records, stripped overview sentences), so a client must treat all of coverage as inert text. **Effect on measures (none changed, no target changed):** M1 to M3 are unchanged in definition; a first reply made unusable by a non-plain title or description leaves no `raw` record, so like every other unusable reply it is outside M1's and M2's denominators and appears only as a `label/unusable` event (M7). S6 now verifies a fallback label exactly (title and description) from the rendered vocabulary in coverage, because the contract now states the construction exactly; it fails if a fallback theme has no coverage entry (its basis cannot be checked). The plain-text rule on shown labels is listed beside S6 with **no target**; it is not added to any verdict, since that would add a measure. P7 now selects a theme with no *plain* concept label and expects the basis and strings section 3 gives (including `theme_number`). New planted type **P21** (non-plain title, description and clause). Planted "good" overview sentences no longer contain digits (ordinal words instead), since a number outside the fact sheet now makes a sentence unsafe and the evaluator cannot see the sheet text | Decided by the owner on 2026-11-16 as a security hardening of what model-written text may reach the stored document, not because of any result; **before any held-out snapshot or landscape output existed** | owner (harness changes: eval-engineer) |
| 2026-11-16 | **Overview sentence status `stripped_unsafe`** (section 3 edited to match; as corrected by the owner after the security review on the same day, before any held-out output). Order: `stripped_invalid` (any well-formed marker outside the allowed ids); `stripped_uncited` (no valid marker: none, or malformed only; or a heading); `stripped_unsafe` when validly cited but (a) it holds a malformed marker, (b) a well-formed marker does not stand alone (before it: start, space or `(`; after it: end, space or `. , ; ! ? )`), (c) its residue (every well-formed marker replaced by a space, nothing else changed, so line breaks stay) holds `[` or `]`, "arxiv" in any case, an arXiv-shaped id (`dddd.dddd`/`dddd.ddddd` not preceded or followed by a digit), a character outside the plain-text rule, or a number token not among the fact sheet's numbers (membership only), or (d) it does not start with a letter, digit, straight or curly opening quote or `(`, or starts with digits followed by `.` or `)`; else `kept`. Number tokens are maximal digit runs with `.` or `,` between digits; the fact sheet's numbers are those of the overview sheet text plus the selected-paper count and each theme's rank and paper count. Unsafe sentences count as stripped for the 20% limit; each `coverage.overview.replies[]` record gains a `stripped_unsafe` count. **Behaviour change:** one valid plus one malformed marker was `stripped_invalid` and is now `stripped_unsafe`; valid plus invalid stays `stripped_invalid`. No planted case combined a valid and a malformed marker (P10 plants malformed forms alone, expected `stripped_uncited`, unchanged; P12 plants valid plus invalid, expected `stripped_invalid`, unchanged). **Not recomputable:** the fact-sheet text is not in coverage, so the evaluator cannot apply the number condition; it judges that condition only when every number token of the residue lies in the subset it can recompute (selected-paper count, theme ranks, theme paper counts) and otherwise counts the sentence as unconfirmable, never approximating it. **Measures:** M4 and M5 keep their definitions (a validly cited unsafe sentence is neither); M6's stripped count includes `stripped_unsafe`; a new **M6u** raw unsafe-sentence rate is added as a diagnostic with **no target** (evaluator's recomputable conditions, application's figure beside, unconfirmable count separate). S4 and S5 keep their definitions and verdicts (a shown sentence with a malformed marker already fails S4; S5 already fails on any shown non-`kept` sentence); beside S4 the shown sentences failing a recomputable unsafe condition, and those holding an unplaced number, are listed with no target. S10 reads `stripped_unsafe` like the other counts and fails on an unknown status. New planted type **P20** (nine variants, each expected `stripped_unsafe`); no variant plants an out-of-sheet number | Same decision and reason as the row above; **before any held-out snapshot or landscape output existed** | owner (harness changes: eval-engineer) |
| 2026-11-16 | **`coverage.labels.retried` reading (S10).** The check compared `retried` with "some theme has a `retry` record", which is wrong whenever the retry reply is unusable (no record; the zero-spend B0 build, where both label attempts are refused, is such a case). Now: True is required when a `retry` record or a `label_retry` request of the landscape job exists; False when neither exists, except that either value is accepted when a `label/budget` event exists (the contract does not say whether a retry refused by the budget before any request counts as made) | Found while absorbing the change above, before any landscape output existed; it fixes what the check reads, not what it requires | eval-engineer |
| 2026-11-16 | **Clarifications from A52 absorbed in S8 and S9; `landscape_min_usable_papers` bound.** S8: the replay excludes a limitation with no evidence span whose field is `limitations[i]` with a non-blank quote (grounding should never store one, so this differs from "the limitations of usable papers" only on inconsistent data) and fails if such a limitation is shown; each replayed member carries the smallest such span id and must equal the shown member's, so the span choice is checked; the excluded count is listed beside S8 (expected 0). S9: `new_concepts` within a bucket must be in the declared order (distinct landscape papers mentioning the concept, descending, then concept id; "mentions" as in the 2026-11-15 reading), so S9's equality now includes order. These are stated because the replay must follow the declared rule to be a replay of it. `Settings.landscape_min_usable_papers` keeps its default 6 (frozen, S15 unchanged); only its lower bound moved to 4 (clustering needs 4 papers); no measure changes | Application clarifications of 2026-11-16, before any held-out snapshot or landscape output existed | owner (readings: eval-engineer) |
| 2026-11-16 | **Landscape-scoped edges; S13's edge set re-read** (contract C3 and sections 3 and 6.2 edited to match; the 2026-11-15 reading of S13 above stays as history). A landscape-scoped edge is a copy of a global edge whose source is a **usable** selected paper and whose `insight_id` is that paper's **checkpoint insight id** (the insight in the extract checkpoint that makes it usable, C3). S13's "provenance-carrying edges" are now that set, computed by the evaluator from the database just before the build (was: global edges from any selected paper with `insight_id` set). The earlier reading contradicted C3 ("non-usable papers contribute no concepts") when a selected paper not usable in this topic carries global edges written by another topic's build (a paper shared by two topics takes the edges of the last build, Phase 5), and let a usable paper carry edges from an insight other than its checkpoint one. S13 also fails on a scoped edge outside that set (other source, or other insight), since an equal count alone would not show which edges were scoped; this states the same rule, it does not add a measure. S7 and S9 already read landscape-scoped edges and are unchanged. **Known limit:** scoped edges are `ON DELETE SET NULL` on `insight_id`, so a later re-extraction of a member paper leaves older landscape versions with NULL-`insight_id` edges; S13's "every landscape-scoped edge has an `insight_id`" is checked on the landscape just built, straight after its build, and older versions are not re-checked. No target changed | Found by the invariant review of the stage; C3 as written, not any result. **Before any held-out snapshot or landscape output existed** | owner's main session (S13 implementation: eval-engineer) |
| 2026-11-16 | **Where the reload data lives (C5).** The contract said everything the columns lack is stored in `landscapes.coverage`. Two things are instead in the landscape job's checkpoint, `jobs.checkpoint["map"]`, written in the same transaction as the landscape and immutable once the job is complete: `usable_paper_ids` (the `usable` flags) and `graph` (the graph job id, its finish time used as `as_of`, the display caps, the meta). The graph is not stored as JSON; a reload re-serialises it from the landscape-scoped edges and the shared `concepts` and `papers` rows. The `coverage` keys are unchanged. **Consequences:** a landscape whose job row is gone cannot be reloaded; a later change to shared rows (re-ingest, another topic's graph build, re-extraction) can make a later reload differ from the file written at build time, so S16 ("`data/out` file equals the DTO reloaded") is a statement about the reload made straight after the build, which is when the harness makes it (`run_checks`, right after each build). No check reads the usable flags or graph parameters from `coverage` or the checkpoint: usable papers are recomputed from the source job's rank and extract checkpoints (C3), S9 takes the pruned set from the reloaded `graph.nodes[]` as before, and no check compares the `usable` flags of `papers[]` with the evaluator's C3 recomputation (S11 compares them only between two builds; a gap noted, not filled: that would add a measure). No measure or target changed | Found while building the stage; no schema change was allowed in Phase 6. **Before any held-out snapshot or landscape output existed** | owner's main session |
| 2026-11-17 | **Decision 1: the overview fact sheet in coverage; S4 and M6u re-read** (contract change already made in the application: `coverage.overview` gains `sheet`, the overview fact-sheet text exactly as sent, delimiters included, identical for the first call and the retry, the retry's feedback line excluded; sections 3, 4, 6.1, 6.2 and 7 edited to match). By the evaluator's own rules: (a) the fact sheet's numbers = the number tokens of `sheet` ∪ {selected-paper count, every theme's rank, every theme's paper count}, so the `stripped_unsafe` number condition is fully recomputed and the "unconfirmable" category of M6u is retired: an application `stripped_unsafe` (or `kept`) the evaluator does not reproduce is listed as an evaluator/application disagreement; (b) the allowed citation ids = the ids of the well-formed `[arXiv:ID]` markers in `sheet`, in order of first appearance, which must equal `coverage.overview.allowed_ids` as lists: a failure condition of S4 (the protocol's existing definition of the allowed set, "exactly the papers supplied to the overview call", now checkable); "the allowed set must be a subset of the landscape's papers" is kept. The evaluator's `known_numbers` is bound to the sheet; the old subset (selected-paper count, theme ranks and sizes) remains only as a fallback that is reported as a contract failure: a document without `sheet` fails S4, is listed under `contract_failures` in the rates, and is refused by the planted-error material builder, which now reads the allowed ids and numbers from the sheet. The P20 variants are unchanged (none plants an out-of-sheet number) | Decided by the owner's main session under delegation, before any held-out snapshot or landscape output existed, not because of any result: the sheet makes a declared rule checkable that was not | owner's main session (harness changes: eval-engineer) |
| 2026-11-17 | **Decision 2: new structural check S18 "shown model text is plain"** (sections 4, 6.2, 8 and 12 edited to match). Every shown theme `title`, `description` and `distinguishes_from`, and every sentence of the final `overview_md` (the evaluator's split on the text as shown; the residue after removing well-formed markers, nothing else changed, so a line break or tab inside a sentence fails; a heading line, which S5 already fails, is judged as its own item) satisfies the evaluator's plain-text rule (`eval/landscape_rules.py`). Target: every shown string, every landscape, no partial credit; verdict "met" if all pass. Applies to B0 builds, to the planted builds as a diagnostic, and, if P2 runs, to model-written documents. The "not plain" listings that stood beside S4 and S6 with no target (2026-11-16 rows above, which said the rule was not added to any verdict) move into S18, details kept | The contract (dto docstring, 2026-11-16 deviation) promises the plain-text rule as an invariant of every shown string; the protocol's principle is that an invariant the system promises is checked everywhere (section 5.2, P6-D11); the evaluator already implements the rule independently. Decided by the owner's main session under delegation, before any held-out snapshot or landscape output existed, not because of any result | owner's main session (S18 implementation: eval-engineer) |
| 2026-11-17 | **Decision 3: S13's source condition confirmed.** A landscape-scoped edge outside the (usable selected paper, checkpoint insight id) set fails S13, as stated in the 2026-11-16 row above. Confirmed as the declared rule (contract C3) stated precisely, not a new measure: an equal count alone cannot show which edges were scoped. No text of S13 changes | Decided by the owner's main session under delegation, before any held-out snapshot or landscape output existed, not because of any result | owner's main session |
| 2026-11-17 | **Decision 4: new structural check S19 "usable flags"** (sections 6.2 and 12 edited to match). `papers[]` is exactly the selected papers of the source job's rank checkpoint, in rank order (the checkpoint's `rank`, else its position), each `papers[i].usable` equals the evaluator's C3 recomputation (checkpoint insight exists and is `ok`), and `coverage.numbers.papers_usable` equals the number of true flags. Target: every paper, every landscape; verdict "met" if every landscape passes. This fills the gap the 2026-11-16 C5 row recorded ("no check compares the `usable` flags ... with the evaluator's C3 recomputation") | C3 is the contract's definition of a usable paper and S8, S13 and S15 rely on it; the per-paper flags were otherwise unchecked (raised by the evaluator on 2026-11-16). Decided by the owner's main session under delegation, before any held-out snapshot or landscape output existed, not because of any result | owner's main session (S19 implementation: eval-engineer) |
| 2026-11-17 | **Contract frozen.** From this row on, the scoring contract (section 3 and the `LandscapeDTO` docstring), the checks S1 to S19 with their definitions, the measures of section 6.1, the planted types of section 7 and every target and verdict rule of section 12 are frozen for the held-out run. Any later change is a deviation, logged here, and every figure it affects is reported "after test exposure" | Freeze before step 8 (held-out zero-spend scoring); no held-out snapshot or landscape output exists at this row | owner's main session |
| 2026-11-17 | **S7's reading corrected to model the contract's fact-sheet sanitisation.** The 2026-11-15 reading compared each supplied concept with a stored canonical label, and each supplied title with a stored member title, by exact equality; but the contract (dto docstring, `coverage.labels.themes[].vocabulary`) says the supplied vocabulary is "exactly as rendered in the fact sheet", after sanitisation, so a label the sanitiser changes (cut at its cap, `"` or `[` replaced) failed although the application did what the contract says. Now a supplied concept is real when a concept reached from a member by a landscape-scoped edge has a canonical label whose sanitised form (cap 48 code points) equals it, and a supplied title is real when it equals a member's stored title sanitised (cap 150; `(untitled)` when empty). The sanitisation is the evaluator's own implementation of the documented rules (`eval/landscape_rules.py`, `sanitise`): in order, every whitespace character becomes a space; other Cc and Cf characters are removed; `"` becomes `'`; `[` and `]` become `(` and `)`; a run of two or more `<` (or `>`) becomes one; space runs collapse; the ends are stripped; the text is cut at the cap (code points, no ellipsis) and stripped again; an empty concept label is never supplied. Exact equality remains the special case of a label the sanitiser leaves unchanged; every other condition of S7 is unchanged. **No target, measure or threshold changes.** Found on development data (dev run `dev-1`: S7 failed on 2 of 4 development topics on labels cut at the cap) after the "Contract frozen" row but before any held-out snapshot or landscape output existed. The "after test exposure" consequence of the "Contract frozen" row is read as in P6-D13 and section 5.2: it applies to changes made once held-out output exists, so this correction is not "after test exposure". (That row's wording, "any later change", is broader than this reading; the reading is stated here so it is not applied silently) | The evaluator's reading omitted a transformation the contract states; it is corrected to the contract, not to the result: the check remains strict equality with the rendered text | owner's main session (S7 implementation: eval-engineer) |
| 2026-11-17 | **Report builder: presentation only, after held-out scoring** (`eval/landscape_report.py` only). Added to `report.md`: (a) S12, which `summary.structural.by_check` does not hold, read from each built topic's `s12` record (passed / failed counts, the failing topics with their failures, how many re-runs reused the current landscape), an S12 column in the per-topic table and `S12` in its "Failed checks" when it fails, with a note that S12 is read from the per-topic records, not from the summary; (b) a planted type with 0 applicable cases (P7 on the held-out topics) is shown as "**not exercised on these topics**" with the per-case `detail` the result records, partly applicable types show how many cases were not applicable, and the table is followed by "Behaviour shown only by application unit tests is not counted here."; (c) a section on the B0 builds read from the stored documents: themes per `label_source` and per `fallback_basis`, overviews per `overview_source`, B0 requests (sum of the per-topic `requests`, and the documents' `coverage.llm.requests` and events), the statement that B0's stand-in refuses every request so all shown labels are deterministic fallbacks and all overviews templates and real model-written labels and overviews were not evaluated (printed only when every theme is `fallback` and every overview `template`), requests logged across all zero-spend steps by purpose, and per topic the open problems shown, the largest group's frequency and S8's limitations, share grouped and groups of size 2+, with no verdict; (d) S13 versions and scoped edges per topic, the S14 case list, S16's counts, S15's case table, failing S11 topics; (e) a section 12 table that applies each verdict rule to check results already in the file (M9 as "met as an upper bound (without P2)" only when every in-scope topic's recorded bound is at most INR 15), saying "not in the result file" or "not determinable from the result file" where the rule needs something the file lacks (application test results; P7 not exercised); (f) the S3 mean silhouette is shown as "mean of N topics" instead of a numerator/denominator fraction (its numerator is the sum of per-topic silhouettes, so "2/12" read as a count of topics), with the count of in-scope topics at or above 0.20 taken from the per-topic silhouettes already recorded; S3 is the only bootstrapped mean in the report (S1's share and the paid rates are pooled counts and keep their fractions); (g) without P2, the S18 line reads "met, on fallback labels and template overviews only" and an S4 line "on template overviews only", as section 12 requires, in the structural section and the section 12 table; (h) the S14 line names the topics this split's S14 used and, on held-out, says the protocol's development S14 cases are in the development result and these are additional; (i) a per-topic M9 bound under section 8's worst-case definition beside the recorded one (next row). **No figure, check, measure, rule, target, planted type or result file changed**; nothing in `eval/` that computes a figure was touched; the held-out `result.json` was read, not re-run or modified. This is therefore not a change "after test exposure" to any measure | The report omitted or misrepresented results the held-out `result.json` already holds (S12 absent; P7's 0 applicable cases read as a pass; fallback-only content not stated; a mean shown as a count) | owner's main session (implementation: eval-engineer) |
| 2026-11-17 | **Disclosures found after held-out scoring (no measure, target or verdict changes).** (1) **S14 ran on held-out topics too.** `landscape_run` runs S14 per scored split on the first `S14_TOPICS = 3` built topics, so besides the protocol's 3 development topics (development run `dev-2`: rag, hyperspectral-image-fusion, text-to-motion-diffusion-model, 6 of 6 cases passed, as reported by the main session; that result file is not read here) it also ran on 3 held-out topics, cs-cl-1, cs-cl-3 and cs-lg-1 (held-out `result.json`: 6 of 6 cases passed). This was not logged before; it adds evidence and changes no verdict. (2) **M9's landscape worst case was computed from B0 requests only.** Section 8 and the 2026-11-15 row define it from the largest requests seen in B0 and in the planted builds; the scoring run's `landscape_worst_inr` used each topic's B0 requests only. Recomputed by the evaluator from the recorded request sizes in the held-out `result.json` (read only; the same `metrics.landscape_worst_inr` applied to every request logged for the topic, B0, S14 and planted, at the INR rate implied by the recorded figure): on every one of the 13 built topics the largest label request is 84 bytes longer in the planted builds than in B0 (e.g. cs-lg-3: 12,348 against 12,264 bytes), the overview maximum is unchanged, and the landscape worst case rises by INR 0.0126 per topic. The largest in-scope M9 bound goes from INR 10.34 to INR 10.35; every in-scope topic stays at or below INR 15, so the verdict "met as an upper bound (without P2)" is unaffected. The report now shows both bounds; `result.json` and `eval/landscape_metrics.py` are unchanged | Found by the closeout accuracy review after held-out scoring; disclosed, not corrected in the result, and not because of a verdict (none changes) | owner's main session (recomputation: eval-engineer) |
| 2026-11-23 | **Coverage statement: the model is credited only with text it wrote** (contract change after the freeze; `app/landscape/coverage.py` and the `build_coverage` call in `app/landscape/assembler.py`). The provenance clause used to read "theme labels and overview by M / label_v1 / overview_v1" whatever produced them, so every B0 build (all labels deterministic fallbacks, every overview the template) credited the model with text it did not write. It now depends on the themes' `label_source` values and `overview_source`: unchanged when every label and the overview are model-written (`llm` or `llm_retry`); "theme labels and overview are deterministic fallbacks; no model-written text is shown" when none is; otherwise "theme labels by M / V" (with ", some replaced by deterministic fallbacks" for a mix) or "theme labels are deterministic fallbacks", then "; overview by M / V" or "; the overview is the deterministic template". The clause adds no number, so S10 (which reads only the statement's numbers and the structured fields) is unaffected; `numbers`, every other coverage key, every check, measure, rule, target, planted type and verdict are unchanged. The held-out and development results were not re-run or modified; documents stored before this change keep the old wording. Any Phase 6 figure computed on this code from now on is **after test exposure** | The statement misattributed deterministic text to the model, found while seeding zero-spend demo landscapes in Phase 7; an accuracy fix, not made because of any result | owner (implementation: owner's main session) |
