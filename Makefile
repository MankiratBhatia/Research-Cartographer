# research-cartographer — developer commands
# Assumes the backend virtualenv is activated (see README).

PYTHON ?= python
BACKEND := backend
FRONTEND := frontend

.PHONY: help setup migrate ingest truth rank extract graph landscape course curriculum-sync course-build foundations fulltext references worker seed-offline import-recorded openapi e2e-fixtures run test lint fmt typecheck eval check check-all frontend-setup frontend-types frontend-dev frontend-check frontend-e2e docker-up docker-down docker-build clean

help:
	@echo "setup         Install backend dependencies (dev extras included)"
	@echo "migrate       Apply database migrations (alembic upgrade head)"
	@echo "ingest        Search arXiv and store papers: make ingest TOPIC=\"rag\""
	@echo "truth         Fetch survey and citation evidence (network): make truth TOPIC=\"rag\""
	@echo "rank          Rank a stored topic's papers: make rank TOPIC=\"rag\""
	@echo "extract       Extract insights for a topic's top papers (LLM): make extract TOPIC=\"rag\""
	@echo "graph         Build a topic's knowledge graph, no LLM; writes data/out/<slug>.graph.json: make graph TOPIC=\"rag\""
	@echo "landscape     Build a topic's landscape (LLM: labels and overview); writes data/out/<slug>.json: make landscape TOPIC=\"rag\" [FORCE=1]"
	@echo "course        Build a topic's concept course from its primer and abstracts, no LLM; writes data/out/<slug>.course.json: make course TOPIC=\"rag\" [FORCE=1]"
	@echo "curriculum-sync  Write data/curriculum/concepts.yaml into the database, no LLM, no network"
	@echo "course-build  Build a topic's A4 course from its lesson files, no LLM, no network; writes data/out/<slug>.course2.json: make course-build TOPIC=\"rag\""
	@echo "foundations   Foundation papers, citation counts and references via OpenAlex (network, no LLM): make foundations TOPIC=\"rag\""
	@echo "fulltext      Fetch, parse and embed a topic's arXiv full text (network, no LLM): make fulltext TOPIC=\"rag\" [ARGS=--purge]"
	@echo "references    Fetch the allow-listed Wikipedia articles at pinned revisions (network, no LLM; needs WIKIMEDIA_CONTACT): make references [FORCE=1] [ARGS=--purge]"
	@echo "openapi       Write docs/api/openapi.json (the frontend's API contract)"
	@echo "e2e-fixtures  Zero-spend end-to-end run on recorded data (server + worker, no network)"
	@echo "import-recorded  Copy extracted topics from a recorded dev run (no model request)"
	@echo "seed-offline  Build a landscape for an extracted topic with NO model request (zero spend)"
	@echo "worker        Run the pipeline worker until Ctrl-C (LLM: each job it runs spends money)"
	@echo "run           Start the API with auto-reload on http://localhost:8000"
	@echo "test          Run the test suite"
	@echo "lint          Check code style and import order"
	@echo "fmt           Auto-fix formatting and fixable lint errors"
	@echo "typecheck     Run static type checking"
	@echo "eval          Run the evaluation suite (placeholder until Phase 9)"
	@echo "check         Run backend lint + typecheck + test (CI's backend job)"
	@echo "check-all     Run the backend and frontend checks (CI without the browser tests)"
	@echo "frontend-setup  Install the frontend's locked dependencies (npm ci; needs Node 24)"
	@echo "frontend-types  Regenerate frontend API types from docs/api/openapi.json (after make openapi)"
	@echo "frontend-dev  Start the frontend on http://localhost:5173 (proxies /api to make run)"
	@echo "frontend-check  Frontend types, lint, format, unit tests and the bundle secret/CSP check"
	@echo "frontend-e2e  Build, then browser tests against recorded API responses (Playwright)"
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

# No language-model request, no network: builds the topic's concept course from
# data/primers/<slug>.yaml and its stored abstracts (needs a current landscape). A primer with
# try_queries also needs the local embedding model, already cached by `make rank`; the hub is
# kept offline, so a missing model is an error, never a download. An unchanged re-run stores
# nothing; FORCE=1 (exactly 1) stores a new version anyway.
course: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make course TOPIC="rag" [FORCE=1]' >&2; exit 2)
	HF_HUB_OFFLINE=1 $(PYTHON) -m scripts.course "$(TOPIC)" $(if $(filter 1,$(FORCE)),--force,)

