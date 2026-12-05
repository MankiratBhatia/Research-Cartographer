# NOVARA learning, checkpoint A1: a course architecture that teaches a whole subject

Date: 2026-12-05. Status: **approved by the owner on 2026-12-05 ("Approve A1"); outcome in
section 14. Nothing is implemented.**

This answers the owner's review of R3.2 and L1 (after L1 was merged): *"NOVARA must teach people a
subject in depth, not simply help them browse research papers."* It replaces the learning direction
set in R3.2 (`docs/PHASE_8_REDESIGN_R3_2_LEARNING_ARCHITECTURE.md`) where the two disagree, and says
where below.

Scope of this step:

- Written: this document only (untracked).
- Read-only checks:
  - `data/app.db` was opened read-only.
  - Two public requests went to the arXiv metadata API for 12 paper records.
  - Three requests checked whether arXiv serves full-text HTML.
- Nothing was implemented, installed or committed, and no model request was sent (₹0).

Evidence labels used throughout, as in earlier checkpoints:

- **Known**: checked today or fixed in code.
- **Estimate**: my calculation from stated assumptions.
- **Not measured**: no number exists.

---

## 0. The short version

1. **What a course becomes.** A NOVARA course becomes a **textbook-depth course**: a 14-part spine,
   about 36 lessons for a topic the size of RAG, and three depths. Each lesson has explanations,
   step-by-step mechanisms, worked examples, diagrams, interactive models, comparisons, check
   questions and research connections.
2. **Two kinds of text, always marked apart.**
   - **Teaching**: the established fundamentals. It is written to explain, checked against
     reference sources where possible, and labelled with its source. It may not name a paper or
     report a finding.
   - **Research**: what specific papers proposed and found. Every claim is verified against a span
     of the paper's real text, or dropped. This is the existing rule, now applied to full text too.
3. **The research database stops being the boundary of what NOVARA can teach.** Three things are
   added:
   - a **reference library** of openly licensed background sources;
   - **foundation finding**, which follows citations to fetch the field's classic papers even when
     the topic search missed them;
   - **full-text processing** of papers (arXiv HTML), so methods, findings and limitations come
     from the paper body, not one abstract sentence.
4. **A global concept library with prerequisite edges** turns a topic into an ordered curriculum.
   Lessons on shared foundations ("embeddings", "BM25", "language models") are written once and
   reused by every topic that needs them.
5. **A model writes the teaching text, and code checks it.** No model can be avoided if a newly
   entered topic is to get a course. Code still owns every number, every citation and every
   verification.
6. **Cost per new RAG-sized course (Estimate):**
   - Sonnet 5.5 writing, Haiku 5.5 extracting and checking: **about ₹500, worst ₹1,460**. It is
     about ₹370 once shared lessons are reused.
   - Haiku 5.5 throughout: about ₹50, worst ₹150.
   - Opus 5.5 writing: about ₹980.

   Quality per model is **not measured**. A small paid pilot (about ₹115 estimate, capped) would
   measure it.
7. **At zero spend**, everything except model-written text for new topics can be built:
   - sources, full text, foundations, the concept library, verifiers, schema, API and the whole
     lesson interface;
   - **a complete RAG course written in this development session**, verified by the same code and
     labelled as drafted with an AI assistant, which proves the experience end to end.

   A newly entered topic at zero spend gets the research layer, any shared lessons it needs, and an
   honest "this topic's own lessons are written only in Generation Mode".

---

## 1. Why the current learning layer cannot reach the vision

| Finding | Evidence |
|---|---|
| The teaching text is hand-written per topic and short | L1's richest lesson (rag lesson 7) has an idea, 1–5 paragraphs per level, one diagram, two models and four try-it questions. The other lessons have only short blocks and abstract sentences. The primer schema caps a paragraph at 1,200 characters and forbids citing papers. |
| Research evidence is single abstract sentences | Every quote comes from `evidence_sentences`, which are abstracts split into sentences. **Known: 3,566 sentences from 1,951 stored papers.** An abstract says *that* a method works, almost never *how*. |
| The classics are missing | **Known (checked today):** none of these is stored in `data/app.db`: RAG (2005.11401), DPR (2004.04906), REALM (2002.08909), FiD (2007.01282), RETRO (2112.04426), Sentence-BERT (1908.10084), ColBERT (2004.12832), HyDE (2212.10496), Self-RAG (2310.11511), Ragas (2309.15217), the RAG survey (2312.10997) or GraphRAG (2404.16130). The search ranks recent, on-topic papers, and `citation_count` is NULL everywhere, so the foundations are never chosen. |
| Extracted concepts are the wrong unit for a curriculum | **Known: 401 concepts**, taken from 124 usable insights. They are method names, tasks and datasets from 2021–2026 abstracts, not "what you must understand first". |
| No model writes anything | Development Mode (zero spend). L1's content was drafted in a development session, so every new topic would need a person to write its primer. That does not scale to "enter any topic". |
| No prerequisite structure across topics | Each primer has its own `needs` list inside one topic. Nothing says that "dense retrieval" needs "embeddings" in every topic that uses it. |

R3.2's demonstration showed that abstracts can support a **beginner** course for RAG. This
proposal keeps that finding and drops R3.2's limit: R3.2 allowed background text only from curated
primers (R3.2-3), which is exactly what keeps the depth shallow.

---

## 2. The two kinds of knowledge, and how the reader tells them apart

### 2.1 Labels (visible on every block)

| Label | Meaning | Allowed content | How it is checked | Example |
|---|---|---|---|---|
| **Teaching · referenced** | Established fundamentals, supported by a named reference passage | Definitions, mechanisms, intuitions, standard formulas | A support check maps each sentence to a passage of a registered reference source (section 4). The reference is shown: "Based on: Wikipedia, *Okapi BM25* (revision pinned), CC BY-SA". | "BM25 scores a document higher when it contains the query's words often, and gives rare words more weight than common ones." |
| **Teaching · standard** | Fundamentals for which no registered reference passage was found | The same, with **no** names, years, figures or results | Mechanical rules only (section 6). Shown with a lighter label, "Explained by NOVARA; not matched to a reference", and capped per lesson. | "Think of the retriever as a librarian and the generator as the writer." |
| **Research** | What a specific paper proposed, measured or concluded | Claims attributed to a paper | **Span verification**: the verbatim quote is in the paper's stored text (abstract or full-text section) and the claim adds no number, name or result the quote lacks. Otherwise it is dropped, never softened. | "DPR's dense retriever beat a strong BM25 system on top-20 passage retrieval accuracy." Quote and link one click away. |
| **Metadata** | Bibliographic facts: year, authors, venue, citation counts | Facts from arXiv and OpenAlex records | Copied from the record, with its source and date | "Published 2020 · cited by N (OpenAlex, 2026-12-05)" |
| **Example** | Made up to illustrate | Invented documents, questions, vectors | Labelled as made up. **Every number in it is computed by code**, not written by a model. | The 3-number embedding example in section 7.4 |
| **Computed by NOVARA** | Produced by running NOVARA's code on the course's papers | Try-it lists, worked-example results, counts | Deterministic and reproducible | L1's "Try it on this course's papers" |
| **Gap** | Something the course should cover but cannot support | One fixed sentence naming what is missing | Raised by the planner or the verifier | "No stored or fetched paper measures this; the lesson does not report a figure." |
| **Reviewed** (badge, per lesson) | A person has read this lesson version | Not a label on text | Review record with date and version | "Reviewed by the owner, 2026-12-20, v3" |

