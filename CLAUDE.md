# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project state

research-cartographer turns an ML topic into a cited "map of the field" (themes, key papers, idea graph) via a deterministic pipeline: search → rank → extract → map. An LLM is used only for structured extraction and cluster narrative; everything else is ordinary code. Every output claim must be span-verified against real arXiv text, and ungroundable claims are dropped, not softened.

**Phase 0 (foundations)** and **Phase 1 (arXiv ingestion: `app/core/topic.py`, `app/ingestion/`, `data/topic_aliases.yaml`)** are implemented. Tests never touch the network (an autouse fixture blocks sockets); the Phase 1 live check is `python -m scripts.search_demo "<topic>"` run manually. `docs/IMPLEMENTATION_PLAN.md` is the source of truth for the roadmap, and its build order is dependency-strict, so don't implement phases out of order. Many `Settings` fields and `config/ranking.yaml` are declared ahead of the phase that uses them (Phases 1–4) and are intentionally unused for now.

## Commands

Run from the repo root with the backend venv activated (the venv lives in `backend/.venv`). The Makefile wraps everything in `cd backend`.

- `make setup` — `pip install -e ".[dev]"`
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

## Testing notes

`tests/conftest.py` has an autouse fixture that clears the `get_settings` cache around every test. Tests that override env vars rely on this, so call `get_settings.cache_clear()` yourself if you change env mid-test. The `client` fixture uses an in-process `TestClient` over a fresh `create_app()`.

## Docker

`docker-compose.yml` builds from `backend/` and mounts `./data` at `/app/data`, overriding `DATA_DIR` and `CACHE_DIR`. `data/` contents are gitignored.
