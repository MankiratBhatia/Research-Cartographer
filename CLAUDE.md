# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project state

research-cartographer turns an ML topic into a cited "map of the field" (themes, key papers, idea graph) via a deterministic pipeline: search → rank → extract → map. An LLM is used only for structured extraction and cluster narrative; everything else is ordinary code. Every output claim must be span-verified against real arXiv text, and ungroundable claims are dropped, not softened.

**Phase 0 (foundations)**, **Phase 1 (arXiv ingestion: `app/core/topic.py`, `app/ingestion/`, `data/topic_aliases.yaml`)** and **Phase 2 (storage: `app/storage/`, `app/pipeline/ingest.py`, Alembic)** are implemented; Phase 3 (embeddings, ranking) is next. Tests never touch the network (an autouse fixture blocks sockets); the Phase 1 live check is `python -m scripts.search_demo "<topic>"` run manually, and `make ingest TOPIC="<topic>"` is the end-to-end check (arXiv → SQLite; a second run adds zero rows). `docs/IMPLEMENTATION_PLAN.md` is the source of truth for the roadmap, and its build order is dependency-strict, so don't implement phases out of order. Many `Settings` fields and `config/ranking.yaml` are declared ahead of the phase that uses them (Phases 1–4) and are intentionally unused for now.

## Commands

Run from the repo root with the backend venv activated (the venv lives in `backend/.venv`). The Makefile wraps everything in `cd backend`.

- `make setup` — `pip install -e ".[dev]"`
- `make migrate` — `alembic upgrade head` (DB defaults to `data/app.db`, via `DATABASE_URL`)
- `make ingest TOPIC="rag"` — runs migrations, then searches arXiv and stores topic/papers/authors/job (`scripts/ingest.py`; hits arXiv unless the response cache is warm)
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

- `app/storage/models.py` defines all 15 tables from plan §6.2 up front, even ones later phases fill. Enums are stored as lowercase values with CHECK constraints; constraint names come from the naming convention. Beyond the plan text: unique `authors.name_norm`, partial unique indexes (one queued/running job per topic, one current landscape per topic, global graph-edge dedupe), and `landscapes.job_id`.
- Repositories (`repositories.py`) `flush()` but never `commit()`; the caller owns the transaction. Storage must not import ingestion, so `PaperRepository` takes anything matching the `PaperLike` protocol (`PaperDTO` does), and `normalise_key` is a copy of `text_clean.title_key` pinned equal by a test. No raw SQL outside migrations.
- `JobRepository` is a state machine: queued → running → complete/failed/cancelled, terminal states have no exit, stages only move forward, progress never decreases. `create` raises `ActiveJobExists`; the partial unique index is the real guarantee.
- SQLite foreign keys are off by default; `make_engine` switches them on. Relative SQLite paths resolve against the repo root, not the CWD.
- Schema changes need a new Alembic revision, never an edit to `0001`. When autogenerating, hand-remove the duplicate per-enum CHECK constraints it emits (and `create_constraint=True` on the enum columns). `tests/test_storage_schema.py` fails on any drift between models and migrations.
- Topic identity is the slug. A topic that resolves to an alias entry uses the entry's key (`RAG` and `retrieval augmented generation` → `rag`). Known gap: an acronym learned from abstracts (not in the table) and its long form still get different slugs.

## Phase 1 behaviour worth knowing

Unknown single-token acronyms (not in `topic_aliases.yaml`) are expanded at search time: `app/ingestion/acronyms.py` mines `Long Form (ACR)` definitions from the first-pass abstracts (Schwartz-Hearst), keeps long forms defined in ≥3 papers, and runs one extra scoped query (`SearchResult.learned_expansions`). Semantic Scholar enrichment (§7.5) is not built, so `papers.citation_count` stays NULL.

## Known Risks and Future Requirements

Stale-job recovery (a process killed mid-run leaves a `running` job that blocks its topic through the unique active-job index).

### Current limitations (as implemented today)

- `JobRepository.fail_stale()` fails `running` jobs whose `started_at` is older than `STALE_JOB_AFTER` (20 min, plan §14.3) with `error_type="Abandoned"`. Only `ingest_topic` calls it, for its own topic, before creating a job. Nothing runs it at startup.
- Age is time since *start*, not since last activity. A healthy job running longer than 20 min would be reaped; when it finishes, `complete()` raises `InvalidJobTransition` and the error handler's `fail()` raises again, masking the original error. Its batch is rolled back, so no bad data is saved. Harmless for `ingest` (seconds), not for long jobs.
- `queued` jobs are never reaped: `jobs` has no `created_at`, and a NULL `started_at` never matches the age filter. None persist today because `ingest_topic` creates and starts a job in one commit.
- Recovery is lazy: it happens only when that same topic is ingested again.

### Future requirements (not built; do not implement ahead of the phase)

- **Before Phase 4 (long LLM extraction):** replace the fixed age check with a heartbeat/lease. A running job renews a lease as it makes progress, and "stale" means the lease expired. This needs a new column and a new Alembic revision. The finish path must also tolerate a job that was reaped underneath it (discard its results, no masked error).
- **Before Phase 7 (enqueue and worker):** add `jobs.created_at` (new Alembic revision, never edit `0001`) so queued jobs can be aged. Define safe queued-job recovery: reaping versus re-dispatching must not silently drop work that was legitimately enqueued.
- **Phase 7 worker startup recovery (plan §14.3):** must work with multiple workers. Reap only jobs whose lease has expired, never "everything that is `running` at startup", because another worker's live job would be killed. Make the reap an atomic conditional update on status and lease, so two workers cannot both reap the same job or race a job that just renewed. Honour `RESUME_JOBS` (resume from `stage` versus fail).

## Testing notes

`tests/conftest.py` has an autouse fixture that clears the `get_settings` cache around every test. Tests that override env vars rely on this, so call `get_settings.cache_clear()` yourself if you change env mid-test. The `client` fixture uses an in-process `TestClient` over a fresh `create_app()`. The `db_engine` / `db_session` fixtures build a fresh temp SQLite file with the real Alembic migration (not `create_all`); `tests/factories.py` builds real `PaperDTO`s (`make_dto`, `make_dtos`). Ingest tests reuse `make_client` / `ok` / `FakeClock` from `tests/test_arxiv_client.py` to mock arXiv.

## Docker

`docker-compose.yml` builds from `backend/` and mounts `./data` at `/app/data`, overriding `DATA_DIR` and `CACHE_DIR`. `data/` contents are gitignored.
