# Phase 3 Explained: Ranking Papers

> **Read this for understanding only.** This is a plain-language guide to what Phase 3
> builds and why. It is not a coding reference or a specification. The roadmap lives in
> `IMPLEMENTATION_PLAN.md`, and the project rules live in `CLAUDE.md`.

---

## 1. The big picture

After Phase 1 and Phase 2, the project can search arXiv for a topic (say, "GRPO") and
store about 150 papers in a database. But 150 papers is far too many to read, and arXiv
returns them in a fairly arbitrary order.

**Phase 3 answers one question: out of these 150 papers, which 40 should we show first,
and in what order?**

To answer it we build a small ranking system with four ingredients:

1. **Keyword matching** (BM25): does the paper use the right words?
2. **Meaning matching** (embeddings): is the paper about the right idea, even in
   different words?
3. **Priors** (recency and citations): is the paper recent, and is it influential?
4. **Diversity** (MMR): don't give me 40 near-copies of the same paper.

Then we **measure** whether the ranking is actually good. A ranking you can't measure is
just an opinion.

### The flow in one picture

```
 150 papers from the database
        |
        v
 +------------------+     +------------------+
 | Keyword score    |     | Meaning score    |
 | (BM25)           |     | (embeddings)     |
 +------------------+     +------------------+
        |                        |
        +----------+-------------+
                   v
        + recency score  + citation score
                   v
          one combined score per paper
                   v
        pick the top 40, avoiding near-duplicates (MMR)
                   v
        label each paper (survey / recent / core / ...)
                   v
          ranked list with an explanation for every score
```

### What Phase 3 does NOT do

- It doesn't read papers or extract insights. That is Phase 4.
- It doesn't build the concept graph or the themes. Those are Phases 5 and 6.
- It doesn't find *new* papers. Recall is limited by what arXiv search returned in
  Phase 1. Phase 3 only **re-orders** what we already have.

---

## 2. Ranking and relevance

### What is "relevance"?

Relevance means "how useful is this paper for someone who wants to understand this
topic?" That sounds simple, but it has several parts:

- **Topical**: is it about the topic at all?
- **Important**: is it a foundational or much-cited paper?
- **Current**: is it recent enough to reflect where the field is now?
- **Not redundant**: does it add something the other papers in the list don't?

No single number captures all of that, which is why we combine several signals.

### Why not just trust arXiv's order?

arXiv ranks by keyword match (or by date). It doesn't know that one paper is a famous
foundation and another is a minor tweak. We rank by meaning, influence, recency and
diversity together, which is the main reason this stage exists.

### Why a ranking, not just a filter?

A filter says "in" or "out". A ranking says "how much". We need "how much" so we can
pick the best 40 and show the user *why* each paper ranked where it did.

### A real-data reality check

Our one stored pool (topic `grpo`, 150 papers) taught us three things that shaped the
design:

