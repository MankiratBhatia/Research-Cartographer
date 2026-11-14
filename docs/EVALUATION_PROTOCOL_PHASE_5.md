# Evaluation protocol: Phase 5 (knowledge graph, concept merging)

Status: **pre-registration, written before any Phase 5 evaluation data was collected and before
the merge threshold was touched.** The methodology was approved by the owner on 2026-11-13;
this document writes it down. Decisions P5-D1 to P5-D14 are in section 14. Once this file is
committed, any change is a deviation and goes in the deviation log (section 17) with its date and
reason. Results are never a reason to change the protocol.

The Phase 4 protocol (`docs/EVALUATION_PROTOCOL.md`) is final and is not changed by this one. Its
decisions D2 (no human review) and D4 (no AI judge of extraction correctness) stay in force.

## 1. Purpose and the claims we want to be able to make

The concept merger decides, for two concept labels of the same kind, whether they name one
concept (**merge**) or two (**keep apart**). A wrong merge shows a user one node where there are
two concepts, and joins edges that do not belong together; a missed merge shows a duplicate node.
As in Phase 4, wrong output is worse than missing output, so the primary measure is **merge
precision**.

The plan's target is merge precision ≥ 0.90 on 100 hand-labelled pairs (plan sections 11.2 and
17.1). The owner has declined to label pairs (P5-D1), and D2 stands, so no pair from our own
topics has a human label. This evaluation can therefore support statements of these forms, and
no others:

> On expert-annotated concept mentions from other papers (SciCo test split, scored once), the
> merger's precision was X (interval), its recall Y, and it merged Z of the parent/child pairs.

> On pairs of distinct expert-corrected entities from other papers (SciREX), it merged W.

> On our own topics, the merger's merges came from these stages, at these similarities and in
> nodes of these sizes, compared with the same figures on SciCo (diagnostic; section 8.1).

It cannot support "merge precision on our topics is verified", and in Phase 5 it makes **no
estimate** of merge precision on our topics at all: the AI-labelled stage that could have given a
provisional one is deferred (P5-D6, section 7).

### 1.1 Evidence levels

The levels are those of the Phase 4 protocol, section 1.1:

| Level | Meaning |
|---|---|
| **Verified (other papers)** | Compared with human-made labels, on data outside our population |
| **Provisional (our topics)** | An estimate for our population that rests on a stated, untestable assumption |
| **Diagnostic** | An automatic measurement; informative, but not a measure of correctness |
| **Not measured** | Stated plainly, with the reason |

**Nothing in this evaluation is verified on our own topics.** No sentence in the report may say
or imply otherwise.

### 1.2 Evidence classes

Every label used in this evaluation belongs to exactly one class. Classes are kept strictly
distinct in every table; figures from different classes are never pooled.

| Class | Where it comes from | Used in | Highest level it can support |
|---|---|---|---|
| Expert-annotated or expert-corrected | External data, other papers (SciCo, SciREX) | Tier 1, section 5 | Verified (other papers) |
| Human-labelled (owner) | **None in Phase 5** (P5-D1) | nothing | (would be verified on our topics) |
| AI-labelled | A model panel (section 7) | **nothing in Phase 5** (Tier 3 is deferred, P5-D6) | Provisional (our topics), and only through the gate |
| Definitional or automatic | Follows from how the data or the system is built | Tier 2, section 8 | Diagnostic, or a direct verdict on an automatic target |

Agreement between models, or between runs of one model, is **never** called verified (P5-D2).

## 2. System under test

The system under test is the concept merger as the application will run it, in three stages:

1. string normalisation, then exact match on the normalised label;
2. the alias table, `data/concept_aliases.yaml`;
3. embedding merge: `bge-small-en-v1.5` cosine similarity to the nearest existing concept of the
   **same kind**, merged if at or above the threshold (starting value 0.86, plan section 11.2).

### 2.1 Scoring contract

The evaluator scores the merger only through this interface. It is the contract the main session
holds the implementer to (confirmed by the main session on 2026-11-13, P5-D10); the evaluator does
not read the implementation (section 11).

- **C1.** A pure function
  `resolve(items: Sequence[tuple[str, str]], *, threshold: float) -> list[Resolution]`, with the
  frozen alias table and the application's embedder bound in. `items` are `(label, kind)` pairs in
  a fixed order; the result has one `Resolution` per item, in order, with `key: str | None` (the
  canonical concept key; None when the label normalises to nothing and is dropped) and
  `stage`, one of `exact`, `alias`, `embedding`, `new`, `dropped`. Items are processed in the
  given order (later items are compared with concepts made by earlier ones).
