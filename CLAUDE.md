# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project state

research-cartographer turns an ML topic into a cited "map of the field" (themes, key papers, idea graph) via a deterministic pipeline: search → rank → extract → map. An LLM is used only for structured extraction and cluster narrative; everything else is ordinary code. Every output claim must be span-verified against real arXiv text, and ungroundable claims are dropped, not softened.

**Phase 0 (foundations)**, **Phase 1 (arXiv ingestion: `app/core/topic.py`, `app/ingestion/`, `data/topic_aliases.yaml`)**, **Phase 2 (storage: `app/storage/`, `app/pipeline/ingest.py`, Alembic)** and **Phase 3 (embeddings and ranking: `app/ml/`, `app/ranking/`, `app/pipeline/rank.py`, `eval/`)** are implemented. Phase 4 (LLM extraction) is implemented and evaluated: closed as *built, four of five automatic targets met, groundedness missed* (see `docs/PHASE_4_CLOSEOUT.md` and "Phase 4 evaluation" below; the test run is final and scored once). Phase 5 (knowledge graph: `app/graph/`, `app/pipeline/graph.py`, `app/pipeline/graph_view.py`, `data/concept_aliases.yaml`) is implemented and evaluated: closed as *built, automatic targets met, merge precision missed on other papers and not verified on our topics* (see `docs/PHASE_5_CLOSEOUT.md` and "Knowledge graph (Phase 5)" below; the test scoring is final and was run once). Phase 3 is closed as *built, evaluation inconclusive*: see `docs/PHASE_3_CLOSEOUT.md` before touching ranking weights or the two ranking fixes. Tests never touch the network (an autouse fixture blocks sockets); the Phase 1 live check is `python -m scripts.search_demo "<topic>"` run manually, and `make ingest TOPIC="<topic>"` is the end-to-end check (arXiv → SQLite; a second run adds zero rows). `docs/IMPLEMENTATION_PLAN.md` is the source of truth for the roadmap, and its build order is dependency-strict, so don't implement phases out of order. Many `Settings` fields and `config/ranking.yaml` are declared ahead of the phase that uses them (Phases 1–4) and are intentionally unused for now.

## Commands

Run from the repo root with the backend venv activated (the venv lives in `backend/.venv`). The Makefile wraps everything in `cd backend`.

- `make setup` — `pip install -e ".[dev]"`
- `make migrate` — `alembic upgrade head` (DB defaults to `data/app.db`, via `DATABASE_URL`)
- `make ingest TOPIC="rag"` — runs migrations, then searches arXiv and stores topic/papers/authors/job (`scripts/ingest.py`; hits arXiv unless the response cache is warm)
- `make rank TOPIC="rag"` — ranks the stored pool (local; embeds with `bge-small-en-v1.5`, cached in `paper_embeddings`) and prints the top 40 with score breakdowns
- `make extract TOPIC="rag"` — ranks, then extracts grounded insights for the selected papers and prints a per-paper table with cost in ₹ (`scripts/extract.py`). **Calls the Anthropic API and spends money** unless `USE_LLM_FIXTURES=true`; needs `USD_TO_INR`. A second run reuses cached insights and sends no requests
- `make graph TOPIC="rag"` — builds the topic's knowledge graph from its extracted insights, prints node and edge counts and the top concepts, and writes `data/out/<slug>.graph.json` (`scripts/graph.py`). No LLM call; needs a completed `make extract` for the topic. A second run changes nothing
- Phase 5 evaluation (`docs/EVALUATION_PROTOCOL_PHASE_5.md`): `python -m eval.concept_pairs`, `python -m eval.merge_run sweep|score-test|our-topics`, `python -m eval.regression_suite snapshot`, `python -m eval.merge_report`. Offline (`HF_HUB_OFFLINE=1` is required), each prints its plan and does nothing without `--yes`; `score-test` and `our-topics` refuse to run twice
- Phase 4 evaluation (`docs/EVALUATION_PROTOCOL.md`): `python -m eval.topic_frame`, `python -m eval.topic_runner`, `python -m eval.scirex_run inspect|extract|score|calibrate`, `python -m eval.run_report <run-id>`, `python -m eval.rehearsal <dev-topic>`, `python -m eval.download_insight_data`. Each prints its plan and does nothing without `--yes`
- `python -m eval.run_eval` — baseline evaluation on gold topics; `python -m eval.run_negatives [--close]` — separate, exploratory known-negative report (needs `python -m eval.negatives [--close]` first). Evaluation commands are offline; set `HF_HUB_OFFLINE=1` so the embedder can never download. `make truth TOPIC=... WORDS=...` fetches survey/citation evidence from OpenAlex (network)
- `make run` — uvicorn with reload on 127.0.0.1:8000 (`/api/health`, `/docs`)
- `make test` — pytest; `make check` — lint + typecheck + test (mirrors CI)
- `make lint` / `make fmt` / `make typecheck` — ruff check + format check / auto-fix / mypy
- Single test: `cd backend && python -m pytest tests/test_config.py::test_name`
- CI runs `pytest -m "not live"`. Tests that hit real external APIs must be marked `@pytest.mark.live`. Markers are strict.

