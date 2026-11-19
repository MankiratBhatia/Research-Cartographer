# research-cartographer — developer commands
# Assumes the backend virtualenv is activated (see README).

PYTHON ?= python
BACKEND := backend

.PHONY: help setup migrate ingest truth rank extract graph landscape worker run test lint fmt typecheck eval check docker-up docker-down docker-build clean

help:
	@echo "setup         Install backend dependencies (dev extras included)"
	@echo "migrate       Apply database migrations (alembic upgrade head)"
	@echo "ingest        Search arXiv and store papers: make ingest TOPIC=\"rag\""
	@echo "truth         Fetch survey and citation evidence (network): make truth TOPIC=\"rag\""
	@echo "rank          Rank a stored topic's papers: make rank TOPIC=\"rag\""
	@echo "extract       Extract insights for a topic's top papers (LLM): make extract TOPIC=\"rag\""
	@echo "graph         Build a topic's knowledge graph, no LLM; writes data/out/<slug>.graph.json: make graph TOPIC=\"rag\""
	@echo "landscape     Build a topic's landscape (LLM: labels and overview); writes data/out/<slug>.json: make landscape TOPIC=\"rag\" [FORCE=1]"
	@echo "worker        Run the pipeline worker until Ctrl-C (LLM: each job it runs spends money)"
	@echo "run           Start the API with auto-reload on http://localhost:8000"
	@echo "test          Run the test suite"
	@echo "lint          Check code style and import order"
	@echo "fmt           Auto-fix formatting and fixable lint errors"
	@echo "typecheck     Run static type checking"
	@echo "eval          Run the evaluation suite (placeholder until Phase 9)"
	@echo "check         Run lint + typecheck + test (what CI runs)"
	@echo "docker-build  Build the backend container image"
	@echo "docker-up     Start the stack in Docker"
	@echo "docker-down   Stop the Docker stack"
	@echo "clean         Remove caches and build artefacts"

setup:
	cd $(BACKEND) && $(PYTHON) -m pip install --upgrade pip
	cd $(BACKEND) && $(PYTHON) -m pip install -e ".[dev]"

migrate:
	cd $(BACKEND) && $(PYTHON) -m alembic upgrade head

ingest: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make ingest TOPIC="rag"' >&2; exit 2)
	$(PYTHON) -m scripts.ingest "$(TOPIC)"

truth:
	@test -n "$(TOPIC)" || (echo 'usage: make truth TOPIC="rag" [WORDS="retrieval augmented"]' >&2; exit 2)
	$(PYTHON) -m scripts.survey_truth "$(TOPIC)" $(if $(WORDS),--name-words $(WORDS),)

rank: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make rank TOPIC="rag"' >&2; exit 2)
	$(PYTHON) -m scripts.rank "$(TOPIC)"

# Calls the Anthropic API (spends money) unless USE_LLM_FIXTURES=true; needs USD_TO_INR.
extract: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make extract TOPIC="rag"' >&2; exit 2)
	$(PYTHON) -m scripts.extract "$(TOPIC)"

# No LLM call: stored insights -> concepts and edges, then the graph JSON. Uses the local
# embedding model (downloaded on first use if not cached, as for `make rank`).
graph: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make graph TOPIC="rag"' >&2; exit 2)
	$(PYTHON) -m scripts.graph "$(TOPIC)"

# Calls the Anthropic API (at most 16 requests) unless USE_LLM_FIXTURES=true; needs USD_TO_INR.
# An unchanged re-run sends nothing. FORCE=1 (exactly 1; any other value is ignored) builds
# a new version and pays again.
landscape: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make landscape TOPIC="rag" [FORCE=1]' >&2; exit 2)
	$(PYTHON) -m scripts.landscape "$(TOPIC)" $(if $(filter 1,$(FORCE)),--force,)

# Runs queued jobs until Ctrl-C. Each job calls the Anthropic API unless USE_LLM_FIXTURES=true.
worker: migrate
	$(PYTHON) -m scripts.worker

run:
	cd $(BACKEND) && $(PYTHON) -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

test:
	cd $(BACKEND) && $(PYTHON) -m pytest

lint:
	cd $(BACKEND) && $(PYTHON) -m ruff check .
	cd $(BACKEND) && $(PYTHON) -m ruff format --check .

fmt:
	cd $(BACKEND) && $(PYTHON) -m ruff format .
	cd $(BACKEND) && $(PYTHON) -m ruff check --fix .

typecheck:
	cd $(BACKEND) && $(PYTHON) -m mypy

# Evaluation harness arrives in Phase 9; kept so the plan's target set is complete.
eval:
	@echo "No evaluation suite yet (Phase 9)."

check: lint typecheck test

docker-build:
	docker compose build

docker-up:
	docker compose up --build

docker-down:
	docker compose down

clean:
	rm -rf $(BACKEND)/.pytest_cache $(BACKEND)/.mypy_cache $(BACKEND)/.ruff_cache
	rm -rf $(BACKEND)/*.egg-info $(BACKEND)/build $(BACKEND)/dist
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