- **C2.** The threshold is an explicit parameter of the resolver (its default comes from the
  application's settings), so the evaluator sweeps it without editing any configuration.
- **C3.** Deterministic for a given order: the same items, order, alias table, embedder and
  threshold give the same result. No network, no database, no clock.
- **C4.** The graph builder exposes a pure function returning, for a set of insights, the ordered
  mention list `(label, kind, paper_id, insight_id, field)` it passes to the resolver. The
  approved ontology: `method_name` → `method`, `techniques[]` → `technique`, `tasks[]` → `task`,
  `datasets[]` → `dataset`. `insight.problem` (a sentence) and metric names do **not** become
  concepts; `builds_on[]` strings are resolved against existing concepts and titles and never
  create concepts. Kinds `problem` and `architecture` exist but are unused in Phase 5, and there
  is no `metric` kind.
- **C5.** For an item resolved at the `embedding` stage, the `Resolution` also carries
  `similarity: float`, the cosine similarity to the concept it was merged into (None at every
  other stage). Section 8.1 needs it; it changes no decision. This is a requirement on the
  implementer, to be confirmed by the main session before the system is frozen.

**Concept identity (P5-D11).** A concept is its normalised label, globally: one concept per
normalised string regardless of kind, and a concept's kind is the plurality kind of its
mentions. So the exact and alias stages may join mentions of different kinds by design; only the
embedding stage is restricted to the same kind.

**Pair decision:** two items are **merged** if both keys are not None and are equal, and
**kept apart** otherwise. A dropped item is never merged.

### 2.2 System record

Recorded with every scoring run: git commit; sha256 of `data/concept_aliases.yaml`; the
threshold; the embedding model and its revision; the kind list; whether `HF_HUB_OFFLINE=1` was
set (it must be); the seeds of section 10; and the sha256 of every frozen pair file.

## 3. Definitions

- **Label key:** a label after Unicode NFKC, case folding and collapsing whitespace to single
  spaces, with leading and trailing whitespace removed. This is the evaluator's own rule, fixed
  here; it is deliberately weaker than the application's normaliser and does not depend on it.
- **Pair:** an unordered pair of two items with different label keys. A **cross-kind pair** is
  one whose items have different kinds; it can merge only at the exact or alias stage.
- **Trivial pair:** two distinct original strings with the same label key (they differ only in
  case or spacing). Trivial pairs are excluded from every primary figure (section 4.6).
- **Positive pair / negative pair:** a pair the gold says should merge / should be kept apart.
- **Hierarchical pair:** a negative pair whose two clusters are ancestor and descendant in the
  transitive closure of SciCo's `relations`.
- **Merge precision:** merged positive pairs ÷ merged pairs. **Merge recall:** merged positive
  pairs ÷ positive pairs. Both micro-averaged (pooled over topics).
- **False-merge rate:** merged negative pairs ÷ negative pairs.
- **Pairwise mode:** each pair is scored by its own call to the C1 function with exactly two
  items, `[a, b]`, where `a` is the item whose label key sorts first by code point.
- **Topic-batch mode:** all of a topic's items are passed in one call, in the order fixed for
  that source; every pair of them is then read off the result. This is how the product merges
  (later items are compared with concepts already made), so it includes chaining.
- **Primary mode: topic-batch** (P5-D9, decided 2026-11-13 before any data was seen). It gives
  the primary figure and drives the threshold sweep; pairwise mode is always computed and
  reported beside it. Reason: the product never judges two labels alone. It attaches each label
  to the nearest existing concept, so two labels can share a node without ever being compared
  with each other, and a label can go to a nearer concept than the one a two-item call would
  offer. Only topic-batch mode scores the nodes a user would see. In the code the choice is a
  single switch (`eval/merge_eval.py`, `PRIMARY_MODE`), to be set to `topic_batch`.
- **Merged node:** in topic-batch mode, a set of two or more of a topic's keys that resolved to
  the same concept key. A merged node is **pure** if all its keys are in one gold cluster.
- **Node purity rate:** pure merged nodes ÷ merged nodes, pooled over topics. Each node counts
  once whatever its size.
- **Per-label precision:** for every key in a merged node, the share of the other keys in its
  node that are in its own gold cluster; the mean over all such keys, pooled over topics (B-cubed
  precision restricted to merged keys, so unmerged keys cannot inflate it).

## 4. Tier 1: SciCo (primary; Verified, other papers)

### 4.1 Source

Cattan et al., "SciCo: Hierarchical Cross-Document Coreference for Scientific Concepts", AKBC
2021 (arXiv 2104.08809). Apache-2.0. Registered in `eval/insight_sources.yaml` (under
`sources`), with sizes, annotation and limits. In short:
topics of paragraphs from several CS papers; mentions of methods and tasks found by DyGIE++ in
S2ORC abstracts and the 438 SciREX papers; clustered by 4 PhDs and graduate students in CS
(coreference CoNLL F1 82.7, hierarchy F1 68.9 between annotators on 40 topics). Splits
(train/validation/test): 221/100/200 topics, 10,925/4,874/10,423 mentions. Clusters may include
"subtle variations around a core concept (e.g., CRF model, CRF tagger)". Whether train was
annotated differently from validation and test is unknown.

### 4.2 Format checks before any scoring

Before any pair is built, and before the merger is run on any SciCo text, the following are
checked on the **train split only** and recorded as a dated entry in the deviation log (as
Phase 4 did for SciREX):

1. **Span end.** Whether `mentions[i][2]` (`end`) is inclusive. Rule: if any mention has
   `start == end`, `end` is inclusive. Otherwise, 20 train mentions drawn with seed 20261113 are
   printed under both conventions, and the convention under which none of them starts or ends
   in the middle of a phrase is chosen; the printout is kept with the record. If neither
   convention is consistent, SciCo is **dropped** and Phase 5 reports no verified figure.
2. **Field layout.** `tokens` is a list of paragraphs of tokens, and `mentions` index into it by
   `paragraph_id`; `relations` pairs are `[parent, child]` cluster ids of the same topic. If the
   layout differs from the dataset card, the difference and the adaptation are logged.
3. **Mention type.** Whether a mention's type (method or task) is in the data. This decides
   section 4.5's rule.
4. **Counts per split:** topics, mentions, clusters, relations, compared with the paper's Table 2.

These checks look at the data's format only; no merger output exists at that point.

### 4.3 Surface forms

A mention's surface form is its tokens, `tokens[paragraph_id][start:end]` (or `end + 1` if
`end` is inclusive), joined with single spaces and then detokenised by these fixed rules only:

- remove the spaces on both sides of `-` and `/`;
- remove the space before `,`, `.`, `;`, `:`, `)`, `]`, `'s`, `n't`, and after `(` and `[`.

No other change is made. The surface forms will not read exactly like labels a model writes;
this is a known confound (section 12).

Within a topic, mentions are grouped by label key. Each key's **representative** is its most
frequent surface form in the topic (ties: the first by code point). The representative is the
label passed to the merger.

### 4.4 Exclusions (fixed before any data is seen)

Applied per topic, in this order, with every count recorded per split:

1. **Generic or pronominal mentions.** A key is dropped if it has no letter, is a single
   character, or every one of its words is in this list: *a, an, the, it, its, this, that,
   these, those, they, them, their, we, our, which, such, both, other, same, above, following,
   one, ones, new, novel, proposed, existing, previous, method, methods, approach, approaches,
   model, models, task, tasks, technique, techniques, system, systems, framework, frameworks,
   algorithm, algorithms, problem, problems, work, paper*.
2. **Context-dependent strings.** A key whose mentions fall in two or more clusters of the topic
   is dropped from that topic altogether (the same string meant different things in different
   places, which a context-free merger cannot get right or wrong).

No key is dropped for any other reason, and never because of what the merger does with it. In
particular a key whose mentions carry both types is **kept**: under P5-D11 one string is one
concept whatever its kind, so dropping it would remove a case the product handles.

### 4.5 Kind

- If the data carries mention types: a key's kind is the plurality type of its mentions (`method`
  or `task`; a tie goes to `method`, the first alphabetically), mirroring how the application
  gives a concept the plurality kind of its mentions. Pairs are formed between **all** kept keys,
  whatever their kinds, because the product compares all labels at the exact and alias stages.
  Cross-kind pairs are tagged and reported as their own row as well as in the totals; they can
  merge only at the exact or alias stage.
- If it does not: every key gets kind `method`. The embedding stage may then compare a method
  with a task, which our system never does, so the false-merge figures are **conservative**
  (higher than a run with correct kinds would give). This is stated with every figure.

### 4.6 Pairs and gold

- **All** pairs of kept keys within a topic are scored; there is no sampling, so no sampling
  seed. Pairs never cross topics (cluster ids are local to a topic).
- A pair is **positive** if both keys are in the same cluster, **negative** otherwise. Negatives
  include hierarchical pairs.
- **Trivial pairs** cannot occur among kept keys (each key is one item). The case and spacing
  variants inside a key are scored separately as a secondary figure: every pair of distinct
  surface forms under one key, run in pairwise mode, reported as "trivial-pair recall".
- The pair files for each split are frozen (sha256 recorded) before the merger is run on them.

### 4.7 Development data and threshold selection

- **Development:** train and validation together (321 topics). They are used for **one thing
  only: choosing the threshold**, a single number. The normaliser and the alias table are written
  without sight of any SciCo split, development included (P5-D13): concept strings recur across
  SciCo topics, so an alias learned from a development topic would be replayed on the test
  split and inflate its figures in a way that does not carry over to our topics.
- **Test:** the 200 test topics, **scored once**, at the chosen threshold, after the system is
  frozen (section 15). No one looks at the test split's pairs before then, beyond the counts of
  section 4.2.
- **Grid:** thresholds 0.70 to 0.99 in steps of 0.01.
- **Rule (fixed):** for each grid threshold, compute development merge precision in the
  primary mode (section 3) with a topic-level bootstrap interval (section 10). A threshold *qualifies* if the lower
  bound is at least 0.90. The chosen threshold `t*` is the **smallest** grid threshold such that
  it and every larger grid threshold qualify. If no grid threshold qualifies, `t*` is the grid
  threshold with the highest lower bound (ties: the larger threshold), and the report states
  that the target was already missed on development data. A threshold at which nothing merges
  has no precision and does not qualify.