### 2.2 The rules that keep the two kinds apart

1. **Teaching text may not carry research.** A Teaching sentence that names a paper, an author, a
   method name the course's papers introduced, a year, a benchmark, or a number with a unit
   ("9%", "top-20", "0.82 F1") is moved to a Research block if it can be verified, and dropped if
   not. This is enforced by code, extending today's `_no_citation` rule.
2. **Research text may not carry teaching.** A Research sentence says only what its quote supports.
   The explanation around it is Teaching.
3. **Numbers in examples are computed.** The model proposes the inputs (made-up vectors, a list of
   ranks), and code computes the outputs (cosine, BM25, RRF, recall@k). A worked example therefore
   cannot contain an arithmetic slip.
4. **Disagreement is shown, not resolved.** Section 7.6 has a real case: one stored paper finds
   that more passages help, another finds that too many hurt.
5. **Unreviewed text says so.** Every lesson shows its review state and the share of its Teaching
   sentences that matched a reference.

---

## 3. What each candidate ingredient contributes

| Ingredient | What it gives | Limits | Verdict |
|---|---|---|---|
| **Stored abstracts and extracted insights** (built) | Recent research: problems, method names, headline results, some limitations; 40 map papers and a pool of 150 for rag | Abstracts rarely explain mechanisms; the foundations are missing; one sentence per claim | **Keep** as the recent-research layer and the map |
| **External scholarly sources**: OpenAlex (free, CC0 metadata, references, citation counts) and the arXiv API | Foundation finding: the papers most often *cited by* the topic's papers become foundation candidates; citation counts fill plan 7.5 | Network dependency; rate limits; OpenAlex abstracts come as inverted indexes; non-arXiv classics (BM25's papers) have metadata only | **Needed (zero spend)** |
| **Full-paper processing** (arXiv HTML first, LaTeX or PDF later) | Methods step by step, findings with their conditions, limitations sections, related-work definitions, reference lists | Licences (store privately, show short quotes only); parsing; a larger prompt-injection surface; longer inputs | **Needed** for the intermediate and advanced depths and for Research blocks on methods. **Known:** arXiv returned full-text HTML for 2504.19754 (2025) and 2005.11401 (2020), and ar5iv also serves 2005.11401. |
| **Reference library** (openly licensed background: Wikipedia, open textbooks, survey papers) | Something checkable behind Teaching text; covers the fundamentals no paper in the pool explains | Licences (attribution, share-alike); quality varies; must pin revisions | **Needed (zero spend)**; a short allow-list of sources, each with a licence note (section 4.3) |
| **Model-generated explanations** | The only way a newly entered topic gets textbook-depth teaching without a person writing it | Hallucination; cost; quality varies by model (**not measured**) | **Needed**, but only inside the rules of section 2 and always checked |
| **Structured lesson and curriculum generation** | A 14-part spine, typed lesson blocks, a planner that maps concepts to lessons | Plans can be unbalanced or skip prerequisites | **Needed**: the planner proposes, code checks coverage of the spine and the prerequisite order |
| **Concept dependency graph** | The order of the course, what to skip at a given level, reuse across topics, links into the map | Prerequisite edges are judgement calls | **Needed**: a global concept library; edges proposed by a person or a model and checked as acyclic; the library entries are reviewed |
| **Diagrams and interactive visualisations** | Pictures of mechanisms; play-with-it models (RRF, BM25, chunking, cosine) | Model-written SVG or HTML would break the trust rules (CSP, plain text) | **Needed**: diagrams are **structured data** rendered by the app (flow, sequence, architecture, comparison table, timeline); widgets come from a **fixed catalogue** of hand-built components that the planner picks and fills |
| **Three learning levels** | One course for a newcomer and a practitioner | Three full rewrites cost three times as much and drift apart | **Needed, as layers**: Beginner text is the core; Intermediate adds "Go deeper" blocks; Advanced adds "Under the hood" (maths, pseudocode, paper detail). The reader's level hides layers, never swaps the core. |
| **Evidence retrieval and citation verification** | Research blocks that hold up | Full text needs offsets per section | **Needed**: hybrid retrieval (BM25 + bge-small, RRF) over passages; verbatim span check; drop, don't soften |
| **Course quality evaluation** | Knowing whether the course teaches and is correct | D1 / P6-D1 forbid human review and AI judges for earlier phases | **Needed, with a new pre-registered protocol** (section 9) that you approve, including whether a model may check text and whether you read samples |
| Local models | Zero API charges | An install; JSON and faithfulness are weaker; R3.2 estimated 30 min to 4 h per course on this machine | **Not now** (same as R3.2-7) |

**The combination needed:** all of the "Needed" rows together. If any one is missing, the vision
fails in a specific way:

- Without the reference library and foundations, Teaching is unchecked prose.
- Without full text, there is no depth beyond the abstract.
- Without the model, there is no course for a new topic.
- Without the verifiers, the model's text cannot be trusted.
- Without the concept graph, there is no order and no reuse.

---

## 4. The proposed architecture

### 4.1 Pipeline

```mermaid
flowchart TD
  T[Topic entered] --> S[search, rank, extract, graph, map<br/>built, Phases 1–6]
  S --> F[foundations<br/>OpenAlex references of the pool,<br/>most-cited works become candidates;<br/>arXiv metadata and abstracts ingested]
  F --> X[full text<br/>arXiv HTML for map and foundation papers;<br/>sections and passages with offsets]
  X --> D[deep extraction · Haiku<br/>method steps, findings with conditions,<br/>limitations, each with a verbatim quote]
  R[(reference library<br/>allow-listed, licensed, pinned)] --> P
  C[(concept library<br/>prerequisite graph, reusable lessons)] --> P
  D --> P[curriculum planner · writer model<br/>concepts → 14-part spine → lessons,<br/>checked: coverage, order, acyclic]
  P --> W[lesson writer · writer model<br/>typed blocks per lesson; retrieves<br/>reference passages + research packets]
  W --> V[verifiers · code + Haiku<br/>research spans, teaching support,<br/>numbers, labels, plain text]
  V --> A[assemble + persist<br/>one transaction, re-run key,<br/>reload self-check]
  A --> UI[Learn · Map · Inspector · Atlas]
  V -- dropped / gaps --> A
```

Each new stage follows the Phase 6 pattern:

- typed "not ready" errors before any job, request or row;
- a checkpoint and a re-run key (equal inputs reuse the stored course, with no request);
- one transaction;
- a reload self-check;
- a stage budget in the ledger;
- the orchestrator's lease and fencing rules.

### 4.2 Layering (unchanged rule: dependencies point down)