- **No paper has a citation count yet** (Semantic Scholar enrichment isn't built). So
  the "influence" signal has nothing to work with today.
- **The oldest paper in the pool is DeepSeekMath, the paper that introduced GRPO.**
  A careless "newer is better" rule would push it to the bottom.
- **The word "grpo" appears in 148 of 150 abstracts.** When nearly every document
  contains a word, that word can't help tell them apart.

So part of Phase 3 is about handling these situations honestly, not just implementing
formulas.

---

## 3. Keyword search: BM25

### The idea

BM25 is a classic way to score how well a document matches the words in a query. It is
old, simple, fast, and still very hard to beat for exact words.

It rests on three intuitions:

1. **More matches are better.** A paper that mentions "policy optimization" five times is
   probably more on-topic than one that mentions it once.
2. **Rare words matter more than common words.** "GRPO" tells you much more than "the"
   or "model". This is called *inverse document frequency* (IDF).
3. **Length shouldn't cheat.** A very long abstract naturally contains more words, so
   BM25 slightly discounts long documents.

Also, repeating a word has *diminishing returns*: the tenth mention helps far less than
the second.

### Why keep it when we have embeddings?

Embeddings are good at meaning but can "smear" exact terms. If you search for a specific
model name, dataset, or acronym, you want papers that literally contain it. BM25 catches
those. Think of it as the **exact-word safety net**.

### Tokenising: how text becomes words

Before scoring, text is chopped into tokens:

- lowercase everything,
- split on anything that isn't a letter or number,
- drop very common words ("the", "of", "and"),
- keep hyphenated terms **both joined and split**: `retrieval-augmented` becomes
  `retrieval-augmented`, `retrieval`, `augmented`, so a search for either form matches.

The query is the topic plus all its known aliases (for example "RAG" plus "retrieval
augmented generation").

### A catch we found in our own data

BM25 rewards *rare* words. But inside a pool that arXiv already filtered by keyword,
the topic words are in almost every paper. In the standard formula, a word found in
more than half the documents can end up with a **negative** weight, which would make
matching the topic word actively hurt a paper. So our version puts a floor under that
weight. In practice, BM25 will mostly help on the *secondary* terms (method names,
datasets), and we expect its tuned weight to be modest.

---

## 4. Semantic similarity and embeddings

### The idea

An **embedding** is a list of numbers (for our model, 384 of them) that represents the
*meaning* of a piece of text. A neural network reads the text and produces the list.

The key property: **texts with similar meaning get similar lists of numbers**, even when
they share no words. "Teaching a model with human feedback" and "reinforcement learning
from human preferences" end up close together; "baking sourdough bread" ends up far away.

### Measuring "close": cosine similarity

To compare two embeddings we use **cosine similarity**, which measures the angle between
two arrows:

- about **1.0**: pointing the same way (very similar meaning),
- about **0**: unrelated,
- negative: roughly opposite (rare in practice for text).

If we first scale every embedding to length 1 (called **L2-normalising**), cosine
similarity becomes a plain dot product. That's fast, and it's why the plan says
"normalise everything".

### How we use it

1. Embed each paper once as `title + ". " + abstract` and save it in the
   `paper_embeddings` table.
2. Embed the topic (and its natural-language variants).
3. Score each paper by its cosine similarity to the query.

### Three details that are easy to get wrong

- **The query prefix.** The bge model expects queries to start with a short instruction
  ("Represent this sentence for searching relevant passages: ..."). Use it for the
  **query only, never for papers**. Getting this backwards silently lowers quality.
- **Natural-language queries only.** Phase 1 stores arXiv-syntax queries like
  `abs:"GRPO" AND (cat:cs.CL ...)`. Those are instructions to arXiv, not meaning.
  We embed plain phrases ("group relative policy optimization") instead.
- **Take the best match across phrasings.** We compare each paper to every phrasing of
  the topic and keep the highest. A paper that matches one phrasing well shouldn't be
  penalised for missing another.

### Caching

Running the model is the slowest part of Phase 3. We store each embedding with a hash of
the text it came from, so unchanged papers are never re-embedded, only new or edited ones.

### Why numpy and not FAISS?

FAISS is a library for fast search over millions of vectors. Our pool is **150 papers**,
so comparing a query to all of them is one tiny matrix multiplication that takes
microseconds. FAISS's simple "flat" mode does the *same* brute-force comparison anyway,
so it would add a dependency and no benefit here.

FAISS becomes useful if we later build a **global index over every paper ever ingested**
(a V1 idea, such as "related landscapes across topics"). At hundreds of thousands to
millions of papers, approximate indexes avoid scanning everything. The ranking code is
written against a small "similarity to candidate vectors" interface so that swap stays
easy if we ever need it.

---

## 5. Combining scores

### The four signals

Each paper gets four scores, each describing a different kind of "good":

| Signal | Question it answers | How it's computed |
|---|---|---|
| **Semantic** | Is it about the right idea? | cosine similarity to the topic |
| **Lexical** | Does it use the right words? | BM25 |
| **Recency** | Is it recent? | exponential decay with a 3-year half-life |
| **Influence** | Is it widely cited? | citations per year, log-compressed |

### Putting them together

The final score is a weighted average:

```
final = 0.45 * semantic + 0.20 * lexical + 0.15 * recency + 0.20 * influence
```

These starting weights are reasonable guesses, not facts. Later we **tune them on
labelled examples** and keep them in `config/ranking.yaml`, so changing them never needs
a code change.

### Putting signals on the same scale

The signals have different ranges: BM25 might be 0 to 12, cosine 0.3 to 0.8. To combine
them fairly we rescale each to 0 to 1 using **min-max normalisation** (the lowest paper
in the pool becomes 0, the highest becomes 1). One trap: if every paper has the *same*
value, min-max divides by zero, so we return 0.5 for everyone instead.

### Two fixes we adopted after reviewing the design

**1. Recency is not min-maxed.** The decay formula already gives an absolute 0-to-1
number: a paper exactly 3 years old scores 0.5. If we then stretched the pool's range to
fill 0 to 1, a 20-month spread would look like "brand new vs ancient". That would unfairly
sink the oldest paper in a young field, like DeepSeekMath in the GRPO pool.

**2. Useless signals are dropped, not averaged in.** If no paper has a citation count,
the influence score is identical for everyone, so it carries no information. Rather than
let a constant dilute the other scores, we **drop that signal and rescale the remaining
weights to still sum to 1**, and we record that this happened. The "seminal" role (below)
is also switched off when citation coverage is too low, because we can't honestly call a
paper seminal without citation data.

### Why not Reciprocal Rank Fusion (RRF)?

RRF combines *rankings* ("paper A was 3rd in list 1 and 7th in list 2") and throws away
how far apart the scores were. Recency and influence aren't rankings from a search
engine; they're measured quantities, and we also want to show the user *why* a paper
ranked where it did ("high because it's cited, not because it's new"). A weighted score
keeps that explanation. We'll still compute RRF as a **comparison baseline** in the
evaluation.

### Why not a cross-encoder reranker?

A cross-encoder reads the query and the paper *together* and gives a more careful
relevance score, but it is slower and mostly adds precision on topical relevance. Almost
every paper in our pool is already on-topic. Our harder problem is *importance*, which a
cross-encoder doesn't model. It stays a later option, adopted only if measurement shows
it helps.

---

## 6. Diversity: MMR and roles

### The problem

If you simply sort by score and take the top 40, hot topics give you 40 papers that all
make nearly the same point. The list is "relevant" but repetitive.

### The fix: MMR (Maximal Marginal Relevance)

MMR builds the top 40 **one pick at a time**:

1. Pick the highest-scoring paper first.
2. For every remaining paper, compute: *its score, minus a penalty for how similar it is
   to anything already picked*.
3. Pick the paper with the best result, and repeat until you have 40.

The knob is **λ (lambda)**, currently 0.7:

- λ = 1 means "ignore similarity, just use scores" (the plain top 40).
- λ = 0 means "only maximise variety".
- 0.7 leans toward relevance but still discourages near-duplicates.

Each paper's score breakdown records its `mmr_penalty`, so the UI can say "this paper
dropped a few places because it overlaps with paper X."

One thing to watch: embeddings tend to make *everything* look fairly similar (cosines
bunched in a narrow range), so the penalty may vary less than λ suggests. We'll tune λ
against measured diversity rather than trust 0.7.

### Role labels (deterministic, no AI)

After selection, each paper gets a simple label for the interface:

| Role | Rule |
|---|---|
| **survey** | title looks like a survey or review (for now, by title wording only) |
| **seminal** | top 15% by influence **and** at least 2 years old (needs citation data) |
| **recent** | 1 year old or less |
| **core** | everything else in the top 20 |
| **peripheral** | ranks 21 to 40 |

Role assignment is its own function, because in Phase 4 we'll know each paper's real type
(survey, method, etc.) and will re-run it with better information.

---

## 7. Evaluation: how do we know it's good?

### Why evaluate at all?

Without measurement, "I tuned the weights" means "I changed numbers until it looked
right to me." With a gold set, you can say "hybrid ranking beat arXiv's own order on
topics it had never been tuned on." That is a real, checkable claim, and a strong portfolio
result.

### The gold set

For a few topics we know well, we **hand-label how relevant each paper is** on a scale of
0 to 3. This is the "answer key". Two important rules:

- **Label the whole pool.** If only 60 of 150 papers are judged, the other 90 are
  silently treated as "irrelevant", which skews the scores. Labelling all of them takes a
  few hours per topic but makes the numbers trustworthy.
- **Freeze the pools.** arXiv gets new papers every day, so a live search gives a
  different pool each run. We save a snapshot of each gold topic's pool so results are
  reproducible. This is also why evaluation can run offline.

We'll start with **3 topics** (the `grpo` pool already exists) and can grow to 5. The
relevance grades must come from **you**. They aren't something to guess or auto-generate.

### The metrics

| Metric | What it tells you | Plain-language version |
|---|---|---|
| **nDCG@20** | Quality of the top 20, rewarding relevant papers near the top | "Did the best papers appear first?" Perfect = 1.0 |
| **Recall@k** | How many of the must-have papers made it into the top k | "Did we miss any essentials?" |
| **MRR** | How high the *first* relevant paper appears | "How quickly do I hit something good?" |
| **Diversity** | How different the selected papers are from each other | Lower average similarity = more varied list |

### Baselines: what we compare against

A number alone means nothing. We compare the hybrid ranker against:

1. **arXiv's native order** (the free baseline, and the honest answer to "why not just
   use arXiv?"),
2. **BM25 only**,
3. **Semantic only**,
4. **RRF** of semantic and lexical,
5. **Hybrid** (our weighted score),
6. **Hybrid + MMR**.

### Tuning without fooling yourself

If you tune the weights on the same 3 topics you then report on, you will look better than
you really are. Instead we use **leave-one-topic-out**: tune on all topics but one, test
on the one you left out, and rotate. We report each topic's score separately, because with
so few topics, small differences are noise.

### Are the original targets realistic?

The plan originally said "nDCG@20 ≥ 0.65 and diversity ≤ 0.75". Those numbers are
arbitrary: they depend on how the gold set is labelled and which embedding model is used.
So the "done" criteria are now **relative**:

- The hybrid ranker beats arXiv's native order **and** the best single-signal baseline on
  held-out topics.
- Absolute nDCG and diversity are **reported**, not used as pass/fail gates.
- Diversity is compared against the same list *without* MMR.
- Speed is reported separately for warm (model already loaded) and cold starts.

---

## 8. Phase 3 build order at a glance

| Step | What gets built | Where |
|---|---|---|
| 1 | Embedding cache (storage) | `app/storage/repositories.py` |
| 2 | Embedder (model wrapper) | `app/ml/embedder.py` |
| 3 | BM25 | `app/ml/bm25.py` |
| 4 | Scoring signals and the "drop useless signals" logic | `app/ranking/scoring.py`, `models.py` |
| 5 | Ranker: fusion, MMR, roles | `app/ranking/ranker.py` |
| 6 | Ranking config | `config/ranking.yaml` |
| 7 | Pipeline and `make rank` command | `app/pipeline/rank.py`, `scripts/rank.py` |
| 8 | Evaluation: metrics, baselines, gold set, reports | `eval/` |

**Not in Phase 3 (deliberately postponed):** FAISS and the global index, cross-encoder
reranking, SPECTER2 embeddings, and Semantic Scholar citation data (which would make the
influence signal real).

---

## 9. How Phase 3 feeds the rest of the project

- **Phase 4 (extraction):** the top 40 papers decide which papers we spend LLM calls on.
  A ranking mistake here becomes a coverage or cost mistake there.
- **Phase 5 (concept graph):** reuses the same embedder (the model is pinned so merge
  thresholds stay valid).
- **Phase 6 (landscape):** clusters the 40 selected papers' embeddings into themes. A more
  diverse selection means more distinct themes.
- **Trust:** the score breakdown, along with which signals were dropped and why, is
  exactly the kind of honest "here is what we could and couldn't measure" disclosure the
  project values.

---

## Glossary

- **Candidate pool**: the roughly 150 papers retrieved for one topic.
- **Embedding**: a list of numbers representing the meaning of a text.
- **Cosine similarity**: how closely two embeddings point in the same direction.
- **BM25**: a classic keyword-matching score.
- **IDF**: how rare a word is across documents; rare words count for more.
- **Min-max normalisation**: rescaling values so the lowest becomes 0 and the highest 1.
- **MMR**: a method that picks results one at a time, balancing score against variety.
- **nDCG**: a ranking-quality score that rewards putting the best items first.
- **Gold set**: your hand-labelled answer key used to measure quality.
- **Baseline**: a simpler method you compare against, to show the new one earns its place.
