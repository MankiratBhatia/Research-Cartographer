# Evaluation protocol: Phase 4 (extraction), Stage E

Status: **pre-registration draft.** This document fixes what will be measured, on what, and how
it will be judged *before* any evaluation data is collected. Decisions D1 to D6 are recorded
(section 13). Once this file is committed, any change is a
deviation and goes in the deviation log (section 16) with its date and reason. Results are never a
reason to change the protocol silently.

## 1. Purpose and the claims we want to be able to make

Research Cartographer is meant to work for arbitrary topics a user enters, not for a fixed set of
examples. The evaluation must therefore support statements of this form:

> On N topics drawn by a fixed, documented procedure from population P, and held out from all
> development, the system did X, with these intervals, and its weakest kind of topic did Y.

It cannot support "works for any topic". It can support claims about a declared population, and
it reports explicitly how the system behaves outside that population.

The product rule (plan section 16.2) makes errors asymmetric: a wrong claim shown to a user is a
broken product; a missing claim is a known limitation. The questions, in priority order:

1. **Faithfulness of what is shown:** of the claims we show, how many are correct?
2. **Usefulness:** do we show enough to be worth having?
3. **Relevance:** are the extracted papers about the topic?
4. **Reliability, cost and latency** per topic.
5. **Behaviour outside competence:** on unsupported, ambiguous or nonsense topics, does the system
   say so, or produce a confident map anyway?

### 1.1 Evidence levels

Every number in the report carries one of these labels, and they are never mixed:

| Level | Meaning |
|---|---|
| **Verified (other papers)** | Compared with human-made labels, on papers outside our population |
| **Provisional (our topics)** | An estimate for our population that rests on a stated, untestable assumption |
| **Diagnostic** | An automatic measurement; informative, but not a measure of correctness |
| **Not measured** | Stated plainly, with the reason |

Under decisions D2 and D4 (no human review, no AI judge), **nothing in this evaluation is
verified on our own topics.** No sentence in the report may say or imply otherwise.

## 2. System under test

Recorded for every run (section 10): git commit, prompt version and its sha256, extraction model,
effort and `max_tokens`, `config/ranking.yaml` sha256 (including `top_k`, currently 40), embedding
model, scope categories, and every non-secret setting.

The system under test is the whole pipeline as a user would run it: topic interpretation (alias
table, acronym mining), arXiv search, ranking, extraction with the repair ladder, and grounding.

**Scope (D1):** the four categories the search uses today, `cs.CL`, `cs.LG`, `cs.AI` and `cs.CV`
(`app/core/topic.py`, `SCOPE_CATEGORIES`). Topics that belong mainly to neighbouring categories
(such as `cs.IR` or `stat.ML`) are included as edge topics to measure how thin coverage is there.

## 3. Definitions

- **Claim:** as counted by `app/extraction/grounding.py`. Every single-value field the model
  filled (`problem`, `method_name`, `method_summary`, `novelty_claim`) and every list item
  (`contributions`, `techniques`, `tasks`, `datasets`, `metrics`, `limitations`, `builds_on`).
  `paper_type` and `confidence` are not claims. A metric whose dataset was nulled
  (`metrics[i].dataset` in `dropped_fields`) is still a kept claim.
- **Returned claims:** claims in the model's validated output. **Kept claims:** those that passed
  grounding. **Dropped claims:** returned minus kept.
- **Shown claim:** a kept claim in an insight with status `ok`. Claims in `unusable` insights are
  never shown (plan section 10.4: such papers are excluded from the graph).
- **Field precision (D3):** the share of *shown* items of a field that are correct. It replaces
  "field precision on 30 gold insights" in the Phase 4 definition of done. Recall is not a Phase 4
  target.
- **Selected papers:** the top-`top_k` papers the ranker returns for a topic.
- **Topic outcome:** the evaluation job's final state (`complete`, `failed`, `cancelled`) plus the
  per-paper outcomes: `ok`, `unusable`, `failed` (after the repair ladder or a refusal),
  `transport_failed`, `skipped_budget`.

## 4. Population and topic frame

Topics come from two parts, fixed before any results are seen.

### 4.1 Seed-paper topics

1. **Population of seed papers:** arXiv papers whose *primary* category is one of the scope
   categories, submitted in the 24 months before the freeze date.