- The full development precision-recall curve is committed with the tuning record. `t*` is
  handed to the main session, which sets it in the application (an application change).
- The alias table and the normaliser are frozen before the sweep. If either changes afterwards,
  the sweep is repeated (development data only). Neither may change after the test split is
  scored; if anything in the system changes after that, there is no second SciCo test split,
  and any re-score is labelled "after test exposure", never a held-out result.

### 4.8 Figures on the test split

| Figure | Mode | Role |
|---|---|---|
| Merge precision at `t*` (merged positive pairs ÷ merged pairs, pooled) | topic-batch, keys in order of first mention (paragraph, then start) | **primary**; the figure compared with the plan's 0.90 |
| Merge recall at `t*` | topic-batch | beside the primary |
| Hierarchical false-merge rate at `t*` | topic-batch | beside the primary |
| Node purity rate at `t*`, with the number of merged nodes | topic-batch | beside the primary: a pair count grows with the square of a node's size, so one large wrong node can dominate the primary figure; this one counts each node once |
| Per-label precision at `t*` | topic-batch | beside the primary, for the same reason (linear in node size) |
| Concentration: share of merged pairs from the 5 topics with the most merged pairs; size of the largest merged node | topic-batch | diagnostic; says how far the primary figure rests on a few topics |
| Primary figures on **unseen pairs** only: test pairs with at least one label key that occurs in no development topic | topic-batch | leakage check (P5-D13): if this differs clearly from the primary figure, the primary is carried by strings the threshold was tuned on, and the report says so |
| Merge precision, recall and hierarchical false-merge rate at `t*` | pairwise | secondary; isolates the merge rule from the order and from attachment to the nearest concept |
| Merge precision and recall at 0.86 (the plan's starting value) | both | second fixed point; no other threshold is scored on test |
| Spread of topic-batch precision over 5 shuffled orders (seeds 1 to 5) | topic-batch | diagnostic of order sensitivity |
| Overall false-merge rate (merged negatives ÷ negatives) | both | secondary |
| Precision with hierarchical pairs excluded | both | secondary (lenient bound) |
| Macro-averaged precision (mean over topics with at least one merge) | both | secondary |
| Cross-kind pairs: precision and recall among them (only if mention types exist) | both | descriptive; they can merge only at the exact or alias stage |
| Trivial-pair recall | pairwise | secondary |
| Merges by stage (`exact`, `alias`, `embedding`) with each stage's precision | pairwise | descriptive (in topic-batch mode the stage of a pair is not defined) |
| Order symmetry: pairs whose decision differs between `[a, b]` and `[b, a]` | pairwise | diagnostic, expected 0 |
| Precision and recall restricted to `hard_20` topics | topic-batch | descriptive subgroup |
| Base rate: positive pairs ÷ all pairs, and all pair counts | | always reported |

Every figure is reported with its interval (section 10) and its pair and topic counts.

### 4.9 Limits stated with the figures

- SciCo mentions were judged **in context**; our labels are merged without context.
- Methods and tasks only. Datasets, techniques, architectures and problems are not covered.
- Mostly 2020 and earlier, from abstracts and SciREX papers, not this project's topics.
- SciCo's "same cluster" includes subtle variations, which is broader than strict synonymy;
  a merge of such a variation counts as correct.
- The surface forms are rebuilt from tokens (section 4.3).
- Annotator agreement (CoNLL F1 82.7) bounds how far the gold can be trusted.
- If mention types are absent, the kind rule makes the false-merge figures conservative.

## 5. Supplementary false-merge check: SciREX (Verified, other papers; negatives only)

**What:** SciREX (Jain et al., ACL 2020; Apache-2.0; already on disk at
`data/eval_external/scirex/release_data/`, all three splits). Salient entities (those in the
document's `n_ary_relations`) have canonical names from Papers with Code result tuples, and an
expert corrected how mentions are linked to them. Two different salient entities of one type in
one document are taken to be different concepts.

**Not positives.** SciREX coreference clusters link mentions loosely (seen by the main session
on train-split examples: "Reactor" with "asynchronous advantage actor-critic (A3C) algorithm",
"BCN" with "bidirectional lstm"). Same-cluster mentions are therefore not used as merge
evidence. SciREX supplies negatives only.

**Labels:** a canonical name with each `_` replaced by a space and whitespace collapsed. Kind:
`Method` → `method`, `Task` → `task`, `Material` → `dataset`. `Metric` entities are not used:
there is no `metric` kind, and metric names never become concepts (contract C4). An entity with
two or
more types in one document is not used.

**Pairs:** every pair of distinct salient entities of the same type within one document, from
all documents and all splits (nothing is tuned on SciREX). Excluded, with counts:

1. **Trivial pairs:** the same label key.
2. **Variant pairs**, reported as their own row and never in the primary rate: the two canonical
   names have the same part before their first `_` (for example `ImageNet_128x128` and
   `ImageNet_64x64`), or one label's sequence of alphanumeric words (case-folded) is a prefix of
   the other's (for example `ResNet` and `ResNet 101`). Whether such variants should be one node
   in a map is a product question, not an error of the merger that SciREX can decide.

**Figure:** false-merge rate in pairwise mode at `t*`, with a document-level bootstrap
(section 10), the pair and document counts, merges by stage, and the variant-pair merge rate as
a separate row. Scored once, after the system is frozen.

**Format check before scoring** (recorded in the deviation log): how many canonical names contain
`_`, and whether the part before it is the shared base name in a sample of 20 such names drawn
with seed 20261113. If the convention does not hold, rule 2's first clause is dropped and only
the prefix clause is used (a logged deviation, decided before the merger is run on SciREX).

**Limits:** distinctness comes from Papers with Code tuples (community-edited) checked by an
expert, not from a judgement made for merging; remaining near-duplicates that neither rule
catches count as false merges, which pushes the rate up. SciCo draws mentions from the same 438
papers, so the threshold was tuned partly on text from these documents.

## 6. Tier 2: author-defined acronyms (Diagnostic)

**What:** pairs `(ACR, Long Form)` defined by an author as "Long Form (ACR)" in an abstract, a
definitional link between two strings. Merge recall on these pairs is reported as a diagnostic.

**Source:** abstracts of the development pools only: the five frozen pools (`eval/pools/`) and
the pools of runs `pilot-1`, `pilot-2` and `pilot-3`. Never `test-1` (reserved for section 8's
checks on our topics, and for Tier 3 should it ever be run).

**Mining:** the Schwartz-Hearst pattern, as implemented in `app/ingestion/acronyms.py` (Phase 1
code, not part of the system under test). Kept: an acronym of 2 to 10 characters with at least
two capital letters, and a long form of at least two words. Pairs are de-duplicated by the two
label keys; an acronym with two different long forms gives two pairs, flagged, with their count
reported.

**Scoring:** pairwise mode, both items with kind `method` (a definitional pair carries no kind;
this is stated). The two forms are passed as **two separate items**, never the combined string
"Long Form (ACR)".

**Circularity:** if the normaliser or the alias table uses the parenthetical pattern, or the
alias table was written with sight of these pools, recall is inflated. The report states which
stage made each merge, and this figure is never more than a diagnostic.

## 7. Tier 3: model panel on our labels (optional, gated, paid; Provisional, our topics)

**Status: deferred. Tier 3 is not run in Phase 5 (P5-D6, decided 2026-11-13 before any data was
seen). No Tier 3 code is built, nothing is spent, and Phase 5 reports no estimate of merge
precision on our topics.** The design below is kept as a specification only. Running it later
needs a new dated decision in section 14 and the owner's approval of the paid step.

Why it is deferred:

1. **It cannot settle the target.** With 200 reported pairs and a panel at the gate's minimum
   (`Se + Sp - 1` = 0.6), the corrected estimate's 95% interval is roughly ±0.10 around 0.90
   before calibration uncertainty is added. It could neither confirm nor refute 0.90.
2. **It cannot change anything.** `t*` is fixed on SciCo before any of our results are seen and
   is never re-tuned on them (section 12), so no decision depends on the estimate.
3. **Its key assumption is weakest exactly where it is needed.** The correction assumes the
   panel is as accurate on our labels as on SciCo. Our labels differ in the ways that matter:
   two of four kinds (technique, dataset) are absent from SciCo, they are judged without
   context, and they are five years newer. The assumption cannot be tested (D2).
4. **There is no independent panel to be had.** Only one vendor is available. Phase 4
   (section 13) already rejected agreement between one vendor's models as evidence, because they
   share blind spots; two passes of one model are less independent still. Calibration measures a
   panel's accuracy on SciCo; it does not make its passes independent.
5. **The gate may not be reachable.** If the merger is precise, expert-different merged pairs are
   rare, and 100 of them may not exist in the calibration split. Phase 4's comparable calibration
   (its section 9) failed its conditions after the work was done.
6. **A provisional number invites misreading.** A figure labelled "our topics" would be read as
   the answer to the plan's target however it is hedged. "Not verified" is the accurate verdict,
   and section 8.1 gives a reader the honest means to judge how far the SciCo figure carries.

What would justify running it: a second vendor's model, or any expert-labelled sample from our
own population against which the transfer assumption could be tested.

If it is ever run, its labels are AI-made and are never described as human-approved or verified
(P5-D2), and it needs the owner's separate approval (section 16).

### 7.1 Panel variants

| Variant | Panel | Needs | What it allows us to claim |
|---|---|---|---|
| V1 | `claude-haiku-5-5`, two blind passes per pair, the second with the pair's order swapped and the batch shuffled differently | nothing new (the only priced model) | "one model, consistent under a change of order, whose accuracy on expert pairs was measured" |
| V2 | `claude-haiku-5-5` and one stronger Anthropic model, one blind pass each (orders swapped between them) | a price entry for the second model in `app/llm/pricing.py`: an application change needing the owner's approval | "two models agree, accuracy measured on expert pairs"; still one vendor, whose models may share blind spots (Phase 4, section 13) |

In both variants a pair is **same** only if every pass says same, **different** only if every
pass says different, and **uncertain** otherwise (including any pass answering uncertain).

### 7.2 What the panel is asked

A fixed prompt, `eval/prompts/concept_pair_v1.txt`, pinned by sha256, asks whether two labels of
a stated kind name the same concept for an ML concept map: the same concept allowing differences
of wording, plurality, abbreviation or a modifier that does not change what is referred to (as
"CRF model" and "CRF tagger"); a more general or more specific concept is **different**. Answers:
`same`, `different`, `uncertain`. Pairs are sent in batches of 20, each pair under an opaque
random id.

**Blind:** the panel never sees the merger's decision, the stage, a similarity, the source of a
pair (SciCo or ours), or another pass's answer. Calibration pairs and our pairs are mixed in the
same batches in a seeded random order. SciCo pairs are shown without context, like ours, with
kind "method or task" if section 4.5's types are absent.

The prompt is developed on pairs from `pilot-1` to `pilot-3` only, then frozen before any
calibration or reported pair is sent.

### 7.3 Samples (all after the system is frozen at `t*`)

| Sample | Drawn from | Size | Rule |
|---|---|---|---|
| Development | merged pairs of `pilot-1..3` topics | at most 100 | for writing the prompt; never reported |
| Calibration | SciCo **train**, topic-batch merged pairs, non-trivial | 100 expert-same + 100 expert-different | uniform within each class, seed 20261113; all, if fewer exist |
| Held-out check | SciCo **validation**, same rule | 50 + 50 | as above |
| Reported | merged pairs of `test-1` topics | 200 | below |

**Reported sample.** The frozen merger runs in topic-batch mode on the items each `test-1` topic
would give the graph builder (contract C4), from the run's recorded insights (offline). The
population is every non-trivial merged pair, pooled over topics; 200 are drawn uniformly at
random (seed 20261113), or all if fewer exist. Uniform sampling from the merged pairs makes the
sample self-weighting for pooled precision. Nothing else about the merger's output (stage,
similarity, cluster size) is used to choose pairs. The calibration sample is restricted to merged
pairs for the same reason: what matters is how the panel judges pairs the merger merged.

### 7.4 Estimate

- **Observed agreement**, `p_obs`: share of committed (not uncertain) reported pairs labelled
  same. Uncertain pairs are excluded from the denominator and their count is reported, with the
  bounds obtained by counting all of them as different and as same.
- **Calibration:** on committed calibration pairs, the panel's sensitivity `Se` (same, given
  expert-same) and specificity `Sp` (different, given expert-different).
