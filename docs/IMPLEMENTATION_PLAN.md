# IMPLEMENTATION_PLAN.md

**Project codename:** AI Research Landscape (working name: `research-cartographer`)
**Document status:** v1.0 — source of truth for implementation
**Owner:** Mankirat
**Last updated:** 2026-12-05 (section 29 added: the learning layer, owner decision A1)

> This document is the single source of truth. Every phase below is written so it can be handed to Claude/Cursor one phase at a time. Do not implement out of order — the build order at the very end is dependency-strict.

---

## Table of Contents

1. [Project Vision and Goals](#1-project-vision-and-goals)
2. [Functional Requirements](#2-functional-requirements)
3. [End-to-End Architecture](#3-end-to-end-architecture)
4. [Component Responsibilities](#4-component-responsibilities)
5. [Recommended Tech Stack with Tradeoffs](#5-recommended-tech-stack-with-tradeoffs)
6. [Database and Data Models](#6-database-and-data-models)
7. [Paper Ingestion Pipeline](#7-paper-ingestion-pipeline)
8. [Search and Retrieval Architecture](#8-search-and-retrieval-architecture)
9. [Paper Ranking Algorithm](#9-paper-ranking-algorithm)
10. [LLM Insight-Extraction Pipeline](#10-llm-insight-extraction-pipeline)
11. [Knowledge Graph Architecture](#11-knowledge-graph-architecture)
12. [Research Landscape Generation](#12-research-landscape-generation)
13. [Agent vs Deterministic-Service Architecture](#13-agent-vs-deterministic-service-architecture)
14. [Backend / API Design](#14-backend--api-design)
15. [Frontend Architecture](#15-frontend-architecture)
16. [Evidence and Hallucination Prevention](#16-evidence-and-hallucination-prevention)
17. [Evaluation Strategy](#17-evaluation-strategy)
18. [MVP Scope](#18-mvp-scope)
19. [V1 and Future Features](#19-v1-and-future-features)
20. [Phased Implementation Roadmap](#20-phased-implementation-roadmap)
21. [Repository / Folder Structure](#21-repository--folder-structure)
22. [Testing Strategy](#22-testing-strategy)
23. [Deployment Architecture](#23-deployment-architecture)
24. [Security, Cost and Scalability](#24-security-cost-and-scalability)
25. [Risks and Failure Modes](#25-risks-and-failure-modes)
26. [Definition of Done per Phase](#26-definition-of-done-per-phase)
27. [Master Implementation Checklist](#27-master-implementation-checklist)
28. [Strict Dependency-Aware Build Order](#28-strict-dependency-aware-build-order)
29. [Learning Layer: Courses That Teach a Subject (amendment, 2026-12-05)](#29-learning-layer-courses-that-teach-a-subject-amendment-2026-12-05)

---

## 1. Project Vision and Goals

### 1.1 Problem statement

A student or researcher entering a new ML subfield (RAG, diffusion models, mechanistic interpretability, RLHF) currently does one of:

- arXiv search → 4,000 results sorted by date, no notion of importance
- Google Scholar → citation-sorted, but no structure, no synthesis, paywalls
- Ask ChatGPT → fluent summary, unverifiable, hallucinated paper titles, stale

None of these answer the actual question: **"What is the shape of this field, what are the 5 ideas I must understand, which papers introduced them, and how do they depend on each other?"**

### 1.2 Vision

> Enter a topic. Get a *map* of the field — clustered themes, the seminal and the current papers inside each theme, the key ideas each paper contributed, and the edges between them — where every single claim is traceable to a span of text in a real paper.

> **Amended 2026-12-05 (owner decision A1, section 29).** NOVARA's purpose is to **teach** a subject in depth, as a structured course, and the map becomes the research half of that course. Courses combine two kinds of text, always labelled apart:
>
> - **Teaching**: the established fundamentals, written to explain and checked against openly licensed reference sources where possible.
> - **Research**: what specific papers proposed and found, span-verified as above.
>
> The rule in section 16.2 still governs every claim about a paper.
### 1.3 Goals (ranked, non-negotiable order)

| # | Goal | Why it is ranked here |
|---|------|----------------------|
| G1 | **Trustworthy output.** Every generated sentence carries a citation to a real arXiv paper, and every extracted fact is span-verified against that paper's text. *(Amended 2026-12-05: in courses, every sentence carries a visible label and its support: a span for Research, a reference passage or the "standard" label for Teaching, and code for computed numbers. Section 29.2.)* | Without this the project is a worse ChatGPT. This is the differentiator. |
| G2 | **Structure over prose.** Output is a graph + themed clusters + timeline, not an essay. | This is what the user actually asked for and what a list-of-papers cannot give. |
| G3 | **Deterministic where possible.** LLM used only for what only an LLM can do (open-ended extraction, natural-language summary). | Cost, latency, testability, reproducibility. |
| G4 | **Honest about coverage.** The system states what it searched, how many papers it read, and refuses to assert what it cannot ground. | Avoids the "confident nonsense" failure that kills credibility in a demo. |
| G5 | **Runs on a student budget.** < ₹500 / month at demo traffic, free-tier deployable, no managed vector DB. | It has to actually stay online for recruiters to click. |

### 1.4 Explicit non-goals (MVP)

- Not a chatbot. No conversational Q&A over papers (that is your `Ask My Docs` project — see §25.9 on differentiation).
- Not a full-text PDF reader in MVP. Abstract + metadata only. Full-text is a V1 upgrade. *(Amended 2026-12-05: full text from arXiv HTML is brought forward for the learning layer; it is stored privately and never served. See section 29 and `docs/SOURCES_POLICY.md`.)*
- Not a citation-graph crawler. No transitive reference expansion in MVP. *(Amended 2026-12-05: one level of references, from OpenAlex, finds a topic's foundation papers. It is still not transitive. See section 29.)*
- Not multi-source. arXiv only in MVP; Semantic Scholar for *metadata enrichment only*. *(Amended 2026-12-05: OpenAlex replaces Semantic Scholar for metadata, references and citation counts. Allow-listed reference sources (Wikipedia at pinned revisions) support course Teaching text. Papers still come only from arXiv. See section 29 and `docs/SOURCES_POLICY.md`.)*
- Not real-time. A landscape takes 2–5 minutes to build and is cached.
- Not an autonomous agent. See §13 — this is a pipeline, and calling it an agent would be a lie you'd have to defend in an interview.

### 1.5 Success criteria

| Metric | Target (MVP) |
|--------|-------------|
| Topic → landscape latency (cold) | ≤ 5 min p50 |
| Topic → landscape latency (cached) | ≤ 2 s |
| Groundedness rate (claims with a verified evidence span) | ≥ 95% |
| Recall@30 vs hand-labelled seed papers on 5 gold topics | ≥ 0.70 |
| Extraction field accuracy on 30 gold papers | ≥ 0.85 |
| LLM cost per new topic | ≤ ₹15 |
| Human eval: "would this save me a week of reading?" | ≥ 4/5 from 5 testers |

---

## 2. Functional Requirements

### 2.1 Must-have (MVP — FR-M)

- **FR-M1** User submits a free-text topic string (3–120 chars).
- **FR-M2** System normalises the topic into one or more arXiv API queries (deterministic template + optional query expansion).
- **FR-M3** System fetches up to N=150 candidate papers from arXiv, deduplicated by arXiv ID and by normalised title.
- **FR-M4** System persists papers with full metadata (id, title, abstract, authors, categories, published, updated, version, PDF URL, DOI if present).
- **FR-M5** System embeds every candidate abstract and the user query with the same embedding model.
- **FR-M6** System ranks candidates by a hybrid score (semantic + lexical + recency + influence) and applies diversity-aware selection to pick the top K=40.
- **FR-M7** For each of the top K, the system extracts a structured insight record via a single constrained LLM call, with mandatory evidence spans.
- **FR-M8** System validates every extraction against a JSON schema and verifies every evidence span exists in the source text; unverified fields are dropped, not kept.
- **FR-M9** System builds a knowledge graph of papers, concepts, methods, tasks and datasets, with typed edges.
- **FR-M10** System clusters papers into 4–8 themes and generates a titled, cited summary per theme.
- **FR-M11** System produces a `Landscape` document: overview, themes, timeline, key papers, graph, open problems, coverage statement.
- **FR-M12** Landscape is rendered in a web UI: interactive graph + theme panels + paper cards, with click-through to the arXiv page and hover-to-see-evidence.
- **FR-M13** Landscapes are cached by normalised topic; re-requesting a known topic returns the cached result immediately.
- **FR-M14** The job is asynchronous: submit → job id → poll status with a per-stage progress indicator.
- **FR-M15** Every landscape shows provenance: query used, number of papers searched/ranked/read, model + prompt version, generation timestamp.

### 2.2 Should-have (V1 — FR-V)

- **FR-V1** Full-text PDF ingestion and section-aware extraction.
- **FR-V2** Citation edges from Semantic Scholar (real `CITES` relations, not inferred).
- **FR-V3** "Reading path": a topologically ordered sequence of 8 papers to read in order.
- **FR-V4** Landscape refresh: re-run for a topic and diff against the previous version ("3 new papers since last month").
- **FR-V5** Export to Markdown / PDF.
- **FR-V6** User accounts and saved landscapes.

### 2.3 Non-functional requirements

- **NFR1** arXiv API politeness: ≥ 3 s between requests, single connection, descriptive User-Agent. Violating this gets you IP-banned and kills the project.
- **NFR2** All LLM calls idempotent and cached by `hash(paper_id + prompt_version + model)`.
- **NFR3** No API key ever reaches the browser.
- **NFR4** Pipeline is restartable: a crash at stage 3 resumes from stage 3, not stage 1.
- **NFR5** Every stage emits structured logs with `job_id` and stage timing.
- **NFR6** The whole backend runs locally with `docker compose up` and no cloud dependency except the LLM API.

---

## 3. End-to-End Architecture

### 3.1 System context

```mermaid
graph TB
    User([User / Browser])
    FE[React SPA<br/>Vite + TS]
    API[FastAPI Backend]
    W[Pipeline Worker]
    DB[(SQLite → Postgres<br/>metadata + graph + landscapes)]
    VEC[(FAISS index<br/>on disk / pgvector)]
    ARX[arXiv API]
    S2[Semantic Scholar API]
    LLM[LLM API<br/>Claude / Gemini]

    User --> FE
    FE -->|REST + polling| API
    API --> DB
    API -->|enqueue job| W
    W --> DB
    W --> VEC
    W -->|fetch metadata| ARX
    W -->|citation counts| S2
    W -->|structured extraction| LLM
```

### 3.2 The four-stage pipeline (with execution class)

```mermaid
flowchart LR
    A[Topic string] --> N[Stage 0<br/>Normalise + plan query<br/>DETERMINISTIC]
    N --> S1[Stage 1: SEARCH<br/>arXiv fetch + dedupe + persist<br/>DETERMINISTIC]
    S1 --> S2[Stage 2: RANK<br/>embed + hybrid score + MMR<br/>ML MODEL + DETERMINISTIC]
    S2 --> S3[Stage 3: EXTRACT<br/>schema-constrained extraction<br/>LLM + DETERMINISTIC VALIDATOR]
    S3 --> S4a[Stage 4a: GRAPH<br/>normalise concepts, build edges<br/>ML + DETERMINISTIC]
    S4a --> S4b[Stage 4b: MAP<br/>cluster, label, narrate<br/>DETERMINISTIC + LLM]
    S4b --> OUT[Landscape document]
```

### 3.3 Detailed data flow

```
topic: "retrieval augmented generation"
   │
   ├─▶ [Normaliser]  slug="retrieval-augmented-generation"
   │                 queries=[ 'abs:"retrieval augmented generation"',
   │                           'abs:"retrieval-augmented" AND cat:cs.CL',
   │                           'all:"RAG" AND cat:cs.CL' ]
   │
   ├─▶ [ArxivClient]  ──3s rate limit──▶ Atom XML ──▶ 150 PaperDTO
   │        │
   │        └─▶ [Deduper] arxiv_id + normalised-title fuzzy match ──▶ 128 unique
   │
   ├─▶ [PaperRepository.upsert]  ──▶ papers table
   │
   ├─▶ [Embedder]  bge-small-en-v1.5 on (title + " " + abstract)  ──▶ 128 × 384 vecs
   │        └─▶ FAISS IndexFlatIP (normalised) + id map
   │
   ├─▶ [Ranker]  0.45·sem + 0.20·bm25 + 0.15·recency + 0.20·influence
   │        └─▶ [MMR λ=0.7] ──▶ top 40 papers, diverse
   │
   ├─▶ [InsightExtractor]  40 × 1 LLM call (batched 5 concurrent, cached)
   │        ├─▶ JSON schema validation  (pydantic)
   │        └─▶ [SpanVerifier] fuzzy-match every evidence quote into abstract
   │                └─▶ drop unverified fields, log drop rate
   │
   ├─▶ [ConceptNormaliser]  alias table + embedding clustering (cos ≥ 0.86)
   │        └─▶ concept nodes, paper→concept edges (USES / ADDRESSES / EVALUATES_ON)
   │
   ├─▶ [GraphBuilder]  + BUILDS_ON edges (from extracted builds_on + title match)
   │
   ├─▶ [Clusterer]  KMeans/agglomerative on paper embeddings, k chosen by silhouette
   │        └─▶ 4–8 themes, each with member papers + top concepts
   │
   ├─▶ [ThemeLabeller + Narrator]  2 LLM calls total, input = cluster facts ONLY
   │
   └─▶ [LandscapeAssembler] ──▶ landscape JSON ──▶ DB ──▶ API ──▶ UI
```

### 3.4 Sequence: job submission

```mermaid
sequenceDiagram
    participant U as Browser
    participant A as FastAPI
    participant D as DB
    participant W as Worker

    U->>A: POST /api/landscapes {topic}
    A->>A: normalise topic → slug
    A->>D: SELECT landscape WHERE slug=? AND fresh
    alt cache hit
        A-->>U: 200 {status: complete, landscape_id}
    else cache miss
        A->>D: INSERT job(status=queued, stage=search)
        A->>W: enqueue(job_id)
        A-->>U: 202 {job_id}
        loop every 2s
            U->>A: GET /api/jobs/{job_id}
            A->>D: SELECT job
            A-->>U: {stage, progress, papers_found, papers_read}
        end
        W->>D: UPDATE job stage-by-stage
        W->>D: INSERT landscape
        U->>A: GET /api/landscapes/{slug}
        A-->>U: full landscape JSON
    end
```

---

## 4. Component Responsibilities

Each component is a module with one job, a typed interface, and no knowledge of the layer above it.

| Component | Module | Responsibility | Must NOT do |
|-----------|--------|----------------|-------------|
| `TopicNormaliser` | `core/topic.py` | Lowercase, strip, slugify, expand known acronyms via a static alias map, build arXiv query strings | Call an LLM (MVP), hit the network |
| `ArxivClient` | `ingestion/arxiv_client.py` | HTTP + Atom XML parsing, rate limiting, retries with backoff, pagination | Business logic, dedupe, persistence |
| `PaperDeduper` | `ingestion/dedupe.py` | Collapse duplicates by arXiv id, DOI, normalised title | Network, DB |
| `PaperRepository` | `storage/repositories.py` | CRUD + upsert for papers, idempotent by arxiv_id | Ranking, scoring |
| `Embedder` | `ml/embedder.py` | Load model once, batch-encode texts, L2-normalise, cache by text hash | Decide what to embed |
| `VectorIndex` | `ml/vector_index.py` | Build/persist/query FAISS index, map row→paper_id | Score fusion |
| `LexicalIndex` | `ml/bm25.py` | BM25 over title+abstract tokens | Semantics |
| `Ranker` | `ranking/ranker.py` | Normalise component scores, weighted fusion, MMR diversification | Fetch anything |
| `LLMClient` | `llm/client.py` | Provider abstraction, retries, timeouts, token accounting, response cache | Prompt content |
| `PromptRegistry` | `llm/prompts/` | Versioned prompt templates as files, `PROMPT_VERSION` constant | Anything dynamic beyond slot filling |
| `InsightExtractor` | `extraction/extractor.py` | One paper → one `PaperInsight`, schema-enforced | Retry forever, invent fallbacks |
| `SpanVerifier` | `extraction/verifier.py` | Fuzzy-locate every evidence quote in source text, return offsets or reject | Rewrite the model's output |
| `ConceptNormaliser` | `graph/concepts.py` | Canonicalise concept strings: alias map → embedding cluster → canonical label | Invent new concepts |
| `GraphBuilder` | `graph/builder.py` | Emit nodes + typed edges with provenance to `insight_id` | Emit an edge without a source |
| `Clusterer` | `landscape/cluster.py` | Cluster paper embeddings, pick k, compute cluster centroids and top terms | Name clusters |
| `ThemeLabeller` | `landscape/labeller.py` | LLM: cluster facts → theme title + 2-sentence description | See any paper not in the cluster |
| `LandscapeAssembler` | `landscape/assembler.py` | Compose final document: overview, themes, timeline, graph, coverage stats | Generate free text |
| `PipelineOrchestrator` | `pipeline/orchestrator.py` | Run stages in order, checkpoint after each, update job row, handle partial failure | Contain domain logic |
| `API layer` | `api/routers/` | HTTP contract, validation, serialisation | Domain logic |

**Architectural rule:** `api` → `pipeline` → `{ingestion, ml, ranking, extraction, graph, landscape}` → `storage`. Dependencies point downward only. No module imports from `api`.

---

## 5. Recommended Tech Stack with Tradeoffs

### 5.1 Decision table

| Layer | Choice | Alternatives considered | Why this, and what it costs you |
|-------|--------|------------------------|--------------------------------|
| Language (backend) | **Python 3.11+** | Node/TS | The ML/embedding/NLP ecosystem is Python. Cost: two languages in the repo. |
| Web framework | **FastAPI + Uvicorn** | Flask, Django | Native async (needed for concurrent LLM calls), Pydantic models double as the API schema and the LLM output schema, free OpenAPI docs. Cost: none meaningful here. |
| Validation | **Pydantic v2** | dataclasses + jsonschema | One schema definition serves API contract, DB DTOs, and LLM structured output. This is the single highest-leverage choice in the stack. |
| DB (MVP) | **SQLite + SQLAlchemy 2.0** | Postgres from day 1 | Zero infra, file-based, perfect for a single-worker student app. Cost: no pgvector, weak concurrency, must migrate before multi-worker. Mitigation: use SQLAlchemy ORM only, no SQLite-specific SQL, so the swap is a URL change. |
| DB (V1) | **Postgres 16 + pgvector** | Keep SQLite; Neo4j | Vectors, JSONB, and graph edges in one store. Cost: needs a hosted instance (Neon/Supabase free tier). |
| Vector store (MVP) | **FAISS `IndexFlatIP`, on disk** | Chroma, Qdrant, Pinecone, Weaviate | At 10k–100k vectors, exact flat search is < 20 ms and needs zero services. Pinecone is a paid dependency for a problem you do not have. Cost: you rebuild the index on restart (acceptable — takes seconds); no metadata filtering (do it in SQL after). |
| Vector store (V1) | **pgvector HNSW** | Qdrant | Collapses two stores into one, survives restarts, filters by SQL. |
| Embeddings | **`BAAI/bge-small-en-v1.5`** (384-d, local, sentence-transformers) | `all-MiniLM-L6-v2`; OpenAI `text-embedding-3-small`; Cohere | Strong on MTEB retrieval for its size, runs on CPU, free, no rate limit, no vendor lock. Cost: ~130 MB model load, ~400 MB RAM — this is the single biggest constraint on free-tier hosting (see §23.4). Fallback if RAM-bound: `all-MiniLM-L6-v2` (90 MB) or switch to a hosted embedding API. |
| Lexical | **`rank_bm25`** (`BM25Okapi`) | Postgres FTS, Elasticsearch | Pure Python, in-memory, 30 lines to wire. Cost: rebuilt per job (fine — candidate pools are ~150 docs). |
| Reranker | **None in MVP.** Cross-encoder `bge-reranker-base` in V1 | Cross-encoder day 1 | You already know cross-encoder reranking from Ask My Docs. Here the candidate pool is 150 abstracts, not 10k chunks — hybrid + MMR is enough, and a cross-encoder doubles cold latency and RAM. Add it in V1 *and measure the nDCG delta* so you can quote a number. |
| LLM | **Claude Haiku 4.5 for per-paper extraction, Claude Sonnet for the 2 narrative calls** | GPT-4o-mini, Gemini Flash, local Llama/Mistral | Extraction is 40 cheap high-volume structured calls (Haiku); narration is 2 low-volume quality-critical calls (Sonnet). Cost: vendor dependency — mitigate with the `LLMClient` abstraction and one alternate provider implemented in Phase 4. Gemini Flash free tier is the recommended zero-cost fallback for development. Local models: do not — quality on strict JSON is poor and your laptop becomes the bottleneck. |
| Structured output | **Tool-use / JSON mode + Pydantic validation + one repair retry** | Free-text parsing, regex | Regex parsing of LLM prose is the #1 source of silent pipeline corruption. |
| Job execution (MVP) | **In-process `asyncio` worker + DB job table** | Celery + Redis, RQ, Temporal | One process, one Docker container, no broker, restartable via job checkpoints. Cost: job dies if the container restarts mid-run — mitigated by stage checkpointing and a `stale job` reaper. |
| Job execution (V1) | **Redis + RQ** | Celery | Simpler than Celery, enough for this. |
| Frontend | **React 18 + Vite + TypeScript** | Next.js, SvelteKit | SPA, no SSR needed (output is cached JSON), fastest dev loop, deploys to Vercel/Netlify static. Cost: no SEO — irrelevant for MVP. |
| Styling | **Tailwind CSS** | CSS modules, MUI | Speed. Cost: verbose className strings. |
| Graph viz | **Cytoscape.js** (`react-cytoscapejs`) | D3 force, react-flow, vis.js | Purpose-built for node-link graphs, has `fcose`/`cola` layouts, handles 300+ nodes, built-in pan/zoom/selection. react-flow is for editable diagrams, not exploration; raw D3 is 3× the work. Cost: imperative API, wrap it carefully in a React component. |
| State/data fetching | **TanStack Query** | Redux, Zustand | Polling, caching, retries, and loading states are the whole frontend problem. |
| Charts (timeline) | **Recharts** | D3 | Good enough for a year-histogram. |
| Testing (BE) | **pytest, pytest-asyncio, respx** (HTTP mocking) | unittest, vcrpy | respx intercepts httpx cleanly; recorded arXiv fixtures make ingestion tests deterministic and offline. |
| Testing (FE) | **Vitest + React Testing Library**, Playwright for one e2e smoke | Jest, Cypress | Vitest shares the Vite config. |
| Lint/format | **ruff + mypy** (BE), **eslint + prettier** (FE) | black+flake8+isort | ruff replaces all three, 100× faster. |
| Containerisation | **Docker + docker compose** | bare venv | Reproducible, and `compose up` is your README's first line. |
| Backend hosting | **Render / Railway / Fly.io** | Vercel functions, AWS | Long-running process with local model weights + disk ≠ serverless. Serverless cold-starting a 130 MB embedding model per request is fatal. Cost: free tiers sleep — accept it, or ₹400/mo for an always-on instance. |
| Frontend hosting | **Vercel / Netlify** (static) | Same box as backend | Free, CDN, instant. |
| CI | **GitHub Actions** | — | Lint + test + build on PR. Never call real LLM or arXiv APIs in CI. |
| Observability | **structlog JSON logs + a `pipeline_runs` table** | Langfuse, Sentry, OpenTelemetry | A DB table of stage timings and token counts gives you 90% of the value for 5% of the work. Add Langfuse in V1 if LLM debugging hurts. |

### 5.2 Stack decisions you should be able to defend verbally

Interviewers will probe these. Prepare a one-liner for each:

1. *Why FAISS flat and not a vector DB?* — 150-to-100k vectors, exact search, zero ops cost; a vector DB solves scale and filtering problems I do not have yet.
2. *Why local embeddings?* — No per-call cost or rate limit on the highest-volume operation; reproducible; the only cost is RAM.
3. *Why two different LLMs?* — 40 high-volume extraction calls are cost-sensitive and schema-constrained (cheap model does this fine); 2 narrative calls are quality-sensitive and cost-irrelevant.
4. *Why not agents?* — See §13; I have a fixed, known task decomposition, so planning at runtime buys nothing and costs determinism.
5. *Why SQLite?* — Single-writer workload, and SQLAlchemy keeps the Postgres migration to a connection-string change.

---

## 6. Database and Data Models

### 6.1 ER diagram

```mermaid
erDiagram
    TOPIC ||--o{ JOB : "triggers"
    TOPIC ||--o{ LANDSCAPE : "has versions"
    JOB ||--o| LANDSCAPE : "produces"
    PAPER ||--o{ PAPER_AUTHOR : ""
    AUTHOR ||--o{ PAPER_AUTHOR : ""
    PAPER ||--o| PAPER_EMBEDDING : ""
    PAPER ||--o{ INSIGHT : "extracted as"
    INSIGHT ||--o{ EVIDENCE_SPAN : "grounded by"
    LANDSCAPE ||--o{ LANDSCAPE_PAPER : "includes"
    PAPER ||--o{ LANDSCAPE_PAPER : ""
    LANDSCAPE ||--o{ THEME : "contains"
    THEME ||--o{ LANDSCAPE_PAPER : "groups"
    CONCEPT ||--o{ GRAPH_EDGE : "endpoint"
    PAPER ||--o{ GRAPH_EDGE : "endpoint"
    LANDSCAPE ||--o{ GRAPH_EDGE : "scoped to"
    LLM_CALL }o--|| JOB : "logged under"
```

### 6.2 Tables

#### `papers` — canonical, topic-independent

| Column | Type | Notes |
|--------|------|-------|
| `id` | TEXT PK | arXiv id without version, e.g. `2005.11401` |
| `latest_version` | INT | |
| `title` | TEXT NOT NULL | |
| `abstract` | TEXT NOT NULL | raw, whitespace-normalised, never truncated in storage |
| `primary_category` | TEXT | `cs.CL` |
| `categories` | JSON | list |
| `published_at` | DATETIME | v1 date |
| `updated_at_source` | DATETIME | |
| `pdf_url` | TEXT | |
| `abs_url` | TEXT | |
| `doi` | TEXT NULL | |
| `comment` | TEXT NULL | often contains venue: "Accepted at NeurIPS 2020" |
| `journal_ref` | TEXT NULL | |
| `citation_count` | INT NULL | from Semantic Scholar, nullable = unknown |
| `citation_fetched_at` | DATETIME NULL | |
| `title_norm` | TEXT | lowercase alnum, for dedupe; INDEX |
| `created_at` / `updated_at` | DATETIME | |

Indexes: `title_norm`, `published_at`, `primary_category`.

#### `authors`, `paper_authors`
`authors(id, name, name_norm)`, `paper_authors(paper_id, author_id, position)` — composite PK.

#### `paper_embeddings`
`paper_id PK/FK`, `model` TEXT, `dim` INT, `vector` BLOB (float32 bytes), `text_hash` TEXT, `created_at`.
Unique on `(paper_id, model)`. `text_hash` lets you detect when an abstract changed and re-embed.

#### `topics`
`id PK`, `slug` UNIQUE, `raw_query` TEXT, `expanded_queries` JSON, `first_seen_at`, `last_built_at`, `build_count`.

#### `jobs`
`id` UUID PK, `topic_id` FK, `status` ENUM(`queued`,`running`,`complete`,`failed`,`cancelled`), `stage` ENUM(`search`,`rank`,`extract`,`graph`,`map`,`done`), `progress` FLOAT 0–1, `stage_detail` JSON (`{papers_found, papers_ranked, papers_read, papers_failed}`), `error_type` TEXT NULL, `error_message` TEXT NULL, `checkpoint` JSON (stage outputs needed to resume), `started_at`, `finished_at`, `cost_inr` FLOAT.

#### `insights` — one per (paper, prompt_version, model)

| Column | Type |
|--------|------|
| `id` PK | |
| `paper_id` FK | |
| `prompt_version` TEXT | e.g. `extract_v3` |
| `model` TEXT | |
| `problem` TEXT | what problem it addresses |
| `method_name` TEXT NULL | named contribution, e.g. "RAG", "FiD" |
| `method_summary` TEXT | 1–2 sentences |
| `contributions` JSON | list[str], ≤ 4 |
| `techniques` JSON | list[str] — normalised later |
| `tasks` JSON | list[str] |
| `datasets` JSON | list[str] |
| `metrics` JSON | list[{name, value, dataset}] nullable |
| `limitations` JSON | list[str] |
| `builds_on` JSON | list[str] — method/paper names claimed as prior work |
| `paper_type` ENUM | `method`\|`survey`\|`benchmark`\|`analysis`\|`application`\|`position` |
| `novelty_claim` TEXT NULL | |
| `confidence` FLOAT | model-reported, 0–1, used only for sorting, never for truth |
| `verified` BOOL | all required spans passed verification |
| `dropped_fields` JSON | list[str] — fields removed by the verifier |
| `input_tokens`/`output_tokens` INT | |
| `created_at` | |

Unique on `(paper_id, prompt_version, model)` → this *is* your LLM cache.

#### `evidence_spans`
`id PK`, `insight_id` FK, `field` TEXT (`contributions[0]`, `method_summary`), `quote` TEXT, `source` ENUM(`abstract`,`title`,`fulltext`), `char_start` INT, `char_end` INT, `match_score` FLOAT.

#### `concepts` — canonical nodes
`id PK`, `canonical_label` TEXT, `label_norm` TEXT UNIQUE, `kind` ENUM(`method`,`technique`,`task`,`dataset`,`problem`,`architecture`), `embedding` BLOB, `mention_count` INT, `first_seen_paper_id` FK NULL.

#### `concept_aliases`
`alias_norm` PK, `concept_id` FK, `source` ENUM(`seed`,`cluster`,`manual`).

#### `graph_edges`
`id PK`, `landscape_id` FK NULL (NULL = global edge), `src_type` ENUM(`paper`,`concept`), `src_id`, `dst_type`, `dst_id`, `relation` ENUM(`USES`,`ADDRESSES`,`EVALUATES_ON`,`INTRODUCES`,`BUILDS_ON`,`IMPROVES`,`CONTRASTS_WITH`,`SURVEYS`), `weight` FLOAT, `insight_id` FK NULL (**provenance — an edge without a source is a bug**), `created_at`.
Unique on `(landscape_id, src_type, src_id, dst_type, dst_id, relation)`.

#### `landscapes`
`id PK`, `topic_id` FK, `version` INT, `status`, `overview_md` TEXT, `coverage` JSON (`{queries, candidates_found, candidates_ranked, papers_read, extraction_failures, date_range}`), `timeline` JSON, `open_problems` JSON, `model` TEXT, `prompt_version` TEXT, `embedding_model` TEXT, `generated_at`, `is_current` BOOL.

#### `themes`
`id PK`, `landscape_id` FK, `rank` INT, `title` TEXT, `description` TEXT, `paper_ids` JSON, `concept_ids` JSON, `centroid` BLOB, `coherence` FLOAT.

#### `landscape_papers`
`landscape_id` FK, `paper_id` FK, `theme_id` FK NULL, `rank` INT, `final_score` FLOAT, `score_breakdown` JSON (`{semantic, lexical, recency, influence, mmr_penalty}`), `role` ENUM(`seminal`,`core`,`recent`,`survey`,`peripheral`). PK `(landscape_id, paper_id)`.

#### `llm_calls` — audit + cost
`id PK`, `job_id` FK NULL, `purpose` TEXT, `model`, `prompt_version`, `input_tokens`, `output_tokens`, `latency_ms`, `cached` BOOL, `status`, `error` TEXT NULL, `created_at`.

### 6.3 Core Pydantic schemas (contract — not implementation)

```text
PaperDTO          : id, title, abstract, authors[], categories[], published_at,
                    updated_at, pdf_url, abs_url, doi?, comment?, journal_ref?
ScoredPaper       : paper: PaperDTO, final_score, breakdown: ScoreBreakdown, rank
ScoreBreakdown    : semantic, lexical, recency, influence, mmr_penalty
EvidenceSpanDTO   : field, quote, source, char_start, char_end, match_score
PaperInsight      : paper_id, problem, method_name?, method_summary, contributions[],
                    techniques[], tasks[], datasets[], metrics[], limitations[],
                    builds_on[], paper_type, novelty_claim?, confidence,
                    evidence: EvidenceSpanDTO[]
GraphNodeDTO      : id, type, label, kind?, size, meta{}
GraphEdgeDTO      : source, target, relation, weight, evidence_insight_id?
ThemeDTO          : id, rank, title, description, paper_ids[], concept_ids[], coherence
LandscapeDTO      : topic, slug, overview_md, themes[], papers: ScoredPaper[],
                    graph{nodes[], edges[]}, timeline[], open_problems[],
                    coverage{}, provenance{model, prompt_version, embedding_model,
                    generated_at}
JobStatusDTO      : job_id, status, stage, progress, stage_detail{}, error?
```

**Rule:** the LLM's output schema is a *strict subset* of `PaperInsight` — the model never fills `paper_id`, offsets, or `verified`. Those are set by your code.

---

## 7. Paper Ingestion Pipeline

### 7.1 Query planning (deterministic, MVP)

Input `"RAG"` → output a list of arXiv query strings.

1. **Normalise**: trim, collapse whitespace, lowercase for slug, keep original for display.
2. **Alias expansion** from a static YAML (`data/topic_aliases.yaml`) you curate — ~50 entries covering the ML topics you care about:
   ```
   rag: ["retrieval augmented generation", "retrieval-augmented generation"]
   rlhf: ["reinforcement learning from human feedback"]
   moe: ["mixture of experts", "sparse mixture-of-experts"]
   ```
3. **Query templates** (arXiv supports `ti:`, `abs:`, `all:`, `cat:`, boolean `AND`/`OR`/`ANDNOT`):
   - Q1 precise: `abs:"<full phrase>"`
   - Q2 scoped: `abs:"<full phrase>" AND (cat:cs.CL OR cat:cs.LG OR cat:cs.AI OR cat:cs.CV)`
   - Q3 acronym: `all:"<acronym>" AND (cat:...)` — only if an acronym alias exists
   - Q4 broad: `all:<tokens joined by AND>`
4. Each query: `max_results=50`, `sortBy=relevance`, plus one extra pass with `sortBy=submittedDate&sortOrder=descending&max_results=25` to guarantee recent coverage (relevance sort is biased toward older, heavily-matched papers).

> **Optional V1 upgrade:** one LLM call for query expansion. Do *not* put this in MVP — it adds a failure mode and latency at the very first stage, and a curated alias file beats it on the 20 topics you will actually demo.

### 7.2 Fetching rules (non-negotiable)

- Endpoint: `https://export.arxiv.org/api/query` (http redirects, doubling each request)
- **≥ 3 seconds between requests**, single connection, no parallelism. Enforce with a module-level async lock + monotonic timestamp, not `sleep(3)` scattered in call sites.
- `User-Agent: research-cartographer/0.1 (mailto:your@email)`.
- Retry on 5xx / timeouts: 3 attempts, exponential backoff 4s → 8s → 16s.
- Treat an empty `<entry>` list as valid (topic may be too narrow) — surface it, don't crash.
- Paginate with `start` only if a single query needs > 100 results (MVP: it does not).
- **Cache raw Atom XML responses to `data/cache/arxiv/{sha256(query)}.xml` with a 24h TTL.** This is what makes local development bearable and CI offline.

### 7.3 Parsing

Use `feedparser` or `xml.etree` against the Atom namespace. Extract per entry:
`id` (strip `http://arxiv.org/abs/` and the `vN` suffix — keep version separately), `title` (collapse newlines), `summary` → abstract, `authors[].name`, `published`, `updated`, `arxiv:primary_category`, all `category` terms, links (`rel=alternate` → abs_url, `title=pdf` → pdf_url), `arxiv:doi`, `arxiv:comment`, `arxiv:journal_ref`.

**Text cleanup (deterministic, tested):** collapse `\n` and multiple spaces; strip LaTeX artifacts (`$...$` kept as-is — do not destroy them, they carry meaning); normalise unicode (NFKC); strip surrounding quotes. Store the cleaned abstract as canonical — evidence offsets refer to *this* string, so it must be stable.

### 7.4 Deduplication

Ordered strategy:
1. Exact `arxiv_id` (version-stripped).
2. Exact `doi` when both present.
3. `title_norm` exact match (lowercase, strip non-alphanumeric, collapse spaces).
4. Fuzzy: `rapidfuzz.token_set_ratio ≥ 95` **and** ≥ 1 shared author surname.

Keep the record with the later `updated` date; merge categories.

### 7.5 Metadata enrichment (Semantic Scholar)

> *Amended 2026-12-05: OpenAlex (CC0, no key) replaces Semantic Scholar as the source of citation counts and references (section 29.3, step A3). Its counts are stored apart from `papers.citation_count` until a ranking evaluation decides whether to use them, because filling that column would switch on the ranker's influence signal (see `docs/PHASE_3_CLOSEOUT.md`). The best-effort, never-fail rule below still applies.*

- Endpoint: batch lookup by arXiv ID (`/graph/v1/paper/batch`, `ids=["ARXIV:2005.11401", ...]`, `fields=citationCount,influentialCitationCount,venue,year`).
- Batches of 100 (respect their limits; unauthenticated is heavily throttled — request a free API key).
- **This stage is best-effort and must never fail the job.** On error, `citation_count` stays NULL and the ranker falls back (§9.4).
- Cache for 7 days.

### 7.6 Persistence

`upsert_papers(papers)` in one transaction: insert-or-update by `id`, insert authors with `name_norm` dedupe, link `paper_authors`. Idempotent — running the same job twice changes nothing.

### 7.7 Stage output

`SearchResult { topic_id, queries_used[], raw_count, unique_count, paper_ids[], warnings[] }` → checkpointed into `jobs.checkpoint`.

---

## 8. Search and Retrieval Architecture

### 8.1 What "semantic search" means here (be precise in your README)

You are **not** doing RAG. You are doing **candidate retrieval + relevance ranking over a per-topic candidate pool**. The corpus is the 100–150 papers arXiv returned for the topic, not a global index. This matters:

- Recall is bounded by arXiv's keyword search, not by your embeddings.
- Your embedding stage's job is **re-ranking and diversification**, not recall.
- Therefore: improving query planning raises the ceiling; improving the ranker raises the floor.

State this honestly in the README. It is also the correct answer when an interviewer asks "why not just use arXiv's own ranking?" — because arXiv ranks by keyword match, and you rank by meaning, influence, recency and diversity jointly.

### 8.2 Two-tier index design

| Tier | What | Lifetime | Used for |
|------|------|----------|----------|
| **Per-job index** | FAISS `IndexFlatIP` over the ~150 candidates for this topic | In-memory, discarded after job | Ranking (Stage 2) |
| **Global index** | FAISS index over *all* papers ever ingested, persisted to `data/index/global.faiss` + `ids.json` | Persistent, rebuilt nightly or incrementally appended | Cross-topic features: "related landscapes", concept similarity, V1 semantic browse |

MVP only strictly needs the per-job tier. Build the global index in Phase 3 anyway — it costs ~40 extra lines and unlocks §19.

### 8.3 Embedding policy

- Embedded text: `f"{title}. {abstract}"`, truncated at the model's 512-token limit (bge truncates gracefully; log when truncation occurs — ~15% of abstracts).
- Query embedding: bge models want an instruction prefix for queries — `"Represent this sentence for searching relevant passages: {topic}"`. **Use it for the query only, never for documents.** Getting this backwards silently degrades retrieval and is a classic bug.
- L2-normalise everything → inner product = cosine.
- Cache: `paper_embeddings` keyed by `(paper_id, model)` with `text_hash`. Never re-embed unchanged text.
- Batch size 32 on CPU.

### 8.4 Lexical channel

BM25Okapi over tokenised `title + abstract` of the candidate pool. Tokenisation: lowercase, split on non-alphanumeric, drop stopwords, keep hyphenated terms both joined and split (`retrieval-augmented` → `retrieval-augmented`, `retrieval`, `augmented`). Query = tokenised topic + all its aliases.

BM25 exists to catch exact-term matches that dense retrieval smears (model names, dataset names, acronyms).

### 8.5 Fusion choice: weighted score, not RRF

You used RRF in Ask My Docs. **Here, use weighted min-max-normalised fusion instead**, because:
- You have four heterogeneous signals, two of which (recency, citations) are *not* rankings from a retriever — RRF is defined over rankings and would throw away magnitude.
- You need an explainable `score_breakdown` in the UI ("this paper ranks high because it's highly cited, not because it's recent").

Be ready to say exactly that if asked why you changed approach between projects.

---

## 9. Paper Ranking Algorithm

### 9.1 Formula

For candidate pool `P` (size ~150), for each paper `p`:

```
final(p) = w_sem · sem(p) + w_lex · lex(p) + w_rec · rec(p) + w_inf · inf(p)

defaults:  w_sem = 0.45   w_lex = 0.20   w_rec = 0.15   w_inf = 0.20   (sum = 1.0)
```

All four components are min-max normalised **within the pool** to [0,1] before weighting (guard: if `max == min`, return 0.5 for all).

### 9.2 Components

**Semantic** — `sem_raw(p) = max over queries q of cosine(embed(q), embed(p))`. Using the max over the expanded query variants, not the mean, avoids penalising a paper that matches one phrasing strongly.

**Lexical** — `lex_raw(p) = BM25(query_tokens, p)`.

**Recency** — exponential decay with a long half-life, because in ML a 2020 paper can still be the most important one:
```
age_years = (now - published_at).days / 365.25
rec_raw(p) = 0.5 ** (age_years / HALF_LIFE),  HALF_LIFE = 3.0 years
```

**Influence** — citations are extremely skewed, so compress and age-adjust:
```
if citation_count is not NULL:
    cpy       = citation_count / max(age_years, 0.5)     # citations per year
    inf_raw   = log1p(cpy)
else:
    inf_raw   = median(inf_raw of papers in pool that have counts)   # neutral fallback
```
Using citations-per-year rather than raw citations stops 2017 papers from permanently dominating a landscape about a 2024 topic.

### 9.3 Diversity: MMR selection

Ranking alone returns 40 near-identical papers on a hot topic. Select the final K greedily:

```
S = {}                            # selected
C = pool sorted by final(p)
S ← argmax final(p)               # take the top paper first
while |S| < K:
    for each p in C \ S:
        redundancy(p) = max over s in S of cosine(emb(p), emb(s))
        mmr(p) = λ · final(p) − (1 − λ) · redundancy(p)
    S ← S ∪ argmax mmr(p)

λ = 0.7,  K = 40
```

Store `mmr_penalty = (1-λ)·redundancy` in `score_breakdown` so the UI can explain selection.

### 9.4 Role assignment (deterministic labels, no LLM)

After selection, tag each paper for the UI:
- `survey` — `paper_type == survey` from extraction, or title matches `/\b(survey|review|overview|systematic)\b/i`
- `seminal` — top 15% by `inf_raw` **and** `age_years ≥ 2`
- `recent` — `age_years ≤ 1`
- `core` — everything else in the top 20
- `peripheral` — ranks 21–40

### 9.5 Tuning protocol

Weights live in `config/ranking.yaml`, not in code. Tune against the gold set (§17.2) by grid search over a small grid (`w_sem ∈ {0.35,0.45,0.55}`, etc., constrained to sum 1.0), optimising nDCG@20. **Record the tuned values and the nDCG before/after in the README** — "hybrid ranking improved nDCG@20 from 0.61 to 0.74 over pure semantic" is a resume line; "I built a hybrid ranker" is not.

### 9.6 Cross-encoder reranking (V1, not MVP)

`bge-reranker-base` over the top 60 by `final()`, blended `0.5·final + 0.5·rerank`. Ship it only after you can measure the delta. If the delta is < 0.02 nDCG, say so publicly and leave it off — that is a stronger signal of engineering judgement than shipping it blindly.

---

## 10. LLM Insight-Extraction Pipeline

### 10.1 Scope and unit of work

**One LLM call per paper.** Input: title + abstract + categories + comment. Output: one `PaperInsight` JSON. 40 calls per new topic; every call cached forever by `(paper_id, prompt_version, model)`.

No chaining, no multi-turn, no self-reflection loops in MVP. One call, one schema, one validator.

### 10.2 The extraction contract

System prompt (`llm/prompts/extract_v1.txt`) enforces:

1. You are given **only** the text below. Use **no** outside knowledge about this paper or its authors.
2. Return **only** JSON matching the given schema. No prose, no markdown fences.
3. Every entry in `contributions`, `techniques`, `datasets`, `tasks`, and `builds_on`, plus `method_summary`, must be accompanied by an `evidence` item containing a **verbatim quote of 5–25 words copied exactly from the supplied text**.
4. If the text does not support a field, return an empty list or `null`. **An empty field is correct; an inferred field is a failure.**
5. Never expand an acronym unless the expansion appears in the text.
6. `confidence` reflects how explicitly the text supports your extraction.

Use the provider's tool-use/JSON mode with the schema attached — do not rely on prompt instructions alone for JSON validity.

### 10.3 Output schema (LLM-facing subset)

```json
{
  "problem": "string",
  "method_name": "string|null",
  "method_summary": "string",
  "contributions": ["string"],
  "techniques": ["string"],
  "tasks": ["string"],
  "datasets": ["string"],
  "metrics": [{"name":"string","value":"string","dataset":"string|null"}],
  "limitations": ["string"],
  "builds_on": ["string"],
  "paper_type": "method|survey|benchmark|analysis|application|position",
  "novelty_claim": "string|null",
  "confidence": 0.0,
  "evidence": [{"field":"string","quote":"string"}]
}
```

Constraints enforced by Pydantic, not by hope: `len(contributions) ≤ 4`, `len(techniques) ≤ 8`, each string ≤ 120 chars, `0 ≤ confidence ≤ 1`.

### 10.4 Validation and repair ladder

```
call LLM
 ├─ JSON parse fails      → strip fences, retry parse → if still fails: 1 repair call
 │                           ("Your output was not valid JSON. Return only JSON.") → else FAIL
 ├─ Pydantic fails        → 1 repair call with the validation error text → else FAIL
 ├─ Span verification     → per-field; unverified fields DROPPED, insight kept,
 │                           dropped_fields recorded, verified=false
 └─ > 50% of fields dropped → mark insight unusable, exclude paper from graph edges
                              (it stays in the ranked list, just without insights)
```

Max 2 total calls per paper. No infinite repair loops — a paper that fails twice is recorded as `extraction_failed` and the job continues. **Partial landscapes are acceptable; stalled jobs are not.**

### 10.5 Span verification algorithm

```
normalise(text): NFKC, lowercase, collapse whitespace, strip punctuation runs
for each evidence item:
    hay  = normalise(abstract + " " + title)
    need = normalise(quote)
    1. exact substring? → offsets from index, match_score = 1.0
    2. else rapidfuzz.partial_ratio(need, hay) ≥ 90 → locate best window via
       fuzz.partial_ratio_alignment, match_score = ratio/100
    3. else → REJECT this evidence item
field is verified iff it has ≥ 1 accepted evidence item
```

Map normalised offsets back to raw-string offsets with an index map built during normalisation — you need raw offsets to highlight text in the UI. (Build the map once per abstract; this is a pure function and gets a unit test with tricky unicode.)

### 10.6 Concurrency, cost and rate limits

- `asyncio.Semaphore(5)` over extraction calls.
- Exponential backoff on 429/529: 1s, 2s, 4s, 8s, with jitter; 4 attempts.
- Hard per-job budget: `MAX_LLM_CALLS_PER_JOB = 60`, `MAX_COST_INR_PER_JOB = 25`. Exceeding it aborts the extraction stage gracefully and produces a landscape from whatever completed, with a coverage warning.
- Log every call to `llm_calls`.

### 10.7 What the LLM is explicitly NOT allowed to do

| Task | Why not the LLM |
|------|-----------------|
| Decide which papers matter | That is the ranker. Deterministic + measurable. |
| Assign papers to themes | That is clustering. The LLM only *names* clusters. |
| Invent `BUILDS_ON` edges between papers | Edges come from extracted `builds_on` strings matched against known method names — an LLM guessing lineage is a hallucination factory. |
| Produce citation counts, dates, author names | All present in metadata. Never ask a model for a fact you already have. |
| Write the overview from its own knowledge | It writes only from the assembled cluster facts you pass it. |

---

## 11. Knowledge Graph Architecture

### 11.1 Node and edge ontology

**Node types:** `Paper`, `Concept` where `Concept.kind ∈ {method, technique, task, dataset, problem, architecture}`.

**Edge types:**

| Relation | From → To | Derived from | Confidence |
|----------|-----------|--------------|-----------|
| `INTRODUCES` | Paper → Concept(method) | `insight.method_name` | high |
| `USES` | Paper → Concept(technique) | `insight.techniques[]` | high |
| `ADDRESSES` | Paper → Concept(problem/task) | `insight.problem`, `tasks[]` | high |
| `EVALUATES_ON` | Paper → Concept(dataset) | `insight.datasets[]` | high |
| `BUILDS_ON` | Paper → Paper \| Concept | `insight.builds_on[]` resolved against known method names / titles | medium |
| `IMPROVES` | Paper → Concept | `builds_on` + a comparative cue in the evidence quote | medium |
| `SURVEYS` | Paper → Concept | `paper_type == survey` + its techniques | high |
| `RELATED_TO` | Concept → Concept | co-occurrence in ≥ 3 papers, PMI-weighted | low (derived) |

Every non-derived edge stores `insight_id`. **An edge with no provenance must fail a test.**

### 11.2 Concept normalisation (this is where the project lives or dies)

Raw extraction yields `"dense retrieval"`, `"Dense Retrieval"`, `"dense passage retrieval"`, `"DPR"`, `"dense retriever"`. Without normalisation your graph is 400 unique nodes of noise. Three-stage, cheap-to-expensive:

1. **String normalisation** — NFKC, lowercase, strip punctuation, singularise trailing plural, strip leading articles, collapse whitespace. Exact match on `label_norm` → existing concept.
2. **Alias table** — `data/concept_aliases.yaml`, seeded with ~150 ML terms you curate by hand (`dpr → dense passage retrieval`, `llm → large language model`, `kv cache → key-value cache`). Grows over time. Deterministic, auditable, instant.
3. **Embedding merge** — embed unmatched labels; for each, find nearest existing concept of the **same `kind`**; if `cosine ≥ 0.86`, merge and record the alias with `source=cluster`; else create a new concept.

Threshold 0.86 is a starting point — validate it on a hand-labelled set of 100 label pairs (Phase 5 test) and record precision/recall of the merge decision. **Never merge across `kind`** — "BERT" the architecture and "BERT-score" the metric must not collapse.

**Pruning before display:** drop concepts with `mention_count < 2` unless they are a `method_name` (a method introduced by exactly one paper is the point). Cap the rendered graph at ~120 nodes by mention count; keep the full graph in the DB.

### 11.3 Storage: relational, not Neo4j

Two tables (`concepts`, `graph_edges`) and recursive CTEs if needed. Reasons:
- Your graph per landscape is ≤ 500 nodes / ≤ 2000 edges. This is a rounding error for SQL.
- Neo4j adds a service, a query language, a hosting cost and an ops burden for zero benefit at this size.
- You get transactional consistency with papers and insights for free.

Revisit only if you implement multi-hop path queries over the *global* graph (V2).

### 11.4 Graph serialisation for the frontend

```json
{
  "nodes": [
    {"id":"paper:2005.11401","type":"paper","label":"Retrieval-Augmented Generation...",
     "year":2020,"size":8.2,"theme_id":2,"role":"seminal"},
    {"id":"concept:42","type":"concept","kind":"method","label":"dense retrieval",
     "size":5.1,"mention_count":11}
  ],
  "edges": [
    {"source":"paper:2005.11401","target":"concept:42","relation":"USES",
     "weight":1.0,"evidence_insight_id":118}
  ]
}
```

`size` = `log1p(mention_count)` for concepts, `log1p(citations_per_year)` for papers. Node colour by theme (papers) / kind (concepts).

---

## 12. Research Landscape Generation

### 12.1 Clustering (deterministic ML)

- Input: L2-normalised embeddings of the selected K=40 papers.
- Algorithm: **agglomerative clustering, cosine metric, average linkage.** Choose `k ∈ [3, 8]` by best silhouette score. (Why not HDBSCAN: it produces a noise cluster and unstable k on 40 points. Why not KMeans: it is fine too — agglomerative is more stable at this size and gives you a dendrogram for free.)
- Compute per cluster: centroid, silhouette (`coherence`), member papers, top-10 concepts by frequency, year range, top-3 papers by `final_score`.
- Reject clusters of size 1 — merge them into their nearest neighbour cluster. A "theme" with one paper is not a theme.

### 12.2 Theme labelling (LLM, tightly boxed)

**One call for all clusters**, so the model can differentiate themes from each other. Input is a compact fact sheet — no abstracts, no outside context:

```
CLUSTER 1  (11 papers, 2019–2024)
  top concepts: dense retrieval(9), passage reranking(6), BM25 hybrid(5)
  representative papers:
    - "Dense Passage Retrieval for Open-Domain QA" (2020) — introduces DPR; dual-encoder...
    - ...
CLUSTER 2 ...
```

Output per cluster: `title` (≤ 6 words), `description` (≤ 2 sentences), `distinguishes_from` (optional one clause). Constraint in the prompt: *use only the concepts and paper titles listed; do not introduce any term not present above.*

Post-validate: every content word in the title must appear in the cluster's concept list or a member title (allow a small stoplist of connectives). On violation → one retry → else fall back to a deterministic label built from the top-2 concepts (`"Dense Retrieval & Passage Reranking"`). The deterministic fallback must exist and must be tested.

### 12.3 Overview narrative (LLM, cited)

One call. Input: topic, theme titles + descriptions, the 8 highest-ranked papers with `method_name` + one-line summary + year, the year histogram, and the top cross-theme concepts.

Output: 3–5 short paragraphs in Markdown covering:
1. What the field is about and what problem it solves
2. The main lines of work (one sentence per theme, in order)
3. How they relate / where the field moved over time
4. What is still open

**Hard requirement:** every factual sentence ends with a citation marker `[arXiv:2005.11401]`, drawn only from the supplied paper list. Post-process: parse all markers, assert each is in the allowed set, strip any sentence with an invalid marker, and log it. If > 20% of sentences are stripped, fall back to a template-generated overview.

### 12.4 Timeline

Pure code. Bucket selected papers by publication year → `[{year, count, top_paper_ids[], new_concepts[]}]`, where `new_concepts` = concepts whose `first_seen_paper_id` falls in that year within this landscape. Renders as a bar chart with annotations. No LLM.

### 12.5 Open problems

Aggregate `insight.limitations[]` across papers → normalise → cluster by embedding (cos ≥ 0.82) → rank by frequency → take top 5, each with the paper ids that raised it. **These are extracted and cited, never generated.** This is one of the most genuinely useful outputs in the product and it costs zero extra LLM calls.

### 12.6 Coverage statement (trust surface)

Rendered verbatim at the bottom of every landscape:

> Searched arXiv with 4 queries; found 128 unique papers; ranked all 128; read and extracted insights from the top 40 (2 extraction failures); papers span 2017–2026. Generated 2026-09-18 with claude-haiku-4.5 / extract_v1 / bge-small-en-v1.5. This map reflects arXiv only and excludes work published elsewhere.

### 12.7 Assembly

`LandscapeAssembler` composes `LandscapeDTO`, persists `landscapes`, `themes`, `landscape_papers`, `graph_edges (landscape-scoped)` in one transaction, marks the previous version `is_current = false`.

---

## 13. Agent vs Deterministic-Service Architecture

### 13.1 The honest classification

Your four "steps" are **a fixed pipeline, not an agent**. Say so in the README and in interviews; claiming otherwise is the kind of thing a good interviewer catches in 30 seconds.

| Stage | Execution class | Justification |
|-------|-----------------|---------------|
| Topic normalisation, query planning | **Deterministic code** | Fixed template + curated alias file. A model adds variance, latency and failure for no measurable recall gain at this scale. |
| arXiv fetch, parse, dedupe, persist | **Deterministic code** | I/O and string logic. |
| Embedding | **ML model (encoder)** | Not generative, not an agent. Frozen weights, deterministic output. |
| BM25, score fusion, MMR, role tagging | **Deterministic code** | Explicit formula, unit-testable, tunable. |
| Insight extraction | **LLM call** (single-shot, schema-constrained) | Open-ended reading comprehension over free text — genuinely needs a language model. |
| Span verification, schema validation | **Deterministic code** | Verification must never be done by the thing being verified. |
| Concept normalisation | **Deterministic + ML (embedding similarity)** | Alias table first, embeddings second. No LLM. |
| Clustering | **ML (unsupervised)** | |
| Theme labelling, overview narrative | **LLM call** (2 calls, constrained input, validated output) | Natural-language synthesis. |
| Timeline, open problems, coverage | **Deterministic code** | Aggregation over extracted facts. |
| Orchestration | **Deterministic state machine** | Fixed DAG, checkpointed. |

**Total LLM calls per new topic: 40 + 1 + 1 = 42.** Total autonomous agents: **0**.

### 13.2 What an agent would mean, and when it is justified

An agent = a loop where an LLM *chooses the next action from a tool set based on observed results*, with no fixed script. That is worth it only when the task decomposition is unknown at design time. Yours is known.

**The one defensible agentic feature, for V2 only** — a *Gap-Filling Researcher*:

```
loop (max 3 iterations, hard budget):
    observe: current landscape coverage — themes with < 3 papers, concepts
             mentioned but never introduced, year gaps
    decide:  which follow-up arXiv query would close the biggest gap
    act:     run search → rank → extract on the new candidates
    stop when: no gap above threshold, or budget exhausted
```

Ship this *only after* the deterministic pipeline is measurably good, and gate it behind an A/B: does the agentic version raise recall@30 on the gold set? If it does not, do not ship it. That experiment — "I tried an agent, measured it, and it added 6% recall for 3× cost, so I made it opt-in" — is worth far more in an interview than an agent you never evaluated.

### 13.3 Boundary rule to enforce in code

> Every LLM call site must be inside `extraction/` or `landscape/labeller.py` / `landscape/narrator.py`. A lint check (or a simple grep test in CI) asserts that `LLMClient` is not imported anywhere else. This keeps the blast radius of non-determinism visible and small.

---

## 14. Backend / API Design

### 14.1 Endpoints

| Method | Path | Purpose | Request | Response |
|--------|------|---------|---------|----------|
| `POST` | `/api/landscapes` | Create or fetch a landscape for a topic | `{topic: str, force_refresh?: bool}` | `202 {job_id, slug}` or `200 {slug, landscape_id, cached: true}` |
| `GET` | `/api/jobs/{job_id}` | Poll job status | — | `JobStatusDTO` |
| `GET` | `/api/landscapes/{slug}` | Full landscape | `?version=n` | `LandscapeDTO` |
| `GET` | `/api/landscapes/{slug}/graph` | Graph only (lazy load) | `?max_nodes=120&kinds=method,dataset` | `{nodes, edges}` |
| `GET` | `/api/landscapes/{slug}/papers` | Ranked papers | `?theme_id&role&limit&offset` | `ScoredPaper[]` |
| `GET` | `/api/papers/{arxiv_id}` | Paper + its insight + evidence spans | — | `{paper, insight, evidence[]}` |
| `GET` | `/api/topics` | Recently built landscapes (homepage) | `?limit=20` | `[{slug, topic, generated_at, paper_count}]` |
| `GET` | `/api/health` | Liveness + model/index readiness | — | `{status, db, index, embedder, version}` |
| `DELETE` | `/api/jobs/{job_id}` | Cancel a running job | — | `204` |

### 14.2 Conventions

- All responses are Pydantic models → OpenAPI schema is generated → frontend types are generated from it (`openapi-typescript`). **Do not hand-write TS interfaces.**
- Errors: RFC 7807-ish `{type, title, status, detail, instance}`. Distinguish `TOPIC_TOO_BROAD`, `NO_PAPERS_FOUND`, `UPSTREAM_ARXIV_ERROR`, `LLM_BUDGET_EXCEEDED`, `EXTRACTION_MOSTLY_FAILED`.
- `POST /api/landscapes` is idempotent on `slug` unless `force_refresh` — concurrent requests for the same topic join the existing job rather than starting a second one (enforce with a unique partial index on `(topic_id)` where `status IN ('queued','running')`).
- Rate limit: 10 landscape creations / hour / IP (`slowapi`). This is your cost circuit-breaker.
- CORS restricted to the deployed frontend origin + localhost.
- Polling, not WebSockets, in MVP. 2s interval, `Retry-After` header respected. WebSockets are a V1 nicety.

### 14.3 Job lifecycle and resumability

`jobs.checkpoint` stores each completed stage's output ids:
```json
{"search": {"paper_ids": [...]},
 "rank":   {"selected": [{"paper_id": "...", "score": 0.81}]},
 "extract":{"insight_ids": [...], "failed": [...]},
 "graph":  {"edge_count": 412}}
```
On worker startup, any job in `running` with `started_at` older than 20 min is marked `failed` (reaper) or, if `RESUME_JOBS=true`, resumed from `stage`. Because extraction results are cached in `insights`, a resumed job costs nothing for already-read papers.

### 14.4 Configuration

Single `Settings` object (`pydantic-settings`) from env: `DATABASE_URL`, `LLM_PROVIDER`, `ANTHROPIC_API_KEY`, `EXTRACTION_MODEL`, `NARRATIVE_MODEL`, `EMBEDDING_MODEL`, `S2_API_KEY`, `MAX_CANDIDATES`, `TOP_K`, `MMR_LAMBDA`, `MAX_COST_INR_PER_JOB`, `CACHE_TTL_DAYS`, `ALLOWED_ORIGINS`, `LOG_LEVEL`. Ranking weights live in `config/ranking.yaml` (hot-reloadable, tunable without a deploy).

---

## 15. Frontend Architecture

### 15.1 Screens

1. **Home / Search** — one input, example topics as chips, list of recently built landscapes.
2. **Building** — stage stepper (Search → Rank → Read → Map) with live counts, elapsed time, and an honest "this takes 2–5 minutes" note. Show papers found as they arrive; a blank spinner for 4 minutes loses every user.
3. **Landscape** — the product. Layout:
   ```
   ┌────────────────────────────────────────────────────────────┐
   │ Topic title            [Refresh] [Export]   coverage badge │
   ├──────────────┬─────────────────────────────────────────────┤
   │ Overview     │                                             │
   │ (cited md)   │          GRAPH CANVAS (Cytoscape)           │
   │              │     papers ● concepts ◆  colour = theme     │
   │ Themes 1..n  │                                             │
   │ (accordion)  │  [filters: node type, year range, theme]    │
   │              │                                             │
   ├──────────────┴─────────────────────────────────────────────┤
   │ Timeline (year histogram, annotated)                       │
   ├────────────────────────────────────────────────────────────┤
   │ Papers table — rank, title, year, role, score breakdown ▸   │
   └────────────────────────────────────────────────────────────┘
   ```
4. **Paper detail drawer** — slides over the graph on node click: title, authors, year, abstract with **evidence spans highlighted**, extracted insight fields, links to arXiv, and the list of graph edges this paper contributed.

### 15.2 Structure

```
src/
  api/          generated types + typed fetch client + query hooks
  components/   ui/ (Button, Badge, Skeleton…), graph/, landscape/, paper/
  features/
    search/     SearchPage, TopicInput, ExampleChips
    building/   BuildingPage, StageStepper, useJobPolling
    landscape/  LandscapePage, OverviewPanel, ThemeList, TimelineChart, PaperTable
    paper/      PaperDrawer, EvidenceHighlighter, InsightFields
  lib/          slugify, formatters, colour scales, cytoscape config
  routes.tsx
```

### 15.3 Key frontend decisions

- **Graph component is the hard part. Isolate it.** `<ResearchGraph nodes edges onNodeClick selectedId />` — a single React component wrapping a Cytoscape instance in a ref, with `useEffect` diffing elements. Never re-create the instance on every render. Layout: `fcose` (or `cola`), run once on data change, then freeze; re-running layout on every interaction causes the nodes-jumping-around effect that makes graph UIs feel broken.
- **Performance guard:** if `nodes.length > 150`, render only papers + top concepts, with a "show all concepts" toggle.
- **Evidence highlighting** is a pure function: given abstract text + spans `[{start,end,field}]`, emit React nodes. Unit-test it with overlapping and adjacent spans.
- **Polling** via TanStack Query `refetchInterval: (data) => data?.status === 'complete' ? false : 2000`, with a 10-minute ceiling then an error state.
- **Empty and failure states are first-class**: no papers found, extraction mostly failed (show the ranked list without insights), job failed (show error + retry). Design these in Phase 8, not as an afterthought.
- **Accessibility:** the graph must have a non-graph equivalent — the theme accordion + paper table *is* that equivalent. Keyboard focus, aria labels on controls, contrast-checked theme colours.
- Mobile: graph collapses to theme cards + paper list. Do not attempt a usable force graph on a 380px viewport.

---

## 16. Evidence and Hallucination Prevention

This is the feature. Treat it as a layered defence, and make each layer independently testable.

| Layer | Mechanism | Failure it prevents |
|-------|-----------|---------------------|
| **L1 Input isolation** | The model sees only the supplied paper text; prompt forbids outside knowledge | Recalling a half-remembered version of a famous paper |
| **L2 Schema constraint** | Tool-use JSON mode + Pydantic, strict types, length caps | Free-form rambling, invented field names |
| **L3 Mandatory evidence** | Every substantive field requires a verbatim quote | Plausible-sounding but unsupported claims |
| **L4 Span verification** | Deterministic fuzzy match back into the source text; unverified → dropped | Quotes the model paraphrased or invented |
| **L5 Provenance on edges** | Every graph edge carries `insight_id`; edges without one are rejected at insert | Silent structural hallucination in the graph |
| **L6 Closed-vocabulary narration** | Theme labels and overview may use only supplied concepts/titles; violations stripped | Model introducing papers or terms not in the landscape |
| **L7 Citation validation** | All `[arXiv:id]` markers checked against the allowed set; invalid sentences removed | Fabricated citations — the most damaging failure mode |
| **L8 Deterministic fallbacks** | Template theme labels and template overview when validation fails | A broken LLM call breaking the whole product |
| **L9 Coverage disclosure** | Explicit statement of what was and wasn't searched/read | Implying completeness the system doesn't have |
| **L10 UI traceability** | Hover a claim → see the quote; click a paper → see highlighted abstract; every card links to arXiv | Users trusting output they cannot check |

### 16.1 Metrics to instrument from day one

- `groundedness_rate` = verified fields / total fields — target ≥ 0.95
- `field_drop_rate` per field name — reveals which prompt slots are weak
- `citation_validity_rate` in narration — target 1.00
- `extraction_failure_rate` — target ≤ 0.05
- `label_vocabulary_violation_rate` — target ≤ 0.10 (retry absorbs the rest)

Store these per landscape in `landscapes.coverage` and show `groundedness_rate` in the UI badge. A visible number is a strong trust signal and a strong demo moment.

### 16.2 The rule that governs everything

> **If a claim cannot be traced to a span of text in a paper we actually fetched, it does not appear in the product.**
> Drop it, don't soften it. Missing information is a known limitation; wrong information is a broken product.

*Scope, amended 2026-12-05 (section 29):*

- This rule governs every claim **about a paper**. That covers Research text, the map, the overview and the Inspector.
- Course **Teaching** text is a labelled exception for established fundamentals. It extends the B0 exception in Appendix A. It may not name a paper or report a finding.
- It is held to its own checks (section 29.2): reference support where a passage is found, the label "Teaching · standard" where none is, computed numbers, and no copied wording.

---

## 17. Evaluation Strategy

### 17.1 What gets evaluated

| Stage | Metric | Method | Target |
|-------|--------|--------|--------|
| Search | recall@150 of gold seed papers | 5 gold topics × 10 hand-picked must-include papers | ≥ 0.80 |
| Rank | nDCG@20, recall@40, MRR | graded relevance labels (0–3) on ~60 papers/topic | nDCG ≥ 0.70 |
| Rank | intra-list diversity (mean pairwise cosine) | computed | ≤ 0.75 |
| Extraction | field-level precision/recall | 30 gold papers annotated by you | ≥ 0.85 P |
| Extraction | groundedness rate | automatic (verifier) | ≥ 0.95 |
| Concepts | merge precision / recall | 100 hand-labelled label pairs | P ≥ 0.90 |
| Clustering | silhouette; human "do these themes make sense?" 1–5 | | ≥ 0.20; ≥ 4 |
| Narrative | citation validity; factual consistency | automatic; 20 sampled sentences manually checked | 1.00; ≥ 0.90 |
| System | latency p50/p95, cost per landscape, failure rate | pipeline logs | §1.5 |

### 17.2 Building the gold set (do this in Phase 3, before you need it)

Pick 5 topics you genuinely know: `retrieval augmented generation`, `parameter efficient fine-tuning`, `diffusion models`, `mixture of experts`, `mechanistic interpretability`.

For each, write `eval/gold/{slug}.yaml`:
```yaml
topic: retrieval augmented generation
must_include:            # papers any good landscape must surface
  - 2005.11401           # RAG
  - 2004.04906           # DPR
  - ...
relevance:               # graded, for nDCG
  2005.11401: 3
  2301.12345: 1
expected_themes:         # loose, for human eval
  - dense retrieval
  - retrieval + generation architectures
  - evaluation of RAG
```

For extraction: `eval/gold/insights/{arxiv_id}.yaml` with hand-written expected `method_name`, `contributions`, `datasets`, `tasks`. 30 papers × ~6 min each ≈ 3 hours of work. **Do it. It is the difference between "I built a pipeline" and "I built a pipeline and here are its numbers."**

### 17.3 Harness

`eval/run_eval.py --suite retrieval|extraction|full --report eval/reports/{date}.json`, plus a Markdown report with a before/after table. Every ranking-weight or prompt change is accompanied by a report diff. Keep reports in git — the trend line is a portfolio artifact.

### 17.4 LLM-as-judge

Use it only for the narrative quality check, with the rubric spelled out and the judge given the source facts. Never for extraction correctness — you have gold labels, use them. Report human agreement on 20 samples before trusting the judge at all.

### 17.5 CI gates

CI runs the **offline** suites (extraction against cached LLM responses, ranking against cached embeddings, span verifier unit tests). A PR that drops nDCG@20 or groundedness below threshold fails. Full live eval runs manually before a release tag.

---

## 18. MVP Scope

### 18.1 In scope

- Single-user, no auth
- One topic in → one cached landscape out
- arXiv metadata only (title + abstract), 150 candidates → 40 read
- Local embeddings, FAISS flat, BM25, hybrid ranking + MMR
- 42 LLM calls per topic, schema-validated, span-verified
- Concept graph with alias + embedding normalisation
- Agglomerative clustering, LLM-labelled themes, cited overview, timeline, open problems
- React SPA: search → progress → landscape (graph + themes + timeline + paper table + evidence drawer)
- SQLite, in-process worker, Docker compose, deployed backend + static frontend
- Eval harness with a 5-topic gold set and a published metrics table

### 18.2 Out of scope (and a one-line reason each, for your README)

| Excluded | Reason |
|----------|--------|
| PDF full text | 5× the tokens and a whole parsing subsystem for a marginal MVP gain |
| Real citation graph edges | Needs S2 reference expansion + rate-limit engineering; enrichment only for now |
| User accounts | Nothing to protect yet |
| Multi-source (PubMed, ACL, S2 search) | arXiv covers ML; adding sources multiplies the dedupe problem |
| Conversational Q&A | Different product; that's Ask My Docs |
| Autonomous agents | §13 |
| Neo4j / managed vector DB | §5.1 |
| WebSockets | Polling is 15 lines |
| Cross-encoder reranking | V1, gated on a measured delta |

### 18.3 Realistic effort (student, ~12–15 h/week)

| Phase | Weeks |
|-------|-------|
| 0 Foundations | 0.5 |
| 1 Ingestion | 1 |
| 2 Storage | 0.5 |
| 3 Embedding + ranking | 1.5 |
| 4 Extraction | 1.5 |
| 5 Graph | 1 |
| 6 Landscape | 1.5 |
| 7 API + orchestration | 1 |
| 8 Frontend | 2 |
| 9 Evaluation | 1 |
| 10 Deploy | 0.5 |
| **Total to deployed MVP** | **≈ 12 weeks** |

Cut to 8 weeks by: skipping the global FAISS index, shipping 3 gold topics instead of 5, using a simpler graph layout. Do not cut span verification or the eval harness — those are the project.

---

## 19. V1 and Future Features

**V1 (next 2 months after MVP)**
1. Full-text ingestion: PDF → sections (GROBID or `pymupdf` + heuristics) → section-aware extraction (Method, Results, Limitations separately). Biggest quality jump available. *(Superseded 2026-12-05 by section 29: arXiv HTML first, in step A3; a PDF fallback later, with its own approval.)*
2. Cross-encoder reranking with a measured nDCG delta.
3. Real `CITES` edges from Semantic Scholar references, restricted to papers inside the landscape. *(Partly superseded 2026-12-05 by section 29: OpenAlex references are stored in A3 to find foundations. No graph edge is built from them yet.)*
4. **Reading path**: topological order over `BUILDS_ON` + citation edges, 8 papers, with a one-line "read this because" per step.
5. Landscape refresh + diff view ("4 new papers, 1 new theme since 12 Aug").
6. Markdown / PDF export.
7. Postgres + pgvector migration; RQ worker.
8. Langfuse tracing for LLM calls.

**V2 (ambitious, only with V1 measured)**
9. Gap-filling agentic loop (§13.2), opt-in, A/B'd against the deterministic pipeline.
10. Multi-source ingestion (Semantic Scholar search, ACL Anthology, OpenReview).
11. Cross-landscape global concept graph + "topics related to this one". *(Brought forward 2026-12-05 by section 29 as the course concept library with prerequisite edges, step A4.)*
12. Author/lab view — who drives which theme.
13. Personalised landscape ("I know transformers, skip the basics") — user-supplied known-concepts filter. *(Brought forward 2026-12-05 by section 29: the course's "known concepts" control, step A6.)*
14. Public shareable landscape URLs with OG images; a small gallery of pre-built landscapes as the homepage.

**Explicitly rejected forever:** generating summaries without source papers; letting an LLM assign citation counts or dates; auto-posting content anywhere. *(Clarified 2026-12-05: course Teaching text (section 29) explains established fundamentals. It is not a summary of papers: it may not name a paper or report a finding, and anything it says about a paper must be a span-verified Research claim.)*

---

## 20. Phased Implementation Roadmap

> Format per phase: **Objective · Dependencies · Files to build · APIs/models · Tests · Expected output · Definition of done.**

---

### Phase 0 — Foundations

**Objective.** A runnable, linted, tested, containerised empty skeleton with config and logging, so no later phase spends time on plumbing.

**Dependencies.** None.

**Files to build.**
```
README.md, .gitignore, .env.example, LICENSE
pyproject.toml                      (ruff, mypy, pytest config; deps)
docker-compose.yml, Dockerfile
Makefile                            (setup, run, test, lint, eval, fmt)
backend/app/__init__.py
backend/app/config.py               Settings (pydantic-settings)
backend/app/logging_conf.py         structlog JSON, job_id context var
backend/app/main.py                 FastAPI app, /api/health, CORS
backend/app/api/routers/health.py
backend/tests/conftest.py
backend/tests/test_health.py
.github/workflows/ci.yml            ruff + mypy + pytest
config/ranking.yaml                 weights (placeholder)
data/.gitkeep, data/cache/.gitkeep
```

**APIs/data models.** `GET /api/health` → `{status, version, db: "unchecked", index: "unchecked"}`. `Settings` with every env var from §14.4 and sane defaults.

**Tests.** `test_health` returns 200 and the version; `test_settings_loads_from_env`; CI green on a clean clone.

**Expected output.** `make setup && make run` serves `/docs`; `make test` passes; `docker compose up` works.

**Definition of done.** Clean clone → `docker compose up` → `/api/health` returns 200. CI green. No TODOs in config. `README` has a one-paragraph vision + run instructions.

---

### Phase 1 — arXiv Ingestion

**Objective.** Given a topic string, reliably obtain a deduplicated list of `PaperDTO`s, politely and offline-testably.

**Dependencies.** Phase 0.

**Files to build.**
```
backend/app/core/topic.py               normalise, slugify, expand aliases, build queries
backend/app/ingestion/arxiv_client.py   rate-limited async client + Atom parser
backend/app/ingestion/models.py         PaperDTO, AuthorDTO, SearchResult
backend/app/ingestion/dedupe.py         dedupe strategy ladder
backend/app/ingestion/text_clean.py     normalise_abstract (canonical form)
backend/app/ingestion/cache.py          on-disk raw response cache w/ TTL
data/topic_aliases.yaml                 ~50 curated entries
backend/tests/fixtures/arxiv_rag.xml    recorded response (real, committed)
backend/tests/fixtures/arxiv_empty.xml
backend/tests/fixtures/arxiv_malformed.xml
backend/tests/test_topic.py
backend/tests/test_arxiv_client.py
backend/tests/test_dedupe.py
backend/tests/test_text_clean.py
scripts/fetch_fixture.py                regenerate fixtures manually
```

**APIs/data models.** `PaperDTO`, `SearchResult`. No HTTP endpoint yet. Internal: `async search_papers(topic: str, max_results: int) -> SearchResult`.

**Tests.**
- Query builder: `"RAG"` → expected 3–4 query strings, deterministic and snapshot-tested.
- Parser against the recorded fixture: 50 entries, correct ids/dates/categories; version stripped from id; pdf/abs links correct.
- Malformed XML → raises a typed `ArxivParseError`, not a bare exception.
- Empty result → `SearchResult` with `unique_count == 0` and a warning, no exception.
- Rate limiter: two consecutive calls are ≥ 3 s apart (fake clock, not real sleeping).
- Retry: 500 then 200 → succeeds; three 500s → typed error.
- Dedupe: same paper with `v1`/`v2` ids collapses; near-identical titles with a shared author collapse; same title with disjoint authors does **not**.
- Unicode/LaTeX abstracts survive cleaning; cleaning is idempotent (`clean(clean(x)) == clean(x)`).

**Expected output.** `python -m scripts.search_demo "retrieval augmented generation"` prints ~120 unique papers with titles and years, in ≤ 25 s, with zero requests when the cache is warm.

**Definition of done.** All tests pass offline (no network in the test suite). Rate limiting provably enforced. A manual live run against arXiv for 3 different topics returns sensible results with no HTTP errors.

---

### Phase 2 — Storage Layer

**Objective.** Durable, idempotent persistence for papers, authors, topics and jobs.

**Dependencies.** Phase 1 (`PaperDTO` shape).

**Files to build.**
```
backend/app/storage/db.py              engine, session factory, get_session dep
backend/app/storage/models.py          SQLAlchemy models for ALL tables in §6.2
backend/app/storage/repositories.py    PaperRepository, TopicRepository, JobRepository
backend/app/storage/migrations/        alembic env + initial revision
backend/tests/test_repositories.py
backend/tests/factories.py             test data builders
```

**APIs/data models.** All tables from §6.2 — create them all now even though later phases fill them; schema churn mid-project is expensive. `PaperRepository.upsert_many`, `.get_by_ids`, `.search_by_title_norm`; `JobRepository.create/advance_stage/fail/complete/find_active_for_topic`.

**Tests.**
- Upsert is idempotent: insert 100 twice → 100 rows, `updated_at` changes, `created_at` doesn't.
- Author dedupe: two papers sharing an author → one `authors` row, two `paper_authors`.
- Job state machine: illegal transition (`complete → running`) raises.
- `find_active_for_topic` prevents a duplicate concurrent job.
- Alembic: `upgrade head` then `downgrade base` runs clean.
- All tests use a temp SQLite file, fresh per test (fixture).

**Expected output.** `make ingest TOPIC="rag"` fetches and persists; a second run adds zero rows.

**Definition of done.** Schema matches §6.2 exactly. All repository methods tested. Alembic migration committed. No raw SQL strings outside migrations.

---

### Phase 3 — Embeddings, Indexing and Ranking

**Objective.** Turn a candidate pool into a ranked, diversified, explainable top-K.

**Dependencies.** Phase 2.

**Files to build.**
```
backend/app/ml/embedder.py             singleton model, batch encode, cache, query prefix
backend/app/ml/vector_index.py         FAISS build/save/load/search, id mapping
backend/app/ml/bm25.py                 tokeniser + BM25 wrapper
backend/app/ranking/scoring.py         minmax, recency decay, influence transform
backend/app/ranking/ranker.py          fusion + MMR + role assignment
backend/app/ranking/models.py          ScoredPaper, ScoreBreakdown
config/ranking.yaml                    weights, HALF_LIFE, MMR_LAMBDA, TOP_K
eval/gold/*.yaml                       5 gold topics (build them NOW)
eval/metrics.py                        ndcg_at_k, recall_at_k, mrr, diversity
eval/run_eval.py                       --suite retrieval
backend/tests/test_embedder.py
backend/tests/test_vector_index.py
backend/tests/test_scoring.py
backend/tests/test_ranker.py
```

**APIs/data models.** `Embedder.encode(texts, is_query=False) -> np.ndarray`; `VectorIndex.search(vec, k)`; `Ranker.rank(query_variants, papers) -> list[ScoredPaper]`. Persists to `paper_embeddings` and `landscape_papers.score_breakdown`.

**Tests.**
- Embeddings are L2-normalised; identical text → identical vector; cache hit avoids re-encode (assert on a spy).
- Query prefix applied only when `is_query=True`.
- FAISS round-trip: build → save → load → same top-5 for a probe vector.
- `minmax` with all-equal input returns 0.5 everywhere (no NaN) — the classic crash.
- Recency: a paper exactly `HALF_LIFE` old scores 0.5.
- Influence: `citation_count=None` gets the pool median, not 0.
- MMR: given two identical embeddings, the second is not selected before a dissimilar lower-scored paper (λ=0.7).
- Ranker determinism: same input → same order, twice.
- Eval: `run_eval --suite retrieval` produces nDCG@20 on ≥ 3 gold topics.

**Expected output.** `make rank TOPIC="rag"` prints top-40 with a score breakdown table. A metrics report at `eval/reports/`.

**Definition of done.** nDCG@20 ≥ 0.65 on the gold set with default weights (≥ 0.70 after tuning). Intra-list diversity ≤ 0.75. Weights tuned via grid search and the before/after recorded in `eval/reports/`. Ranking runs in ≤ 5 s for 150 papers on CPU.

---

### Phase 4 — LLM Insight Extraction

**Objective.** Convert the top-K papers into validated, span-grounded `PaperInsight` records.

**Dependencies.** Phase 3.

**Files to build.**
```
backend/app/llm/client.py              provider-agnostic: complete_json(), retries,
                                       token accounting, llm_calls logging, cache
backend/app/llm/providers/anthropic.py
backend/app/llm/providers/gemini.py    (fallback / free-tier dev)
backend/app/llm/prompts/extract_v1.txt
backend/app/llm/prompts/registry.py    PROMPT_VERSION constants, loader
backend/app/extraction/schemas.py      LLM-facing Pydantic schema + PaperInsight
backend/app/extraction/extractor.py    one paper → insight, repair ladder
backend/app/extraction/verifier.py     span location + offset mapping
backend/app/extraction/runner.py       concurrency, budget, failure accounting
backend/tests/fixtures/llm/*.json      recorded responses: good, bad-json,
                                       schema-violation, hallucinated-quote
backend/tests/test_extractor.py
backend/tests/test_verifier.py
backend/tests/test_llm_client.py
eval/gold/insights/*.yaml              30 hand-annotated papers
eval/run_eval.py                       --suite extraction
```

**APIs/data models.** `PaperInsight`, `EvidenceSpanDTO`; tables `insights`, `evidence_spans`, `llm_calls`.

**Tests.**
- Happy path: fixture response → valid `PaperInsight`, all spans verified, persisted.
- Bad JSON → one repair call → success (assert exactly 2 calls, not 3).
- Schema violation (`contributions` has 9 items) → repair → success or typed failure.
- **Hallucinated quote** (quote not in the abstract) → that field dropped, `verified=false`, `dropped_fields` records it, insight still persisted. This is the single most important test in the repo.
- Verifier: exact match; whitespace/case variation; unicode dash variation; paraphrase → rejected; offsets map back to the *raw* abstract and slicing it yields the expected text.
- Cache: same `(paper_id, prompt_version, model)` → zero LLM calls on the second run.
- Budget: `MAX_LLM_CALLS_PER_JOB` exceeded → stops cleanly, partial results returned.
- Concurrency: 40 papers with a semaphore of 5 → never more than 5 in flight (spy on the client).
- **No test calls a real LLM API.**

**Expected output.** `make extract TOPIC="rag"` reads 40 papers in ≤ 90 s, prints a table of `method_name`, contribution count, groundedness; cost printed in ₹.

**Definition of done.** Groundedness ≥ 0.95 and field precision ≥ 0.85 against the 30 gold insights. Extraction failure rate ≤ 5%. Cost per topic ≤ ₹15, measured and logged. Re-running a topic makes zero LLM calls.

---

### Phase 5 — Knowledge Graph

**Objective.** Turn insights into a clean, normalised, provenance-carrying graph.

**Dependencies.** Phase 4.

**Files to build.**
```
backend/app/graph/normalise.py         string normalisation rules
backend/app/graph/concepts.py          alias table → embedding merge → canonical concept
backend/app/graph/builder.py           insights → nodes + typed edges
backend/app/graph/serialise.py         graph → frontend JSON, pruning, sizing
data/concept_aliases.yaml              ~150 curated ML aliases
eval/gold/concept_pairs.yaml           100 labelled merge/no-merge pairs
backend/tests/test_normalise.py
backend/tests/test_concepts.py
backend/tests/test_graph_builder.py
```

**APIs/data models.** `concepts`, `concept_aliases`, `graph_edges`; `GraphNodeDTO`, `GraphEdgeDTO`.

**Tests.**
- Normalisation: `"Dense Retrieval"`, `"dense retrievals"`, `"dense-retrieval"` → same `label_norm`.
- Alias table wins over embedding merge (deterministic first).
- Embedding merge respects the threshold and **never merges across `kind`** (explicit test with "BERT" method vs "BERTScore" metric).
- Every emitted edge has a non-null `insight_id` (property test over a synthetic insight set).
- Edge dedupe: the same relation from two insights → one edge, weight 2.
- Pruning: concepts with `mention_count == 1` and not a `method_name` are excluded from serialisation but remain in the DB.
- Merge precision ≥ 0.90 on `concept_pairs.yaml`.

**Expected output.** `make graph TOPIC="rag"` prints node/edge counts by type and the top-20 concepts; a `graph.json` dumped to `data/out/` that can be pasted into a Cytoscape demo page.

**Definition of done.** For the RAG topic: ≤ 120 concept nodes after pruning, ≥ 90% of them recognisable ML terms on manual inspection, zero edges without provenance, merge precision ≥ 0.90.

---

### Phase 6 — Landscape Generation

**Objective.** Produce the full `LandscapeDTO`: themes, overview, timeline, open problems, coverage.

**Dependencies.** Phase 5.

**Files to build.**
```
backend/app/landscape/cluster.py       agglomerative + k selection + coherence
backend/app/landscape/factsheet.py     cluster → compact fact sheet for the LLM
backend/app/landscape/labeller.py      LLM theme labels + vocabulary validation +
                                       deterministic fallback
backend/app/landscape/narrator.py      LLM overview + citation validation + fallback
backend/app/landscape/timeline.py      year buckets, new-concept detection
backend/app/landscape/problems.py      limitation aggregation + clustering
backend/app/landscape/assembler.py     compose + persist LandscapeDTO
backend/app/llm/prompts/label_v1.txt
backend/app/llm/prompts/overview_v1.txt
backend/tests/test_cluster.py
backend/tests/test_labeller.py
backend/tests/test_narrator.py
backend/tests/test_timeline.py
backend/tests/test_assembler.py
```

**APIs/data models.** `landscapes`, `themes`, `landscape_papers`; `LandscapeDTO`, `ThemeDTO`.

**Tests.**
- Clustering: synthetic 3-blob embeddings → k=3 chosen; singleton clusters merged.
- Deterministic given a fixed random seed.
- Labeller: fixture response with an out-of-vocabulary term → retry → fallback label used; fallback is built from top-2 concepts and is never empty.
- Narrator: a fixture overview containing `[arXiv:9999.99999]` (not in the allowed set) → that sentence stripped, event logged; > 20% stripped → template fallback.
- Timeline: papers across 2018–2026 → correct bucket counts, no missing years inside the range.
- Open problems: limitations from 5 papers with 2 semantic duplicates → 4 clusters, each carrying its source paper ids.
- Assembler: persists in one transaction; previous landscape for the slug gets `is_current=false`; a mid-way exception leaves no partial landscape.

**Expected output.** `make landscape TOPIC="rag"` writes `data/out/rag.json` — a complete landscape you can read end to end and sanity-check by eye.

**Definition of done.** End-to-end CLI run on 3 gold topics produces 4–8 coherent themes each, citation validity 1.00, coverage statement accurate, and your own honest judgement that the overview is *useful* — not just grammatical.

---

### Phase 7 — API and Orchestration

**Objective.** Expose the pipeline over HTTP as an asynchronous, resumable, cached job.

**Dependencies.** Phase 6.

**Files to build.**
```
backend/app/pipeline/orchestrator.py   stage state machine + checkpointing
backend/app/pipeline/stages.py         thin wrappers: search/rank/extract/graph/map
backend/app/worker/runner.py           asyncio worker loop, stale-job reaper
backend/app/api/routers/landscapes.py
backend/app/api/routers/jobs.py
backend/app/api/routers/papers.py
backend/app/api/routers/topics.py
backend/app/api/errors.py              typed errors → RFC7807 responses
backend/app/api/deps.py                session, settings, rate limiter
backend/tests/test_api_landscapes.py
backend/tests/test_orchestrator.py
backend/tests/test_resume.py
```

**APIs/data models.** All endpoints in §14.1. `JobStatusDTO`, error payloads.

**Tests.**
- `POST /api/landscapes` with a new topic → 202 + job id; job row created `queued`.
- Same topic while running → joins the existing job, does not create a second.
- Cached topic → 200 with `cached: true` and no job.
- `force_refresh=true` → new job, new landscape version, old one `is_current=false`.
- `GET /api/jobs/{id}` reflects stage transitions (drive the orchestrator with stubbed stages).
- Orchestrator: stage 3 raises → job `failed`, `error_type` set, checkpoint retains stages 1–2.
- Resume: restart the worker with a half-finished job → resumes at `extract`, makes zero LLM calls for already-extracted papers.
- Rate limit: 11th request in an hour → 429.
- OpenAPI schema generates without warnings; `openapi-typescript` produces valid TS.

**Expected output.** `curl -X POST .../api/landscapes -d '{"topic":"mixture of experts"}'` → poll → full landscape JSON, cold, in ≤ 5 min.

**Definition of done.** All endpoints implemented, tested, documented in `/docs`. A killed worker mid-job resumes correctly. No endpoint returns a 500 for any tested input — every failure has a typed error.

---

### Phase 8 — Frontend

**Objective.** A usable, honest interface that makes the landscape explorable.

**Dependencies.** Phase 7 (OpenAPI schema).

**Files to build.**
```
frontend/ (vite scaffold, tailwind, tsconfig, eslint, prettier)
src/api/types.gen.ts          generated from OpenAPI (npm run gen:api)
src/api/client.ts, hooks.ts   typed fetch + TanStack Query hooks
src/features/search/*         SearchPage, TopicInput, ExampleChips
src/features/building/*       BuildingPage, StageStepper, useJobPolling
src/features/landscape/*      LandscapePage, OverviewPanel, ThemeList,
                              TimelineChart, PaperTable, CoverageBadge
src/components/graph/ResearchGraph.tsx    Cytoscape wrapper (isolated)
src/components/graph/graphConfig.ts       styles, layout, colour scales
src/features/paper/*          PaperDrawer, EvidenceHighlighter, InsightFields
src/components/ui/*           Button, Badge, Skeleton, EmptyState, ErrorState
frontend/tests/*              Vitest unit tests
e2e/landscape.spec.ts         Playwright smoke test vs a mocked API
```

**APIs/data models.** Consumes every endpoint in §14.1; types generated, never hand-written.

**Tests.**
- `EvidenceHighlighter`: non-overlapping, adjacent, and overlapping spans render correctly; empty spans render plain text.
- `useJobPolling`: stops on `complete`; surfaces `failed`; times out after 10 min.
- `ResearchGraph`: mounts once, updates elements on prop change without re-instantiating (spy on the constructor); `onNodeClick` fires with the right id.
- `PaperTable` sorting and theme filtering.
- Empty/error states render for: no papers found, job failed, extraction mostly failed.
- Playwright: submit topic → progress → landscape renders with graph + ≥ 1 theme (API mocked, no real backend).

**Expected output.** `npm run dev` → enter "diffusion models" → watch stages → explore the graph → click a node → see the abstract with highlighted evidence.

**Definition of done.** Full flow works against the real local backend. Lighthouse performance ≥ 80 on the landscape page. No hardcoded API responses. All three failure states designed and reachable. Graph usable with 120 nodes without stutter.

---

### Phase 9 — Evaluation and Hardening

**Objective.** Numbers you can publish, and a system that degrades gracefully.

**Dependencies.** Phase 8.

**Files to build.**
```
eval/run_eval.py                       --suite full
eval/judges/narrative_judge.py         rubric-based, with human-agreement check
eval/reports/README.md                 how to read a report
backend/app/observability/metrics.py   per-stage timings, token/cost rollups
backend/tests/test_failure_modes.py    arXiv down, LLM 429, empty results,
                                       all-extractions-fail
docs/EVALUATION.md                     methodology + results table
docs/ARCHITECTURE.md                   diagrams from §3 + decisions from §5
```

**Tests.** Each failure mode produces a graceful, typed, user-visible outcome — never a 500 and never a silently empty landscape.

**Expected output.** `eval/reports/2026-xx-xx.md` with the full metrics table from §17.1, and a README section quoting the headline numbers.

**Definition of done.** Every target in §1.5 either met or explicitly documented as missed with the reason. CI enforces the offline eval gates. `docs/` is good enough for a stranger to understand the design without reading code.

---

### Phase 10 — Deployment

**Objective.** A public URL that a recruiter can open and that does not fall over.

**Dependencies.** Phase 9.

**Files to build.**
```
Dockerfile                    multi-stage; model weights baked into the image layer
docker-compose.prod.yml
.github/workflows/deploy.yml
render.yaml / fly.toml
frontend/.env.production
docs/DEPLOYMENT.md
scripts/seed_demo_topics.py   pre-build 6 landscapes so the demo is instant
```

**Tests.** Production smoke: `/api/health` green; a seeded topic loads in ≤ 2 s; a cold topic completes end to end once on the deployed instance.

**Expected output.** Frontend on Vercel, backend on Render/Fly, 6 pre-seeded landscapes on the homepage.

**Definition of done.** Public URL works from a phone on mobile data. Secrets only in the host's env store. Rate limiting active. A cold start does not time out the frontend. README has a demo GIF and the live link.

---

## 21. Repository / Folder Structure

```
research-cartographer/
├── README.md
├── Makefile
├── docker-compose.yml
├── docker-compose.prod.yml
├── .env.example
├── .github/workflows/{ci.yml,deploy.yml}
│
├── config/
│   └── ranking.yaml
├── data/
│   ├── topic_aliases.yaml
│   ├── concept_aliases.yaml
│   ├── cache/{arxiv,s2,llm}/
│   ├── index/
│   └── out/
│
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── app/
│   │   ├── main.py  config.py  logging_conf.py
│   │   ├── api/
│   │   │   ├── deps.py  errors.py
│   │   │   └── routers/{health,landscapes,jobs,papers,topics}.py
│   │   ├── core/topic.py
│   │   ├── ingestion/{arxiv_client,models,dedupe,text_clean,cache,semantic_scholar}.py
│   │   ├── storage/{db,models,repositories}.py
│   │   ├── storage/migrations/
│   │   ├── ml/{embedder,vector_index,bm25}.py
│   │   ├── ranking/{scoring,ranker,models}.py
│   │   ├── llm/
│   │   │   ├── client.py
│   │   │   ├── providers/{anthropic,gemini}.py
│   │   │   └── prompts/{registry.py,extract_v1.txt,label_v1.txt,overview_v1.txt}
│   │   ├── extraction/{schemas,extractor,verifier,runner}.py
│   │   ├── graph/{normalise,concepts,builder,serialise}.py
│   │   ├── landscape/{cluster,factsheet,labeller,narrator,timeline,problems,assembler}.py
│   │   ├── pipeline/{orchestrator,stages}.py
│   │   ├── worker/runner.py
│   │   └── observability/metrics.py
│   └── tests/
│       ├── conftest.py  factories.py
│       ├── fixtures/{arxiv/*.xml, llm/*.json}
│       └── test_*.py
│
├── frontend/
│   ├── Dockerfile  package.json  vite.config.ts  tailwind.config.ts
│   ├── src/{api,components,features,lib,routes.tsx,main.tsx}
│   ├── tests/
│   └── e2e/
│
├── eval/
│   ├── run_eval.py  metrics.py
│   ├── gold/{*.yaml, insights/*.yaml, concept_pairs.yaml}
│   ├── judges/narrative_judge.py
│   └── reports/
│
├── scripts/
│   ├── search_demo.py  fetch_fixture.py  seed_demo_topics.py  tune_weights.py
│
└── docs/
    ├── IMPLEMENTATION_PLAN.md   ← this file
    ├── ARCHITECTURE.md  EVALUATION.md  DEPLOYMENT.md  DECISIONS.md
```

---

## 22. Testing Strategy

### 22.1 Pyramid and targets

| Level | Count (approx.) | Runtime | What |
|-------|-----------------|---------|------|
| Unit (pure functions) | ~90 | < 10 s | normalisation, scoring, MMR, verifier, dedupe, timeline |
| Component (with DB) | ~30 | < 30 s | repositories, extractor+verifier, graph builder, assembler |
| API/contract | ~20 | < 30 s | routers, error shapes, OpenAPI |
| Frontend unit | ~20 | < 15 s | highlighter, hooks, graph wrapper |
| E2E | 2 | < 60 s | Playwright smoke (mocked API); one live CLI run (manual, not CI) |

Coverage target: **85% on `ranking/`, `extraction/`, `graph/`** (the logic that matters), 60% elsewhere. Do not chase 100% — API glue tests bought at the cost of real verifier tests is a bad trade.

### 22.2 Rules

1. **No network in CI.** arXiv → committed XML fixtures via `respx`. LLM → committed JSON fixtures. Semantic Scholar → fixtures. If a test needs the network, it is marked `@pytest.mark.live` and excluded by default.
2. **Determinism.** Fix seeds for clustering and any sampling. Freeze time with `freezegun` for recency scoring. A flaky test gets fixed or deleted the same day.
3. **Golden files for prompts.** Each prompt version has a fixture input + expected parsed output. Changing a prompt requires bumping `PROMPT_VERSION` and updating the golden file — this makes prompt changes visible in review, which is the whole point.
4. **Property tests** (`hypothesis`) for three things: `minmax` never returns NaN; `clean(clean(x)) == clean(x)`; every emitted edge has provenance.
5. **Adversarial extraction fixtures** are mandatory: hallucinated quote, empty abstract, non-English abstract, abstract that is a single sentence, abstract with heavy LaTeX.
6. **Test the failure path, not just the happy path.** For every external call, there is a test for timeout, 429, 500, and malformed response.

### 22.3 CI pipeline

```
on PR:  ruff → mypy → pytest (offline) → eval offline gates → frontend lint → vitest → build
on main: + docker build → deploy
nightly (optional): live smoke against arXiv with 1 topic, alert on failure
```

---

## 23. Deployment Architecture

### 23.1 Topology (MVP)

```mermaid
graph LR
    B([Browser]) --> V[Vercel / Netlify<br/>static React build]
    V -->|HTTPS /api| R[Render or Fly.io<br/>single container:<br/>FastAPI + asyncio worker]
    R --> S[(SQLite on persistent disk<br/>/data/app.db)]
    R --> F[(FAISS index + model cache<br/>/data/index, /data/models)]
    R --> L[Anthropic API]
    R --> X[arXiv API]
    R --> SS[Semantic Scholar API]
```

API and worker in **one container** for MVP: no broker, no second bill, and the embedding model is loaded once. Split them when you move to Postgres + RQ.

### 23.2 Container

Multi-stage Dockerfile:
1. builder — install deps into a venv
2. model layer — `python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')"` so weights are **baked into the image**, not downloaded on every cold start (this alone saves ~60 s of cold start)
3. runtime — slim base, non-root user, `HEALTHCHECK` hitting `/api/health`

### 23.3 Environments

| Env | DB | LLM | Notes |
|-----|-----|-----|------|
| local | SQLite file | Gemini Flash free tier or recorded fixtures | `USE_LLM_FIXTURES=true` for offline work |
| CI | in-memory SQLite | fixtures only | no keys present |
| prod | SQLite on persistent disk (→ Neon Postgres in V1) | Claude Haiku + Sonnet | keys from host env store |

### 23.4 Resource sizing and the honest constraint

- Embedding model + FAISS + FastAPI ≈ **600–800 MB RSS**. Render's free tier (512 MB) will OOM. Options, in order of preference:
  1. Paid instance, ~₹550/mo (1 GB) — simplest, recommended if you want it always up.
  2. Fly.io 256 MB × shared-cpu with `all-MiniLM-L6-v2` (90 MB) and lazy model loading — tight but possible.
  3. Switch to a hosted embedding API (Voyage/OpenAI) → backend drops to ~250 MB and fits free tiers, at a small per-call cost.
- Persistent disk: 1 GB (DB + index + cache).
- **Free tiers sleep.** A sleeping backend means a 40 s first load. Mitigation: a cron ping every 10 min, and pre-seeded landscapes so the first thing a visitor sees is cached JSON.

### 23.5 Migration path

`SQLite → Postgres` is a `DATABASE_URL` change plus an Alembic run plus moving vectors from the `paper_embeddings` BLOB into a `vector(384)` column. Write `scripts/migrate_to_pg.py` when you do it; do not pre-build it now.

---

## 24. Security, Cost and Scalability

### 24.1 Security

| Concern | Control |
|---------|---------|
| API keys | Server-side only, from env; `.env` gitignored; a pre-commit secret scan (`gitleaks`) |
| Prompt injection via paper text | Abstracts are untrusted input. Wrap them in explicit delimiters, instruct the model that delimited content is data and never instructions, and validate output against the schema + span verifier. A malicious abstract cannot produce a valid unverified field — **the verifier is also your injection defence**. |
| Cost abuse | Per-IP rate limit; per-job LLM call and cost caps; global daily budget kill-switch that disables new job creation |
| Injection (SQL) | ORM only, no string-built SQL |
| CORS | Explicit origin allowlist |
| PII | None collected in MVP. No accounts, no analytics beyond aggregate counts. |
| Dependency risk | `pip-audit` / `npm audit` in CI; pinned versions in a lockfile |
| Abuse of the graph endpoint | `max_nodes` capped server-side regardless of the query param |

### 24.2 Cost model (per new topic, indicative)

| Item | Volume | Unit | Cost |
|------|--------|------|------|
| arXiv API | ~6 requests | free | ₹0 |
| Semantic Scholar | 2 batch requests | free | ₹0 |
| Embeddings | 150 abstracts, local CPU | free | ₹0 |
| Extraction | 40 calls × ~900 in / ~450 out tokens (Haiku-class) | ~₹0.15/call | **₹6** |
| Labelling + overview | 2 calls × ~2.5k in / ~800 out (Sonnet-class) | ~₹2/call | **₹4** |
| **Total per new topic** | | | **≈ ₹10** |
| Cached topic | | | **₹0** |

At 100 new topics/month: **₹1,000**. Controls: hard per-job cap (₹25), daily global cap, aggressive caching (the same 20 demo topics cost ₹200 once, ₹0 forever), and a `USE_LLM_FIXTURES` dev mode so you never burn budget while coding.

Hosting: ₹0 (free tiers, with sleep) to ₹600/mo (always-on 1 GB).

### 24.3 Scalability — what breaks, in order

| Scale | First thing that breaks | Fix |
|-------|------------------------|-----|
| 5 concurrent jobs | SQLite write contention | Postgres |
| 10 concurrent jobs | Single-process worker, LLM rate limits | RQ + N workers; a provider queue |
| 100k papers | FAISS flat rebuild time, RAM | pgvector HNSW or FAISS IVF |
| 1M concepts | Embedding merge is O(n) per new label | ANN index over concept embeddings |
| Many users | Pipeline latency perception | Precompute a catalogue of popular topics nightly |

**Design already in place for this:** stateless API, all state in the DB, a job table that a broker can replace, an ORM that hides the DB, and a `VectorIndex` interface that hides FAISS. None of it is built now — the seams are just placed correctly.

---

## 25. Risks and Failure Modes

| # | Risk | Likelihood | Impact | Mitigation | Detect via |
|---|------|-----------|--------|-----------|-----------|
| R1 | **arXiv keyword search misses key papers** — your recall ceiling | High | High | Curated alias file; 4 query variants; relevance + date passes; document the limitation openly; V1 citation expansion | recall@150 on gold set |
| R2 | **Abstract-only extraction is shallow** — "we propose a novel method" and nothing else | High | Medium | Accept it in MVP, measure it, prioritise full-text in V1; `confidence` field surfaces weak extractions | field-level recall on gold insights |
| R3 | **Concept explosion / noisy graph** — 400 near-duplicate nodes | High | High | Three-stage normalisation, curated aliases, mention pruning, kind-scoped merging, validated threshold | node count + manual inspection per landscape |
| R4 | LLM hallucination in extraction | Medium | Critical | Span verification (L4); drop-don't-soften | `groundedness_rate` |
| R5 | Fabricated citation in the overview | Medium | Critical | Citation marker allowlist validation (L7) + template fallback | `citation_validity_rate` (must be 1.00) |
| R6 | arXiv rate-limit ban | Low | Critical | Hard 3 s limiter, single connection, UA with email, response cache | HTTP 403/429 alerting |
| R7 | LLM cost runaway | Medium | High | Per-job caps, daily global cap, cache, fixtures in dev | `llm_calls` cost rollup |
| R8 | Free-tier OOM from model weights | High | High | §23.4 options; lazy load; smaller model fallback | memory metric / crash logs |
| R9 | Job dies mid-run | Medium | Medium | Stage checkpointing + resume + reaper; insight cache makes resume cheap | stale-job count |
| R10 | Clustering produces incoherent themes | Medium | Medium | Silhouette-based k, singleton merging, deterministic label fallback, human eval in the loop | coherence score + human 1–5 |
| R11 | **Scope creep** (agents, multi-source, accounts, chat) | **Very High** | **High** | §18.2 is a contract with yourself; V1 features stay in §19 until MVP is deployed | Is it deployed yet? If no, the answer is no |
| R12 | Graph UI is slow/unusable at 200+ nodes | Medium | Medium | Prune, cap, freeze layout after first run, provide the table as an equivalent view | manual perf check at 120/200 nodes |
| R13 | Prompt drift breaking downstream silently | Medium | High | `PROMPT_VERSION` in the cache key + golden-file tests | CI golden diff |
| R14 | Semantic Scholar throttling / downtime | Medium | Low | Best-effort, nullable citations, median fallback in the ranker | enrichment failure rate |
| R15 | **Project reads as "Ask My Docs 2"** to interviewers | Medium | Medium | See §25.9 below | — |

### 25.9 Differentiating this from your existing RAG project

You already have a hybrid-retrieval, citation-enforced RAG system as your lead project. A reviewer will ask what is new here. Have the answer ready and make it true in the code:

- **Different output type.** That project answers a question; this one produces a *structured map* — clusters, typed graph edges, timeline. The hard part here is synthesis and normalisation, not retrieval.
- **Different retrieval problem.** There, retrieval over a fixed private corpus. Here, an *open* corpus you must first construct via query planning, with recall bounded upstream.
- **Different LLM role.** There, generation grounded in retrieved chunks. Here, **structured information extraction** with per-field span verification and a downstream graph that inherits provenance.
- **New machinery you didn't have:** MMR diversification, concept canonicalisation with embedding merge, unsupervised theme discovery, closed-vocabulary generation with citation allowlisting, and a multi-stage checkpointed pipeline.

Put this comparison in the README as a short section. Pre-empting the obvious objection is worth more than hoping nobody asks.

---

## 26. Definition of Done per Phase

A phase is done only when **all** boxes are ticked. No "I'll come back to the tests."

| Phase | Definition of Done |
|-------|--------------------|
| **0 Foundations** | Clean clone → `docker compose up` → `/api/health` 200. CI green (ruff, mypy, pytest). `.env.example` complete. README has vision + run steps. |
| **1 Ingestion** | Offline test suite green with committed fixtures. Rate limiter provably ≥ 3 s. Dedupe handles version/fuzzy/author cases. Live run on 3 topics returns sane results. `search_demo` CLI works. |
| **2 Storage** | All §6.2 tables created via Alembic. Upsert idempotent (proven by test). Job state machine rejects illegal transitions. No raw SQL outside migrations. |
| **3 Ranking** | nDCG@20 ≥ 0.70 on the gold set after tuning; before/after recorded in `eval/reports/`. Diversity ≤ 0.75. Ranking ≤ 5 s for 150 papers. Weights in YAML, not code. Gold set for 5 topics committed. |
| **4 Extraction** | Groundedness ≥ 0.95; field precision ≥ 0.85 on 30 gold insights; failure rate ≤ 5%; cost ≤ ₹15/topic; re-run makes 0 LLM calls; the hallucinated-quote test passes. |
| **5 Graph** | ≤ 120 pruned concept nodes for RAG; ≥ 90% recognisable on inspection; 0 edges without `insight_id`; merge precision ≥ 0.90; never merges across `kind`. |
| **6 Landscape** | 3 gold topics each yield 4–8 coherent themes; citation validity 1.00; both deterministic fallbacks (label, overview) implemented and tested; coverage statement accurate; assembler transactional. |
| **7 API** | All §14.1 endpoints live, typed errors for every failure, no 500s in tests, concurrent duplicate topics join one job, resume-after-kill works, OpenAPI → TS generation clean. |
| **8 Frontend** | Full flow against the real backend; graph smooth at 120 nodes; evidence highlighting correct incl. overlaps; all three failure states reachable and designed; Playwright smoke green; types generated not hand-written. |
| **9 Evaluation** | `docs/EVALUATION.md` with the full §17.1 table; every §1.5 target met or documented as missed with a reason; CI enforces offline gates; failure-mode tests green. |
| **10 Deploy** | Public URL works on mobile data; 6 seeded landscapes load in ≤ 2 s; one cold topic completes end-to-end in prod; secrets in the host store; rate limiting active; README has the live link + demo GIF. |

---

## 27. Master Implementation Checklist

### Phase 0 — Foundations
- [ ] Repo, `.gitignore`, LICENSE, README skeleton
- [ ] `pyproject.toml` with ruff + mypy + pytest config
- [ ] `Settings` from env; `.env.example`
- [ ] structlog JSON logging with `job_id` context
- [ ] FastAPI app + `/api/health` + CORS
- [ ] Dockerfile + docker-compose + Makefile
- [ ] GitHub Actions CI (lint, types, tests)

### Phase 1 — Ingestion
- [ ] `topic.py`: normalise, slugify, alias expansion, query builder
- [ ] `data/topic_aliases.yaml` (~50 entries)
- [ ] Rate-limited async arXiv client (≥ 3 s, UA, retries, backoff)
- [ ] Atom parser → `PaperDTO`
- [ ] `text_clean.normalise_abstract` (canonical, idempotent)
- [ ] Deduper: id → DOI → title_norm → fuzzy+author
- [ ] On-disk raw response cache (24 h TTL)
- [ ] Committed fixtures: normal, empty, malformed
- [ ] Tests: parser, limiter, retries, dedupe, cleaning, query builder
- [ ] `scripts/search_demo.py`

### Phase 2 — Storage
- [ ] SQLAlchemy models for **all** §6.2 tables
- [ ] Alembic initial migration (up + down verified)
- [ ] `PaperRepository` (idempotent upsert, author dedupe)
- [ ] `TopicRepository`, `JobRepository` (state machine)
- [ ] Unique partial index preventing duplicate active jobs
- [ ] Tests + factories + temp-DB fixture

### Phase 3 — Ranking
- [ ] `Embedder` singleton, batching, normalisation, query prefix, cache
- [ ] `paper_embeddings` persistence with `text_hash`
- [ ] FAISS per-job index + persisted global index
- [ ] BM25 tokeniser + index
- [ ] `scoring.py`: minmax (NaN-safe), recency decay, influence transform
- [ ] `ranker.py`: weighted fusion + MMR + role assignment + breakdown
- [ ] `config/ranking.yaml`
- [ ] **5 gold topics** with must-include + graded relevance
- [ ] `eval/metrics.py` (nDCG, recall, MRR, diversity)
- [ ] `eval/run_eval.py --suite retrieval`
- [ ] Weight tuning + before/after report committed
- [ ] Tests incl. the all-equal-scores and identical-embedding cases

### Phase 4 — Extraction
- [ ] `LLMClient`: JSON mode, retries, timeouts, token accounting, `llm_calls` logging
- [ ] Anthropic provider + one fallback provider
- [ ] `extract_v1.txt` with the §10.2 contract
- [ ] `PROMPT_VERSION` registry
- [ ] Pydantic LLM schema with length caps
- [ ] Repair ladder (max 2 calls/paper)
- [ ] `SpanVerifier` with normalised→raw offset mapping
- [ ] Drop-unverified-fields policy + `dropped_fields`
- [ ] Insight cache keyed `(paper_id, prompt_version, model)`
- [ ] Concurrency semaphore + budget caps
- [ ] `USE_LLM_FIXTURES` dev mode
- [ ] **30 gold insight annotations**
- [ ] `eval/run_eval.py --suite extraction`
- [ ] Adversarial fixtures: hallucinated quote, empty, non-English, LaTeX-heavy

### Phase 5 — Graph
- [ ] String normalisation rules + tests
- [ ] `data/concept_aliases.yaml` (~150 entries)
- [ ] Embedding merge, kind-scoped, threshold validated on 100 labelled pairs
- [ ] `GraphBuilder` with provenance on every edge
- [ ] Edge dedupe + weighting
- [ ] Derived `RELATED_TO` via co-occurrence/PMI
- [ ] Pruning + sizing + frontend serialisation
- [ ] `make graph` CLI dumping `graph.json`

### Phase 6 — Landscape
- [ ] Agglomerative clustering + silhouette k-selection + singleton merge
- [ ] Cluster fact sheet builder
- [ ] `label_v1.txt` + vocabulary validation + deterministic fallback
- [ ] `overview_v1.txt` + citation allowlist validation + template fallback
- [ ] Timeline builder (year buckets, new concepts)
- [ ] Open-problems aggregation + clustering + source ids
- [ ] Coverage statement generator
- [ ] Transactional `LandscapeAssembler` + versioning (`is_current`)
- [ ] `make landscape` CLI → `data/out/{slug}.json`

### Phase 7 — API
- [ ] `PipelineOrchestrator` state machine + checkpointing
- [ ] Asyncio worker loop + stale-job reaper + resume
- [ ] All §14.1 endpoints
- [ ] Typed errors → RFC7807
- [ ] Cache-hit path + `force_refresh` + duplicate-job join
- [ ] Rate limiting (10/hr/IP)
- [ ] OpenAPI → TS generation script
- [ ] Tests incl. mid-stage failure and resume

### Phase 8 — Frontend
- [ ] Vite + TS + Tailwind + router scaffold
- [ ] Generated API types + typed client + query hooks
- [ ] SearchPage with example chips
- [ ] BuildingPage with stage stepper + live counts + honest ETA
- [ ] `ResearchGraph` Cytoscape wrapper (mount-once, freeze layout)
- [ ] Theme accordion, TimelineChart, PaperTable with score breakdown
- [ ] `PaperDrawer` with evidence highlighting
- [ ] CoverageBadge with groundedness %
- [ ] Empty / failed / partial-extraction states
- [ ] Mobile fallback layout
- [ ] Vitest unit tests + Playwright smoke

### Phase 9 — Evaluation & Hardening
- [ ] `--suite full` eval
- [ ] Narrative judge with human-agreement check
- [ ] Failure-mode tests (arXiv down, LLM 429, zero results, all extractions fail)
- [ ] Per-stage timing + cost metrics persisted
- [ ] `docs/ARCHITECTURE.md`, `docs/EVALUATION.md`, `docs/DECISIONS.md`
- [ ] CI eval gates (nDCG, groundedness)
- [ ] README results table + differentiation section (§25.9)

### Phase 10 — Deploy
- [ ] Multi-stage Dockerfile with baked model weights
- [ ] Persistent disk for DB + index
- [ ] Backend on Render/Fly with health check + keep-alive ping
- [ ] Frontend on Vercel with prod API URL
- [ ] Secrets in host env store; `gitleaks` pre-commit
- [ ] `seed_demo_topics.py` → 6 pre-built landscapes
- [ ] Production smoke test
- [ ] Demo GIF + live link in README

---

## 28. Strict Dependency-Aware Build Order

Each step depends only on steps above it. Do not start a step until its prerequisites are **done** by §26's definition, not "mostly working".

### Part A — Empty repo → working backend pipeline (CLI only, no HTTP, no UI)

```
A1.  git init, .gitignore, LICENSE, README stub
A2.  pyproject.toml + deps + ruff/mypy/pytest config          ← A1
A3.  Settings + .env.example                                   ← A2
A4.  structlog logging config                                  ← A3
A5.  FastAPI app + /api/health + test                          ← A4
A6.  Dockerfile + compose + Makefile                           ← A5
A7.  GitHub Actions CI (lint, types, tests)                    ← A6
       ▸ CHECKPOINT 0: clean clone runs and CI is green
A8.  topic.py (normalise/slugify) + tests                      ← A3
A9.  data/topic_aliases.yaml + query builder + tests           ← A8
A10. text_clean.py + idempotence tests                         ← A2
A11. arXiv fixtures committed (scripts/fetch_fixture.py, run once, live) ← A2
A12. Atom parser → PaperDTO + tests vs fixtures                ← A10, A11
A13. Rate limiter + retry/backoff + tests (fake clock)         ← A12
A14. Response cache (24h TTL)                                  ← A13
A15. dedupe.py + tests                                         ← A12
A16. scripts/search_demo.py                                    ← A9, A14, A15
       ▸ CHECKPOINT 1: topic string → ~120 deduped papers, offline-testable
A17. SQLAlchemy models for ALL tables                          ← A3
A18. Alembic init + first migration (up/down verified)         ← A17
A19. PaperRepository + TopicRepository + tests                  ← A18
A20. JobRepository + state machine + active-job index + tests   ← A19
A21. Wire search_demo → persistence (make ingest)               ← A16, A19
       ▸ CHECKPOINT 2: papers persist idempotently
A22. Embedder + cache + query-prefix handling + tests           ← A19
A23. paper_embeddings persistence                               ← A22
A24. VectorIndex (FAISS) build/save/load/search + tests         ← A23
A25. BM25 index + tokeniser + tests                             ← A22
A26. scoring.py (minmax/recency/influence) + tests              ← A2
A27. ranker.py fusion + MMR + roles + tests                     ← A24, A25, A26
A28. config/ranking.yaml wired                                  ← A27
A29. eval/gold/*.yaml — 5 topics, hand-labelled                 ← A16
A30. eval/metrics.py + run_eval --suite retrieval               ← A27, A29
A31. Weight tuning (scripts/tune_weights.py) + report           ← A30
       ▸ CHECKPOINT 3: nDCG@20 ≥ 0.70 on gold, recorded in eval/reports/
A32. semantic_scholar.py enrichment (best-effort) + tests       ← A19
A33. LLMClient + provider + JSON mode + llm_calls logging       ← A3, A19
A34. PromptRegistry + extract_v1.txt                            ← A33
A35. Extraction Pydantic schemas                                ← A34
A36. SpanVerifier + offset mapping + tests                      ← A10
A37. extractor.py repair ladder + drop policy + tests           ← A35, A36
A38. runner.py concurrency, budget caps, failure accounting     ← A37
A39. Insight + evidence persistence, cache by prompt version    ← A38, A19
A40. LLM fixtures (incl. adversarial) + USE_LLM_FIXTURES mode   ← A37
A41. eval/gold/insights/*.yaml (30 papers) + --suite extraction ← A39
       ▸ CHECKPOINT 4: groundedness ≥ 0.95, precision ≥ 0.85, ≤ ₹15/topic
A42. graph/normalise.py + tests                                 ← A10
A43. data/concept_aliases.yaml + alias resolution               ← A42
A44. Embedding merge (kind-scoped) + threshold validation set   ← A43, A22
A45. GraphBuilder (provenance-enforced) + edge dedupe + tests   ← A44, A39
A46. Derived RELATED_TO edges                                   ← A45
A47. serialise.py pruning/sizing → graph JSON + make graph      ← A46
       ▸ CHECKPOINT 5: clean graph, zero edges without provenance
A48. cluster.py + k selection + singleton merge + tests         ← A22, A27
A49. factsheet.py                                               ← A48, A39
A50. labeller.py + vocabulary validation + fallback + tests     ← A49, A33
A51. narrator.py + citation allowlist + fallback + tests        ← A50
A52. timeline.py + problems.py + coverage statement             ← A39, A48
A53. assembler.py (transactional, versioned) + tests            ← A47, A51, A52
A54. make landscape → data/out/{slug}.json                      ← A53
       ▸ CHECKPOINT 6: full landscape JSON from a CLI command, 3 gold topics
```

### Part B — Pipeline → working MVP (HTTP + UI, locally)

```
B1.  pipeline/stages.py thin wrappers over A16/A27/A38/A45/A53   ← A54
B2.  orchestrator.py state machine + checkpointing + tests       ← B1, A20
B3.  worker/runner.py loop + stale reaper + resume + tests       ← B2
B4.  api/errors.py typed errors → RFC7807                        ← A5
B5.  POST /api/landscapes (cache hit, job join, force_refresh)   ← B3, B4
B6.  GET /api/jobs/{id}, DELETE /api/jobs/{id}                   ← B5
B7.  GET /api/landscapes/{slug} (+ /graph, /papers)              ← A53, B4
B8.  GET /api/papers/{arxiv_id} with insight + spans             ← A39
B9.  GET /api/topics                                             ← A19
B10. Rate limiting + CORS allowlist                              ← B5
B11. API tests incl. resume and duplicate-job join               ← B3..B9
       ▸ CHECKPOINT 7: curl → poll → full landscape JSON over HTTP
B12. openapi → TS type generation script                         ← B11
B13. Vite + TS + Tailwind + router scaffold                      ← B12
B14. Typed API client + TanStack Query hooks                     ← B12, B13
B15. SearchPage + TopicInput + example chips                     ← B14
B16. BuildingPage + useJobPolling + StageStepper + tests          ← B14
B17. ResearchGraph Cytoscape wrapper + config + tests             ← B13
B18. LandscapePage shell + OverviewPanel + CoverageBadge          ← B14, B17
B19. ThemeList + TimelineChart + PaperTable (breakdown)           ← B18
B20. PaperDrawer + EvidenceHighlighter + tests                    ← B8, B18
B21. Empty / failed / partial-extraction states                   ← B18
B22. Mobile fallback layout                                       ← B19
B23. Playwright smoke vs mocked API                               ← B21
       ▸ CHECKPOINT 8 — MVP COMPLETE LOCALLY:
         type a topic in the browser → watch it build → explore the map
```

### Part C — MVP → deployed application

```
C1.  Failure-mode tests (arXiv down, LLM 429, 0 results, all-fail)   ← B11
C2.  Per-stage timing + cost metrics persisted                        ← B3
C3.  eval --suite full + narrative judge + human agreement check      ← A41, A54
C4.  docs/ARCHITECTURE.md, EVALUATION.md, DECISIONS.md                ← C3
C5.  CI eval gates (fail PR on nDCG/groundedness regression)          ← C3
       ▸ CHECKPOINT 9: numbers published, system degrades gracefully
C6.  Multi-stage Dockerfile with baked model weights                  ← B23
C7.  Persistent disk volume for /data (db, index, cache)              ← C6
C8.  Backend deployed (Render/Fly) + health check + keep-alive ping   ← C7
C9.  Secrets in host env store + gitleaks pre-commit                  ← C8
C10. Frontend built + deployed (Vercel) with prod API URL             ← C8
C11. CORS + rate limits verified in prod                              ← C10
C12. scripts/seed_demo_topics.py → 6 pre-built landscapes             ← C11
C13. Production smoke test (seeded ≤ 2 s; one cold run end-to-end)    ← C12
C14. README: live link, demo GIF, results table, §25.9 differentiation ← C13
       ▸ CHECKPOINT 10 — DEPLOYED: a stranger can open the URL,
         type a topic, and get a cited research map.
```

### Hard ordering rules

1. **No frontend work before Checkpoint 7.** Building UI against an unstable API contract is the most common way student projects stall.
2. **Gold sets before the things they measure** (A29 before A31; A41 before Phase 5 tuning). Building the eval set after the system is built biases it toward what the system already does.
3. **Span verification (A36) before graph building (A45).** Never let an unverified field become a graph edge.
4. **Deterministic fallbacks (A50, A51) ship in the same commit as the LLM call they protect**, not "later".
5. **Deploy (C6–C13) before V1 features.** A deployed MVP beats an undeployed V1, every time. *(Exception recorded 2026-12-05: the learning layer of section 29 brings full text, references and the global concept graph ahead of Phases 9 and 10. See Appendix A.)*

---

## 29. Learning Layer: Courses That Teach a Subject (amendment, 2026-12-05)

> Added after the owner approved A1 (`docs/PHASE_8_LEARNING_COURSE_ARCHITECTURE.md`, "Approve A1", 2026-12-05). This section is the roadmap for the learning layer. Its own documents hold the detail: `docs/EVALUATION_PROTOCOL_COURSES.md` (pre-registered evaluation) and `docs/SOURCES_POLICY.md` (sources and licences). Steps A3–A8 run in order, and each needs the owner's go-ahead. So does any schema change, new dependency or paid run within a step.
>
> **Naming.** These A2–A8 are the learning track's own step numbers (decision A1). They are unrelated to section 28's Part A build ids A1–A54 ("A3. Settings…", "A29 before A31").
>
> **Placement.** The learning track belongs to Phase 8. It runs **before Phases 9 and 10**, which is a recorded exception to section 28's hard rule 5 (Appendix A). Phase 9's hardening and Phase 10's deployment follow it, and cover the learning layer's endpoints and stages too.

### 29.1 Objective

Enter a topic and get a **course**, and not only a map. A course is a 14-part spine:

1. introduction and prerequisites;
2. concepts and terminology;
3. why the technology exists;
4. how it works step by step;
5. each component;
6. architecture and workflows;
7. worked examples;
8. approaches and techniques;
9. advantages and limitations;
10. key papers and the field's history;
11. comparisons;
12. open questions;
13. applications;
14. further reading and an advanced path.

The spine is filled with ordered lessons at three layered depths (Beginner core, "Go deeper", "Under the hood"). A beginner should be able to learn the subject from it. A topic's map, themes, timeline and paper Inspector become the course's research half.

### 29.2 The trust model (amends sections 1.3 G1 and 16.2)

| Label | Content | Check |
|---|---|---|
| Teaching · referenced | Established fundamentals | Supported by an allow-listed reference passage (`docs/SOURCES_POLICY.md`), judged by a checker model. The verdict is shown to the reader. |
| Teaching · standard | Fundamentals for which **no relevant reference passage was found** | Mechanical rules only. Shown with a lighter label. A lesson over the protocol's cap is marked "needs review". |
| *(dropped)* | A Teaching sentence whose retrieved reference passage **does not support it or contradicts it** | Dropped, never relabelled "standard": section 16.2's drop-don't-soften rule applied to Teaching. This tightens A1 section 6, which relabelled every failed support check, and needs the owner's confirmation in A2. |
| Research | What a specific paper proposed or found | Section 16.2 unchanged: a contiguous verbatim span of the paper's stored text (abstract or full text), no added number, name or result; otherwise dropped |
| Metadata | Years, venues, citation counts | Copied from the arXiv or OpenAlex record, with its source and date |
| Example / Computed | Made-up illustrations; NOVARA's own runs | Every number is computed by code, never written by a model |
| Gap | What the course cannot support | A fixed sentence |

Further rules:

- Teaching text may not name a paper, an author, a year, a benchmark or a figure. Code enforces it.
- Teaching text may not reuse 8 or more consecutive words of a source.
- Unreviewed lessons say so.
- The checker model is a production filter, not an evaluator. Its verdicts are reported only as counts of what the filter did (Diagnostic), never as correctness (protocol, CD2 and CD5).
- Until a checker has run (every course built at zero spend), each Teaching sentence is "standard". How the cap behaves then is fixed by the A4 contract (protocol, section 21, item 9).

### 29.3 Steps

| Step | Objective | Dependencies | Builds | Definition of done |
|---|---|---|---|---|
| **A2** | Pre-registration and policy | A1 | `docs/EVALUATION_PROTOCOL_COURSES.md`, `docs/SOURCES_POLICY.md`, this section, `docs/PHASE_8_LEARNING_A3_PLAN.md` | The owner approves all four (docs only, ₹0). Approving the A3 plan document is **not** approval to start A3, nor of its schema (A3-1) or live runs (A3-5): each has its own go-ahead. |
| **A3** | Sources: full text, licences, foundations, references | A2; schema approval | Migration `0007`; `app/sources/` (network, no DB); `app/pipeline/fulltext.py`, `foundations.py`, `references.py`; `make fulltext`, `make foundations`, `make references`. See the A3 plan. | Each command runs on rag at ₹0 and a second run sends nothing. Coverage of HTML full text on the map and foundation papers of the four demo topics is measured. `papers.citation_count` is unchanged. Tests use recorded responses only. |
| **A4** | Curriculum and verification core | A3 | `app/learn/`: the 14-part spine, a global concept library and prerequisite graph (`curriculum_concepts`, `concept_prerequisites`), typed lesson blocks, `verify.py` (span, faithfulness, no research in Teaching, copied-wording check, computed numbers, plain text), `compute.py`; the passage retrieval index; course API fields; schema for lessons, claims, claim support and reviews. **The model-side modules too:** deep extraction from full text (`deep_extract_v1`), planner, lesson writer (`lesson_v1`) and checker (`check_v1`). Each prompt is pinned by sha256, each call site is added to `tests/test_llm_call_sites.py` and section 13.3's list, and each ships with its deterministic fallback in the same change (section 28, rule 4). They are tested only with the fixture provider, at ₹0. | The structural checks and planted-error tests of the protocol pass at ₹0; the model-side modules pass on fixture replies, with no request sent |
| **A5** | The RAG course, written in development sessions | A4 | 36 lessons (A1, section 7) as course data, drafted with an AI assistant, verified by A4's code. Shared lessons for the other three demo topics. | Every structural check passes. The owner reads the protocol's pre-drawn sample. Labelled "drafted with an AI assistant". |
| **A6** | The learning interface | A4 (contract), A5 (content) | Course view, layered lesson page, widget catalogue, Inspector tabs (Summary, Evidence in full text, Builds on, Taught in), map learning overlay, Atlas changes, in design-then-build checkpoints as in L1 | The protocol's interface checks, `make check-all` and `make frontend-e2e` |
| **A7** | Paid pilot and paid evaluation steps, each approved separately | A6; Sonnet 5.5 and Opus 5.5 prices added to `app/llm/pricing.py`; owner approval per step | Steps on the courses ledger `data/eval/courses/spend.json` (protocol section 20): P-A, rag full text and deep extraction (cap ₹60); V, SciREX and the checker test (cap ₹30); P-B, the writer-model comparison on the same lessons, read blind (cap ₹335); K, the checker over the A5 course (cap ₹15). The caps total ₹440. | Results reported at the protocol's evidence levels. **The owner chooses the writer model (A1-9)**, informed by the pre-registered rule (protocol section 11.4). |
| **A8** | Generation for new topics | A7; owner budget | The A3 and A4 stages wired into the orchestrator (jobs, leases, fencing, checkpoints, a course budget per job); the chosen writer model in settings; Batch API for courses built without a waiting user | A course for a new topic within its budget; every check passing; Development Mode defaults unchanged |

**A2 is done:** the owner approved all four documents on 2026-12-05 ("Approve A2"). Answers to the
protocol's section 21 and the policy's S-1 to S-4 are recorded in those documents.

**A3 is done** (closed 2026-12-06 without Wikipedia: `docs/PHASE_8_LEARNING_A3_SOURCES.md`,
section 9). Full text for 153 of the 161 map and foundation papers of the four demo topics; no
reference library, so Teaching cannot be "referenced" until a reference source is allowed. A4's
build plan is `docs/PHASE_8_LEARNING_A4_PLAN.md`.

**A4's plan was approved on 2026-12-07** ("Approve as recommended"; decisions A4-1 to A4-8 in
`docs/PHASE_8_LEARNING_A4_PLAN.md`, section 1). Its scoring contract is
`docs/PHASE_8_LEARNING_A4_CONTRACT.md` (`contract_v1`, fixed). A4 is built in steps A4.2 to A4.6,
one PR each.

### 29.4 What does not change

- Development Mode defaults: zero spend until the owner approves a budget.
- The layering rule:
  - `app/sources/` sits beside `app/ingestion/`, with network and no DB;
  - `app/learn/` stays pure;
  - only `app/pipeline/` meets storage.
- The frozen constants of Phases 3–6.
- Section 13. The new call sites join section 13.3's list in A4. Section 13.1 says verification must never be done by the thing being verified, so:
  - the checker is always a separate call with its own prompt, seeing only the sentence and its passages, never the writer's context;
  - if the owner's writer choice (A1-9) makes the writer and the checker the same model, the course coverage statement says so.
- The rule that tests never touch the network.

## Appendix A. Recorded deviations

| Date | Deviation | Approval and record |
|---|---|---|
| 2026-12-03 | **Learning layer, step B0.** A layer `app/learn` (`api → pipeline → {…, learn} → storage`), two tables beyond section 6.2 (`evidence_sentences`, `courses`, migration `0006`), an endpoint beyond section 14.1 (`GET /api/landscapes/{slug}/course`) and a command `make course`. Courses show curated primer text (background, examples, check questions) that no span supports. This is a deliberate exception to section 16.2, limited to text labelled as background and never as research. The course notice says the primer was drafted with an AI assistant and whether the owner has reviewed it. Research evidence stays span-exact: whole sentences quoted verbatim with offsets, and a gap where none is found. | Owner approved R3.2 and B0 on 2026-12-03 (`docs/PHASE_8_REDESIGN_R3_2_LEARNING_ARCHITECTURE.md`, section 4.3: curated primers). Step record: `docs/PHASE_8_B0_LEARNING.md` |
| 2026-12-05 | **Learning layer redirected (A1).** NOVARA's purpose becomes teaching a subject (section 1.2 amended; section 29 added). Model-written **Teaching** text is allowed under labels and checks (section 29.2), which widens the B0 exception to section 16.2 and reverses R3.2-3 ("background only from curated primers"). A **checker model** is allowed as a production filter whose verdict is shown to readers. It is never an evaluation judge, so Phase 4's D4 and the AI-judge part of P6-D1 stay in force for evaluation. The owner's reading of a pre-drawn sample is allowed as course evaluation, at a new evidence level, "Reviewed sample (one reader, not independent)": a courses-only exception to Phase 4's D2 (no human review) and the human-review part of P6-D1. A1 wrote "D1"; the protocol corrects it (`docs/EVALUATION_PROTOCOL_COURSES.md`, section 1.2 and Appendix B). | Owner: "Approve A1", 2026-12-05; decisions A1-1 to A1-7 (`docs/PHASE_8_LEARNING_COURSE_ARCHITECTURE.md`, section 14) |
| 2026-12-05 | **Section 28, hard rule 5 (deploy before V1 features), excepted for the learning layer.** Full-text ingestion (section 19, V1 item 1), references (V1 item 3), the global concept graph (V2 item 11) and the known-concepts filter (V2 item 13) are brought forward into section 29, ahead of Phases 9 and 10. | Owner: decisions A1-1 and A1-7, 2026-12-05 |
| 2026-12-05 | **Sources beyond arXiv abstracts.** Full text from arXiv HTML (section 1.4 non-goal amended), one level of OpenAlex references for foundation papers (section 1.4 amended), OpenAlex instead of Semantic Scholar for citation counts (section 7.5 amended), and allow-listed reference sources (Wikipedia at pinned revisions), all under `docs/SOURCES_POLICY.md` | Owner: decision A1-4, 2026-12-05; the policy itself awaits approval in A2 |
| 2026-12-07 | **Reference sources without Wikipedia.** Wikipedia stays off (policy S-2, 2026-12-06). Allow-listed arXiv papers whose full text is stored may be Teaching reference sources (A4-3); the list needs the owner's review before any check uses it | Owner: "Approve as recommended", 2026-12-07 (`docs/PHASE_8_LEARNING_A4_PLAN.md`, A4-3; policy change log P-2) |

---

*End of IMPLEMENTATION_PLAN.md*
