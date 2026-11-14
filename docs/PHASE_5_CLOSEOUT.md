# Phase 5 closeout: built, automatic targets met, merge precision missed on other papers and not verified on our topics

Closed 2026-11-14 on branch `phase-5-knowledge-graph`. Evaluated under the pre-registered protocol
(`docs/EVALUATION_PROTOCOL_PHASE_5.md`); every deviation is in its section 17. Phase 6 (landscape
generation) is next.

> Nothing here is verified on our own topics. No pair from our topics has a human label (the owner
> does not label pairs, and Phase 4's decision D2 stands), and Phase 5 makes no estimate of merge
> precision on our topics at all. Every number carries its evidence level.

## What was built
- **Normalisation** (`app/graph/normalise.py`): string rules that keep symbol-bearing names apart
  ("C*-RASP" and "C-RASP") and split a trailing acronym from its long form.
- **Concept resolution** (`app/graph/concepts.py`, `data/concept_aliases.yaml`): exact match, then a
  curated alias table (177 concepts, 236 aliases, 20 never-merge pairs, 33 acronyms left out as
  ambiguous), then a kind-scoped embedding merge against one fixed vector per concept. The alias
  table always wins and merges cannot chain.
- **Graph builder** (`app/graph/builder.py`): concepts from `method_name`, `techniques`, `tasks`
  and `datasets`; typed edges, each constructed only with an `insight_id`.
- **Storage and stage** (`app/storage/repositories.py`, `app/pipeline/graph.py`): global edges
  replaced per paper, concept counts and kinds recomputed from edges, one transaction, the job
  lease pattern. A re-run changes nothing.
- **Serialisation** (`app/graph/related.py`, `serialise.py`, `dto.py`, `app/pipeline/graph_view.py`):
  `RELATED_TO` computed by the `cooccurrence_v1` rule and never stored, pruning on topic-local
  counts, a 120-node cap, and `make graph`.
- **Evaluation** (`eval/concept_pairs.py`, `merge_eval.py`, `merge_run.py`, `our_topics.py`,
  `merge_report.py`, `regression_suite.py`): frozen pair files, threshold sweep, a single test
  scoring, checks on our topics, a report builder, and a CI regression suite.
- No schema change, no new dependency, no LLM call anywhere in the graph code. Tests: 1,629
  passing; lint and mypy clean. System under test: commit `39d8866`, threshold 0.98,
  `bge-small-en-v1.5`.

## Results (scored once; intervals are 95% topic-level bootstraps)

| Target | Verdict | Evidence |
|---|---|---|
| Merge precision ≥ 0.90, our topics | **not verified** | no labels exist for our topics; no estimate is made |
| Merge precision ≥ 0.90, other papers | **missed** | 0.884 (0.828 to 0.929) on SciCo test, 635 of 718 merged pairs. Verified (other papers), expert-annotated |
| Never merges across kind | met | unit tests; 0 in the evaluator's checks on SciREX trap pairs and on 16 topics |
| Zero edges without provenance | met | 0 global edges without an insight after building 16 held-out topics and RAG |
| ≤ 120 concept nodes after pruning (RAG) | met | 31 concept nodes for RAG; 0 to 47 across the 16 held-out topics |
| ≥ 90% recognisable ML terms | **not measured** | no reviewer |

Beside the primary figure, on the same SciCo test split at 0.98: recall 0.027; share of merged
nodes holding one concept 0.895 (0.867 to 0.922); per-label precision 0.900 (0.872 to 0.926);
precision on pairs with a label unseen in development 0.882 (0.823 to 0.928); precision with
parent/child pairs set aside 0.919 (0.860 to 0.961). On SciREX, 20 of 9,045 pairs of distinct
entities were merged (0.002). Author-defined acronym pairs merged: 0.120 (78 of 651), diagnostic.

These are SciCo and SciREX papers, mostly from 2020 or earlier, judged by experts in context,
covering methods and tasks only. They are reported **next to** the 0.90 target, never in its place.

## Why the threshold is 0.98, not the plan's 0.86
On SciCo development data no threshold reached a lower bound of 0.90, so the pre-registered
fallback chose the one with the highest lower bound.

| Threshold | Precision (development) | Recall |
|---|---|---|
| 0.86 (plan) | 0.487 (0.454 to 0.521) | 0.691 |
| 0.90 | 0.621 (0.583 to 0.655) | 0.551 |
| 0.94 | 0.749 (0.723 to 0.776) | 0.258 |
| 0.98 (chosen) | 0.911 (0.890 to 0.930) | 0.037 |
| 0.99 | 0.901 (0.875 to 0.927) | 0.020 |

On the test split 0.86 gave 0.493 (0.458 to 0.530). At 0.86 about half of all merges were wrong;
at 0.98 about one in nine. The cost is recall: the embedding stage is close to inert.

## What this means for the graph
- **Merging on our labels is almost entirely string rules and the alias table.** Across 16
  held-out topics (2,034 labels) the embedding stage made 3 merges; exact matches resolved 19% of
  labels and the alias table 1%.
- **Graphs are sparse.** RAG (40 papers, 39 usable insights): 126 concepts reached, 95 pruned as
  single-mention, 31 shown (10 shared, 21 introduced methods), 71 stored-relation edges and 1
  `RELATED_TO` edge. The only heavily shared concept is the topic itself (27 papers).
- **Variants stay separate.** Word-order variants ("multispectral and hyperspectral image fusion"
  against "hyperspectral and multispectral images fusion") and acronym/long-form pairs not in the
  alias table are not merged.

## Decisions made during the phase (all approved by the owner)
- **Deterministic graph.** No LLM in graph construction; an LLM relationship pass was considered and
  rejected because cross-paper relations inferred from abstracts cannot be span-verified.
- **Concept identity is the normalised label**, globally; kind is the plurality over mentioning
  papers. Measured before deciding: 1 to 2% of labels occur under two kinds, and in the
  development runs each was one entity in two roles.
- **`ADDRESSES` from `tasks[]` only.** `insight.problem` is a sentence and never becomes a concept;
  metric names do not either. Kinds `problem` and `architecture` are unused.
- **`RELATED_TO` is derived at serialisation**, with its supporting papers and insight ids on every
  edge. Nothing without an `insight_id` is stored.
- **Evaluation:** expert-annotated external data as primary evidence; the AI-labelled stage
  deferred; a regression suite (`eval/regression/`) that asserts no precision figure and is never
  reported as evidence. This supersedes the plan's `eval/gold/concept_pairs.yaml` and its test
  "merge precision ≥ 0.90 on `concept_pairs.yaml`".

## Review findings fixed before commit
An independent invariant review found one blocker and two should-fix items in the graph stage:
edges could keep a NULL `insight_id` after a paper shared by two topics was re-extracted (every
build now deletes such edges and recomputes their concepts); a concept and an alias could end up
with the same name after the alias file changed (the write step removes the stale alias); and one
mention could change a stored concept's kind for the rest of a build (a stored concept now keeps
its stored kind for the merge filter). The second review (serialiser) had no blockers.