- **Corrected estimate:** `(p_obs + Sp - 1) / (Se + Sp - 1)` (Rogan-Gladen, as in Phase 4
  section 9), with a bootstrap over calibration topics and our topics together.

### 7.5 Reporting gate (all must hold)

1. At least 80 committed calibration pairs in each expert class.
2. Uncertain share at most 0.20 on the calibration sample and at most 0.20 on the reported
   sample.
3. Lower bound of `Se + Sp - 1` at least 0.6, and lower bound of `Sp` at least 0.80.
4. The corrected estimate is defined and within [0, 1] in every bootstrap draw.
5. The held-out check's `Se` and `Sp` fall inside the calibration intervals.
6. Every batch was answered (a run stopped by the budget or a failure is not reported in part).

If the gate holds, the corrected estimate is reported as **Provisional (our topics),
AI-labelled**, beside `p_obs` and the uncertain bounds. If not, only the gate's outcome and the
reasons are reported, and Tier 3 gives no estimate.

**Untestable assumption, stated with any estimate:** the panel's accuracy on SciCo pairs
(methods and tasks, mostly before 2021, expert labels made in context) carries over to our labels
(all kinds, 2024 to 2026, context-free). It cannot be checked without human labels on our
population, which D2 rules out.

### 7.6 Cost