2. **Sampling:** equal allocation across the scope categories (so each category can be reported),
   uniformly at random within a category and the date window, with a recorded seed. Equal
   allocation is chosen over volume-proportional because the real mix of user topics is unknown.
   Seed papers are drawn in a recorded random order per category, so that later removals
   (section 4.4) and replacements follow that order.
3. **Topic phrase:** each seed paper's title is turned into a short topic phrase of the kind a user
   would type. Under D6 the extraction model writes it from the title and abstract. A phrase is
   accepted only by fixed automatic rules, with **no human review**: 2 to 6 words; every word
   occurs in the seed paper's title or abstract; it does not contain a name the paper itself
   introduces (a capitalised coinage, or a term defined as "we call/propose X"). A rejected
   phrase is replaced by the next seed of the same category, and the rejection is logged.
4. **Known-item check:** because the topic comes from the seed paper, the seed paper should be
   retrieved and ranked. This is an easier test than real recall (the topic was written from the
   paper's own title) and is reported as a sanity floor, never as recall.

### 4.2 Hand-written edge topics

Each tests a behaviour, and each has its **expected behaviour written down before any run**:

| Kind | Example of the kind (actual strings chosen in step 6) | Expected behaviour, written before running |
|---|---|---|
| Ambiguous term | "diffusion", "attention" | The intended sense is stated; most selected papers are in it |
| Colliding acronym | an acronym with two common ML expansions | The intended expansion is stated; most selected papers use it |
| Very broad | "transformers" | A map is produced; it is not judged for completeness |
| Neighbouring category outside scope | a mainly `cs.IR` or `stat.ML` topic | Coverage is reported; thin coverage is recorded |
| Clearly out of scope | "monetary policy" | The system should report insufficient coverage instead of a confident map |
| Nonsense or typo | a misspelt or meaningless phrase | As above |

Whether "most selected papers are in the intended sense" holds can only be judged by a person or a
model, and neither is used (D2, D4). For edge topics it is therefore assessed only through the
automatic relevance signals of section 6 and reported as a diagnostic.

The system currently has **no abstention mechanism** (it always ranks and extracts the top
`top_k`). The out-of-scope and nonsense rows are therefore expected to fail today; they are
measured as a finding about the product, not as a Phase 4 gate.

### 4.3 Development and test sets

- The five existing pools (`rag`, `grpo`, `diffusion-models`, `mi`, `speculative-decoding`) are
  **development only**; they were used while building the system.
- The **pilot** (development) is 2 seed topics (from two categories chosen at random) and 1 edge
  topic (the "very broad" kind), assigned with a recorded seed.
- Everything else drawn is the **test set**, scored once, for the release report. If anything in
  the system changes after test results have been seen, the changed system is scored on a newly
  drawn test set; the old results are kept and reported, not replaced.

### 4.4 Sample size and the budget rule

- **Pilot:** 3 topics, as above.
- **Test, at most:** 16 seed topics (4 per scope category) and 6 edge topics (one per kind), 22 in
  total. The unit of analysis is the topic; per-category and per-kind results (4 and 1 topics) are
  descriptive only.
- **Resizing after the pilot (fixed in advance):** the number of test topics is
  `min(22, floor(B / (1.2 × c_max)))`, where `B` is ₹150 minus everything spent on the pilot and
  on SciREX (section 8), and `c_max` is the highest cost of a single pilot topic, counting the
  worst case of any unknown-cost request. If the result is below 22, seed topics are removed
  evenly across categories, last-drawn first; edge topics are kept. The computed number is
  recorded before the test set is run.

## 5. Procedure

1. **Freeze** the topic list, the expected behaviours, and the dev/test assignment (committed).
2. **Run** each topic through the real pipeline (ingest, rank, extract) with the evaluation runner:
   - against a **separate evaluation database** (`data/eval/<run-id>.db`); the runner refuses
     `data/app.db`, so the live database is never touched and the insight cache cannot make a
     run look cheaper than it is;
   - using the real-time API, because latency and retry behaviour are part of what is measured;
   - recording every arXiv response and every model reply, so analyses can be re-run offline;
   - recording the wall-clock time of each stage;
   - under the evaluation-wide spending cap of section 11.
3. **Re-run** each topic once against the same evaluation database to check that it sends zero
   requests.
4. **Analyse** offline from the recordings (sections 6 and 7).
5. Run the SciREX evaluation (section 8) between the pilot and the test set.

**Exclusions:** a topic may be excluded only for a failure outside the system (an arXiv or API
outage), with the reason logged; it is re-run once if the budget allows. Topics and papers are
never excluded because of poor results.

## 6. Automatic metrics on our topics (diagnostics)

All are computed per topic, then summarised across topics. Intervals: a topic-level (cluster)
bootstrap, 10,000 resamples, fixed seed, because claims and papers within a topic are not
independent. Results are reported per kind of topic and per scope category, with the **worst kind
shown alongside the overall figure**. No single pooled number is reported without its breakdown.

| Area | Metric | Definition |
|---|---|---|
| Reliability | Extraction failure rate | papers `failed` ÷ papers sent to the model |
| Reliability | Incompleteness rate | (`failed` + `unusable` + `transport_failed` + `skipped_budget`) ÷ selected papers |
| Reliability | Budget-skip rate | `skipped_budget` ÷ selected papers (checks that the conservative cost accounting does not cut runs short) |
| Reliability | Job outcome | share of topics whose job completes |
| Cost | Cost per topic | sum of `cost_inr` over the topic job's `llm_calls`. If any request has unknown cost, the topic's cost is reported as a range: known cost to known cost plus those requests' recorded worst case |
| Latency | Stage times | wall-clock for ingest, rank and extract; end-to-end p50 and p95 across topics |
| Caching | Re-run requests | requests sent by the second run of each topic (expected 0) |
| Model behaviour | Groundedness | kept claims ÷ returned claims (pooled over the topic's papers). A diagnostic of the model following instructions: a model returning fewer claims scores higher, so it is never read as quality on its own |
| Model behaviour | Drop rate per field | dropped ÷ returned, for each field |
| Model behaviour | Repair rate | papers needing a second logical call ÷ papers sent |
| Usefulness | Yield | shown claims per selected paper; share of selected papers with a shown `method_name`, at least one `dataset`, at least one `task`; share of empty or `unusable` insights |
| Relevance (signals) | Pool size | papers ingested for the topic |
| Relevance (signals) | Known-item | seed topics only: seed paper in the pool (yes/no) and its rank (or not ranked) |
| Relevance (signals) | Lexical drift | share of selected papers whose title and abstract contain none of the topic's query variants after normalisation. A weak signal: synonyms count as drift |
| Out-of-scope | Confident-map rate | edge topics whose written expectation was "insufficient coverage" but which produced a complete map |
| Paraphrase | Content-word excess | share of shown free-text claims containing a content word (not a stop word, after normalisation and simple stemming) that appears in none of the claim's quotes. **Not an error rate**: legitimate paraphrase also adds words |
| Paraphrase | Number mismatch | share of shown claims containing a number that appears in none of their quotes |
| Datasets role | Role-cue flag rate | share of shown `datasets` items whose quote carries none of the evaluation cues fixed in section 9 |

## 7. Planted-error tests (diagnostics of the safety net)

Known-wrong claims are constructed from real extraction outputs and passed through the verifier and
grounding, to measure what the safety net catches. Error types, fixed in advance:

1. a dataset, task or technique name taken from a different paper;
2. a number in a claim or metric value changed;
3. a quote replaced by a sentence from a different paper;
4. a quote reworded (paraphrased) instead of copied, beyond the verifier's tolerance of one
   changed character per word;
5. a claim negated while its real quote is kept;
6. a metric value attached to a quote that does not contain it.

For each type, the catch rate (share dropped) is reported. Types 1 to 4 and 6 are expected to be
caught by construction; type 5 is expected **not** to be caught, since the quote is real. That
expected gap is the point: it shows which errors only a judgement of meaning could find. This
measures the safety net, not how often the model makes these errors.

## 8. SciREX: verified precision on other papers

**What it is:** SciREX (Jain et al., ACL 2020; Apache-2.0) is full-text ML papers in which the
*salient* datasets, tasks, methods and metrics (those in the paper's result tuples) were
pre-labelled automatically and then corrected by an expert annotator (kappa 0.95 on 5 documents
among 4 experts). Details and provenance: `eval/insight_sources.yaml`.

**Matching papers:** none. Our extractor runs on the SciREX papers themselves; they have no
overlap with our population (all from 2020 or earlier, while our pools are mostly 2024 to 2026).

**Input:** each paper's title and abstract, rebuilt from SciREX's token list. Extraction and
verification both use the same rebuilt string, so quote checking is consistent; the slightly
unnatural spacing (`BLEU - 4 ( ... )`) is a confound noted in the report.

**Rule fixed in advance:** if the release does not let the title and abstract be identified
reliably from its section structure, SciREX is **dropped**, and Phase 4 reports no verified
precision at all. Abstracts are not fetched from elsewhere, because the gold spans would no longer
align.

**Sample:** 150 papers drawn at random (recorded seed) from all splits, keeping only papers with at
least one salient entity mentioned in the abstract. Nothing is trained on SciREX, so all splits
may be used. 100 of the 150 (drawn at random) are the calibration set of section 9; the other 50
are its held-out check. Extraction precision and recall are reported on all 150.

**Gold:** salient entities (SciREX's coreference clusters) with at least one mention inside the
abstract. SciREX's other entity mentions are not used: according to the paper they were not
systematically corrected.

**Field mapping:**

| Our field | SciREX gold | Evaluated as |
|---|---|---|
| `datasets` | salient Material | precision and recall |
| `tasks` | salient Task | precision and recall |
| `metrics[].name` | salient Metric | precision and recall of names only |
| `method_name` | salient Method | precision; recall as "at least one salient method found" (approximate: salient methods are usually, not always, the paper's own) |
| `techniques`, `builds_on`, free-text fields, metric values, metric-dataset pairing | none | not evaluated |

**Scoring:** every shown name-like item occurs verbatim in the abstract, and every gold mention is
a span, so matching is by position:

- **Primary:** an item matches a gold entity if one of its occurrences in the abstract overlaps a
  mention of that entity by at least 50% of the shorter span.
- **Strict bound:** identical spans. **Lenient bound:** any overlap. Both reported as a range.
- **Duplicates:** two items matching one gold entity are both correct for precision; recall counts
  the entity once.
- **Wrong type:** an item matching a gold entity of another type (a `datasets` item matching a
  salient Method) is a role error, counted as incorrect and shown in a confusion table.
- **Precision:** matching shown items ÷ shown items (micro-averaged), with a paper-level bootstrap.
  **Recall:** gold entities found ÷ gold entities with an abstract mention.
- The matching rule is fixed here and not changed after results are seen.

**Limitations reported with the numbers:** papers from 2020 or earlier, all benchmark papers with
results tables; possible memorisation of well-known papers (pushes results up); salience taken
from Papers with Code tables, so a correct item missing from them counts as an error (pushes
results down). The two biases cannot be weighed against each other, so no direction is claimed.
**Our prompt does not say that `datasets` means "evaluated on"** (section 15), while SciREX gold
does; items the model lists as training or merely mentioned datasets count as errors here.

## 9. Role-rule calibration (provisional precision on our topics, conditional)

**Rules:** fixed patterns indicating that a `datasets` item is evaluated on, written before any
SciREX output is seen (for example "evaluate(d) on X", "experiments on X", "results on X",
"X benchmark", "on X, Y and Z" after a results verb). The exact list is committed with the
evaluation code, before step 7.

**Calibration:** on the 100 calibration papers of section 8, each shown `datasets` item is labelled
by SciREX salience; the rule's sensitivity and specificity are measured, and checked on the 50
held-out papers.

**Correction:** the rule's flag rate on our test topics is converted into an estimated precision
with the Rogan-Gladen correction, `(p_obs + Sp - 1) / (Se + Sp - 1)`, with a bootstrap interval
over both the calibration papers and our topics. It is reported **only if all hold**:

- at least 50 positive and 50 negative calibration items;
- the lower bound of `Se + Sp - 1` is at least 0.6;
- the estimate stays within [0, 1] across the bootstrap;
- the held-out check's sensitivity and specificity fall inside the calibration intervals.

Otherwise only the flag rate is reported, as a diagnostic (section 6). Even when reported, the
estimate is **provisional**: it assumes the rule behaves the same on 2024 to 2026 abstracts as on
SciREX's older ones, which cannot be tested without labels from our population.

No such rules are calibrated for `tasks` or `builds_on` (no usable gold); any cue checks for them
are diagnostics only.

## 10. Reproducibility record (written by the runner)

For every run: the run id; the freeze date; every seed; the system record of section 2; the topic
list with its dev/test assignment and expected behaviours; for every topic, the recorded arXiv
responses, the recorded model replies, each request's worst-case cost as reserved (the database
does not store it), the stage timings and the per-paper outcomes; the SciREX sample ids and its
rebuilt texts' hashes. Analyses read only these records, so they can be repeated offline exactly.

## 11. Budget (D5)

**Ceiling: ₹150 for everything in this protocol.** Spending above it needs the owner's approval.

Estimate per paper (to be measured by the pilot): about 2,800 input tokens (prompt, schema,
abstract) and 1,500 output tokens including thinking, about $0.001, or **about ₹0.09 per paper** at
an assumed ₹85 per US dollar (`USD_TO_INR` must be set before any run); about ₹0.15 in a high case.

| Item | Central | High |
|---|---|---|
| Pilot, 3 topics | ₹12 | ₹18 |
| SciREX, 150 papers | ₹15 | ₹23 |
| Test, up to 22 topics | ₹88 | ₹132 |
| Topic phrases, if made with an LLM (D6) | ₹2 | ₹2 |
| Re-run check, diagnostics, planted errors, calibration | ₹0 | ₹0 |
| **Total** | **about ₹117** | **about ₹175** |

Safeguards, because the high case exceeds the ceiling:

1. **An evaluation-wide cap:** the runner keeps a running total across every run of this protocol
   and does not start a topic (or the SciREX batch) unless the remaining budget covers that
   topic's worst case.
2. **The resizing rule** of section 4.4, applied after the pilot and SciREX.

Order: pilot, then SciREX, then the test set.

## 12. Judging the Phase 4 targets

Each target is reported as **met (with confidence)**, **met (point estimate only)**, **missed**,
**provisional**, or **not verified / not measured**, with its reason.

| Target | Measured by | Met with confidence | Met (point estimate) |
|---|---|---|---|
| Groundedness ≥ 0.95 | section 6 | interval lower bound ≥ 0.95 | point estimate ≥ 0.95 |
| Extraction failure rate ≤ 5% | section 6 | interval upper bound ≤ 0.05 | point estimate ≤ 0.05 |
| Cost ≤ ₹15 per topic | section 6 | every in-scope test topic ≤ ₹15, including the worst case of unknown-cost requests | median topic ≤ ₹15 |
| Re-run makes 0 calls | section 5, step 3 | every test topic sends 0 requests | (no partial credit) |
| ≤ 90 s for 40 papers (extraction stage) | section 6 | p95 ≤ 90 s | median ≤ 90 s |
| Field precision ≥ 0.85, our topics | none available | **not verified** (D2, D4) | |
| Field precision, other papers | section 8 | reported for `datasets`, `tasks`, metric names, `method_name` as **verified (other papers)**, next to the target, never in its place | |
| `datasets` precision, our topics | section 9 | **provisional**, only if section 9's conditions hold; otherwise not measured | |
| Precision of free-text claims | none available | **not measured** | |
| Hallucinated-quote test passes | unit tests | already met | |

"In-scope test topic" means the seed topics and the in-scope edge topics; out-of-scope and
nonsense topics are reported separately (section 6, confident-map rate).

## 13. Decisions

| Id | Decision | Date |
|---|---|---|
| D1 | Scope: the four current categories (`cs.CL`, `cs.LG`, `cs.AI`, `cs.CV`) | 2026-11-03 |
| D2 | No human review of claims, by the owner or by paid experts | 2026-11-03 |
| D3 | Field precision means precision of shown items; it replaces "30 gold insights" | 2026-11-03 |
| D4 | No AI judge of extraction correctness (plan section 17.4 kept) | 2026-11-03 |
| D5 | Ceiling of ₹150 for this protocol, with the safeguards of section 11 | 2026-11-03 |
| D6 | Topic phrases are written by the extraction model (prompt `eval/prompts/topic_phrase_v1.txt`, hash recorded in each frame) and accepted only by the automatic rules of section 4.1, with no human review | 2026-11-03 |

Considered and not used, with reasons: random-paper sampling (the system never extracts random
papers); CSAbstruct (evidence-placement mapping is our assumption, labels about 75% consistent,
and it cannot test faithfulness); SciERC (oldest, no licence, entity type only); dataset-catalogue
checks (they test the string, not the role); an off-the-shelf entailment model (uncalibrated on
scientific text, and excluded by D4's intent); cross-model agreement as evidence (models from one
vendor share blind spots); human or expert review and an AI judge (D2, D4).

## 14. Order of work

Nothing touches the network or spends money without its own approval.

| Step | Work | Network | Spend |
|---|---|---|---|
| 1 | This protocol | no | none |
| 2 | Stress fixtures and planted-error tests (offline) | no | none |
| 3 | Evaluation runner: separate database, recordings, timings, evaluation-wide cap (tested with fakes) | no | none |
| 4 | Metrics, intervals, per-kind reports, paraphrase and role-cue diagnostics (synthetic tests) | no | none |
| 5 | SciREX loader, matcher and role-rule calibration (tested on synthetic data; manifest marks CSAbstruct and SciERC unused) | no | none |
| 6 | Topic frame: seed-paper sampling, phrases (D6), automatic acceptance, freeze | **yes** (arXiv) | about ₹2 if D6 uses an LLM |
| 7 | SciREX download; inspect its structure against section 8's drop rule | **yes** | none |
| 8 | Pilot, 3 topics; apply the resizing rule | **yes** | about ₹12 |
| 9 | SciREX extraction, 150 papers | **yes** | about ₹15 |
| 10 | Test run | **yes** | about ₹88 |
| 11 | Report and `docs/PHASE_4_CLOSEOUT.md` | no | none |

## 15. Findings recorded for later phases (not acted on in Phase 4)

- **The prompt does not define the role of `datasets`.** The graph will use them as
  EVALUATES_ON edges, so "datasets the paper evaluates on" is the intended meaning, but
  `extract_v1` only says to write dataset names as they appear. Fixing it needs a new prompt
  version, which would be scored on a newly drawn test set.
- **Show the quote with the claim.** Precision of free-text claims cannot be measured without
  human or model judgement; showing each claim's verified quote beside it (or instead of a
  paraphrase) makes faithfulness checkable by the reader. A requirement candidate for Phases 6
  and 8.
- **No abstention.** The pipeline always produces a map, even for out-of-scope or nonsense topics.
  Plan item L9 (the coverage statement) belongs to Phase 6.

- **Stop words empty the search.** Found in test run `test-1` (2026-11-11): when the exact phrase
  matches nothing, the keyword fallback (`app/core/topic.py`, `build_queries`) ANDs every word,
  including stop words such as "for", "in" and "to"; arXiv matches nothing for those, so the whole
  query returns 0. Five of 16 seed test topics got no papers this way and count as failed (an
  inside-the-system failure, so not excluded). Checked on live arXiv: "visual token pruning video
  llms" finds 46 papers, with "for" added it finds 0. The test results stand as run; the fix
  belongs to search (Phase 1 code) and is made after the Phase 4 close-out, with tests.

## 16. Deviation log

| Date | Change | Reason | Decided by |
|---|---|---|---|
| 2026-11-03 | Section 7, type 2 is reported as two kinds: `changed_metric_value` (expected caught) and `changed_claim_number` (expected **not** caught). The expectation "types 1 to 4 and 6 are caught" no longer covers a number changed in free-text claim wording. | Building the harness showed the original expectation was wrong: grounding checks metric values against their quote but never checks the wording of free-text claims. The section 6 number-mismatch diagnostic is what flags such numbers. Found before any evaluation data was collected. | Owner |
| 2026-11-03 | Section 12, cost per topic: each topic's cost for the verdict is the higher of its upper cost and a *cold estimate* (papers served from another topic's cache in the same run, priced at that topic's own cost per paper sent). Section 5's claim that the separate database stops the cache making a run look cheaper holds between runs, not between topics of one run. | Topics in one run share the evaluation database, so a later topic can reuse papers an earlier topic extracted and look cheaper than a fresh topic. Found while building the metrics, before any evaluation data was collected. | Owner |
| 2026-11-03 | Section 6, number mismatch: computed on shown free-text claims only (not on names or metric values). | Names must occur verbatim in the paper and metric values in their quote, so both are already checked; including them would only add noise. Found while building the metrics, before any evaluation data was collected. | Owner |
| 2026-11-03 | Section 6, memorisation (support by publication date): **not measured**. | It needs a judgement of whether claims are supported; decisions D2 (no human review) and D4 (no AI judge) leave no such judgement. Found while building the metrics, before any evaluation data was collected. | Owner |
| 2026-11-03 | Section 8, the abstract rule: a document is kept only if its first section starts with the release's marker "document :", which is stripped from the title; the title must be 1 to 25 words, followed by an abstract of 30 to 500 words. Documents without the marker are dropped. Word spans confirmed end-exclusive. | Checked against the downloaded release (no extraction run): 334 of 438 documents carry the marker and their first section is title plus abstract; the 104 others start with page headers, all-caps titles or no title, so the original rule would have used wrong text. Result: 325 documents located, 302 with gold in the abstract (the sample needs 150). Drops depend on format only, never on results. A few abstracts end with LaTeX leftovers (for example "./ figs /"); kept, and noted as a confound. | Owner |
| 2026-11-11 | System change before the pilot: the arXiv client calls `https://export.arxiv.org` (was `http://`) and waits 30 s, 60 s, then 120 s after an HTTP 429 (or longer if `Retry-After` asks, capped at 300 s); 5xx and timeouts keep 4 s and 8 s. | Building the frame (step 6) was throttled twice. arXiv redirects http to https, so every request was two hits and the 3 s limiter really allowed one hit per 1.5 s; the old 4 s and 8 s waits were too short for a 429 to clear. Found before any extraction data; no prompt, model or ranking change. Frame build cost INR 0.34 across the three attempts. | Owner |
| 2026-11-11 | System change after the pilot, before SciREX and the test set: extraction uses a new prompt version, `extract_v2`, which differs from `extract_v1` only in rule 8 ("each one short statement of at most 15 words; a statement longer than 120 characters is rejected"). The pilot is repeated as run `pilot-2` with the same three pilot topics, and section 4.4's resizing uses `pilot-2` for `c_max`; `B` still subtracts everything spent, including `pilot-1`. `pilot-1` is kept and reported, not replaced. `MAX_LLM_CALLS_PER_JOB` stays 60 (plan section 10.6). | In `pilot-1`, 68 of 93 first replies broke the 120-character claim limit (the schema states it, but the provider cannot enforce it), so the repair rate was 0.68, two topics reached the 60-request cap, 12 papers were skipped for budget (budget-skip rate 0.14), and the re-run sent 15 and 8 requests to finish them. The pilot exists to find such faults; no test results have been seen. The `datasets` wording finding (section 15) is deliberately not folded in. | Owner |
| 2026-11-11 | Analysis fix: the run report scores each paper by its first-run outcome. A paper the first run left `skipped_budget`, `transport_failed` or `unfinished` may later be completed by the re-run (or another topic); the report keeps it as the first run's outcome with no shown claims and does not read its mixed recordings, instead of stopping with a database mismatch. | `pilot-1`'s report stopped on this case. The later requests are still counted, as re-run requests. Analysis code only; the system under test is unchanged. | Owner |
| 2026-11-11 | System change after `pilot-2` and SciREX run `scirex-1`, before the test set: extraction uses `extract_v3`, which differs from `extract_v2` only in rule 2 ("each quote is one continuous passage of 5 to 20 words; a quote longer than 25 words is rejected"). The verifier's 5 to 25 word limit is unchanged. The pilot is repeated as `pilot-3` and SciREX as `scirex-2` with the same seed and documents, so the reported SciREX numbers describe the system the test uses; section 4.4 uses `pilot-3` for `c_max`, and `B` subtracts everything spent. `pilot-1`, `pilot-2` and `scirex-1` are kept and reported, not replaced. | `pilot-2` missed groundedness (0.900). Re-checking its 80 dropped claims offline: 55 had quotes that appear word for word in the abstract but run past 25 words (median 28), 1 quote was under 5 words, 24 were names not written that way in the text, and none were invented quotes. The model was not keeping to rule 2's length, as with rule 8 before. This is a pilot (development) finding and no test results have been seen. Nothing was changed because of the SciREX scores: most unmatched SciREX items are names its salient-only gold does not cover (section 8), and the `datasets` wording finding (section 15) stays deferred. | Owner |
