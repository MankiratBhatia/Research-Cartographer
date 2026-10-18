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

> **Status: Phase 1 (arXiv ingestion) complete.**
> Phase 0 provides the skeleton, configuration, logging, health endpoint, tests, container and
> CI. Phase 1 adds topic normalisation and alias expansion, a rate-limited arXiv client with an
> on-disk response cache, abstract cleaning and deduplication. Storage begins in Phase 2. See
> `docs/IMPLEMENTATION_PLAN.md` for the full roadmap.
>
> Try ingestion (hits arXiv; cached afterwards):
> `cd backend && python -m scripts.search_demo "retrieval augmented generation"`

---

## Requirements

- Python 3.11 or newer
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

- <http://localhost:8000/api/health> — health check
- <http://localhost:8000/docs> — interactive API documentation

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

## Project layout

```
research-cartographer/
├── backend/
│   ├── app/
│   │   ├── config.py          Settings, loaded from environment / .env
│   │   ├── logging_conf.py    Structured JSON logging
│   │   ├── main.py            FastAPI app assembly (entry point)
│   │   └── api/routers/       One router per resource group
│   ├── tests/
│   ├── Dockerfile
│   └── pyproject.toml         Dependencies + ruff/mypy/pytest config
├── config/ranking.yaml        Ranking weights (Phase 3)
├── data/                      Local database, caches, indexes (gitignored)
├── docker-compose.yml
├── Makefile
└── .github/workflows/ci.yml
```

## Configuration

All configuration is read through a single validated `Settings` object in
`backend/app/config.py`. Copy `.env.example` to `.env` and edit it; never commit `.env`.
Variables belonging to later phases are declared already and are unused until then.

## Architecture rules

Dependencies point downward only:

```
api → pipeline → {ingestion, ml, ranking, extraction, graph, landscape} → storage
```

`config.py` and `logging_conf.py` sit beneath all of it and import nothing from the
application. `main.py` is the single assembly point permitted to wire layers together.

## License

MIT — see [LICENSE](LICENSE).