Let `P` be pair labellings, `k` passes (2) and `b` the batch size (20). Development pairs count
once per prompt version tried, at most 3 versions: `P ≤ 3 × 100 + 200 + 100 + 200 = 800`.
Logical calls `L = k × ceil(P / b)` ≤ 80. Each logical call is at most 2 calls through the repair
ladder and each call at most 4 attempts, so requests `R ≤ 8 × L` = 640. Per request, the worst
case used by the budget (`app/llm/pricing.py`, `worst_case_usd`) is
`(B_in × r_in_max + T_max × r_out) / 10^6` USD, with `B_in` the request's UTF-8 input bytes
(capped at 8,000 by the batch builder), `T_max` = 2,048 tokens, and for `claude-haiku-5-5` (the
standard tier, since `B_in` < 100,000) `r_in_max` = 0.20 and `r_out` = 0.50 USD per million
tokens: at most 0.002624 USD per request (about ₹0.22 at ₹85 per US dollar). So the
**theoretical worst case is `640 × 0.002624` USD ≈ 1.68 USD ≈ ₹143** at ₹85. The central
estimate is about 1,500 input and 600 output tokens per call, 0.00045 USD, so **about ₹3** for 80
calls (about ₹2.3 if the first prompt version is kept).

V2 replaces one of the two passes with the stronger model: the same formula, with that model's
rates for half of the requests.

The ceiling (section 16) is enforced per request, as in Phase 4: a request is sent only if its
worst case still fits.

## 8. Automatic checks (definitional or automatic)

| Check | How | Expected |
|---|---|---|
| The embedding stage never merges across kind | Application unit tests (plan Phase 5). In addition, the evaluator scores the **cross-kind trap pairs** below in pairwise mode at `t*` and counts those merged at the `embedding` stage | 0 |
| ≤ 120 concept nodes after pruning | Count of concept nodes in the serialised graph: for the RAG topic (the plan's definition of done) and, as a distribution, for every `test-1` topic, built offline from recorded insights | ≤ 120 |
| Zero edges without provenance | Count of non-derived edges with no `insight_id`, on the same graphs | 0 |
| No embedding merge across kind in real graphs | On the same graphs (through contract C4 and the resolver), mentions resolved at the `embedding` stage whose kind differs from the kind of the mention that created the concept (stage `new` or `alias`) | 0 |

If no RAG insights exist outside `data/app.db`, building them is a paid extraction needing its
own approval (about ₹4 at Phase 4 costs); the `test-1` distribution is reported regardless.

**Cross-kind trap pairs.** Under P5-D11 the same string under two kinds **is** one concept, so it
is no trap. A trap is a pair of **different** label keys of **different** kinds whose labels are
lexically close: character-trigram Jaccard similarity of the two label keys (each padded with two
leading spaces and one trailing space) of at least 0.5, for example a method "SQuADNet" and a
dataset "SQuAD". Traps are drawn from every kept SciREX label (section 5) and, if SciCo carries
mention types, every kept SciCo label, de-duplicated by `(key, kind)`. They test the kind-scoped
embedding rule, **not accuracy**: a merge at the exact or alias stage is allowed by design and is
not counted. Evidence class: definitional.

### 8.1 Shift indicators on our topics (Diagnostic)

The verified figures come from SciCo, not from our labels. To let a reader judge how far they
carry, the same descriptive figures are computed on SciCo test and on every `test-1` topic
(topic-batch mode at `t*`, items from contract C4, built offline from recorded insights), and
shown side by side:

- share of items resolved at each stage (`exact`, `alias`, `embedding`, `new`, `dropped`);
- for `embedding` merges, the quartiles of `similarity` (contract C5) and the share within 0.02
  of `t*`;
- the distribution of merged-node sizes, and the largest;
- share of items in a merged node, by kind.

These are reported as **Diagnostic**. **No precision estimate for our topics is derived from
them**, by re-weighting or otherwise: doing so would rest on the same untestable transfer
assumption as Tier 3. If the two profiles differ clearly (for example most of our merges coming
from a stage that is rare on SciCo), the report says that the SciCo figures describe a
different mix of merges.

### 8.2 Regression suite (not evidence)

**Decision (P5-D7, 2026-11-13).** The plan's `eval/gold/concept_pairs.yaml` ("100 hand-labelled
pairs") cannot exist as described, because no one labels pairs (P5-D1). It is replaced by a
regression suite whose only job is to make CI fail when merge behaviour changes unintentionally.

- **Location and name:** `eval/regression/concept_merge_regression.yaml`, with the label vectors
  it needs in `concept_merge_regression.npz` beside it (as `eval/pools/` already does), so CI
  replays the embedding stage offline without loading a model. **Not** under `eval/gold/` and
  **not** named `concept_pairs`: nothing in this file is gold for our system, and the path must
  not suggest it.
- **Contents:** 100 SciCo **train** pairs drawn with seed 20261113 (50 positive, 50 negative, of
  which at least 15 hierarchical), each with its expert label and provenance "SciCo expert
  annotation, Cattan et al. 2021, Apache-2.0"; plus 20 cross-kind trap pairs drawn with the same
  seed from the traps above, with provenance "definitional". Rule cases that need no data
  (idempotence, the alias table beating the embedding stage, `never_merge` pairs, symbol-bearing
  names) are application unit tests, not part of this file.
- **What CI asserts:** for every pair, the merger's decision in pairwise mode equals the decision
  **recorded in the file when the system was frozen**; and no trap pair merges at the embedding
  stage. A changed decision fails CI and names the pair. The snapshot is regenerated only on
  purpose, with the reason in the commit message.
- **What CI never asserts:** a precision figure or any threshold on one. There is no test of the
  form "merge precision ≥ 0.90 on this file". The plan's test line of that form is superseded,
  not implemented.
- **Why it is not evidence, stated in the file's header and in the test's docstring:** the pairs
  are development data the threshold was tuned on; 120 pairs are far too few for an interval;
  and the expected values are the system's own recorded decisions, not the expert labels. The
  expert labels are kept in the file for provenance and for reading a failure, and the count of
  recorded decisions that disagree with them is printed, never gated on.
- **Reporting rule:** no figure computed on this file appears in the Phase 5 report, the
  closeout, the README or `CLAUDE.md`. The only statement allowed is that the suite exists and
  passes.

This supersedes two lines of the plan's Phase 5 (the file `eval/gold/concept_pairs.yaml` and the
test "merge precision ≥ 0.90 on `concept_pairs.yaml`"). The plan itself is not edited, following
Phase 4 (its D3 replaced "30 gold insights" the same way); the supersession takes effect when
the owner accepts this protocol for commit, and is repeated in the Phase 5 closeout.

## 9. "Recognisable ML terms" (Not measured; optional diagnostic specified, not built)

The plan's definition of done asks for ≥ 90% of displayed concepts to be recognisable ML terms
on manual inspection. There is no reviewer (D2), so this is **not measured**.

An optional diagnostic is specified here and is not built in Phase 5 without a further decision:
the share of displayed concept labels whose label key exactly matches an entry (or listed alias)
of a public ML vocabulary. It is a **lower bound** on "recognisable" (new terms from 2024 to 2026
are missing from older vocabularies), never a quality score, and a vocabulary that contains
generic words (such as "model") would inflate it.

Candidate vocabularies, none checked yet:

| Candidate | What must be verified before use |
|---|---|
| Papers with Code methods, tasks and datasets (archived dumps; the site closed in 2025) | licence of the archive and of any mirror; who made the entries (community edits and automatic import); snapshot date |
| Computer Science Ontology (Salatino et al.) | licence; how entries were made (automatic generation, expert revision); last release date; coverage of ML terms after 2020 |
| Wikidata items under machine learning concepts | licence (stated as CC0 by the project; to confirm); the query that defines "ML term"; uneven coverage |
| SciCo and SciREX entity strings | already registered; older, methods and tasks (and SciREX datasets) only |

