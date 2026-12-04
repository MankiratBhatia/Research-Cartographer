# NOVARA redesign, checkpoint R3.2: learning architecture (Options B and C)

Date: 2026-12-03. Status: **investigation and demonstration done; awaiting the owner's decisions.
Nothing is implemented.**

This follows the owner's review of R3.1: *"I still couldn't understand the research concepts. The
interface was presenting information about papers and themes, but it wasn't actually teaching me
what the concepts mean."*

Scope:

- Changed: `design/r3-preview/` (untracked) and this document.
  - New: `learn-demo-rag.json`, `understand.js`.
  - Small edits: router, Atlas links, styles.
- Not changed: `frontend/`, the backend, the API, the database, configuration.
- Nothing installed, no model request, no network call beyond 127.0.0.1, nothing committed.

Labels used below:

- **Known**: measured, or fixed by a dated price or a coded cap.
- **Estimate**: my calculation from stated assumptions, never measured.
- **Not measured**: no number exists.

---

## 1. Why R3.1 did not teach

R3.1 rearranged what NOVARA stores: themes, papers, one-line summaries of each paper's problem and
method, quotes, and a quiz. Every item answers "what did this paper do?". None answers "what is
this thing, and how does it work?". The data explains why:

| Finding | Evidence |
|---|---|
| No stored paper introduces the field's basics | None of the foundational RAG papers is in `data/app.db`: Lewis et al. 2020, DPR, REALM, Sentence-BERT, FAISS, the Transformer, BERT, ColBERT, RETRO, FiD, HNSW, HyDE, Self-RAG, GraphRAG. The rag pool starts in 2021. |
| NOVARA cannot find the basics by citations | `papers.citation_count` is NULL everywhere: citation enrichment (plan 7.5) is not built. |
| The extracted concepts are the wrong unit for teaching | They are method names, techniques, tasks and datasets taken from 2021–2026 abstracts, such as "GraphRAG", "BM25" or "activation patching". Concepts a beginner needs first, such as "embedding", "vector database" and "reranking", are often not concepts on the map at all. |
| Abstracts rarely define or explain | An abstract states a claim, and seldom says how something works. Of the 83 displayed concepts counted in R3.1, 51 have an introducing paper's one-line method summary, 23 have only context, and 9 have nothing (R3.1). |
| **But the wider stored pool does explain** | The rag search pool holds 150 papers and the dense-retrieval pool 115, against 40 papers on the map. Across them, enough abstract sentences describe what RAG is, why it exists, embeddings, vector search, chunking, keyword against dense retrieval, reranking, generation and limitations to support a full beginner course. Section 5 shows it: **33 of its 47 quotes come from papers that are stored but not on the map.** |

