"""Application configuration.

A single, validated Settings object sourced from environment variables and the
repository-root `.env` file. Every module that needs configuration imports
`get_settings()` from here — no module reads os.environ directly.

Dependency rule: this module must not import from any other application module.
It sits at the bottom of the dependency graph.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# /repo/backend/app/config.py -> parents[0]=app, [1]=backend, [2]=repo root
BACKEND_DIR: Path = Path(__file__).resolve().parents[1]
REPO_ROOT: Path = Path(__file__).resolve().parents[2]


# Ledger identities priced at a known 0 (`app.llm.pricing._FREE_PREFIXES`; equal by a test).
FREE_MODEL_PREFIXES = ("fixture/", "offline/")


class Settings(BaseSettings):
    """Typed application settings.

    Fields marked for later phases are declared now so the configuration surface
    is defined in one place, per IMPLEMENTATION_PLAN.md section 14.4. They are
    unused until the phase that introduces them.
    """

    model_config = SettingsConfigDict(
        # Both locations are checked; missing files are ignored silently, which is
        # what we want in Docker/CI where configuration arrives as real env vars.
        env_file=(REPO_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---- Application (Phase 0) ----
    environment: Literal["local", "ci", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)
    allowed_origins: str = "http://localhost:5173,http://localhost:3000"

    # ---- Paths (Phase 0) ----
    data_dir: Path = REPO_ROOT / "data"
    cache_dir: Path = REPO_ROOT / "data" / "cache"

    # ---- Database (Phase 2) ----
    database_url: str = "sqlite:///./data/app.db"

    # ---- LLM providers (Phase 4) ----
    # "gemini" is accepted here but deferred (decision D6): building a client for it fails.
    llm_provider: Literal["anthropic", "gemini"] = "anthropic"
    # SecretStr: its repr, str() and JSON dump are masked, so a traceback, a log line or a
    # settings dump cannot show the key. Read it with `.get_secret_value()`.
    anthropic_api_key: SecretStr = SecretStr("")
    extraction_model: str = "claude-haiku-5-5"
    narrative_model: str = "claude-sonnet-5"
    extraction_effort: Literal["low", "medium", "high"] = "low"
    # Thinking tokens count toward this cap, so it is generous to keep truncation rare.
    extraction_max_tokens: int = Field(default=8192, ge=1)
    llm_request_timeout_seconds: float = Field(default=60.0, gt=0.0)
    llm_concurrency: int = Field(default=5, ge=1)
    # Every provider request counts: first calls, repairs and transport retries (D3).
    max_llm_requests_per_job: int = Field(default=60, ge=1)
    # Replay recorded responses instead of calling the provider; never falls back to it.
    use_llm_fixtures: bool = False
    llm_fixtures_dir: Path = REPO_ROOT / "data" / "llm_fixtures"
    # No default on purpose: the cost cap is in INR and an invented rate would make it
    # meaningless. The LLM client refuses to start while this is unset.
    usd_to_inr: float | None = Field(default=None, gt=0.0)

    # ---- Embeddings (Phase 3) ----
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # ---- Knowledge graph (Phase 5) ----
    concept_aliases_path: Path = REPO_ROOT / "data" / "concept_aliases.yaml"

    # ---- Learning layer (R3.2, step B0) ----
    # Curated primers, one `<slug>.yaml` per topic: the course outline, prerequisites and the
    # background text no stored paper states. Hand-written and reviewed by the owner.
    primers_dir: Path = REPO_ROOT / "data" / "primers"
    # Embedding-merge cosine threshold (plan section 11.2 step 3). 0.98 is the value chosen
    # on development data by the pre-registered rule of docs/EVALUATION_PROTOCOL_PHASE_5.md
    # (section 4.7); the plan's starting value of 0.86 gave merge precision 0.49 there.
    # Change it only with a new evaluation.
    concept_merge_threshold: float = Field(default=0.98, gt=0.0, le=1.0)
    # Display only (plan 11.2): cap on concept nodes, and on derived RELATED_TO edges.
    max_concept_nodes: int = Field(default=120, ge=1)
    max_related_edges: int = Field(default=200, ge=1)

    # ---- Landscape generation (Phase 6) ----
    # Both landscape calls (theme labels, overview). The only priced model; `narrative_model`
    # above is unpriced and is not used (docs/EVALUATION_PROTOCOL_PHASE_6.md, section 2).
    landscape_model: str = "claude-haiku-5-5"
    landscape_effort: Literal["low", "medium", "high"] = "low"
    landscape_max_tokens: int = Field(default=4096, ge=1)
    # Fewer usable papers (selected, with an `ok` insight) than this: no landscape is built.
    landscape_min_usable_papers: int = Field(default=6, ge=4)  # clustering needs 4
    # Limitations at or above this cosine are shown as one open problem (plan 12.5). The
    # plan's value, never validated: frozen by the Phase 6 protocol, not to be tuned.
    open_problem_threshold: float = Field(default=0.82, gt=0.0, le=1.0)

    # ---- Learning courses, the model side (step A4.5) ----
    # No live use in Development Mode: in A4 the course stage is wired only with no client or
    # the refusing stand-in, and the deep extraction stage has no command. Sonnet 5.5 is not
    # priced (`app/llm/pricing.py`), so a live request with it is refused before it is sent;
    # its price is added in A7, before any paid step (plan section 29.3).
    # Deep extraction over a paper's full text (`deep_extract_v1`, `app/extraction/deep.py`).
    deep_extraction_model: str = "claude-haiku-5-5"
    deep_extraction_effort: Literal["low", "medium", "high"] = "low"
    deep_extraction_max_tokens: int = Field(default=8192, ge=1)
    # UTF-8 bytes of passage text one deep extraction request may carry (the rest of the
    # paper is not sent; the stored document says how many passages were).
    deep_extraction_max_input_bytes: int = Field(default=60_000, ge=1000)
    # The course planner (`plan_v1`), lesson writer (`lesson_v1`) and checker (`check_v1`).
    course_planner_model: str = "claude-sonnet-5-5"
    course_writer_model: str = "claude-sonnet-5-5"
    course_checker_model: str = "claude-haiku-5-5"
    course_effort: Literal["low", "medium", "high"] = "medium"
    course_max_tokens: int = Field(default=8192, ge=1)

    # ---- API and worker (Phase 7) ----
    # Run the pipeline worker inside the API process (its own thread and event loop). Off by
    # default: every job the worker runs calls the LLM provider and spends money, so neither
    # `make run` nor the tests start it unless asked. `make worker` runs it on its own.
    api_run_worker: bool = False
    # A running worker job whose lease expired is resumed from its checkpoint (plan 14.3);
    # false fails it as abandoned instead. Jobs started by the CLI are never resumed.
    resume_jobs: bool = True
    # A job claimed this many times without finishing is failed, not resumed again.
    worker_max_attempts: int = Field(default=3, ge=1)
    # How often an idle worker looks for queued or abandoned jobs, and polls for cancellation.
    worker_poll_seconds: float = Field(default=2.0, gt=0.0)
    # New paid landscape jobs per client IP per hour (plan 14.2's cost circuit-breaker).
    landscape_rate_limit_per_hour: int = Field(default=10, ge=1)
    # New paid landscape jobs per hour from ALL clients together: the ceiling that many
    # addresses cannot get around. 0 (the default) creates no new paid job at all (503
    # NEW_JOBS_DISABLED); cached landscapes, joins and every read still work. A job's hard
    # cap is TWO stage budgets (extraction and landscape each up to MAX_COST_INR_PER_JOB),
    # so worst-case new spend per hour is this times 2 x MAX_COST_INR_PER_JOB. The window is
    # in memory and per process: it is not a cumulative budget. Raise it only on purpose.
    landscape_global_limit_per_hour: int = Field(default=0, ge=0)
    # Kill-switch: false refuses every request that would start a new paid job (503);
    # cached landscapes and jobs already in flight are still served.
    api_accept_new_jobs: bool = True
    # Longest accepted topic text; bounds the slug, which names data/out/<slug>.json.
    topic_max_length: int = Field(default=200, ge=1, le=1000)

    # ---- External metadata (Phase 1) ----
    # Deprecated and unused: Semantic Scholar enrichment is replaced by OpenAlex (plan 7.5 as
    # amended on 2026-12-05). Removing the field is a separate small change.
    s2_api_key: str = ""
    # arXiv asks API clients to identify themselves; a contact address goes in the UA.
    arxiv_contact_email: str = ""
    # NFR1: never go below 3 s between requests. Validated, not just defaulted.
    arxiv_min_interval_seconds: float = Field(default=3.0, ge=3.0)

    # ---- Learning sources (step A3, docs/SOURCES_POLICY.md) ----
    # OpenAlex asks for at most 10 requests a second without a key; NOVARA sends at most one.
    openalex_min_interval_seconds: float = Field(default=1.0, ge=1.0)
    # Optional contact (`mailto:` address or URL) for the OpenAlex User-Agent.
    openalex_contact: str = ""
    # Required by Wikimedia's User-Agent policy: blank means `make references` refuses to run.
    wikimedia_contact: str = ""
    # Map papers plus foundations whose full text one topic may fetch (policy cap: 60).
    fulltext_max_papers_per_topic: int = Field(default=60, ge=1, le=60)
    # A cited work is a foundation when at least this many map papers cite it.
    foundations_min_citing: int = Field(default=3, ge=2)
    foundations_max: int = Field(default=15, ge=1, le=30)
    fulltext_cache_ttl_days: int = Field(default=90, ge=0)
    openalex_cache_ttl_days: int = Field(default=7, ge=0)

    # ---- Pipeline tuning (Phase 3+) ----
    max_candidates: int = Field(default=150, ge=1)
    top_k: int = Field(default=40, ge=1)
    mmr_lambda: float = Field(default=0.7, ge=0.0, le=1.0)
    max_cost_inr_per_job: float = Field(default=25.0, ge=0.0)
    cache_ttl_days: int = Field(default=1, ge=0)

    @field_validator(
        "extraction_model",
        "landscape_model",
        "narrative_model",
        "deep_extraction_model",
        "course_planner_model",
        "course_writer_model",
        "course_checker_model",
    )
    @classmethod
    def _no_free_model_prefix(cls, value: str) -> str:
        """`fixture/` and `offline/` name the zero-cost ledger identities of the fixture and
        offline providers (`app.llm.pricing`, pinned equal by a test). A configured model with
        such a prefix would be priced at 0 when sent to a real provider, voiding the budget."""
        if value.startswith(FREE_MODEL_PREFIXES):
            raise ValueError(f"{value!r}: a model name may not start with {FREE_MODEL_PREFIXES}")
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _uppercase_log_level(cls, value: object) -> object:
        """Accept `info` as well as `INFO` from the environment."""
        if isinstance(value, str):
            return value.upper()
        return value

    @property
    def arxiv_user_agent(self) -> str:
        """User-Agent for arXiv requests, with a mailto contact when configured."""
        base = "research-cartographer/0.1"
        return f"{base} (mailto:{self.arxiv_contact_email})" if self.arxiv_contact_email else base

    @property
    def openalex_user_agent(self) -> str:
        """User-Agent for OpenAlex requests, with the contact when configured."""
        base = "research-cartographer/0.1"
        return f"{base} ({self.openalex_contact})" if self.openalex_contact else base

    @property
    def wikimedia_user_agent(self) -> str | None:
        """User-Agent for Wikimedia requests; None while no contact is set (policy S-2)."""
        contact = self.wikimedia_contact.strip()
        return f"research-cartographer/0.1 ({contact})" if contact else None

    @property
    def allowed_origins_list(self) -> list[str]:
        """ALLOWED_ORIGINS as a list.

        Stored as a comma-separated string rather than a list field because
        pydantic-settings would otherwise require JSON syntax in the .env file.
        """
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the cached Settings instance.

    Cached so the .env file is parsed once per process. Tests call
    `get_settings.cache_clear()` before overriding environment variables.
    """
    return Settings()