For each: licence, provenance, snapshot date, size, the share of generic entries, and the exact
matching rule are recorded before any figure is computed.

## 10. Intervals and seeds

- **Unit:** the topic for SciCo and our topics; the document for SciREX; the topic for Tier 2
  pools. Pairs within a topic are not independent.
- **Bootstrap:** 10,000 resamples of units, percentile 95% intervals, seed **20261113** for
  everything in this protocol.
- **Sampling seed:** 20261113 for every random draw named above; shuffled-order diagnostics use
  seeds 1 to 5.
- Sample sizes (pairs, positives, units) are reported with every figure.

## 11. Independence rules

- **Alias table and normaliser.** `data/concept_aliases.yaml` and the normaliser are written
  without sight of **any SciCo split** (P5-D13), of the SciREX files, and of any `test-1` labels
  (the implementer has been told all three are off limits; SciCo had not been downloaded when
  the alias table was first written). They may use general ML knowledge and the development runs
  `pilot-1` to `pilot-3`. The alias table's sha256 is recorded before the threshold sweep. Its
  use of the development pools is stated with the Tier 2 figure. If either is later changed with
  sight of SciCo data, the Tier 1 figures are reported as "after exposure", never as held out.
- **Evaluator.** The evaluator does not read `backend/app/graph/` (or its tests) before this
  protocol, which fixes the pair construction rules, is committed; afterwards it uses only the
  contract of section 2.1.
- **What has been seen, as of 2026-11-13.** The main session: label examples from `pilot-1` to
  `pilot-3` only, aggregate counts from `test-1`, and a handful of SciREX train-split coreference
  examples. The evaluator: no SciCo data, no Phase 5 labels, no merger output; it has read
  `eval/scirex.py` (Phase 4), `app/ingestion/acronyms.py` and the storage models, but not
  opened the SciREX files for Phase 5, nor anything under `backend/app/graph/`.
- **Test data.** SciCo test and SciREX (for this purpose) are each scored once, after the freeze
  of section 15. Nothing is tuned on them, or on the `test-1` figures of section 8.

## 12. Known limits

- External pairs are in-context mentions; our labels are context-free.
- SciCo covers only tasks and methods; datasets are covered only as negatives (SciREX), and
  techniques, architectures and problems not at all.
- `t*` is tuned on SciCo and may not be the best threshold for our labels. It is fixed before
  any of our own results are seen, and is not re-tuned on them.
- Rebuilt surface forms (section 4.3) and underscore-derived SciREX labels (section 5) do not
  read exactly like model-written labels.
- Pairwise mode isolates the merge rule; topic-batch mode is what the product does. Both are
  reported, topic-batch as primary.
- The primary figure pools pairs, and a node of n labels holds n(n-1)/2 of them, so it is
  sensitive to a few large nodes and large topics. Node purity, per-label precision and the
  concentration figure are reported beside it for that reason.
- Each SciCo topic is scored with a fresh, empty set of concepts. The product keeps one set of
  concepts across topics, so merges into concepts created by an earlier topic are not evaluated.
- Concept strings recur across SciCo topics, so the test split is not independent of the
  development split at the level of strings. Only one number is tuned on development data, and
  the unseen-pair figures show what remains when recurring strings are set aside.
- Our topics get no precision estimate of any kind in Phase 5 (Tier 3 is deferred).
- External data is mostly 2020 and earlier; our topics are 2024 to 2026.

## 13. Judging the Phase 5 targets

Verdict vocabulary as in Phase 4, section 12: **met (with confidence)**, **met (point estimate
only)**, **missed**, **provisional**, **not verified / not measured**, each with its reason.

| Target | Measured by | Verdict available |
|---|---|---|
| Merge precision ≥ 0.90, our topics | none available | **not verified**: no human labels on our topics (P5-D1, D2) |
| Merge precision ≥ 0.90, other papers (SciCo test, topic-batch, `t*`) | section 4 | met with confidence if the lower bound is ≥ 0.90; met (point estimate) if the point estimate is ≥ 0.90; missed otherwise. Reported **beside** the plan's target, never in its place, with recall, the hierarchical false-merge rate, node purity, per-label precision and the unseen-pair figures |
| False merges of distinct entities, other papers | section 5 | reported (no pre-set target), with the variant-pair row separate |
| Merge precision, our topics (estimate) | none in Phase 5 (Tier 3 deferred, P5-D6) | **not measured**; section 8.1's shift indicators are diagnostic only |
| Regression suite | section 8.2 | passes or fails in CI; **never a verdict on any target** |
| Acronym recall | section 6 | diagnostic (no target) |
| Never merges across kind | unit tests; section 8 | met if every test passes and the evaluator's check finds 0 |
| ≤ 120 concept nodes after pruning | section 8 | met if the RAG graph has ≤ 120; the `test-1` distribution reported beside it |
| Zero edges without provenance | section 8 | met if 0 on every graph built |
| ≥ 90% recognisable ML terms | none available | **not measured** (D2); section 9's diagnostic only if built |

## 14. Decisions

| Id | Decision | Date |
|---|---|---|
| P5-D1 | The owner does not label pairs (does not consider their own judgement reliable ground truth); there are no human labels on our topics in Phase 5 | 2026-11-13 |
| P5-D2 | Agreement between models, or between passes of one model, is never called verified; AI labels are recorded as AI-labelled | 2026-11-13 |
| P5-D3 | The Phase 4 protocol is final and unchanged; D2 and D4 stay in force. Tier 3 labels concept identity, not extraction correctness | 2026-11-13 |
| P5-D4 | SciCo is the primary source; the threshold is chosen on train and validation by section 4.7's rule; the test split is scored once | 2026-11-13 |
| P5-D5 | SciREX supplies negatives only; its coreference clusters are not used as positives | 2026-11-13 |
| P5-D6 | Tier 3 (AI-labelled estimate on our topics) is **deferred: not run in Phase 5**, in any variant. Reasons in section 7. Its design is kept as a specification; running it needs a new decision here and the owner's approval of the paid step. Phase 5 spends nothing | 2026-11-13 |
| P5-D7 | The plan's "100 hand-labelled pairs" is replaced by SciCo pairs for evidence, and by a regression suite for CI at `eval/regression/concept_merge_regression.yaml` (section 8.2): a snapshot of the frozen system's decisions on 100 SciCo train pairs and 20 trap pairs. It asserts no precision figure, is not under `eval/gold/`, and no figure from it is ever reported. The plan's file and its test "merge precision ≥ 0.90 on `concept_pairs.yaml`" are superseded | 2026-11-13 |
| P5-D8 | "≥ 90% recognisable ML terms" is not measured; a vocabulary lower bound is specified but not built | 2026-11-13 |
| P5-D9 | The primary figure is merge precision over label pairs in **topic-batch mode**, pooled over topics, with a topic-level bootstrap interval; it drives the threshold sweep. It keeps the plan's unit (label pairs) so it stays comparable with the 0.90 target, and scores the nodes the product would actually form. Reported beside it: recall, hierarchical false-merge rate, node purity rate, per-label precision, concentration, unseen-pair figures, and pairwise mode | 2026-11-13 |
| P5-D10 | Resolver contract C1 to C4 (section 2.1): the threshold is an explicit parameter; the builder exposes the ordered mention list; `problem` and metric names are not concepts; `builds_on` never creates concepts; there is no `metric` kind, so SciREX `Metric` entities are not used | 2026-11-13 |
| P5-D11 | A concept is its normalised label, globally, with the plurality kind of its mentions; only the embedding stage is kind-scoped. Consequences: mixed-type SciCo strings are kept (section 4.4), cross-kind pairs are scored (section 4.5), and cross-kind traps are different strings of different kinds (section 8) | 2026-11-13 |
| P5-D12 | Tier 2 uses kind `method` for every pair and mines with `app/ingestion/acronyms.py` | 2026-11-13 |
| P5-D13 | Leakage: SciCo development data tunes the threshold and nothing else. The normaliser and alias table are written without sight of any SciCo split. The primary figures are also reported on unseen pairs (section 4.8) | 2026-11-13 |
| P5-D14 | Our topics get shift indicators (section 8.1, diagnostic) in place of an estimate; no precision figure for our topics is derived from them. Contract C5 (similarity on embedding merges) is added for this | 2026-11-13 |