So the problem is not a lack of material. NOVARA's learning layer looks at the wrong unit
(papers and map concepts instead of ideas) and the wrong set of evidence (the 40 map papers
instead of the topic's whole stored pool).

## 2. The redefined learning experience

NOVARA should take a newcomer through four stages, in this order:

| Stage | The reader learns | Built from |
|---|---|---|
| **1. Prepare** | The few ideas the field assumes, such as "language model", "prompt" and "vector". These are short, and skipped if already known. | Curated background, labelled as such |
| **2. Understand** (new, the core of the change) | A **course** of ordered lessons, one per core idea, each building on the ones before. For RAG: what it is → why it exists → embeddings → vector search → chunking → retrieval → reranking → generation → one worked example → limitations. Each lesson has three depths (Beginner, Intermediate, Technical), a "where this sits in the system" strip, examples, one check question, and every research claim cited with its quote. | Evidence sentences from the topic's pool, curated background, examples |
| **3. Connect** | The R3.1 guided tour, reframed: the field's themes, its history, who introduced what, and what is still open. The reader now has the vocabulary to follow it. | Themes, papers, timeline, open problems (already built) |
| **4. Explore** | The eight analysis lenses, the map, the Inspector, Compare and the Library, for readers who want to go further. | Already built |

Rules that make it trustworthy:

1. **Every sentence carries one of five labels**, and the label is visible:
   - **Research**: cited, with the verbatim quote one click away.
   - **General background**: standard teaching material that no stored paper states.
   - **Example**: invented to illustrate.
   - **About NOVARA**: a fact about the app itself.
   - **Gap**: the stored research does not cover this.
2. **A research claim must follow from its quote.** It cannot add a number, a name or a result the
   quote does not contain.
3. **When the evidence is thin, NOVARA says so** with a Gap block. It never fills the space with
   an unlabelled guess.
4. **Contradictions are shown, not resolved.** For example, one stored study found BM25 below its
   baseline, while hybrid keyword-plus-dense retrieval is reported as highly competitive.

## 3. The demonstration (built, zero spend)

Open http://127.0.0.1:5173/#/understand/rag. There is also an **Understand the concepts** button
on the Atlas for rag, and an entry in the preview's screen list.

- **Content**: `design/r3-preview/learn-demo-rag.json`. It holds 11 lessons and about 2,100
  words, written by hand for this checkpoint. **No model wrote it.**
- **Blocks**: 51 research blocks citing 47 quotes from 42 papers, 18 general-background blocks,
  13 examples, 1 About-NOVARA block, and 3 Gap notes.
- **Where the quotes come from**: 14 from papers on the rag map, 23 from the rest of the rag pool,
  and 10 from the dense-retrieval pool.
- **Verification**: a script opened `data/app.db` read-only and confirmed that **all 47 quotes
  appear word for word** in their paper's stored abstract (whitespace normalised). It also
  confirmed that every research block cites at least one quote, that every cited quote exists,
  and that every prerequisite points to a real lesson.
- **Rewording**: while checking, I reworded several claims so that each says no more than its own quote. For example,
  "in one finance study" became "in one study", because the word *finance* is in another sentence
  of that abstract, not in the quote.
- **The page**: the lesson path with progress (kept in this browser), the level switch, a legend
  with counts, a five-stage pipeline strip, colour-coded blocks, quote cards that open in place
  (showing the paper title, year, whether it is on the map, and an arXiv link), Gap notes, a
  check question with an explanation, and "Continue in the research map" links into the paper
  dossiers.
- **Browser checks** (Playwright, headless):
  - 11 lessons × 3 levels, each with up to two quotes open, at 1440 px and in the 390 px phone
    frame: no sideways scroll.
  - Dark mode checked on the phone.
  - 0 console errors or warnings.
  - The right answer's position varies between lessons.

**The appendix holds the full Beginner text of the five core lessons**, exactly as a reader sees
it, so you can judge whether it teaches.

What the demonstration proves, and what it does not:

- **It proves** that the stored abstracts can support a real beginner course for RAG, if
  (a) the evidence is the whole stored pool, (b) a curated background layer covers what papers
  never state, and (c) a curriculum orders the ideas.
- **It does not prove** that a model can write this automatically at this quality. That is
  Option B's open question, and it can only be answered by a measured paid run (section 7).
- **It shows the limit of abstracts.** About 30% of the text is general background or examples,
  and it is exactly the part that explains *how* things work:
  - how an LLM writes an answer;
  - how a cross-encoder scores a passage;
  - how BM25 weighs words;
  - how Reciprocal Rank Fusion merges rankings.

  No stored abstract says these things.

## 4. Option B: grounded concept explanations

### 4.1 Architecture

```
topic pool (all stored papers of the topic, plus related pools)
  │
  ├─ B0 (deterministic, zero spend) ──────────────────────────────────────────────
  │   1. evidence index: split each abstract into sentences with character offsets;
  │      embed with bge-small (local); BM25 over sentences          → evidence_sentences
  │   2. sentence roles by fixed rules: definition-like ("X is", "referred to as"),
  │      motivation ("however", "struggle", "limited"), mechanism ("encode", "score",
  │      "retrieve"), result (numbers), limitation                   → role column
  │   3. curriculum: concepts from a curated primer for the field + map concepts with
  │      enough evidence; prerequisite edges (acyclic, checked)     → course
  │   4. per concept and level: ranked evidence sentences, or a Gap when fewer than
  │      3 sentences from 2 papers                                   → "What the papers say"
  │
  └─ B1 (model-written, paid, needs approval) ───────────────────────────────────
      5. per concept: prompt explain_v1 gets ONLY the allowed evidence sentences
         (ids + text) and the curated background; returns structured JSON:
         sentences[{level, kind: research|example, text, evidence_ids[], quote}]
      6. verifier (code, no model): every research sentence cites ids from the
         allowed list; its quote is a verbatim substring of a cited sentence; every
         number in the sentence appears in a cited sentence; plain-text rule. A failed
         sentence is dropped, never repaired; a lesson with too much dropped falls back
         to B0's evidence view
      7. store explanations + sentences + verdicts; coverage records what was dropped
```

### 4.2 How each requirement is met

| Requirement | How |
|---|---|
| Simple but accurate | Beginner text in plain words, limited to the evidence given. The model never sees open-ended questions, only the allowed sentences. |
| Three levels | One call per concept returns all three levels. Beginner uses definition and motivation sentences, Intermediate mechanism sentences, Technical results and limitations. |
| Step-by-step | The curriculum orders the concepts. The pipeline strip places each one. Each lesson's "needs" list sets the prerequisites. |
| Examples and relations | Examples are labelled *Example*, so they are never presented as findings. Relations come from the prerequisite edges and from the graph's co-occurrence and INTRODUCES edges, which are already built. |
| Every factual research claim cited | Mechanical verifier (step 6), the same drop-don't-soften rule as Phase 4. The quote is always shown beside the claim, so the reader can check it. |
| Detects insufficient research | Abstention thresholds at B0 (count, papers, roles). A Gap block when a level has no evidence. Coverage lists every Gap. |
| No hallucinated definitions | The model may not write a definition as Research unless a definition-like sentence is cited. Foundational definitions come from the **curated primer**, not the model. See decision B-3. |

### 4.3 The hard part: background text

The demonstration needed 18 background blocks that no stored paper supports. Three ways to supply
them:

| Way | Cost | Risk | Recommendation |
|---|---|---|---|
| **Curated primer**: a versioned file per field (`data/primers/rag.yaml`), with about 10–15 short entries such as "embedding", "BM25" or "cross-encoder", written or edited by hand and reviewed by you, like `data/concept_aliases.yaml` | Your review time, about 1–2 hours per field | Low; it can be checked before anyone reads it | **First** |
| Model-written background, labelled "model-written, not checked against papers" | Small (part of B1) | Plausible but unverified text is what NOVARA promises not to show | Only with your explicit approval, and always labelled |
| External reference (for example Wikipedia), fetched and quoted | Free, but a network dependency, and a licence to respect (CC BY-SA attribution) | Medium | Later, if primers do not scale |

### 4.4 Backend changes Option B needs

All of these need separate approval: schema, plan deviation, and new API fields.

- **Tables:**
  - `evidence_sentences`: `paper_id`, `idx`, `text`, `char_start`, `char_end`, `source`
    (abstract or, later, full text), `role`, `embedding`.
  - `curriculum_concepts`.
  - `concept_prerequisites`.
  - `explanations` (B1).
  - `explanation_sentences` (B1): kind, level, text, evidence ids, verdict.
- **Stages:**
  - `learn_index` (B0, deterministic, after graph).
  - `learn` (B1, after map, inside the orchestrator).
  - Both checkpointed, with a re-run key, like Phase 6.
- **Prompt:** `explain_v1`, pinned by sha256.
  - Only `app/learn/explainer.py` may call the model (extend `tests/test_llm_call_sites.py`).
- **API:**
  - `GET /api/landscapes/{slug}/course`.
  - `GET /api/concepts/{id}/explanation?level=`.
  - Evidence ids in responses.
  - The OpenAPI contract and frontend types are regenerated.
- **Evaluation:** a pre-registered protocol, as for Phases 4–6.
  - Structural checks at zero spend: every research sentence cited, quotes verbatim, the numbers
    rule, abstention and acyclicity.
  - D1 still applies (no AI judge, no human review), so **explanation quality would be "not
    measured"** unless you change that rule. Section 7 suggests a narrow exception: you read the
    output of one landscape.

## 5. Option C: full-paper processing

### 5.1 What it adds over abstracts

| Need | Abstract | Full text |
|---|---|---|
| Definition of a basic term | Rare (1–2 sentences per pool, when lucky) | Common: Introduction and Background sections define terms, often citing the foundational paper |
| How a method works | One sentence ("we propose X that does Y") | The Method section, often step by step, with figures and equations |
| Results with conditions | Headline numbers only | Tables, ablations, settings |
| Limitations | Often missing; a selection bias toward positive results | A Limitations section, increasingly common |
| Foundational papers | Not stored | Named in related work and reference lists. **This is the bigger gain:** reference lists find the foundations NOVARA lacks (Lewis 2020, DPR, …), which could then be ingested as abstracts. |

### 5.2 Architecture

1. **Acquisition**, with arXiv politeness (one request every 3 s, the same client discipline as
   Phase 1):
   - arXiv **HTML** (LaTeXML) first: available for most papers since late 2023, and it keeps the
     section structure.
   - Then the **LaTeX source** (e-print).
   - Then the **PDF**.
   - Downloads are kept in a private cache.
2. **Parsing**:
   - HTML with the standard library's parser, so no new dependency.
   - PDF needs a parser:
     - `pdfminer.six` or `pypdf` (MIT/BSD, pure Python): **new dependency, needs approval**.
     - GROBID: best structure, but a Java service, heavy to run.
     - Avoid PyMuPDF (AGPL), and Nougat or Marker (GPU-heavy, licences).
3. **Storage**:
   - `documents` (source format, hash, licence).
   - `sections` (a path such as "3.2 Retrieval").
   - `passages` (paragraphs with character offsets, and page numbers for PDFs), with local
     embeddings.
   - Text only is about 50–150 KB per paper (estimate); about 25 MB for four maps' 160 papers,
     about 0.5 GB if PDFs are kept.
4. **Retrieval**: hybrid BM25 plus bge-small over passages, scoped to the topic.
   - It feeds Option B's evidence list as passages instead of single sentences.
5. **Citation**: `[arXiv:ID §3.2 ¶4]`, with the verbatim quote and offsets (page numbers for PDFs).
   - The Inspector would open the passage instead of the abstract.
6. **Optional re-extraction**: Phase 4's insight extraction run on full text.
   - This needs a new prompt version and invalidates the insight cache.

### 5.3 Limits and risks

| Area | Limits and risks |
|---|---|
| **Licences** | Many arXiv papers use the default arXiv licence, which does not grant redistribution. NOVARA may store text privately and show short quotes with a link, but must **never serve full text**. This needs a written policy. |
| **Parsing quality** | Tables, equations and two-column PDFs break text order. HTML is clean but not available for every paper. |
| **Long inputs** | Full papers are 8–25k tokens. Prompts above 100k tokens cost five times as much on Haiku. Chunked retrieval avoids that. |
| **Prompt injection** | Full text is a far larger surface than abstracts. The Phase 6 sanitising and plain-text rules would have to extend to passages. |
| **Engineering size** | Roughly Phase 1 plus Phase 4 together: an ingestion path, a parser, schema, re-extraction and a new evaluation (SciREX has full texts, which helps). |
| **Evaluation** | The Phase 4 figures were measured on abstracts. Full-text extraction needs its own run. |

### 5.4 Would C substantially improve B?

**At the Intermediate and Technical levels, yes. At the Beginner level, only partly.** Method and
limitation sections are exactly what the demonstration had to fill with background. But a
beginner's first needs ("what is an embedding?") are best met by foundational papers and a
curated primer, and C mainly helps by *finding* those foundations through reference lists. So:

- B on abstracts with a primer gives a good beginner course.
- C makes the deeper levels real.
- Foundation acquisition (citations and references) is what fills the beginner gap with research
  instead of background.

## 6. Feasibility and cost comparison

### 6.1 Known figures

| Figure | Value | Source |
|---|---|---|
| Haiku 5.5 price, prompts up to 100k tokens | $0.10 input, $0.50 output per million tokens | `backend/app/llm/pricing.py`, dated 2026-10-31 |
| Haiku 5.5 price, prompts over 100k tokens | $0.50 input, $2.50 output per million tokens | Same file |
| Sonnet 5.5 price (not in `pricing.py`; the code would refuse it until added) | $2 / $10 per million tokens | Claude API reference, cached 2026-11-03 |
| Opus 5.5 price (not in `pricing.py`) | $4 / $20 per million tokens | Same reference |
| Batch API discount | 50% (the project's client does not use batches today) | Same reference |
| Exchange rate | ₹93.61 per USD | `USD_TO_INR`, used in Phase 7 |
| Cap per job and stage | ₹25 | `MAX_COST_INR_PER_JOB` |
| Extraction cost per topic, measured | median ₹3.40, highest ₹4.36 | Phase 4 |
| Landscape stage worst case per topic | ₹6.09 (a computed bound; it has never run against a real model) | Phase 6 |
| Spending since 2026-11-20 | ₹0 | Development Mode |

### 6.2 Estimates

Assumptions per landscape:

- **Option B**:
  - About 30 concept explainers: about 12 curriculum ideas plus about 18 map concepts with enough
    evidence.
  - Each call is about 3,200 input tokens and 1,800 output tokens, with a 30% repair rate.
  - One curriculum call: 8,000 input and 2,500 output tokens.
  - Seven theme "why it matters" calls: 2,500 input and 400 output tokens each.
- **Worst case**: every call reaches `max_tokens` (4,000 for explainers) and is repeated once.
- **Option C** adds:
  - about 4,000 input tokens of passages per explainer;
  - optional full-text re-extraction of the 40 map papers: about 15k input and 1.5k output
    tokens each (worst case 25k input, 4k output, two calls).

**None of these are measured.**

| Option | Money, one landscape | Money, four landscapes | Time per landscape | What it delivers | Main risk |
|---|---|---|---|---|---|
| **0. Existing data only** (R3.1 as built) | ₹0 (known) | ₹0 | none | A tour of papers and themes | Does not teach concepts (your finding) |
| **B0. Option B, deterministic, on existing data** | ₹0 (known) | ₹0 | Minutes on the CPU (estimate) | A course with ordered lessons, curated background, and a ranked "what the papers say" view per concept and level. No synthesis: the reader reads quotes, not a written explanation. | Quotes read unevenly. Primers need your time. |
| **B-local. Option B with a local model** | ₹0 in API charges; electricity about ₹2 (estimate) | ₹0 in API charges | **Estimate**: a 3–4B model on the 4 GB GPU at about 20–40 tokens/s takes about 30–60 min; a 7–8B model only partly fits and on the CPU runs at about 3–8 tokens/s, taking about 2–4 h | The same pipeline as B1 | Needs a new runtime (llama.cpp or Ollama, plus CUDA in WSL): **an install, needs approval**. Small models follow strict JSON and faithful paraphrase less reliably, so the verifier drops more and more lessons fall back to B0. Quality **not measured**. |
| **B1. Option B with Haiku 5.5** | **Estimate ₹5, worst ₹15** | **Estimate ₹20, worst ₹60** | Minutes | Model-written explainers at three levels, verified sentence by sentence | Haiku's explanation quality is **not measured**. The fallback rate is unknown. |
| B1 with Sonnet 5.5 | Estimate ₹99, worst ₹298 | Estimate ₹395, worst ₹1,193 | Minutes | Likely better prose; same verifier | 20 times Haiku's cost; needs a pricing entry |
| B1 with Opus 5.5 | Estimate ₹198, worst ₹597 | Estimate ₹791, worst ₹2,386 | Minutes | Same | 40 times Haiku's cost |
| **C. Full text with Haiku** (passages in B1, plus re-extraction) | **Estimate ₹18, worst ₹51** (₹6–18 without re-extraction) | **Estimate ₹71, worst ₹206** | Downloads at 3 s per paper: about 2 min for 40 papers; parsing on the CPU takes minutes | Deep levels: mechanisms, results, limitations, and references to the foundations | Engineering size, licence policy, parser dependency, new evaluation |

How to read it: on Haiku, money is not what stops B1. A whole four-landscape run is estimated at
under ₹60 in the worst case. The costs that matter are **unmeasured quality** and **engineering
effort**. Sonnet and Opus raise the money cost by 20 to 40 times, and that is worth it only if a
small measured comparison shows Haiku's text falls short.

## 7. Recommendation

### 7.1 Sequence

| Step | What | Spend | Needs your approval for |
|---|---|---|---|
| **1. Approve the learning model** (sections 2–3) as the target of R4 and R5 | Prepare → Understand → Connect → Explore, with five visible labels | ₹0 | This document (plan deviation: NOVARA's purpose becomes learning a field) |
| **2. Build B0 in production** | Evidence index over each topic's **whole pool**, sentence roles, curriculum, curated primer for the four fields, "What the papers say" per concept and level, Gap handling, course API. The frontend builds the Understand screen from the demonstration. | ₹0 | Schema (2 to 3 tables), a new deterministic stage, API fields, plan deviation |
| **3. Measure B1 on one landscape** | `explain_v1` and the verifier on rag, Haiku 5.5, under a **₹10 cap** on its own ledger, like the Phase 4 and 6 paid steps. You read the result, a narrow, explicit exception to D1 for learning quality. Optional: the same 5 concepts on Sonnet 5.5 (about ₹10 estimate) to see whether model size matters. | ≤ ₹10 (or ≤ ₹20 with the comparison) | The paid run itself; also the protocol |
| **4. Roll out B1** to the four landscapes if step 3 is good | Same stage | Estimate ₹15, worst ₹45 more | Separate approval |
| **5. Foundation acquisition** (deferred) | Citation enrichment (plan 7.5) to add highly cited foundations to each pool as abstracts | ₹0 money (OpenAlex or Semantic Scholar are free; network) | Plan order: 7.5 is already planned |
| **6. Option C** (deferred) | Full text, HTML first, private storage, passages as evidence | Estimate ₹70, worst ₹206 for four | A design checkpoint of its own: licence policy, parser dependency, schema |

**What to defer and why:**

- **C** until B shows how much the deeper levels are missing in practice.
- **Local models** until there is a reason to avoid even about ₹20. An install plus a likely
  drop in quality is a poor trade at Haiku's prices.
- **Sonnet and Opus** until a measured comparison justifies 20 to 40 times the cost.

**Possible at zero spend:** steps 1, 2 and 5, plus the whole frontend course experience. With
curated primers, B0 already teaches the beginner basics. The demonstration is roughly what B0
plus a primer could show, minus the hand-written connecting sentences that B1 would add.

### 7.2 How learning connects to the rest of NOVARA

| Surface | Change |
|---|---|
| **Atlas** | Each landscape's main action becomes **Start learning** (the course). The guided tour becomes the second step, **Tour the field**. Progress shows on the card. |
| **Workspace** | A new first lens, **Understand**, holds the course. The tour and the eight lenses follow. Linked terms (R3.1) open the matching lesson at the reader's level, not just a concept card. |
| **Inspector** | A **concept** opens its explanation at the reader's level, with "Open the lesson" and the research sentences with their quotes. A **paper** gets a "Concepts this paper uses" list linking to lessons. A research claim's citation opens the paper on its **Evidence** tab with the quoted sentence highlighted. Abstract sentences already have character offsets, so this needs no new data. |
| **Map** | A **learning overlay**: concepts grouped by lesson and coloured by prerequisite depth, learned ones marked, and "start here" nodes for beginners. Choosing a lesson highlights its concepts and the papers that discuss them. Each lesson ends with **Continue in the research map**, as in the demonstration. |
| **Library** | Course progress and check-question results saved alongside papers. Durable libraries still need the planned backend work. |

## 8. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| R3.2-1 | Adopt the redefined learning model: Prepare → Understand → Connect → Explore, five visible labels, the evidence drawn from the whole stored pool, Gaps shown | Approve |
| R3.2-2 | Accept the demonstration (`#/understand/rag`) as the reference for the Understand screen in R4 and R5 | Approve, after you have read the appendix and the page |
| R3.2-3 | Background text comes from **curated primers you review**, not from a model; model-written background only with explicit, visible labelling | Approve primers |
| R3.2-4 | Build **B0** first (zero spend): schema for evidence sentences and curriculum, a deterministic stage, API fields | Approve as planned backend work, with its own approval at implementation |
| R3.2-5 | **B1 measurement**: one landscape, Haiku 5.5, ≤ ₹10 (optionally ≤ ₹20 with a Sonnet comparison), with you as the reader | Approve when B0 exists; the spend decision is yours |
| R3.2-6 | Defer Option C to its own design checkpoint after B1; do citation enrichment (plan 7.5) before C | Defer |
| R3.2-7 | Do not pursue local models now | Agree |
| R3.2-8 | Then start R4, planning the frontend around this structure | Approve |

These replace R3.1-3 to R3.1-6. R3.1-1 and R3.1-2 are folded into R3.2-1.

Still open from earlier checkpoints:

- R1-3: commit C4.
- R1-4: run the Trace studio.
- R1-5: keep the C4.1 identity.
- R2-7: Spectral for production.
- C4.1 D3: remove the extra skills.
- R3-2 to R3-4: Atlas details and per-paper data access.

---

## Appendix: the Beginner text of the five core lessons

Generated from `design/r3-preview/learn-demo-rag.json`, exactly as a reader sees it at the
Beginner level. Research sentences are followed by their verified quote.

### Embeddings: turning meaning into numbers

- **General background.** An embedding is a vector that represents a piece of text. A trained model reads the text and outputs a list of a few hundred numbers. Texts with similar meaning get similar lists, even when they use different words.
- **Research.** In research, retrieval that works this way is called dense retrieval, because it uses dense vectors, also called embeddings, to represent texts.
  - *“Such a retrieval approach is referred to as dense retrieval, since it employs dense vectors (a.k.a., embeddings) to represent the texts.”*: Dense Text Retrieval based on Pretrained Language Models: A Survey (2022), arXiv:2211.14876, stored, not on the map.
- **Example.** Picture each text as a point on a map. "How do I reset my password?" and "I forgot my login details" land close together. "Best pizza in Rome" lands far away. Searching becomes: find the points nearest to the question's point.
- **About NOVARA.** NOVARA does this too: it turns every stored abstract into an embedding with a small model called bge-small-en-v1.5, and uses those embeddings to rank papers for a topic.
- **Check yourself.** Two sentences use completely different words but mean the same thing. What should happen to their embeddings? Answer: They should be close together. General background: embeddings place texts with similar meaning near each other. Identical lists would only happen for identical inputs.

### Vector search and vector databases

- **General background.** Once every document piece has an embedding, retrieval is a search problem: which stored vectors are closest to the question's vector? A vector database is a store built to answer that question quickly, even with millions of vectors.
- **Research.** RAG has become one of the most prominent uses of vector databases.
  - *“Retrieval-augmented generation (RAG) has emerged as one of the most prominent applications of vector databases.”*: RAG-Stack: Co-Optimizing RAG Quality and Performance From the Vector Database Perspective (2025), arXiv:2510.20296, stored, not on the map.
- **General background.** Closeness is measured with a simple score, such as cosine similarity (do the two vectors point the same way?) or the inner product (multiply the numbers pairwise and add them up).
- **Research.** In dense retrieval, each document is scored against a query by the inner product of their embeddings.
  - *“each document is scored against a query by the inner product of their vector embeddings”*: Non-negative Elastic Net Decoding for Information Retrieval (2026), arXiv:2606.17910, stored, not on the map.
- **Check yourself.** Why do vector databases often use approximate search? Answer: Exact comparison against millions of vectors is too slow. General background, illustrated by 2304.12139 (HNSW for efficient approximate nearest neighbour search).

### Retrieval: keyword, meaning, or both

- **Research.** Traditional retrieval methods match keywords: a document ranks high when it shares words with the question.
  - *“Traditional retrieval methods rely on keyword matching and topic proximity, ranking content based on how closely it sounds like the user's query.”*: Evaluating Factual Density in Multi-Source RAG: A Study in Medical AI Accuracy (2026), arXiv:2605.31506, stored, not on the map.
- **Research.** Dense retrieval instead scores documents with learned vectors rather than word overlap, and it is increasingly popular.
  - *“Retrieval approaches that score documents based on learned dense vectors (i.e., dense retrieval) rather than lexical signals (i.e., conventional retrieval) are increasingly popular.”*: Lexically-Accelerated Dense Retrieval (2023), arXiv:2307.16779, stored, not on the map.
- **Example.** Question: "Can I return a laptop I bought online?" A keyword search may miss a page titled "Refund policy for internet orders" because few words match. A dense search finds it because the meanings match. But for an exact product code like "XPS-9320", keyword search is often better, because the code has no "meaning" to embed.
- **Check yourself.** A user searches for an exact error code. Which retriever is most likely to find the right page? Answer: Keyword retrieval such as BM25. Illustrative example: exact strings with no wider meaning are what keyword matching handles best. This is teaching material, not a stored finding.

### Reranking: a second, more careful look

- **General background.** The first search must be fast, so it is a little rough. Reranking takes its top results, say the best 50, and re-scores each one more carefully against the question, keeping only the best few.
- **Research.** Research systems describe the same step: re-ranking and filtering the retrieved evidence before passing the most informative pieces to answer generation.
  - *“re-ranking and filtering the retrieved evidence before feeding the most informative pieces into the answer generation.”*: RAG-based Question Answering over Heterogeneous Data and Text (2024), arXiv:2412.07420, stored, not on the map.
- **Example.** Like a hiring process: a quick CV screen picks 50 candidates (retrieval), then interviews pick the best 5 (reranking). Interviewing all 10,000 applicants would be too slow.
- **Gap.** How rerankers are trained is not described in any stored abstract. The cross-encoder explanation above is general background.
- **Check yourself.** Why not use the careful reranker on the whole collection? Answer: It is too slow to run on every document. General background: a cross-encoder must read each question-passage pair, so it is only practical on a short list.

### Generation: writing the answer from the evidence

- **Research.** RAG adds the retrieved knowledge to the model's input prompt.
  - *“Retrieval-augmented generation (RAG) enhances the capabilities of large language models (LLMs) by incorporating external knowledge into their input prompts.”*: Conflict-Aware Soft Prompting for Retrieval-Augmented Generation (2025), arXiv:2508.15253, on the rag map.
- **General background.** The prompt typically says something like: "Answer the question using only the sources below. If they do not contain the answer, say so." Then come the chunks, then the question. The model writes its answer by reading all of it.
- **Research.** Some systems also make the model cite the documents it used.
  - *“constrained retrieval-augmented generation with explicit document citations.”*: Guardian Crawler: Retrieval-First Knowledge Discovery with Bounded LLM Augmentation for Noisy Web Intelligence (2026), arXiv:2608.08994, stored, not on the map.
- **Gap.** How the language model itself turns a prompt into an answer is general background. No stored abstract explains it.
- **Check yourself.** You double the number of chunks in the prompt. What does the research say may happen? Answer: Quality may rise at first, then fall. 2409.01666: answer quality forms an inverted U as the number of retrieved chunks increases.

The Intermediate and Technical text, and the other six lessons, are in the same file and on the page.
