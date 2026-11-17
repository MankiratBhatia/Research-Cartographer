# Phase 6 closeout: built, theme count and silhouette missed, other structural targets met, model-written labels and overviews not evaluated, definition of done not met

Closed 2026-11-17 on branch `phase-6-landscape`. Evaluated under the pre-registered protocol
(`docs/EVALUATION_PROTOCOL_PHASE_6.md`); every deviation is in its section 17. Phase 7 (API and
orchestration) is next.

> **No model-written theme label or overview was evaluated.** The held-out run was the protocol's
> zero-spend build B0: a stand-in provider refused every request, so every theme label shown is a
> deterministic fallback and every overview is the deterministic template. The paid step that would
> score real replies (P2) was not run. Nothing here says anything about how well the model labels
> themes or writes overviews.
>
> The Phase 6 definition of done is **not met**: it asks for an end-to-end `make landscape` run on
> three gold topics, and no run on the real database has succeeded yet (below, "Definition of done").
>
> Nothing is verified. No human reviewer and no AI judge took part (decision P6-D1), and no external
> labelled data exists for any Phase 6 component (P6-D2). Every figure below is a structural verdict
> or a diagnostic, and theme quality, overview accuracy, citation correctness and usefulness are
> **not measured**.

## What was built
- **Clustering** (`app/landscape/cluster.py`): Ward linkage on the selected papers' unit embeddings,
  k in [3, 8] chosen by the cosine silhouette after singleton clusters are merged, ties to the
  smallest k, no randomness. Average linkage (the plan's) gave one theme on all seven development
  topics examined, so Ward replaced it before any held-out data existed (logged 2026-11-15).
- **Fact sheets** (`factsheet.py`): the only input the model sees. Every untrusted field (titles,
  concept labels, insight strings, the topic) is sanitised and capped, and each sheet carries the
  exact record its validator uses: the per-cluster vocabulary and the citation allowlist.
- **Theme labels** (`labeller.py`, prompt `label_v1`): one call, one retry, then a deterministic
  fallback. Titles and descriptions are held to a closed vocabulary (the cluster's concepts and
  member titles) and to a plain-text rule; the fallback uses plain concept labels, else a plain
  member title, else "Theme N".
- **Overview** (`narrator.py`, prompt `overview_v1`): one call, retried only after an unusable
  reply. A sentence is kept only with a valid `[arXiv:ID]` marker from the sheet's list, a marker
  that stands alone, plain text and only numbers the sheet states; more than 20% stripped gives a
  template built from the sheet and checked by the same rules.
- **Timeline, open problems, coverage statement** (`timeline.py`, `problems.py`, `coverage.py`):
  pure code. Open problems group stored, span-verified limitations by greedy complete linkage at
  cosine 0.82 and show each group's text verbatim with its quotes. Every number printed in the
  coverage statement is a field of `coverage.numbers`.
- **Assembly and stage** (`assembler.py`, `app/pipeline/landscape.py`): typed errors before any
  side effect; one transaction that retires the previous version and stores the landscape, themes,
  papers and landscape-scoped edges; a reload self-check that rolls back if the stored rows do not
  reload to exactly the document built; reuse with no request when inputs are unchanged.
- **CLI** (`scripts/landscape.py`, `make landscape TOPIC=... [FORCE=1]`): writes
  `data/out/<slug>.json`.
- **Evaluation harness** (`eval/landscape_*.py`): the evaluator's own rules, structural checks
  S1 to S19, planted errors P1 to P21, snapshot preparation, a refusing stand-in, bootstrap
  intervals and an offline report builder.
- No schema change, no migration, no new dependency. The LLM is called only from `labeller.py` and
  `narrator.py` (`tests/test_llm_call_sites.py`).

## Tests
- 2,163 tests pass at the frozen commit, with lint and mypy clean (`make check`); 2,171 pass at
  closeout, the 8 added being report-builder tests. The Phase 6 test
  files are `test_cluster.py`, `test_factsheet.py`, `test_labeller.py`, `test_narrator.py`,
  `test_landscape_text.py`, `test_timeline.py`, `test_problems.py`, `test_coverage.py`,
  `test_assembler.py`, `test_pipeline_landscape.py`, `test_landscape_script.py`, and the harness
  tests `test_landscape_rules.py`, `test_landscape_checks.py`, `test_landscape_harness.py`.
- Every test in the plan's Phase 6 list exists: three blobs give k = 3 and singletons merge;
  output is deterministic; an out-of-vocabulary label is retried and then falls back; an invented
  citation is stripped and logged, and over 20% stripped gives the template; a timeline over
  2018 to 2026 has every year; five papers with two duplicate limitations give four groups; the
  assembler persists in one transaction, retires the previous version and leaves nothing after a
  mid-way exception.
- Unit tests also cover what the held-out run did not exercise (next section): the fallback from a
  member title, the "Theme N" fallback, a lost lease or reaped job mid-run, and a landscape whose
  build record is missing.

## Results (scored once; intervals are 95% topic-level bootstraps, seed 20261115)

System under test: commit `9ea16f4`, no tracked changes; `claude-haiku-5-5` configured but never
reached; prompts `label_v1`, `overview_v1`, `extract_v3` pinned by sha256; `bge-small-en-v1.5`.
Inputs: Phase 4's `test-1` recordings, replayed with 0 requests; every prepared topic's (16)
selection matched its recording, and the 6 topics whose Phase 4 search found nothing have no
extraction to replay. Held-out groups as pre-registered: 12 in scope, 1 out of scope (`monetary policy`),
3 with too few usable papers, 6 with no papers.

| Target (protocol section 12) | Verdict | Evidence |
|---|---|---|
| 4 to 8 themes per topic | **missed** | 10 of 13 built landscapes (0.769, 0.538 to 1.000); `cs-cv-3`, `edge-acronym` and the out-of-scope topic got 3 themes. In scope: 10 of 12 |
| Silhouette ≥ 0.20 | **missed** | mean 0.139 (0.104 to 0.188) over the 12 in-scope topics; 1 of 12 topics is above 0.20 (SAM, 0.366). Separation in `bge-small` space only, and k was chosen to maximise it |
| No singleton themes | met | 0 on 13 of 13 |
| Citation validity 1.00 | met, **on template overviews only** | 13 of 13 (S4). The template is built from the allowlist, so this holds by construction and says nothing about the validator on real replies; no model-written overview exists to score |
| Coverage statement accurate | met | every number on 13 of 13 (S10) |
| Assembler transactional | met | S13 13 of 13; S14 6 of 6 on the protocol's 3 development topics (dev-2: `rag`, hyperspectral image fusion, text-to-motion diffusion model) and 6 of 6 on 3 held-out topics (`cs-cl-1`, `cs-cl-3`, `cs-lg-1`; run per split, disclosed in section 17), each a fatal error on the label call and on the overview call |
| Re-run sends nothing, no new version | met | S12 13 of 13 |
| Deterministic output | met | S11 13 of 13 |
| Open problems cited, never generated | met | S8 13 of 13 |
| Timeline correct | met | S9 13 of 13 |
| Shown text is plain (S18) | met, **on fallback labels and template overviews only** | 13 of 13; the rule requires this wording without P2 |
| Usable flags (S19) | met | 13 of 13 |
| Abstention below 6 usable papers | met | the 3 too-few topics (1, 2, 3 usable) raised `InsufficientCoverage`, the 6 no-paper topics `LandscapeNotReady`, all with 0 requests; no topic with 6 or more usable papers abstained |
| Both fallbacks implemented and tested | **not verified** | the rule is "met if the tests pass and P2, P7, P13, P14, P15 behave as expected": tests pass; P2 13 of 13, P13 26 of 26, P14 26 of 26, P15 26 of 26 as expected; **P7 0 of 13 applicable (not exercised)**, so the rule cannot be met as written (below) |
| Cost per new topic ≤ ₹15 | met, as an upper bound | highest bound ₹10.34 (recorded extraction plus the landscape worst case, ₹6.09 at most); no real landscape cost exists. The worst case was computed from B0 requests only, not from the largest request seen in B0 and planted builds as section 8 defines it; recomputed under that definition from the recorded request sizes, the highest bound is ₹10.35 and the verdict is unchanged (disclosed in section 17) |
| Label vocabulary violation rate ≤ 0.10 | **not measured** | needs real replies (P2) |
| Factual consistency ≥ 0.90 | **not measured** | P6-D1 |
| Coherent themes; "do these themes make sense" | **not measured** | P6-D1 |
| Useful overview; "would this save me a week" | **not measured** | P6-D1 |
| Latency, topic to landscape ≤ 5 min | **not measured** | stages ran at different times; B0 build latency p50 0.50 s, p95 2.41 s is diagnostic only |

### Per topic (held-out, B0)

| Topic | Usable | Themes | Sizes | Silhouette | Open problems (largest group) |
|---|---|---|---|---|---|
| efficient LLM inference serving | 40 | 4 | 14, 13, 10, 3 | 0.075 | 2 (1 paper) |
| machine unlearning large language models | 37 | 7 | 16, 7, 4, 3, 3, 3, 2 | 0.098 | 5 (3 papers) |
| federated world model learning | 39 | 5 | 19, 6, 6, 5, 4 | 0.109 | 5 (1) |
| multi-reward reinforcement learning | 40 | 8 | 7, 7, 7, 5, 5, 4, 3, 2 | 0.098 | 5 (1) |
| Lean proof agents | 40 | 5 | 25, 6, 5, 2, 2 | 0.192 | 5 (1) |
| multi-turn tool use orchestration | 40 | 6 | 11, 9, 9, 6, 3, 2 | 0.130 | 5 (1) |
| unified face attack detection | 40 | 6 | 18, 9, 5, 4, 2, 2 | 0.151 | 4 (1) |
| neural implicit surface reconstruction | 37 | **3** | 23, 12, 5 | 0.110 | 5 (1) |
| diffusion (ambiguous) | 40 | 6 | 11, 10, 6, 6, 5, 2 | 0.080 | 5 (2) |
| SAM (acronym) | 39 | **3** | 25, 10, 5 | 0.366 | 5 (1) |
| large language models (broad) | 38 | 8 | 9, 8, 8, 5, 3, 3, 2, 2 | 0.164 | 3 (2) |
| learning to rank (neighbour) | 39 | 6 | 13, 11, 6, 5, 3, 2 | 0.099 | 4 (1) |
| monetary policy (out of scope) | 37 | **3** | 24, 11, 5 | 0.092 | 3 (1) |

The out-of-scope topic got a full landscape, as pre-registered: abstention is size-based, not
relevance-based (P6-D11).

## Definition of done (plan section 20) and the gold-topic checkpoint

- **End-to-end CLI run on 3 gold topics: not met.** No `make landscape` run on `data/app.db` has
  succeeded: `rag`'s stored rank checkpoint predates paper roles and is refused until `make
  extract` and `make graph` are re-run, and `grpo` and `mi` were never extracted (paid step X not
  approved). The plan's expected output, `make landscape TOPIC="rag"` writing `data/out/rag.json`,
  has been shown only in tests and on a scratch copy of the database, not on the real one.
- **Gold-topic checkpoint, labelled development** (section 12, S1 rule): `rag` from the frozen
  commit's development run dev-2, a B0 build with fallback labels and the template overview:
  7 themes (sizes 12, 11, 5, 4, 3, 3, 2), silhouette 0.104, 39 of 40 papers usable. `grpo` and
  `mi`: **not measured**.
- **4 to 8 themes:** missed on held-out (above); `rag` has 7 (development).
- **Coherent themes; a useful overview:** not measured (P6-D1).
- **Citation validity 1.00:** met on template overviews only.
- **Coverage statement accurate:** met (S10).
- **The plan's listed Phase 6 tests:** all exist and pass.

## What the held-out run exercised, and what only unit tests show

- **Fallback usage.** All 70 shown theme labels are fallbacks, every one with basis `concepts`.
  All 13 overviews are the template. 1,728 requests were logged across all zero-spend steps: 52 in
  the B0 builds and 52 in the S11 rebuilds, refused by the stand-in; the S14 cases, which got a
  fatal error on one section; the rest in planted-error builds, answered by scripted replies. S12
  re-runs sent none. No request reached a model.
- **P7 was not exercised.** P7 plants a theme with no concept label so the fallback must come from
  the top paper's title. On every held-out topic (and on 4 development topics) every theme had a
  plain concept label, so all 13 P7 cases were not applicable. The `top_paper_title` and
  `theme_number` fallbacks were therefore **never used in the held-out run**; they are shown only
  by unit tests (`test_labeller.py`: a cluster without concepts falls back to its top paper's
  title; the best-ranked plain title is used; "Theme N" is the last resort; every fallback is
  plain text).
- **Real replies were not exercised at all.** The validators were exercised by scripted planted
  replies (P1 to P21, including the expected-not-caught P17 and P18, which behaved as predicted:
  a wrongly cited but well-formed sentence and a plausible but wrong in-vocabulary title are not
  caught). How often the real model breaks the vocabulary or citation rules is unknown.
- **The lease and reaped-job paths, and the reload of a landscape without its build record**, are
  unit-tested only.

## Observations (diagnostic, not targets)
- **Open problems barely group.** On 10 of 13 topics no two limitations reached cosine 0.82, and
  the largest group anywhere came from 3 papers. In practice the shown open problems are
  single-paper limitations. The threshold is the plan's value, frozen and unvalidated.
- **Themes are uneven.** The largest theme holds up to 62.5% of a topic's papers (Lean proof
  agents and SAM, 25 of 40 each), and 8 of 13 landscapes have a theme of only 2 papers.
- **Fallback titles barely differ.** On the development topic `rag` every fallback title starts
  with the topic's own top concept ("retrieval-augmented generation & ..."), because that concept
  is the most frequent in every cluster.
- **Concept labels are cut for the sheet.** Labels longer than 48 characters (some extracted
  "concepts" are whole phrases) appear cut mid-word in fact sheets and fallback titles.

## Decisions and deviations (all logged in protocol section 17)
- **While building the harness (2026-11-15):** the definitions of the coverage numbers for S10;
  the readings of S5, S7, S9, S11 and S13; snapshot preparation by replaying each recorded topic
  through `extract_topic` with a refusing provider, keeping only topics whose selection is
  unchanged; the mechanics of the planted errors, S14 and M2/M9, including M9's worst-case
  definition; the input-order shuffle diagnostic dropped.
- **Before any held-out data, with A48 (2026-11-15):** Ward linkage replaced the plan's average
  linkage and the k rule counts themes after the singleton merge, because average linkage gave one
  theme on all seven development topics examined.
- **During implementation (2026-11-16):** the reading of `coverage.labels.retried` in S10 (an
  unusable retry leaves no record); A52's clarifications absorbed in S8 and S9 (a limitation
  without a stored span is excluded; `new_concepts` order), with `landscape_min_usable_papers`'
  lower bound moved to 4 (its default stays 6); a plain-text rule for shown model text and a new
  `stripped_unsafe` sentence status (security hardening, with a new `theme_number` fallback
  basis); landscape-scoped edges restricted to a usable paper's own checkpoint insight, so a paper
  not usable in a topic adds no concept (found by the invariant review); the reload data
  (`usable_paper_ids`, graph serialisation record) kept in the landscape job's checkpoint rather
  than in `coverage`.
- **Contract decisions before the freeze (2026-11-17), made under the owner's delegation:** the
  overview fact sheet stored in `coverage.overview.sheet` so the evaluator recomputes the number
  rule and the allowlist itself; new checks S18 (shown text plain) and S19 (usable flags); S13's
  source condition kept. Then the contract was frozen.
- **After the freeze, before any held-out data (2026-11-17):** S7's reading corrected to compare
  vocabulary as the fact sheet renders it (labels cut at 48 characters failed exact comparison on
  2 development topics; the stage was right, the check was wrong). Logged with the reading that
  "after test exposure" applies once held-out output exists.
- **After held-out scoring (2026-11-17):** the report builder was changed to show what the result
  file already held (S12 from the per-topic records, P7 marked not exercised, a fallback-usage
  section, the silhouette line no longer printing its numerator as a count, the S18 and S4
  qualifiers). Two disclosures were logged: S14 also ran on 3 held-out topics, and M9's worst case
  used B0 requests only. No figure, check, target or result file changed, and nothing was
  re-scored; `report.md` was rebuilt from the unchanged `result.json`.
- **Not done:** no clustering, threshold, prompt or configuration change was made after seeing
  held-out results.

## Review findings fixed before commit
- **Hardening (security review):** a citation marker could be used as Markdown link text; a kept
  sentence could carry a line break that renders as a heading; reply key names could reach the
  retry message and logs. All fixed and tested.
- **A53 (invariant review):** a selected paper that was not usable in the topic could bring another
  topic's edges, and so concepts, into the landscape (contract C3); the reload's dependence on the
  job checkpoint was undocumented. Both fixed and logged.
- **A54 (invariant review):** `FORCE=0` forced a paid rebuild; a reused fallback landscape printed
  no warning; two errors surfaced as tracebacks. Fixed.

## Spending
Phase 6 spent nothing. No paid step (P1, X, P2) was approved or run, and no real landscape call
has been made. `data/eval/phase6/spend.json` was not drawn on.

## Known limitations
- **Model-written output is unevaluated.** Labels and overviews from `claude-haiku-5-5` have never
  been produced on a held-out topic; their rule-break rates, cost and latency are unknown.
- **Development-only data for real runs.** `data/app.db`'s `rag` rank checkpoint predates paper
  roles, so `make landscape TOPIC="rag"` refuses it until `make extract` and `make graph` are
  re-run; `make extract` re-ranks with today's clock and may pay to extract newly selected papers.
- **Reload drift.** A landscape is reloaded from shared `papers`, `concepts` and insight rows, so a
  later re-ingest, another topic's graph build or a re-extraction can make a reload differ from the
  file written at build time; a landscape whose job row is deleted cannot be reloaded.
- **Concurrent runs.** A graph build or extraction of another topic that lands between the model
  calls and the save fails the landscape job after the calls were paid for.
- **Fallback reuse.** A landscape that fell back after a transport or budget failure is reused until
  inputs change or `FORCE=1`.
- **Plain text is about characters, not meaning.** Bare domains (`example.com/x`) and look-alike
  letters pass the rule, and paper titles, concept labels, open-problem text and everything in
  `coverage` are shown verbatim: the Phase 8 frontend must render all of it as inert text and never
  linkify it.
- **The number rule is membership only.** An overview number must appear in the fact sheet, but
  nothing checks that it refers to the right thing.
- **Very long topic text** gives a slug that may exceed a file-name limit, so the file write fails
  after the landscape is committed (to be bounded by topic-length validation in Phase 7).
- **Prompts do not state the hardening rules.** `label_v1` and `overview_v1` predate the plain-text
  and line-break rules, so a model that breaks them loses that text to the fallback or stripping. A
  new prompt version would fix this; any figure for it would be "after test exposure".
- **`make lint` does not cover `eval/`.** Under the project's ruff configuration `eval/` has 14
  findings and 4 unformatted files. One finding is Phase 6's: a 101-character line in
  `eval/landscape_planted.py` that holds a pre-registered planted string. The rest are in Phase 3
  and Phase 4 files (`run_negatives.py`, `negatives.py`, `truth.py`, `insight_metrics.py`) and
  predate this phase.

## Deferred
- **P1, X and P2 (paid, each needs the owner's approval):** development landscape calls (cap ₹8),
  extraction of `grpo` and `mi` (cap ₹30), held-out landscape calls (from the ₹25 cap). Without P2,
  every model-behaviour figure in section 6.1 stays not measured.
- The plan's end-to-end run on three gold topics: re-run `make extract` and `make graph` for `rag`
  (possibly paid), extract `grpo` and `mi` (step X, paid), then `make landscape` on each.
- A prompt version that states the plain-text and line-break rules.
- Snapshotting shared rows into the landscape so a reload cannot drift (a contract change).
- A validated open-problem threshold.

## Where the evidence is
Report: `data/eval/phase6/heldout-score/report.md`, built offline from `result.json` in the same
folder (`python -m eval.landscape_report data/eval/phase6/heldout-score/result.json --yes`).
Snapshot: `data/eval/phase6/heldout/test-1/` (prepared database sha256 `7bac7082...`). Development
runs: `data/eval/phase6/dev-score/dev-1/` (before the S7 correction) and `dev-2/`. `data/` is
gitignored, so these stay on this machine.