Considered and not used, with reasons: labels by the owner (P5-D1); SciREX coreference clusters
as positives (they link loosely); AI labels as the primary measure (no verified accuracy on our
population); cross-model agreement without calibration on expert pairs (Phase 4, section 13);
the merger's own normaliser output as gold (circular); generic synonym resources such as WordNet
(not ML vocabulary).

Also considered for the headline figure and not used (P5-D9): **pairwise mode** as primary (it
scores a comparison the product never makes, and misses labels that share a node without being
compared); **MUC link precision** (it counts one wrong link when two whole concepts are joined,
which is lenient exactly where a map is most wrong); **B-cubed precision over all keys**
(unmerged keys score 1 and swamp the figure); **node purity as the headline** (the clearest
figure for a reader, but its unit is the node, so it would not be comparable with the plan's
pair-based 0.90; it is reported beside the primary instead); **macro-averaged precision as the
headline** (undefined for topics with no merge, and unstable for topics with one).

Also considered for our topics and not used (P5-D6, P5-D14): a **two-model panel** (one vendor,
needs a price entry in the application, and Phase 4 already rejected one-vendor agreement as
evidence); **one model in two passes** (not independent passes); a **post-stratified estimate**
that re-weights SciCo precision by our mix of stages and similarities (free, but it rests on the
same untestable transfer assumption and would read as a precision figure for our topics).

Also considered for the regression suite and not used (P5-D7): keeping the plan's path and its
"precision ≥ 0.90" assertion on SciCo train pairs (it would look like the definition-of-done
evidence while being development data); **no regression suite** (nothing would catch a later
change to the normaliser, alias table or threshold); a suite asserting agreement with the expert
labels (recall on hard paraphrases is expected to be low, so it would either fail by design or
need a tolerance that hides real changes).

## 15. Order of work

Nothing touches the network or spends money without its own approval.

| Step | Work | Network | Spend |
|---|---|---|---|
| 1 | This protocol; SciCo registered in `eval/insight_sources.yaml` | no | none |
| 2 | Loader accepts the Phase 5 measures; `scico` moves into `sources`; pair builder (`eval/concept_pairs.py`), scorer and bootstrap (`eval/merge_eval.py`) tested on synthetic data and a stub of the contract | no | none |
| 3 | SciCo download (`python -m eval.download_insight_data scico --yes`); checksum pinned | **yes** | none |
| 4 | Format checks of sections 4.2 and 5, logged; pair files built and frozen (sha256) | no | none |
| 5 | Merger built; alias table frozen; contract checked against the stub's tests | no | none |
| 6 | Threshold sweep on SciCo train and validation; `t*` chosen; the main session sets it in the application | no | none |
| 7 | System frozen (section 2.2 recorded); regression suite snapshot written (section 8.2) | no | none |
| 8 | SciCo test scored once; SciREX; Tier 2; section 8 checks and section 8.1 indicators | no | none |
| 9 | Report; results table and wording handed to the main session for the Phase 5 closeout | no | none |

Tier 3 is not a step (deferred, P5-D6).

## 16. Budget

**Phase 5 evaluation spends nothing.** Every step above is offline except the SciCo download,
which is free. Tier 3 is deferred; if it is ever run it needs its own approval and its own
ceiling and ledger (₹15 was proposed; section 7.6 gives the cost formula), separate from
`data/eval/spend.json`, which belongs to the Phase 4 protocol's ₹150 cap and is not drawn on.

One paid step lies outside this protocol: if no RAG insights exist outside `data/app.db`, the
plan's node-count check for RAG needs one extraction (about ₹4 at Phase 4 costs), with its own
approval (section 8).

## 17. Deviation log