Style: ruff line length 100, double quotes. mypy requires typed defs (`disallow_untyped_defs`).

## Architecture

Layering is a hard rule. Dependencies point downward only:

```
api → pipeline → {ingestion, ml, ranking, extraction, graph, landscape} → storage
```

- `app/config.py` and `app/logging_conf.py` are at the very bottom and must not import from other application modules.
- `app/main.py` is the **only** place allowed to wire layers together. `create_app(settings=None)` builds the app (logging, CORS, routers). Add new routers via `app.include_router` there. The module-level `app = create_app()` is what uvicorn loads.
- Config goes only through `get_settings()` (`lru_cache`d `Settings`). No module reads `os.environ` directly. `.env` is looked up at the repo root, then in `backend/`. `ALLOWED_ORIGINS` is a comma-separated string, exposed as `allowed_origins_list`, to avoid pydantic-settings' JSON parsing requirement.
- Routers live in `app/api/routers/`, one per resource group.
- `app/pipeline/` is where ingestion (network, no DB) meets storage (DB, no network); only it may import both. `ingest_topic()` commits the job as `running` before the network call, then commits results in one transaction; failures roll back the batch and leave a `failed` job.

### Storage (Phase 2)

- `app/storage/models.py` defines all 15 tables from plan §6.2 up front, even ones later phases fill. Enums are stored as lowercase values with CHECK constraints; constraint names come from the naming convention. Beyond the plan text: unique `authors.name_norm`, partial unique indexes (one queued/running job per topic, one current landscape per topic, global graph-edge dedupe), `landscapes.job_id`, `jobs.lease_expires_at` (migration `0002`), and from migration `0003` `insights.status` (`ok`/`unusable`/`failed`, so failed papers are cached too), `insights.source_hash` (title+abstract hash; a cached insight whose hash no longer matches the paper is stale) and `llm_calls.cost_inr`. `insights.problem`, `method_summary` and `paper_type` are nullable: a field the verifier dropped is NULL, never a placeholder, and `failed` rows carry no content. `0003`'s downgrade refuses to run while such NULL rows exist rather than deleting them. Migration `0004` makes `llm_calls` a ledger of provider requests: one row per request sent (retries and repairs included), written as `in_flight` before sending and settled after, with `paper_id`, `attempt`, `cost_usd`, a CHECK on `status`, and nullable tokens/latency/cost (NULL = the provider reported no usage, never 0). Insight-cache hits get no row. `0004` refuses to upgrade over an unknown status and to downgrade over NULL usage.
- Repositories (`repositories.py`) `flush()` but never `commit()`; the caller owns the transaction. Storage must not import ingestion, so `PaperRepository` takes anything matching the `PaperLike` protocol (`PaperDTO` does), and `normalise_key` is a copy of `text_clean.title_key` pinned equal by a test. No raw SQL outside migrations.
- `JobRepository` is a state machine: queued → running → complete/failed/cancelled, terminal states have no exit, stages only move forward, progress never decreases. `create` raises `ActiveJobExists`; the partial unique index is the real guarantee.
- SQLite foreign keys are off by default; `make_engine` switches them on. Relative SQLite paths resolve against the repo root, not the CWD.
- Schema changes need a new Alembic revision, never an edit to `0001`. When autogenerating, hand-remove the duplicate per-enum CHECK constraints it emits (and `create_constraint=True` on the enum columns). `tests/test_storage_schema.py` fails on any drift between models and migrations.
- Topic identity is the slug. A topic that resolves to an alias entry uses the entry's key (`RAG` and `retrieval augmented generation` → `rag`). Known gap: an acronym learned from abstracts (not in the table) and its long form still get different slugs.

