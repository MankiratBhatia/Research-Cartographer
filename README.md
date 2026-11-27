# research-cartographer

Enter a machine-learning topic — "retrieval augmented generation", "mixture of experts" —
and get back a **map of the field** rather than a list of papers: the main lines of work
grouped into themes, the seminal and current papers inside each, the key ideas each paper
contributed, and a graph of how those ideas connect. Every claim in the output is traceable
to a verbatim span of text in a real arXiv paper; anything that cannot be grounded is
dropped rather than softened.

Built as a deterministic four-stage pipeline — search → rank → extract → map — where a
language model is used only for the two things that genuinely require one (structured
extraction from paper text, and natural-language synthesis of clusters). Everything else is
ordinary code and standard ML models.

> **Status: Phases 0–7 built; running in Development Mode.**
> The pipeline (search → rank → extract → graph → map) runs as one checkpointed, resumable job
> behind an HTTP API (`/api/landscapes`, `/api/jobs`, `/api/papers`, `/api/topics`,
> `/api/health`) with an in-process or stand-alone worker. Phase 8, the **NOVARA** web client
> under `frontend/`, is in progress: its foundation is built (see
> `docs/PHASE_8_C2_FOUNDATION.md`). `docs/IMPLEMENTATION_PLAN.md` holds the roadmap and
> `docs/PHASE_7_CLOSEOUT.md` says where Phase 7 stands.
>
> **Development Mode (the default) spends nothing:** the API serves the stored landscapes and
> refuses new builds with a typed `503 NEW_JOBS_DISABLED`, which `GET /api/health` also reports.
> The four demo landscapes in the local database were built at zero spend, so their theme
> labels and overviews are deterministic fallbacks, and each one's coverage statement says so.
> Generation Mode is the same build with two settings changed; see
> [docs/DEVELOPMENT_MODE.md](docs/DEVELOPMENT_MODE.md).

---

## Requirements

- Python 3.11 or newer
- Node.js 24 (LTS; the exact version is in `frontend/.nvmrc`) and npm 11, for the frontend only
- Docker and Docker Compose (optional, for the container workflow)
- `make` (optional; every target has a raw-command equivalent below)

## Quick start (local)

```bash
# 1. Clone and enter the project
git clone https://github.com/MankiratBhatia/research-cartographer.git
cd research-cartographer

# 2. Create your local environment file
cp .env.example .env

# 3. Create and activate a virtual environment (inside backend/)
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
cd ..

# 4. Install dependencies
make setup                       # or: cd backend && pip install -e ".[dev]"

# 5. Run the API
make run                         # or: cd backend && uvicorn app.main:app --reload
```

Then open:

- <http://localhost:8000/api/health> — liveness, readiness and whether new builds are accepted
- <http://localhost:8000/docs> — interactive API documentation
- <http://localhost:8000/api/topics> — the topics that have a landscape

To build a demo landscape with no model request, for a topic that is already extracted:

```bash
make seed-offline TOPIC="rag"            # zero spend: fallback labels, template overview
make e2e-fixtures                        # server + worker end to end on recorded data
```

Commands that call the model (`make extract`, `make landscape`, `make worker`, and the API in
Generation Mode) spend money unless `USE_LLM_FIXTURES=true`.

## Quick start (Docker)

```bash
cp .env.example .env
docker compose up --build
```

The API is published on <http://localhost:8000> with the same endpoints.

## Development commands

| Command | What it does |
|---------|--------------|
| `make setup` | Install backend dependencies including dev tools |
| `make run` | Start the API with auto-reload |
| `make test` | Run the test suite |
| `make lint` | Check code style and import ordering |
| `make fmt` | Auto-fix formatting and fixable lint errors |
| `make typecheck` | Run static type checking |
| `make check` | Everything CI runs: lint + typecheck + test |
| `make docker-up` | Build and start the stack in Docker |
| `make docker-down` | Stop the Docker stack |
| `make migrate` | Apply database migrations |
| `make ingest` / `rank` / `extract` / `graph` / `landscape` `TOPIC=...` | Run one pipeline stage from the CLI (`extract` and `landscape` call the model) |
| `make worker` | Run queued jobs until Ctrl-C (each job calls the model) |
| `make seed-offline TOPIC=...` | Build a stored landscape for an extracted topic with no model request |
| `make import-recorded SOURCE=...` | Copy extracted topics from a recorded development run |
| `make e2e-fixtures` | Zero-spend end-to-end check on recorded data (FIXTURE-ONLY report) |
| `make openapi` | Write `docs/api/openapi.json`, the API contract |
| `make frontend-setup` | Install the frontend's locked dependencies (`npm ci`) |
| `make frontend-dev` | Start the NOVARA web client on http://localhost:5173 (proxies `/api` to `make run`) |
| `make frontend-check` | Frontend API-type freshness, typecheck, lint, format, unit tests, bundle secret/CSP scan |
| `make frontend-e2e` | Build, then Playwright browser tests against recorded API responses |
| `make frontend-types` | Regenerate the frontend's API types after `make openapi` |
| `make check-all` | Backend and frontend checks together |

## Project layout

```
research-cartographer/
├── backend/
│   ├── app/
│   │   ├── config.py          Settings, loaded from environment / .env
│   │   ├── main.py            FastAPI app assembly (entry point)
│   │   ├── api/               Routers, typed errors, readiness, request/response models
│   │   ├── pipeline/          Stages, orchestrator, seeding and import tools
│   │   ├── worker/            The job worker (in the API process or `make worker`)
│   │   ├── ingestion/         arXiv client, response cache, topic expansion
│   │   ├── ml/ ranking/       Embeddings and ranking
│   │   ├── llm/ extraction/   Model client, providers, prompts, grounded extraction
│   │   ├── graph/ landscape/  Knowledge graph and landscape assembly (pure)
│   │   └── storage/           Models, repositories, Alembic migrations
│   ├── tests/
│   └── pyproject.toml         Dependencies + ruff/mypy/pytest config
├── config/ranking.yaml        Ranking weights
├── data/                      Local database, caches, outputs (gitignored)
├── docs/                      Plan, protocols, phase closeouts, API contract (docs/api/)
├── eval/                      Offline evaluation harnesses
├── frontend/                  NOVARA web client (React, Vite, TypeScript; Phase 8)
├── scripts/                   CLI entry points
├── docker-compose.yml
├── Makefile
└── .github/workflows/ci.yml
```

## Configuration

All configuration is read through a single validated `Settings` object in
`backend/app/config.py`. Copy `.env.example` to `.env` and edit it; never commit `.env`.
Whether the API accepts new (paid) builds is decided by `LANDSCAPE_GLOBAL_LIMIT_PER_HOUR`
(default `0`: none), `API_RUN_WORKER` (default `false`) and the kill-switch
`API_ACCEPT_NEW_JOBS`; see [docs/DEVELOPMENT_MODE.md](docs/DEVELOPMENT_MODE.md).

## Architecture rules

Dependencies point downward only:

```
api → pipeline → {ingestion, ml, ranking, extraction, graph, landscape} → storage
```

`config.py` and `logging_conf.py` sit beneath all of it and import nothing from the
application. `main.py` is the single assembly point permitted to wire layers together; the
worker's own entry point (`app.worker.runner.run_worker`) wires the worker when it runs alone.

## License

MIT — see [LICENSE](LICENSE).