## Spending
The Phase 5 evaluation spent nothing. One application run was paid: `make extract TOPIC="rag"`,
46 requests, ₹3.53.

## Known gaps
- **Order dependence across builds.** The concept set is global, so a topic's graph depends on
  which topics were built before it, and a paper shared by two topics takes the edges of whichever
  build was last.
- **Provenance window.** Re-extracting a paper leaves its old edges without a source until the next
  graph build; the serialiser filters them in the meantime.
- **No model marker on concept vectors.** A different embedding model with the same dimension
  would not be detected. Fixing it needs a schema change.
- **Order symmetry.** 16 SciCo pairs get a different decision depending on which label comes first
  (0 was expected). Not investigated; the likely cause is that an alias-file concept is compared
  using the file's spelling.
- **Search provenance pointer.** After a graph run, a later `make extract` records the graph job as
  the source of its search results. `make rank` and `make extract` still work.
- **Papers with a failed or unusable insight** appear as paper nodes with no edges.
- **Paper node sizes are a constant** until citation counts are collected.
- **Docker.** The alias file is looked up under the repository's `data/`, while Docker overrides
  the data directory (Phase 10).

## Deferred
- A string rule for reordered "A and B" phrases (helps our labels; needs unit tests, and any SciCo
  re-score would be "after test exposure").
- Growing the alias table from observed acronym definitions.
- LLM relation extraction as a grounded `relations[]` field in extraction: a new prompt version
  and a newly drawn test set, compared against this baseline.
- The AI-labelled estimate on our topics (protocol section 7), if a second vendor or any
  expert-labelled sample from our population becomes available.
- A model marker column for concept vectors.

## Where the evidence is
Report: `data/eval/phase5/report.md`, built from `sweep.json`, `test-score.json` and
`our-topics.json` in the same folder (`python -m eval.merge_report`). Frozen pair files and their
digests: `data/eval/phase5/pairs/` and protocol section 17. RAG graph: `data/out/rag.graph.json`.
`data/` is gitignored, so these stay on this machine.