### LLM client (Phase 4)

- `app/llm/` may import only `app.llm.*` and `app.config`: never storage or extraction. The database-backed request ledger therefore belongs in `app/pipeline/`; `app/llm/ledger.py` holds only the `RequestLedger` protocol, the pure `BudgetPolicy` and an `InMemoryLedger` for tests. Status strings in `app/llm/types.py` are pinned equal to `LLMCallStatus` by a test.
- `LLMClient.complete_json(request, parse)` is one logical call: up to 4 attempts, each reserving a ledger slot before it is sent and settled exactly once, even on cancellation. The concurrency semaphore covers only the send, never a backoff sleep. Retried: 429 with `retry-after` (≤ 60 s; longer ends the call), 5xx, 529, timeouts, connection errors. Any other 4xx, or a 429 without `retry-after`, raises `FatalProviderError`. Parse failures, `max_tokens` and refusals settle as `invalid_output` / `truncated` / `refused` and raise `UnusableReply`; repairs are the caller's decision.
- Providers sit behind the `Provider` protocol, chosen by `make_provider(settings)`. `AnthropicProvider` passes the key, base URL and timeout explicitly with SDK retries off (`max_retries=0`), sends structured outputs via `output_config` and no `thinking` or sampling parameters. Gemini is deferred and fails loudly. An empty `ANTHROPIC_API_KEY` refuses to start, and so does a missing `USD_TO_INR` (no default rate is invented).
- Fixture mode (`USE_LLM_FIXTURES`) replays `<LLM_FIXTURES_DIR>/<prompt_version>/<paper_id>.json` in order, records calls as `fixture/<model>` at a known cost of 0 (so fixture output never enters the real model's cache key), and treats a missing fixture as a hard error, never a fallback to the API.
- Prompts live in `app/llm/prompts/` (`extract_v1.txt`; `extract_v2.txt` adds a word budget for claims in rule 8; `extract_v3.txt`, the current one, adds a 20-word budget for quotes in rule 2), each version pinned to its file's sha256 by `registry.py`; the version is part of the insight cache key, so a changed prompt needs a new version, never an edit.
- `app/extraction/extractor.py` runs the repair ladder (≤ 2 logical calls per paper: one repair for invalid JSON or a schema breach, one re-ask for `max_tokens`, none for a refusal) and grounds the result; transport, budget, fatal and job errors propagate instead of becoming results. `runner.py` uses a fixed worker pool (`LLM_CONCURRENCY`), so the ledger never reserves a slot per paper up front. `extraction` may import `app.llm`, never storage.
- `app/pipeline/llm_ledger.py` (`DatabaseLedger`) reserves each request in one transaction: `JobRepository.hold` (locks the job row; only while `running` with an unexpired lease), count the job's requests, `BudgetPolicy.admit`, insert the `in_flight` row, commit. `app/pipeline/extract.py` runs one job search → rank → extract, copying the ingest job's `search` checkpoint (with `source_job_id`) so `make rank` still finds its pool. A cached `ok` / `unusable` / `failed` insight with an unchanged source hash is reused; stale insights, transport failures, budget-skipped and interrupted papers are never cached and are retried next run. Each insight is committed before the job's progress, so a reaped job keeps it.
- `app/llm/pricing.py` holds dated USD prices; an unknown model raises rather than costing 0. The budget counts every request and treats in-flight or unknown-cost requests at their worst case (UTF-8 input bytes at the dearest input rate, plus `max_tokens` of output).

## Knowledge graph (Phase 5)

- `app/graph/` is pure: no session, repository, network or LLM. It may import `app.graph.*`, `app.config` and enums from `app.storage.models`; the embedder is injected. Database work is in `app/pipeline/graph.py` (the stage) and `app/pipeline/graph_view.py` (a read-only loader). `app/graph/dto.py` depends only on Pydantic so a future router can import it.
- Resolution order is fixed: string rules (`normalise.py`) → alias table (`data/concept_aliases.yaml`) → embedding merge → new concept. The alias table always wins. A concept is its normalised label, globally (one concept per string, whatever the kind); only the embedding stage is kind-scoped. Each concept has one vector (its display label's), never updated, and labels are compared with concept vectors only, so merges cannot chain. A stored concept keeps its stored kind for the merge filter.
- `concept_merge_threshold` is **0.98**, chosen on SciCo development data by the pre-registered rule; the plan's 0.86 gave merge precision 0.49 there. Do not change it, the normaliser's rules or the alias table's role without a new evaluation: SciCo's test split has been scored once, so any re-score is "after test exposure". Never write alias entries with sight of SciCo, SciREX or `test-1` data.
- Concepts come only from `method_name`, `techniques[]`, `tasks[]` and `datasets[]` of `ok` insights. `problem` (a sentence), metric names, contributions and limitations never become concepts; `builds_on[]` strings never create concepts (title match → paper→paper, else exact/alias lookup → paper→concept, else no edge). Kinds `problem` and `architecture` are unused.
- Every stored edge has an `insight_id`: the edge types cannot be built without one, the repository refuses one, and each graph build deletes any global edge whose `insight_id` became NULL (the foreign key is `ON DELETE SET NULL`, and re-extracting a paper replaces its insight row). `RELATED_TO` is never stored: the serialiser computes it by the `cooccurrence_v1` rule (≥ 3 shared papers in the topic, normalised PMI > 0) and each such edge lists its supporting papers and insight ids.
- Edges are global rows (`landscape_id IS NULL`) replaced per source paper on each build; `mention_count`, `kind` and `first_seen_paper_id` are recomputed from edges, never incremented. Consequences: a re-run changes nothing; a topic's graph depends on which topics were built before it; a paper shared by two topics takes the edges of the last build.
- Pruning and the 120-node cap are display-only and use topic-local mention counts (a concept with one mention in the topic is dropped unless a paper there introduces it). The serialiser drops and counts any edge without an `insight_id`. Paper `role` and `theme_id` are pass-through inputs for Phase 6; paper sizes are a constant until citation counts exist.
- The graph stage creates its own job and copies the `search`, `rank` and `extract` checkpoints forward, so `make rank` and `make extract` still find their pool. A later ingest or extract hides the graph until `make graph` is run again.
- Evaluation rules: nothing is verified or estimated on our own topics; SciCo and SciREX figures are "verified (other papers)" and are reported beside the plan's target, never in its place; the AI-labelled stage (protocol section 7) is deferred. `eval/regression/concept_merge_regression.yaml` is a CI snapshot of the frozen system's decisions: **not evidence**, asserts no precision figure, and no number computed on it may be reported. Regenerate it only on purpose, with the reason in the commit message.

## Phase 4 evaluation (Stage E)

- `docs/EVALUATION_PROTOCOL.md` is a pre-registration: it fixed what is measured and how it is judged before any data. Any change goes in its deviation log (section 16) with date and reason, and never because of results. Decisions D1 to D6 are in section 13: no human or expert review and no AI judge, so **nothing may be reported as verified precision on our own topics**; every number carries an evidence level (verified on other papers, provisional, diagnostic, not measured).
- Evaluation runs write only under `data/eval/` (gitignored): each run has its own SQLite database, and the runner refuses `data/app.db`. They record every arXiv response, model reply (replayable through `FixtureProvider`) and reserved worst-case cost, so reports are rebuilt offline (`eval/run_report.py`, which stops if the database and the recordings disagree).
- Spending is capped at INR 150 across the whole protocol (`data/eval/spend.json`); an extraction starts only if one job's worst case still fits. Paid steps need `USD_TO_INR`, `ANTHROPIC_API_KEY` and `EXTRACTION_MODEL=claude-haiku-5-5` (the only priced model), and each needs explicit approval.
- Topics come from a frozen frame (`eval/topic_frame.py`; the committed copy in `eval/frames/`): uniformly drawn seed papers with LLM-written, automatically accepted phrases, plus hand-written edge topics. The five existing pools are development only; the test split is scored once.
- SciREX (`eval/scirex.py`, the only external source in use) gives precision and recall verified *on other papers* for `datasets`, `tasks`, metric names and `method_name`; the role-rule correction for `datasets` on our topics is provisional and reported only if section 9's conditions hold. Documents are kept only if the release's "document :" marker identifies the title and abstract.
- `eval/rehearsal.py` runs development topics against live arXiv and the real embedder with a free local stand-in for Claude, under `data/eval-rehearsal/`. Its reports are headed REHEARSAL and give no verdicts: they test plumbing, never extraction.

## Ranking and evaluation (Phase 3)

- `Ranker` (`app/ranking/`) is a weighted fusion of semantic, BM25, recency and influence (`config/ranking.yaml`), then MMR and role assignment. Cosine similarity is plain numpy and BM25 is a small in-repo implementation; FAISS was dropped on purpose (keep it in mind only for a future global index). A degenerate signal (all values equal, or influence with no citations) is dropped and the remaining weights renormalised. `papers.citation_count` is NULL until citation enrichment is built, so influence is currently dropped.
- Two ranking fixes exist and are **off by default** (`foundation_slots: 0`, `mmr_center: false`). Do not enable either or change the weights without new evidence; the evidence so far is inconclusive (`docs/PHASE_3_CLOSEOUT.md`).
- `eval/` is offline and reproducible: frozen pools (`eval/pools/`, neighbour-only pools in `eval/pool_neighbours/`), gold files generated from labelling sheets (`eval/labels/`). AI-made labels are never treated as human-approved: provenance (`human` / `evidence-verified`) is recorded and uncertain papers stay uncertain instead of being forced to a grade. Do not change `eval/run_eval.py` gates to obtain a pass.
- Known-negative reports (`eval/run_negatives.py`) are exploratory and separate from the baseline gates; never tune weights on them, and never pick negatives using a ranker score.

## Phase 1 behaviour worth knowing

Unknown single-token acronyms (not in `topic_aliases.yaml`) are expanded at search time: `app/ingestion/acronyms.py` mines `Long Form (ACR)` definitions from the first-pass abstracts (Schwartz-Hearst), keeps long forms defined in ≥3 papers, and runs one extra scoped query (`SearchResult.learned_expansions`). Semantic Scholar enrichment (§7.5) is not built, so `papers.citation_count` stays NULL.

## Known Risks and Future Requirements

Stale-job recovery (a process killed mid-run leaves a `running` job that blocks its topic through the unique active-job index).

### Current limitations (as implemented today)

- Jobs carry a lease (`jobs.lease_expires_at`, migration `0002`, `JOB_LEASE` = 20 min, plan §14.3). `start()`, `update_progress()` and `advance_stage()` renew it; a stage with no progress point calls `renew_lease()`. `JobRepository.fail_stale()` fails `running` jobs whose lease has expired with `error_type="Abandoned"`, so a long job that keeps reporting progress is never reaped. Only `ingest_topic` calls it, for its own topic, before creating a job. Nothing runs it at startup.
- Every `JobRepository` write first runs a conditional no-op UPDATE on the job's expected status (`_guard`), so a write after another session reaped or finished the job raises `JobAbandoned` instead of overwriting that outcome; `fail_stale` re-checks status and lease the same way, so it never reaps a job that renewed after the sweep's select.
- Reaped-job tolerance: before writing results a worker calls `ensure_running(job_id)`, which reloads the row and raises `JobAbandoned` if the job is no longer `running`; the results are discarded. Error handlers must check the job is still `running` before calling `fail()`/`cancel()`, so the original exception is never masked (`ingest_topic` does this). New long-running stages must follow the same pattern.
- The lease is a single constant, not a per-job setting. `ingest_topic` makes one long network call and cannot renew mid-call, so it relies on the 20-min default.
- `queued` jobs are never reaped: `jobs` has no `created_at`, and a queued job has no lease. None persist today because `ingest_topic` creates and starts a job in one commit.
- Recovery is lazy: it happens only when that same topic is ingested again.

### Future requirements (not built; do not implement ahead of the phase)

- **Before Phase 7 (enqueue and worker):** add `jobs.created_at` (new Alembic revision, never edit `0001`) so queued jobs can be aged. Define safe queued-job recovery: reaping versus re-dispatching must not silently drop work that was legitimately enqueued.
- **Phase 7 worker startup recovery (plan §14.3):** must work with multiple workers. Reap only jobs whose lease has expired, never "everything that is `running` at startup", because another worker's live job would be killed. The reap is already an atomic conditional update on status and lease (`fail_stale`); keep it that way. Honour `RESUME_JOBS` (resume from `stage` versus fail).

## Subagent team (development only)

Six project subagents live in `.claude/agents/`. They are development assistants for this session; the application itself has no agents. The main session stays the orchestrator: it talks to the user, owns git, `CLAUDE.md`, `README.md`, `docs/` (except evaluation docs), `backend/pyproject.toml`, `.gitignore`, and every schema or dependency decision, and it runs the final `make check`.

| Agent | Writes | Use for |
|---|---|---|
| `synthesis-engineer` | `app/graph/`, `app/landscape/`, new prompts, graph/map stage modules | Phases 5 and 6 |
| `platform-engineer` | orchestrator, worker, `app/api/`, observability, Docker, CI, deploy config | Phase 7, Phase 9 hardening, Phase 10 |
| `frontend-engineer` | `frontend/` only | Phase 8 |
| `eval-engineer` | `eval/`, eval tests, `docs/EVALUATION.md` | gold sets before the code they measure; Phase 9 evaluation |
| `invariant-reviewer` | nothing (read-only) | every phase task, before a commit is proposed |
| `security-reliability-reviewer` | nothing (read-only) | endpoints, worker, prompts, frontend rendering, Docker/CI/deploy |

- Delegate one plan step at a time, with the step id and the files in play. Small or cross-cutting changes stay in the main session.
- One writer at a time in `backend/`. Parallel runs are only for work with disjoint files and no shared result: the two reviewers on a finished change; `eval-engineer` building a gold set while `synthesis-engineer` builds the code it will measure; `frontend-engineer` beside backend hardening.
- Reviewers get the task and the list of changed files, and report findings; the implementer (or the main session) fixes them. Do not ask a reviewer to re-check what the other covers.
- Subagents never commit, push, deploy, change the schema, add dependencies, or run paid or live commands; they return the request and the main session asks the user.

## Testing notes

`tests/conftest.py` has an autouse fixture that clears the `get_settings` cache around every test. Tests that override env vars rely on this, so call `get_settings.cache_clear()` yourself if you change env mid-test. The `client` fixture uses an in-process `TestClient` over a fresh `create_app()`. The `db_engine` / `db_session` fixtures build a fresh temp SQLite file with the real Alembic migration (not `create_all`); `tests/factories.py` builds real `PaperDTO`s (`make_dto`, `make_dtos`). Ingest tests reuse `make_client` / `ok` / `FakeClock` from `tests/test_arxiv_client.py` to mock arXiv.

## Docker

`docker-compose.yml` builds from `backend/` and mounts `./data` at `/app/data`, overriding `DATA_DIR` and `CACHE_DIR`. `data/` contents are gitignored.