# Learning step A4.4: no language-model request, no network, no job. curriculum-sync writes the
# concept library (data/curriculum/concepts.yaml) into curriculum_concepts and its prerequisite
# edges; a cycle or an invalid file writes nothing.
curriculum-sync: migrate
	$(PYTHON) -m scripts.curriculum_sync

# course-build: the topic's A4 course from development-session files (data/curriculum/,
# data/courses/<slug>/), verified by code, stored in one transaction and written to
# data/out/<slug>.course2.json (needs a current landscape). Uses the local embedding model,
# kept offline. An unchanged re-run stores nothing.
course-build: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make course-build TOPIC="rag"' >&2; exit 2)
	HF_HUB_OFFLINE=1 $(PYTHON) -m scripts.course_build "$(TOPIC)"

# Learning step A3 (docs/SOURCES_POLICY.md). These use the NETWORK (free; no model request).
# foundations: OpenAlex (<= 1 request/s) for the map papers' counts and references, then arXiv
# (the shared 3 s limiter) only for foundation candidates not yet stored. Counts go to
# paper_external, never to papers.citation_count; existing paper rows are never updated.
foundations: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make foundations TOPIC="rag"' >&2; exit 2)
	$(PYTHON) -m scripts.foundations "$(TOPIC)"

# fulltext: arXiv HTML and licence for the map papers and stored foundations (at most 60),
# embedded with the local model (kept offline). ARGS=--purge deletes every stored full text.
fulltext: migrate
	HF_HUB_OFFLINE=1 $(PYTHON) -m scripts.fulltext $(if $(TOPIC),"$(TOPIC)",) $(ARGS)

# references: data/reference_sources.yaml (reviewed by the owner first) at pinned revisions;
# refuses to run until WIKIMEDIA_CONTACT is set. FORCE=1 (exactly 1) re-pins changed articles;
# ARGS=--purge deletes every stored reference article.
references: migrate
	HF_HUB_OFFLINE=1 $(PYTHON) -m scripts.references $(if $(filter 1,$(FORCE)),--force,) $(ARGS)

# No model request, no network: copies extracted topics from a recorded development run
# (SOURCE=data/eval/runs/pilot-3); refuses held-out data. Then run seed-offline per topic.
import-recorded: migrate
	@test -n "$(SOURCE)" || (echo 'usage: make import-recorded SOURCE=data/eval/runs/pilot-3' >&2; exit 2)
	$(PYTHON) -m scripts.import_recorded "$(SOURCE)"

# Zero spend: builds a stored landscape for an already-extracted topic with a provider that
# refuses every request (fallback labels, template overview). Never extracts anything new.
seed-offline: migrate
	@test -n "$(TOPIC)" || (echo 'usage: make seed-offline TOPIC="rag" [FORCE=1]' >&2; exit 2)
	HF_HUB_OFFLINE=1 $(PYTHON) -m scripts.seed_offline "$(TOPIC)" $(if $(filter 1,$(FORCE)),--force,)

# Runs queued jobs until Ctrl-C. Each job calls the Anthropic API unless USE_LLM_FIXTURES=true.
worker: migrate
	$(PYTHON) -m scripts.worker

# Write the API contract to docs/api/openapi.json (commit it; a test fails when it is stale).
openapi:
	$(PYTHON) -m scripts.export_openapi

# Zero spend, no network: a real server and worker build one topic from recorded arXiv
# responses and recorded model replies in a scratch folder (data/e2e/); FIXTURE-ONLY report.
e2e-fixtures:
	HF_HUB_OFFLINE=1 $(PYTHON) -m scripts.e2e_fixture_check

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

check-all: check frontend-check

# ---- Frontend (NOVARA web client; Node version in frontend/.nvmrc) ----
# None of these calls the API's build endpoints or any model: tests replay recorded responses.

frontend-setup:
	cd $(FRONTEND) && npm ci

frontend-types:
	cd $(FRONTEND) && npm run gen:api

frontend-dev:
	cd $(FRONTEND) && npm run dev

frontend-check:
	cd $(FRONTEND) && npm run check

frontend-e2e:
	cd $(FRONTEND) && npm run e2e

docker-build:
	docker compose build

docker-up:
	docker compose up --build

docker-down:
	docker compose down

clean:
	rm -rf $(BACKEND)/.pytest_cache $(BACKEND)/.mypy_cache $(BACKEND)/.ruff_cache
	rm -rf $(BACKEND)/*.egg-info $(BACKEND)/build $(BACKEND)/dist
	rm -rf $(FRONTEND)/dist $(FRONTEND)/coverage $(FRONTEND)/playwright-report $(FRONTEND)/test-results
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