| Date | Change | Reason | Decided by |
|---|---|---|---|
| 2026-11-13 | Section 4.2 format checks recorded, on the downloaded release (sha256 `324c13035caaeb4e6535cf6e998667091656f4f94c8b49f4d2986886a98237eb`), before any pair was built and before the merger saw any SciCo text. (1) **Span end: inclusive.** 483 train mentions have `start == end`, so check 1's first rule decides it; the seeded sample of 20 agrees (exclusive cuts phrases short: "Sentence" for "Sentence Compression", "ACF - LDA -" for "ACF - LDA - 4"), and under the inclusive reading every train mention ends inside its paragraph. (2) **Layout as on the dataset card:** `tokens` is a list of paragraphs of tokens, `mentions` are `[paragraph_id, start, end, cluster_id]`, `relations` are `[parent, child]` ids of clusters of the same topic (all 2,514 train relations name clusters present in their topic). Differences: `hard_10`, `hard_20` and an undocumented `curated` field are present on 82 train topics, not only on test; `metadata` is a per-document list. No adaptation: the `hard_20` subgroup is reported on test only, as section 4.8 says. (3) **No mention type** in the data (no per-mention field), so section 4.5's second rule applies: every key gets kind `method`; the false-merge figures are conservative, SciCo gives no cross-kind pairs, and section 8's traps come from SciREX only. (4) **Counts** (topics / mentions / clusters, counted as distinct cluster ids per topic / relations): train 221 / 10,922 / 4,079 / 2,514; validation 100 / 4,873 / 1,747 / 1,088; test 200 / 10,423 / 3,711 / 2,379. Against the figures transcribed in section 4.1 and the registry: train and test agree (train has 3 fewer mentions and 1 fewer cluster); **validation does not**: 1,747 clusters against 1,867 and 1,088 relations against 1,747. 1,747 appears in the transcription as the validation relation count, so the transcription may be in error; the main session is to check the paper's Table 2. No adaptation: the release itself is the gold, and validation is development data used only for the threshold. Only counts were read from the validation and test splits. | The checks section 4.2 requires; nothing in them depends on results. | Pre-registered rules, applied by the evaluator; for the owner's review |
| 2026-11-13 | Section 5, rule 2: the first clause ("the same part before their first `_`") is **dropped**; variant pairs are those where one label's alphanumeric words are a prefix of the other's. In the code: `eval/concept_pairs.py`, `UNDERSCORE_BASE_RULE = False`. | The format check section 5 requires: 791 of the 1,277 salient canonical names in all three SciREX splits contain `_`, and in the seeded sample of 20 it mostly stands for a space inside one name ("CCG_Supertagging", "3D_Face_Reconstruction", "Average_PSNR", "Instance_Segmentation"); doubled underscores stand for removed punctuation ("Atari_2600_Montezuma_s_Revenge", "Penn_Treebank__Word_Level_"). The part before the first `_` is a shared base name in only a few ("Rotowire__Content_Selection_"); the clause would have marked pairs such as "Average_PSNR" and "Average_Recall" as variants. As pre-registered, the convention does not hold, so only the prefix clause is used. Consequence: pairs such as `ImageNet_64x64` and `ImageNet_128x128` are no longer set aside as variants and count in the primary false-merge rate, which can only push it up. Decided before the merger was run on SciREX. | Pre-registered fallback, applied by the evaluator; for the owner's review |
| 2026-11-13 | Section 8.2: the regression suite holds **all 5** cross-kind trap pairs instead of 20 ("all, if fewer"), and section 8's trap check covers those 5 pairs. The trap rule is unchanged. | Building the pair files: section 8's rule (different keys, different kinds, character-trigram Jaccard ≥ 0.5) finds only 5 pairs among the 1,112 distinct `(key, kind)` SciREX labels, and SciCo gives none (no mention types, see the entry above). Found before the merger was run on anything; widening the rule to reach 20 would be choosing traps after seeing how many exist, so it is not done. The check stays definitional and small; this is stated with it. | Evaluator; for the owner's review |
| 2026-11-13 | Record, not a change: the pair files were frozen (`python -m eval.concept_pairs freeze`, `data/eval/phase5/pairs/`, manifest with counts) before the merger saw any of them. sha256: `scico-train` `8e72b368286ad7eac0f14a666708b3f7ce160b0663116f61c6d91a2a1933fafc`, `scico-validation` `96c74f0ecf025443dd303dbd1104e0665197885201ef9b0d0af66ceca3350340`, `scico-test` `c3c6c2dadb43877e9626ae5d913355296faff7e85f6876893b96a812bd4aafd4`, `scirex` `ceaa531a44c86a20cc9a4a68f0d612ed12d905732d27857a6f6d35ac7cd33931`, `traps` `83a0edd201f01ccdbd21022c1cc149fe5f65204f5f5990169c8372b962fbfaa6`, `acronyms` `5224b688c02e15c10e71efba14f0b9c59edb69315234c2e644bc925b6573d7da`. The generic-mention rule (section 4.4, rule 1) dropped no key in any SciCo split; the context-dependent rule dropped 125 (train), 54 (validation) and 126 (test) keys. The test pairs were counted, not inspected. | Section 4.6 requires the digests before scoring. | Evaluator |
| 2026-11-13 | Record: the development sweep (step 6) ran on commit `1263e8c`. No grid threshold qualifies: the highest lower bound of topic-batch precision is 0.890, at 0.98 (point estimate 0.911, 1,209 merged pairs, recall 0.037); at the plan's 0.86 precision is 0.487 (0.454 to 0.521) with recall 0.691; at 0.99 it is 0.901 (0.875 to 0.927). By section 4.7's rule `t*` = **0.98**, and the 0.90 target is **already missed on development data**. Only the aggregate curve was read; no development or test pair was inspected. The curve is in `data/eval/phase5/sweep.json`. | Section 4.7 requires the tuning record. | Pre-registered rule, applied by the main session |
| 2026-11-13 | System change after the first sweep, before the test split was scored: in `app/graph/concepts.py`, a concept loaded from the database keeps its stored kind for the embedding stage's same-kind filter, where before one mention in the current batch could change it. Concepts created during a call (the only kind the evaluation meets, since contract C1 starts every call from an empty set) behave exactly as before. The sweep was repeated on commit `6d2722b`: all 30 grid points and the selection are identical to the first run (first run kept as `sweep.before-kind-fix.json`). The normaliser, the alias table (sha256 `6e0fde0e…`) and the threshold default were not changed. | An independent invariant review of the graph code found that the stored graph's "never merge across kind" rule could be weakened within one build. The change was not prompted by the sweep's figures and does not affect them. As section 4.7 requires after a system change, the sweep was repeated. | Main session |
| 2026-11-13 | Analysis-code change: `eval/merge_run.py` records `working_tree_clean` from tracked files only (`git status --porcelain --untracked-files=no`). | Two untracked local files of the owner's editor (`.claude/`) are never part of the system, and they made every record say the tree was not clean. Both sweeps were also run while later, unrelated graph files (builder, serialiser) were uncommitted in the tree; the merger files were committed and unchanged in both. Analysis code only. | Main session |
| 2026-11-14 | Record, not a change: how sections 8 and 8.1 are computed on our topics (`eval/our_topics.py`, `python -m eval.merge_run our-topics`), fixed in code before anything was run on `test-1`. (1) **Shift indicators** use the builder's mention list (contract C4) for every `test-1` topic with a completed extraction and at least one `ok` insight, resolved in topic-batch mode at `t*` with a fresh concept set per topic, as on SciCo. Items are counted as given (a label repeated across papers counts each time); merged-node size counts distinct label keys, so it is comparable with SciCo, whose items are keys. (2) **"No embedding merge across kind in real graphs"** is computed through C4 and the resolver, as section 8 says, fresh per topic; a second figure resolves all topics' mentions in one call, in the frame's order, as a stand-in for the product's shared concept set. The stored graph cannot give this figure: it records neither the stage that resolved a mention nor the kind of the mention that created a concept. (3) **Node count and edge provenance** come from the application's real path (`build_topic_graph`, then `load_topic_graph`) on a read-only copy of the run's database, with the threshold passed explicitly. Topics are built in the frame's order with one shared concept set, as in the product, and each graph is counted twice: after its own build and after every topic is built. Edges without provenance are counted in the database copy; the serialised graph cannot carry one, because its DTO refuses it. (4) Topics with no completed extraction or no `ok` insight are listed, not scored. The plan's node-count check names RAG, which is not a `test-1` topic, so for RAG it stays not measured unless a RAG extraction is approved (section 8). | These details are not spelled out in sections 8 and 8.1. They are fixed here before any `test-1` figure exists, so they cannot follow from results. | Evaluator; for the owner's review |

## 18. Settled points, and what still needs the owner

All technical points were settled on 2026-11-13, before any data was seen, by the main session
acting as architect and evaluation lead at the owner's instruction: contract C2, C4 and C5, the
absence of a `metric` kind, concept identity (P5-D10, P5-D11), the alias-file independence rule
(section 11, P5-D13), Tier 2's kind and miner (P5-D12), the primary mode and headline figure
(P5-D9), the deferral of Tier 3 (P5-D6), the shift indicators (P5-D14) and the regression suite
(P5-D7).

Two things are the owner's, because they touch constraints set outside this protocol:

1. **Acceptance of this protocol for commit.** That is what makes P5-D7 supersede two lines of
   the plan's Phase 5 (the file `eval/gold/concept_pairs.yaml` and the test "merge precision
   ≥ 0.90 on `concept_pairs.yaml`") and makes "not verified" the recorded verdict for the plan's
   0.90 target on our topics.
2. **The SciCo download** (network, no cost), run by the main session after the commit.

Follow-up for the evaluator's code, none of it done as part of these decisions: set
`PRIMARY_MODE` to `topic_batch`; add the node purity, per-label precision, concentration and
unseen-pair figures and the section 8.1 indicators; build the regression suite at its new path;
build no Tier 3 code.