| Package | May touch | New modules |
|---|---|---|
| `app/sources/` (new, like `app/ingestion/`) | Network, no DB | `openalex.py` (references, citation counts), `arxiv_fulltext.py` (HTML fetch and parse with the standard library's parser; polite, one request every 3 s, cached), `reference.py` (the allow-listed reference sources, pinned revisions) |
| `app/learn/` (pure, as today) | No session, network or clock; the embedder and the model client are injected | `spine.py` (the 14 parts), `concepts.py` (library, prerequisite checks, topological order), `planner.py`, `writer.py`, `checker.py` (the only new model call sites, added to `tests/test_llm_call_sites.py`), `verify.py` (span, numbers, label and plain-text rules), `compute.py` (worked-example arithmetic), `assemble.py` |
| `app/pipeline/course.py` (extended) and new `foundations.py`, `fulltext.py` | Storage plus the packages above | The stages; budget and ledger |
| `app/api/` | Read endpoints | Course, lesson, concept and passage endpoints |

### 4.3 Sources and provenance policy (a written policy, approved once)

| Source | Use | Licence handling |
|---|---|---|
| arXiv papers, full text (HTML; LaTeX or PDF later) | Research blocks; deep extraction | Stored privately. Show only short verbatim quotes with a link to arXiv; never serve the full text. Record each paper's licence from arXiv metadata. |
| OpenAlex | References, citation counts, metadata for non-arXiv classics | CC0 |
| Wikipedia (REST API, revision pinned) | Teaching references for fundamentals | CC BY-SA 4.0: attribute the article and revision, link it, and quote short spans. Teaching text is NOVARA's own wording, checked against the passage, not copied. |
| Open textbooks (for example *Dive into Deep Learning*) | Teaching references | Only after the licence of the exact edition is confirmed and recorded |
| Survey papers on arXiv (for example 2312.10997) | Both kinds: surveys teach and are research | As for arXiv papers |
| Textbooks that are free to read but not openly licensed (for example the information-retrieval and speech-and-language books by well-known authors) | **Further reading links only** | Never fetched or quoted |
| Blogs, forums, model output | **Not sources** | |

---

## 5. Data model changes (each needs schema approval)

| Table | Purpose | Notes |
|---|---|---|
| `sources` | One row per fetched document: `kind` (arxiv_fulltext, wikipedia, textbook, openalex_work), `url`, `title`, `licence`, `revision`, `sha256`, `fetched_at`, optional `paper_id` | The provenance anchor for everything shown |
| `passages` | `source_id`, `section_path` ("3.2 Retrieval"), `idx`, `text`, `char_start`, `char_end`, `role` | Generalises `evidence_sentences`, which becomes the abstract case. Embeddings go in a sibling table, like `paper_embeddings`. |
| `paper_references` | `citing_paper_id`, cited work (OpenAlex id, arXiv id if any, DOI, title) | Foundation finding; later "what this builds on" in the Inspector |
| `curriculum_concepts` | Global: `slug`, `label`, `kind` (foundation, technique, architecture, evaluation, application), `level`, optional link to Phase 5 `concepts.id` | Distinct from extracted concepts, but linked so the map can highlight them |
| `concept_prerequisites` | `concept`, `requires`, `origin` (authored, model, reviewed) | Checked acyclic on every write |
| `lessons` | Library lessons (keyed by concept and version) and topic lessons; `document` JSON of typed blocks; `review_state` | Shared lessons are written once |
| `lesson_claims` | One row per shown sentence: `lesson_id`, block, `label`, `text`, `verdict` | An audit trail. The page itself is served from the assembled document, as today. |
| `claim_support` | `claim_id`, `passage_id`, `method` (span, model_check, computed, metadata), `score` | What lets the page say "Based on …" |
| `reviews` | Reviewer, date, lesson version, verdict, notes | For the Reviewed badge |
| `courses` (exists) | Gains `outline` (spine to lessons) and `inputs` (the re-run key) | Same versioning as today |

**Storage (Estimate).** Text only is about 50–150 KB per paper:

- RAG's 40 map papers plus about 12 foundations is about 3–8 MB.
- The reference library is a few MB.

---

## 6. Verification, in detail

| Check | Applies to | Mechanism | On failure |
|---|---|---|---|
| Span check | Research | The quote is a verbatim (whitespace-normalised) substring of a stored passage of the cited paper, with offsets | Drop the claim |
| Faithfulness | Research | The claim's numbers, names and comparatives all occur in the quote (code); then the checker model is asked only "does the quote state this?" | Drop |
| No research in teaching | Teaching | Regexes for arXiv ids, years, percentages and units; lookup of author names and method names introduced by the course's papers | Move to Research if verifiable, else drop |
| Reference support | Teaching | Hybrid retrieval of the top reference passages for each sentence; the checker model judges entailment against those passages only | Label "Teaching · standard"; over the per-lesson cap (proposed 30%) the lesson is marked "needs review" |
| Computed numbers | Example, worked steps | Code recomputes every number from the stated inputs | Replace with the computed value; never show the model's figure |
| Spine coverage | Course | Each of the 14 parts has at least one lesson, or an explicit Gap | Gap shown in the outline |
| Prerequisite order | Course | Every lesson's prerequisites come earlier, or in the shared library | Planner retry once, then deterministic topological reorder |
| Plain text and safety | Everything shown | Today's plain-text and sanitising rules, extended to passages (full text is untrusted input) | Drop the sentence |

**The checker model is an AI judge.** Using one needs your explicit approval, because D1 and
P6-D1 forbade AI judges for evaluation. Here it is a **production filter whose result is shown to
the reader**, not an evaluation claim. Section 9 keeps the two apart.

---

## 7. RAG as the example: what a comprehensive course contains

### 7.1 The 14-part spine mapped to lessons (36 lessons)

Each lesson is marked **[L]** if it is a shared library lesson that other topics reuse.

| Part (owner's list) | Module and lessons |
|---|---|
| 1. Introduction and prerequisites | **M0 Before you start:** 0.1 How this course works (About NOVARA) · 0.2 Language models in one lesson [L] · 0.3 Tokens, prompts and context windows [L] · 0.4 Vectors and similarity [L] |
| 2. Concepts and terminology | **M1 The problem:** 1.4 The vocabulary of RAG: corpus, document, chunk, query, retriever, generator, grounding, citation |
| 3. Why it exists | 1.1 Where a model's knowledge comes from · 1.2 Hallucination, stale knowledge and missing sources · 1.3 Three ways to give a model knowledge |
| 4. How it works, step by step | **M2:** 2.1 The pipeline end to end (indexing time versus question time) · 2.2 One question through the whole pipeline (worked) |
| 5. Every important component | **M3 Components:** 3.1 Parsing documents · 3.2 Chunking · 3.3 Embeddings and embedding models [L] · 3.4 Vector indexes and approximate nearest-neighbour search [L] · 3.5 Keyword retrieval with BM25 [L] · 3.6 Hybrid retrieval and rank fusion (L1's lesson) · 3.7 Reranking with cross-encoders [L] · 3.8 Building the prompt from retrieved context · 3.9 Generating answers with citations |
| 6. Architecture and workflows | **M4:** 4.1 The original RAG models and Fusion-in-Decoder · 4.5 Retrieval inside the model: REALM and RETRO (advanced) |
| 8. Approaches and techniques | 4.2 Query transformation (rewriting, multi-query, HyDE) · 4.3 Iterative and adaptive retrieval (multi-hop, Self-RAG, when to stop) · 4.4 Graph-based retrieval (GraphRAG) · 4.6 Multimodal RAG |
| 7. Worked demonstrations | **M5:** 5.1 Build one: a RAG system over a policy handbook, with numbers · 5.2 Measuring RAG: retrieval metrics and answer metrics [L, in part] · 5.3 Debugging: a failure taxonomy |
| 9. Advantages, disadvantages and limitations | **M6:** 6.1 What RAG is good and bad at |
| 11. Comparisons | 6.2 RAG versus fine-tuning versus long context · 6.3 Sparse, dense and hybrid; RAG versus GraphRAG |
| 10. Papers and the field's history | **M7:** 7.1 How the field evolved, 2019–2026 · 7.2 The themes of current research (opens the map) |
| 12. Open questions | 7.3 Open problems |
| 13. Applications | **M8:** 8.1 Where RAG is used, and what practitioners report |
| 14. Further reading and advanced path | 8.2 Further reading and a path onwards (to dense retrieval, long-context models and evaluation topics) |

Size (Estimate):

- About 2,500 words per lesson across its three layers, so about 90,000 words in all: a short
  textbook.
- The Beginner layer alone is about 900 words per lesson, about 2.5–3 hours of reading.

### 7.2 Prerequisite graph (a subset)

```mermaid
flowchart LR
  LM[0.2 Language models] --> CTX[0.3 Context windows]
  VEC[0.4 Vectors and similarity] --> EMB[3.3 Embeddings]
  LM --> WHY[1.1–1.3 Why RAG exists]
  CTX --> WHY
  WHY --> PIPE[2.1 The pipeline]
  PIPE --> PARSE[3.1 Parsing] --> CHUNK[3.2 Chunking]
  EMB --> ANN[3.4 Vector indexes]
  CHUNK --> ANN
  BM25[3.5 BM25] --> HYB[3.6 Hybrid + fusion]
  ANN --> HYB
  HYB --> RR[3.7 Reranking]
  RR --> PROMPT[3.8 Building the prompt]
  CTX --> PROMPT
  PROMPT --> GEN[3.9 Answers with citations]
  GEN --> EVAL[5.2 Measuring RAG]
  GEN --> ADV[4.2–4.4 Query transformation,<br/>adaptive retrieval, GraphRAG]
  EVAL --> CMP[6.2–6.3 Comparisons]
  ADV --> HIST[7.1 History] --> OPEN[7.3 Open problems]
```

How it is used:

- **Order.** The outline is a topological order.
- **Skipping.** "I already know language models" marks 0.2 as known and hides it from the path.
  The reader's progress is shared across topics: knowing "Embeddings" in RAG counts in "Dense
  retrieval".
- **Levels.** Beginner readers see M0–M3, 5.1, 6.1–6.2, 7.1 and 8.1 as the core path. The rest
  is marked "Optional at this level".

### 7.3 Sample lesson 1.2: *Hallucination, stale knowledge and missing sources* (Beginner layer, complete)

> *Written for this document by the development assistant (an AI) from general knowledge. It is
> **not** reference-checked and **not** reviewed. In production every Teaching sentence below
> would carry a reference or the "standard" label.*

**Teaching.** A language model learns by reading a very large amount of text during training. It
does not keep that text. It keeps a compressed pattern of it, spread across billions of numbers
called *parameters*. What a model "knows" is therefore called **parametric knowledge**: it lives
in the parameters, not in any document you can open.

**Teaching.** Storing knowledge this way causes three problems:

1. **It goes stale.** Training stops on some date. Anything that happened later, such as a new
   law, a new product or a new paper, is simply not there.
2. **It never contained your private documents.** Your company's policies, your lecture notes and
   your codebase were not in the training text.
3. **It cannot show its sources.** The answer comes from patterns in the parameters, so there is
   no page to point at.

**Teaching.** Worse, when a model lacks a fact it does not reliably say "I don't know". It
generates the most plausible-sounding continuation, which can be fluent, confident and wrong.
This is called **hallucination**.

**Example.** Ask a model trained before a policy changed: "What is the current refund window for
online orders?" It may answer "30 days" with full confidence, because that was common in its
training text, even if your company changed it to 14 days last month.

**Research.** The paper that named RAG describes the same gap: models store facts in their
parameters, but have trouble showing where an answer came from and keeping their knowledge up to
date.
> "providing provenance for their decisions and updating their world knowledge remain open
> research problems." *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks* (2020),
> arXiv:2005.11401. **Fetched from arXiv today; not yet stored.**

**Research.** A 2023 survey lists the same three problems as the motivation for RAG.
> "Large Language Models (LLMs) showcase impressive capabilities but encounter challenges like
> hallucination, outdated knowledge, and non-transparent, untraceable reasoning processes."
> *Retrieval-Augmented Generation for Large Language Models: A Survey* (2023), arXiv:2312.10997.
> **Fetched today; not yet stored.**

**Teaching.** RAG's answer is simple: **look it up first**. Before the model answers, a search
system finds passages from a trusted collection and puts them into the prompt. The model then
answers from the passages, like an open-book exam instead of a closed-book one, and can cite the
pages it used.

**Check yourself** (apply): *A model answers a question about a law passed after its training.
Which of the three problems is this?* → Stale knowledge. *What would RAG change?* → A search
would find the new law's text and put it in the prompt, so the answer could rely on it and cite it.

### 7.4 Sample lesson 3.3: *Embeddings*, worked example (numbers computed by code)

**Example (made up; computed by NOVARA).** Real embedding models output hundreds of numbers per
text. **About NOVARA:** the bge-small-en-v1.5 model that NOVARA uses outputs 384. Here we use
three, so you can follow the arithmetic.

| Text | Vector | Dot product with the question | Length | Cosine similarity |
|---|---|---|---|---|
| Question: "Can I return a laptop I bought online?" | (0.9, 0.1, 0.3) | — | 0.954 | — |
| A: "Refund policy for internet orders" | (0.8, 0.2, 0.4) | 0.86 | 0.917 | **0.984** |
| C: "Returning items bought in store" | (0.6, 0.1, 0.7) | 0.76 | 0.927 | 0.859 |
| B: "Laptop battery care" | (0.1, 0.9, 0.2) | 0.24 | 0.927 | 0.271 |

**Teaching.** Cosine similarity = dot product ÷ (length of one vector × length of the other). It
measures whether two vectors point the same way, ignoring how long they are.

**Teaching (the lesson of the example).** Page A wins even though it shares almost no words with
the question. That is what embeddings buy you. But page C scores 0.859: it is about returns, just
not online ones. **High similarity means "about the same thing", not "answers the question".**
This is why later lessons add reranking (3.7) and evaluation (5.2).

**Interactive model (from the catalogue): `cosine-playground`.** Drag the three arrows and watch
the cosine and the ranking change. *Prediction first:* "If you make A's vector twice as long, does
its cosine change?" (No: cosine ignores length; the dot product would double.)

### 7.5 Sample lesson 3.2: *Chunking* (all three layers, as a reader would see them)

**Diagram (structured data, drawn by the app; General background):**

```
 Document ──▶ Parse to text ──▶ Split into chunks ──▶ Add metadata ──▶ Embed each chunk ──▶ Index
 (PDF, HTML)  (keep headings,    (size, overlap,      (title, section,  (one vector per       (vector store
               tables, order)     boundaries)          page, date)       chunk)                + keyword index)
```

**Beginner layer**

- **Teaching.** A retriever does not search whole documents. It searches **chunks**: pieces of a
  document, each with its own embedding. There are two reasons:
  - a vector for an 80-page manual would blur every topic in it into one point;
  - the generator can only read a limited amount of text at once (lesson 0.3).
- **Teaching.** Chunking has a basic tension:
  - **Chunks too small** lose context. "It must be returned within 14 days" is useless if "it"
    was defined two paragraphs earlier.
  - **Chunks too large** mix several topics, match questions loosely, and waste the generator's
    limited context.
- **Teaching.** A common remedy is **overlap**: each chunk repeats the end of the previous one, so
  a sentence cut at a boundary still appears whole somewhere.
- **Example (made up; computed by NOVARA).** A 1,000-word document, with chunks of 200 words and
  an overlap of 50, gives **7 chunks**: words 0–200, 150–350, 300–500, 450–650, 600–800, 750–950
  and 900–1,000. Each new chunk starts 150 words after the previous one.
- **Research.** One stored study names the problem directly.
  > "Traditional methods address this by chunking external documents into smaller, fixed-size
  > segments." / "While this approach alleviates input limitations, it often fragments context,
  > resulting in incomplete retrieval and diminished coherence in generation."
  > *Reconstructing Context: Evaluating Advanced Chunking Strategies for RAG* (2025),
  > arXiv:2504.19754, **on the rag map**.
- **Check yourself** (predict): *You halve the chunk size and keep everything else the same. Name
  one thing likely to get better and one likely to get worse.* → Better: each chunk is about one
  thing, so matches are more precise. Worse: answers that span two chunks lose context.

**Intermediate layer: "Go deeper"**

- **Teaching.** There are four families of strategy:
  1. **Fixed-size**, by words or tokens.
  2. **Structure-aware**: split at headings, paragraphs, list items or table rows.
  3. **Semantic**: split where the topic shifts, detected as a drop in similarity between
     neighbouring sentences.
  4. **Hierarchical** ("small-to-big"): search small chunks but hand the generator the larger
     section around the best match.
- **Teaching.** Metadata matters as much as boundaries. Store the title, section path, page and
  date with each chunk. It lets you filter ("only 2026 policies") and lets the answer cite a
  precise place.
- **Research.** Two newer techniques try to keep the wider document context in each chunk, and
  one stored comparison reports a trade-off between them.
  > "Our results indicate that contextual retrieval preserves semantic coherence more effectively
  > but requires greater computational resources." / "In contrast, late chunking offers higher
  > efficiency but tends to sacrifice relevance and completeness." arXiv:2504.19754, **on the rag
  > map**.
- **Research.** A cleverer splitter does not always win.
  > "Under the tested configuration, cluster-based chunking did not outperform simpler
  > strategies." *Evaluating Chunking Strategies for RAG on Academic Texts* (2026),
  > arXiv:2607.01852, **on the rag map**.
- **Interactive model: `chunk-splitter`.** Paste or pick a sample text, set the size, overlap and
  strategy, and see the chunks, which question each chunk would match, and where a key sentence
  gets cut.

**Advanced layer: "Under the hood"**

- **Teaching (pseudocode).** Semantic chunking:

  ```
  sentences = split_sentences(doc)
  vectors   = embed(sentences)
  for i in 1..n-1: gap[i] = 1 - cosine(vectors[i-1], vectors[i])
  cut where gap[i] is above the p-th percentile of all gaps (p is a setting, e.g. 90)
  merge pieces smaller than min_size into a neighbour
  ```

- **Teaching.** Chunking interacts with the parser and the embedding model, so tuning one in
  isolation can mislead.
- **Research.** A controlled study supports this.
  > "We find that no single retriever family dominates across documents; parser and chunker choice
  > interact significantly; …" *Parser, Chunking, and Embedding Interactions in RAG over Indian
  > Government Regulatory Documents* (2026), arXiv:2609.31660, **on the rag map**.

  The quote is shortened with "…". In production a quote is always a contiguous verbatim span, so
  the verifier would show the full sentence.
- **Gap.** No stored or fetched paper gives a recommended chunk size, so this lesson does not give
  one. Measure it on your own data (lesson 5.2).

**Common misconceptions** (Teaching):

1. "Smaller chunks are always more precise." They are more focused, but can lose the context that
   makes a passage answer the question.
2. "Overlap removes boundary problems." It reduces them, at the cost of duplicate text in the index
   and in the prompt.

**Sources for this lesson** (footer):

- Teaching references: Wikipedia articles would be attached here after the support check, with
  pinned revisions.
- Research: 3 papers, 5 quotes.
- Examples: 1 computed.
- Review state: not reviewed.

### 7.6 Sample lesson 6.2: *RAG versus fine-tuning versus long context* (comparison)

| | Retrieval (RAG) | Fine-tuning | Long context ("put everything in the prompt") |
|---|---|---|---|
| Where the knowledge lives | An external index, read at question time | The model's parameters | The prompt, every time |
| Updating knowledge | Re-index the changed documents | Train again | Change the prompt |
| Can cite sources | Yes, if the passages are kept | No | Possibly, if asked |
| Cost per question | Search plus a moderate prompt | Low prompt; training cost up front | Grows with the amount of text sent |
| Good for | Facts that change; private collections; answers you must justify | Style, format, specialised behaviour | Small collections; questions needing the whole text at once |
| Typical failure | Wrong or missing passage retrieved | Learned facts go stale; hard to know what was learned | Relevant text ignored when buried |

*(Teaching; the table states general trade-offs, not measurements.)*

**Research: two findings that seem to disagree, shown side by side.**

> "we observe that the performance of this method significantly improves when increasing the
> number of retrieved passages." *Leveraging Passage Retrieval with Generative Models for Open
> Domain QA* (2020), arXiv:2007.01282. **Fetched today.**

> "However, excessive retrieval with high k parameter can lead to retrieving irrelevant chunks
> which degrades model performance." *Optimizing RAG for Object Constraint Language* (2025),
> arXiv:2505.13129, **on the rag map**.

**Teaching (how to read the disagreement).** These are different models, tasks and collections.
One architecture was built to combine many passages; the other study found that extra passages
added noise. The honest summary is that "more passages" is not a safe default: measure it.

**Research (why "just use a long context" is not free).**

> "performance is often highest when relevant information occurs at the beginning or end of the
> input context, and significantly degrades when models must access relevant information in the
> middle of long contexts, even for explicitly long-context models." *Lost in the Middle* (2023),
> arXiv:2307.03172, **stored, not on a map**.

### 7.7 Sample lesson 7.1: *How the field evolved* (timeline; Metadata plus Research)

| Year | Paper (Metadata; arXiv records fetched today) | What it contributed (Research: each line restates its quote) | Verbatim support |
|---|---|---|---|
| 2019 | Sentence-BERT, 1908.10084 | Sentence embeddings that can be compared with cosine similarity, making similarity search practical | "derive semantically meaningful sentence embeddings that can be compared using cosine-similarity" |
| 2020 | REALM, 2002.08909 | A retriever learned during pre-training, so the model can look up documents | "we augment language model pre-training with a latent knowledge retriever" |
| 2020 | DPR, 2004.04906 | Dense retrieval alone beat BM25 on passage retrieval | "our dense retriever outperforms a strong Lucene-BM25 system largely by 9%-19% absolute in terms of top-20 passage retrieval accuracy" |
| 2020 | ColBERT, 2004.12832 | Late interaction: separate encodings, then a cheap fine-grained match | "ColBERT introduces a late interaction architecture that independently encodes the query and the document using BERT" |
| 2020 | RAG, 2005.11401 | Named the approach: a generator plus a dense index of Wikipedia | "the parametric memory is a pre-trained seq2seq model and the non-parametric memory is a dense vector index of Wikipedia, accessed with a pre-trained neural retriever" |
| 2020 | Fusion-in-Decoder, 2007.01282 | Generators combine evidence from many passages | "generative models are good at aggregating and combining evidence from multiple passages" |
| 2021 | RETRO, 2112.04426 | Retrieval from a 2-trillion-token database inside the language model | "With a $2$ trillion token database, our Retrieval-Enhanced Transformer (RETRO) obtains comparable performance to GPT-3 and Jurassic-1 on the Pile, despite using 25$\times$ fewer parameters." |
| 2022 | HyDE, 2212.10496 | Generate a hypothetical answer document, then retrieve real documents near it | "Given a query, HyDE first zero-shot instructs an instruction-following language model (e.g. InstructGPT) to generate a hypothetical document." |
| 2023 | Self-RAG, 2310.11511 | Retrieve only when needed, and critique one's own output | "adaptively retrieves passages on-demand, and generates and reflects on retrieved passages and its own generations using special tokens" |
| 2023 | Ragas, 2309.15217 | Evaluating RAG without human reference answers | "a framework for reference-free evaluation of Retrieval Augmented Generation (RAG) pipelines" |
| 2023 | RAG survey, 2312.10997 | Naive, Advanced and Modular RAG as stages of the field | "the progression of RAG paradigms, encompassing the Naive RAG, the Advanced RAG, and the Modular RAG" |
| 2024 | GraphRAG, 2404.16130 | Graph indexes and community summaries for whole-corpus questions | "RAG fails on global questions directed at an entire text corpus" |
| 2025–26 | The rag map (40 stored papers) | Chunking, conflict between retrieved text and model memory, attribution, GraphRAG evaluation, reproducibility | Each linked to the map's themes (lesson 7.2) |

The verbatim support for every row before 2025 comes from arXiv abstracts fetched today, so each
quote is real. In production, foundation finding would **store** these papers, and the span check
would run against the stored text.

The RETRO quote keeps the abstract's LaTeX (`$2$`, `25$\times$`). The verifier normalises this
before showing it.

### 7.8 Sample lesson 7.3: *Open problems* (Research, from the rag map; all quotes stored)

| Problem (Teaching framing) | Research evidence |
|---|---|
| **Knowing when to stop retrieving.** Multi-step systems must decide when they have enough. | "However, these systems struggle to decide when to stop searching once enough information has been gathered." (2604.19899) |
| **When the passage and the model disagree.** Retrieved text can contradict what the model learned. | "…it often fails to resolve the conflict between incorrect external context and correct parametric knowledge, known as context-memory conflict." (2508.15253) |
| **Pointing to the exact evidence.** Citations name documents, not the passage. | "existing approaches in RAG primarily link generated content to document-level references, making it challenging for users to locate evidence among multiple content-rich retrieved documents." (2412.14457) |
| **Relevance against redundancy.** Top-similarity results repeat each other. | "common retrieval methods like cosine similarity maximize relevance at the cost of introducing redundant content, which can reduce information recall." (2601.17212) |
| **Fair comparison of approaches.** | "a systematic understanding of the relative strengths, limitations, and trade-offs between RAG and GraphRAG on widely used text benchmarks remains limited." (2502.11371) |
| **Reproducibility.** | "…reveal lower absolute scores than reported, reflecting challenges with closed-source LLM updates, missing implementation details, and unreleased prompts." (2604.19899) |
| **Moving to practice.** | "…system evaluation is predominantly conducted by humans rather than automated methods." (2508.14066) |

The "…" marks are this document's shortening; production quotes are whole spans. Each row links to
the paper in the Inspector and to its theme on the map.

### 7.9 Lesson 5.1 (worked project), outline only

The worked project builds a RAG system over a 40-page made-up "store policy handbook", end to end.
Every number is computed by NOVARA's own code on the made-up corpus:

1. Parse the handbook and chunk it (counts shown).
2. Embed the chunks and index them.
3. Ask five questions.
4. For each question, show:
   - the keyword, dense and fused top 5 (L1's machinery, run on the handbook);
   - reranked order;
   - the assembled prompt;
   - a **fixed, pre-written answer** labelled Example (no live model call in the page);
   - its citations.
5. Measure. For example, with ranks d7, d2, d9, d4, d1 and relevant pages {d2, d4, d8}:
   - recall@1 = 0.00, recall@3 = 0.33, recall@5 = 0.67;
   - reciprocal rank = 0.5 (computed).
6. Break it on purpose (a bad chunk size, no reranker) and watch the metrics move.

### 7.10 The lesson page, as laid out

```
┌ Lesson 3.2 · Chunking ─────────────────────── Level: Beginner ▸ Intermediate ▸ Advanced ┐
│ Needs: 2.1 The pipeline ✓  3.1 Parsing ✓        Time: 12 min (Beginner) · 25 min (all)  │
│ On this page: Why chunk · Step by step · Example · Model · Research · Check · Sources   │
├─────────────────────────────────────────────────────────────────────────────────────────┤
│ [Teaching · referenced]  …core explanation…                      Based on: Wikipedia ↗  │
│ [Diagram]  Document → Parse → Split → Metadata → Embed → Index                          │
│ [Example · computed]  1,000 words, size 200, overlap 50 → 7 chunks                      │
│ [Model]  chunk-splitter (predict first)                                                 │
│ ▸ Go deeper (Intermediate)      ▸ Under the hood (Advanced)                             │
│ [Research]  "…fragments context…" 2504.19754 · on the map ↗ · Inspector ↗               │
│ [Gap]  No paper gives a recommended chunk size.                                         │
│ Check yourself (3)    Misconceptions (2)    Sources: 3 papers · 5 quotes · not reviewed │
└─────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 8. Integration with the Atlas, the Inspector and the research map

| Surface | Today | Proposed |
|---|---|---|
| **Atlas** | Topic cards and search; the build flow; "Your work" | Each topic card leads with **Learn this subject**: course size, levels, the reader's progress, review state. A **concept library** section ("Foundations you can learn once": Embeddings, BM25, Language models …) shows which topics reuse each concept. Entering a new topic shows what is available now (the research layer, shared lessons) and, in Generation Mode, what building the course will add and cost. |
| **Workspace: Learn lens** | Lesson path plus lesson page (L1) | **Course view**: the outline by module with prerequisite badges and "optional at your level"; the lesson page of section 7.10; a "known concepts" control that prunes the path; progress that carries across topics. |
| **Workspace: Tour, Overview, Themes, Timeline, Matrix, Problems** | Research views | Each gains a "Learn the background" link to the lesson that explains it: Timeline ↔ lesson 7.1, Problems ↔ 7.3, Themes ↔ 7.2. |
| **Map** | Concepts and papers graph | A **learning overlay**: curriculum concepts coloured by prerequisite depth, learned ones ticked, "start here" nodes. Choosing a lesson lights up its concepts and the papers its Research blocks cite. Choosing a node offers "Learn this concept" at the reader's level. |
| **Inspector (paper)** | Abstract with highlighted evidence | Tabs: **Summary** (deep extraction: problem, method steps, findings with conditions, limitations, each with its quote); **Evidence** (the cited passage highlighted *in its full-text section*, with "§3.2 ¶4"); **Builds on** (references, linking to foundation papers and their lessons); **Taught in** (the lessons that cite this paper). |
| **Inspector (concept)** | Concept card | The concept's library lesson at the reader's level, its prerequisites, the papers that introduce or use it, and its map neighbourhood |
| **Library** (planned) | Saved papers | Saved lessons, check-question results and notes |

---

## 9. Course quality evaluation (to be pre-registered before any course is generated)

| Layer | Measure | Spend | Evidence level |
|---|---|---|---|
| Structural (every build, CI) | Spine coverage; prerequisite order; every Research claim span-verified; no research in Teaching; every computed number recomputes; plain text; label counts; share of Teaching sentences matched to a reference | ₹0 | Known (mechanical) |
| Research faithfulness, other papers | Run deep extraction and Research claims on SciREX full texts (already used in Phase 4) | About ₹10–20 (Estimate) | Verified on other papers |
| Teaching correctness | (a) the reference-support rate (a model check, shown to the reader); (b) **you read a pre-drawn sample**, for example 6 lessons × 3 layers, against a written rubric (accurate, complete for the level, clear, correctly labelled) | (a) included in the build cost; (b) your time, about 2–3 hours | (a) Provisional; (b) Human-reviewed sample, **if you lift D1 for courses** |
| Teaching effectiveness | Pre- and post-quiz per module, from readers (yourself first) | ₹0 | Diagnostic, one reader |
| Comparison of writer models | The same 3 lessons from Haiku 5.5, Sonnet 5.5 and Opus 5.5, read blind against the rubric | About ₹115 (Estimate), worst ₹335 | Diagnostic |

The rules carry over from Phases 4–6:

- a frozen protocol;
- a deviation log;
- the held-out topics scored once;
- nothing reported as verified on our own topics unless a person verified it.

---

## 10. Backend, database, model and retrieval: today versus proposed

| Area | Today | Proposed | Approval needed |
|---|---|---|---|
| Sources | arXiv search metadata and abstracts | Plus OpenAlex references and citation counts, arXiv full-text HTML, an allow-listed reference library | Plan deviation (adds a source family); the sources policy |
| Parsing | None | HTML with the standard library's parser; PDF later | A PDF parser is a new dependency (later, separate approval) |
| Database | 18 tables; `courses` holds a JSON document | Plus 9 tables (section 5); `evidence_sentences` generalised into `passages` | Schema (one migration, with downgrade rules) |
| Pipeline | search → rank → extract → graph → map; course built deterministically | Plus foundations → full text → deep extraction → curriculum → lessons → verify → assemble, each checkpointed and budgeted | Plan deviation |
| Models | Haiku 5.5 for extraction (priced); landscape prompts (never run live) | Haiku 5.5 for deep extraction and checks; a **writer model** for the planner and lessons (Sonnet 5.5 recommended, pending the pilot); new prompts `plan_v1`, `lesson_v1`, `check_v1`, `deep_extract_v1`, each pinned by sha256 | Model prices added to `pricing.py`; any paid run |
| Retrieval | Hybrid BM25 + bge-small with RRF over abstracts (ranking, try-it) | The same hybrid over passages from full text and references, scoped by course; top-k packets feed the writer and the checker | None beyond the schema |
| Verification | Span check on abstracts; plain-text rules | Section 6 | The checker model (an AI judge as a production filter) |
| Budget | ₹25 per stage; a global limit of 0 in Development Mode | A course stage budget sized from the pilot; Batch API (50% off) for building courses without someone waiting | Your budget decision |
| API | `GET /api/landscapes/{slug}/course` | Plus `/course/outline`, `/lessons/{id}?level=`, `/concepts/{slug}`, `/papers/{id}/passages/{pid}` | OpenAPI regeneration |
| Frontend | L1 lesson page | The course view, the layered lesson page, new catalogue widgets (cosine, BM25, chunking, reranking, metrics), Inspector tabs, map overlay | Each checkpoint, as today |

---

## 11. Cost (Estimate; nothing here is measured)

Prices: Haiku 5.5 $0.10/$0.50, Sonnet 5.5 $2/$10, Opus 5.5 $4/$20 and Fable 5.2 $8/$40 per million
input/output tokens. These come from the Claude API reference (cached 2026-11-03), and Haiku's also
from `pricing.py` (checked 2026-10-31). Batch API: 50% off. ₹93.61 per USD (the `USD_TO_INR` used
in Phase 7).

Assumptions for one RAG-sized course:

- 36 lessons; 52 papers in full text (40 on the map plus 12 foundations).
- Deep extraction (Haiku): about 20k input and 2.5k output tokens per paper, with 15% repairs.
- Planner: two calls of 20k in and 8k out, plus one prerequisite call of 10k in and 4k out.
- Writer: about 16k in and 7k out per lesson (thinking included), with 30% repairs.
- Checker (Haiku): about 12k in and 2.5k out per lesson.
- **Worst case**: every call hits `max_tokens` (writer 16k, extraction and checker 6k, planner
  16k) and is repeated once.
- **Reuse**: shared lessons (about 30%) are already written by an earlier topic.

| Writer model | One course, first topic | Later topics (30% reuse) | Worst, first topic | Where the money goes |
|---|---|---|---|---|
| Haiku 5.5 | **₹51** | ₹42 | ₹152 | Extraction ₹18, lessons ₹22, checks ₹10 |
| **Sonnet 5.5 (recommended to pilot)** | **₹503** | ₹366 | ₹1,463 | Lessons ₹447, planner ₹28, extraction ₹18, checks ₹10 |
| Opus 5.5 | ₹978 | ₹707 | ₹2,843 | Lessons ₹894 |
| Fable 5.2 | ₹1,927 | ₹1,388 | ₹5,602 | Lessons ₹1,787 |

- **Batch API** halves every figure when no one is waiting, for example building the four demo
  courses overnight. A course for a topic a user is waiting on uses the standard API.
- **The four demo topics** with Sonnet 5.5: about ₹1,600 standard or ₹800 batched (Estimate).
- **Full text and deep extraction alone** (Haiku, no lessons): about ₹18 per topic, worst ₹54. This
  is the cheapest high-value paid step.
- **The pilot:** 3 lessons per model, read blind.
  - Haiku: about ₹2.
  - Sonnet: about ₹37.
  - Opus: about ₹75.
  - Total about ₹115, worst ₹335. A hard cap on its own ledger, like earlier paid steps.
- **Time** (Estimate): full-text downloads at 3 s per paper take about 3 minutes; writing 36 lessons
  four at a time on Sonnet takes about 15–25 minutes. A user entering a new topic would wait about
  as long as a landscape build plus 20 minutes.
- **The money is not the main risk.** The main risks are teaching quality (not measured), the
  amount of engineering (about the size of Phases 4 and 6 together), and evaluation, which needs
  your decision on D1.

---

## 12. What can be achieved at zero spend

| Item | At ₹0? | Notes |
|---|---|---|
| Sources: OpenAlex foundations, arXiv full-text HTML, reference library fetch and passage index | **Yes** | Free public network, polite clients, recorded responses for tests |
| Schema, stages, verifiers, compute module, API, OpenAPI | **Yes** | Tested with the fixture provider, as Phases 4–7 were |
| Concept library and prerequisite graph for ML foundations | **Yes** | Authored in development sessions and reviewed by you, like `concept_aliases.yaml` |
| **A complete RAG course** (36 lessons, three layers) | **Yes**: written in development sessions with an AI assistant (no API spend; it uses your Claude Code plan), then run through the same verifiers. Research claims are span-checked against stored and full text. Teaching sentences get the mechanical rules; the reference-support check needs a model, so they show "Teaching · standard" until a paid check or your review. | This is how L1's lesson was made. It proves the whole experience and the interface before any spend. |
| Library lessons reused by the other three demo topics | **Yes**, the same way | |
| A course for a **newly entered** topic | **Partly** | It gets the research layer, foundations and full-text Research blocks, the shared lessons it needs, and an outline of what its own lessons would be. The topic's own lessons say "written only in Generation Mode". |
| Deep extraction from full text; reference-support checks; model-written lessons | **No** | Paid: about ₹18 per topic for extraction, the rest as in section 11 |

---

## 13. Proposed sequence (each step gated by your approval, as before)

| Step | What | Spend |
|---|---|---|
| **A1** | This document; your decisions in section 14 | ₹0 |
| **A2** | Pre-register the course quality protocol (section 9); write the sources and licence policy; amend `docs/IMPLEMENTATION_PLAN.md` (NOVARA's purpose becomes teaching a subject) | ₹0 |
| **A3** | Schema and sources: `sources`, `passages`, `paper_references`; OpenAlex foundations; arXiv full-text HTML; reference library; passage index; citation counts (plan 7.5) | ₹0 |
| **A4** | Concept library, prerequisite graph, the 14-part spine, typed lesson blocks, verifiers, compute module, course API | ₹0 |
| **A5** | The RAG course, written in development sessions (36 lessons), verified; you review a sample | ₹0 |
| **A6** | Frontend: course view, layered lesson page, widget catalogue, Inspector tabs, map overlay, Atlas changes, in design-then-build steps like L1 | ₹0 |
| **A7** | Paid pilot: full text and deep extraction for rag (≤ ₹60) and the writer comparison (≤ ₹335 worst) | Your approval |
| **A8** | Generation pipeline for new topics with the chosen writer model; a course budget per job; Batch API for the catalogue | Your approval of a budget |

B1 (two papers side by side, common misreadings) folds into lessons 6.2, 6.3 and the
"misconceptions" blocks. The benchmark stays after the design work, as you asked.

---

## 14. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| A1-1 | Adopt the textbook-depth course (14-part spine, layered levels, typed lessons) as NOVARA's learning model, replacing R3.2-1 to R3.2-3 where they conflict | Approve |
| A1-2 | Adopt the labels and rules of section 2: Teaching (referenced or standard), Research (span-verified), Metadata, Example, Computed, Gap, Reviewed | Approve |
| A1-3 | Allow **model-written Teaching text** under those rules (reverses R3.2-3: "background only from curated primers") | Approve |
| A1-4 | Add external sources (OpenAlex, arXiv full text, the allow-listed reference library) under a written licence policy | Approve |
| A1-5 | A global concept library with prerequisite edges and shared lessons | Approve |
| A1-6 | Allow a **checker model** as a production filter whose verdict is shown to the reader; and **allow your reading of a pre-drawn sample** as course evaluation (a narrow exception to D1 for courses) | Approve both; otherwise Teaching quality stays "not measured" |
| A1-7 | Build A2–A6 at zero spend, including a development-session-written RAG course | Approve |
| A1-8 | Paid steps A7 (pilot, ≤ ₹395 worst in total) and A8 (budget per course) | Decide when A6 is done |
| A1-9 | Writer model: decide after the pilot; Sonnet 5.5 is the working assumption, Haiku 5.5 the fallback if the pilot shows it is good enough | Defer to the pilot |

**Outcome (2026-12-05, "Approve A1"):** the decisions were taken as recommended.

- **A1-1 to A1-7 are approved.** They replace R3.2-1 to R3.2-3 where those conflict. A1-3
  reverses R3.2-3. A1-6 is a narrow exception for courses only, written into the A2 protocol.
  - **Correction (A2):** this document named the wrong decision. The exception is to Phase 4's
    D2 (no human review) and to the human-review part of P6-D1, not to D1, which is Phase 4's
    scope decision. D4 (no AI judge) still holds for evaluation: the checker model is a production
    filter only. See `docs/EVALUATION_PROTOCOL_COURSES.md`, Appendix B, which also records the
    other points this document left open.
- **A1-8 waits until A6 is done.**
- **A1-9 waits for the pilot.**
- **Every step from A2 onwards still needs its own go-ahead.** So does any schema change,
  dependency or paid run within a step.

---

## Appendix: facts checked for this document

- **`data/app.db`, opened read-only:**
  - 1,951 papers, 124 `ok` insights, 401 concepts, 3,566 evidence sentences, 17 topics.
  - The rag map has 40 papers.
  - None of the 12 foundational papers listed in section 1 is stored; 2307.03172 is stored, not
    on a map.
- **arXiv API (`export.arxiv.org`, one request for 12 records, 2026-12-05):** the ids, titles,
  years and abstracts of the 12 foundational papers. Every quote attributed to them above is copied
  from those abstracts.
- **arXiv full-text HTML (2026-12-05):** `arxiv.org/html/2504.19754` and
  `arxiv.org/html/2005.11401` returned HTTP 200 (about 148 KB and 244 KB). So did
  `ar5iv.labs.arxiv.org/html/2005.11401`.
- **Quotes from stored papers** are copied from `evidence_sentences` or `papers.abstract`.
- **Worked-example numbers** (cosine table, chunk spans, recall@k) and the **cost table** were
  computed by a script, not by hand.
- **The Teaching text in section 7** was written for this document by the development assistant
  from general knowledge. It is not reference-checked and not reviewed, as its label says.
