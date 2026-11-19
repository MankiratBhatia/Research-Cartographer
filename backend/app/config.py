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

    # ---- API and worker (Phase 7) ----
    # A running worker job whose lease expired is resumed from its checkpoint (plan 14.3);
    # false fails it as abandoned instead. Jobs started by the CLI are never resumed.
    resume_jobs: bool = True
    # A job claimed this many times without finishing is failed, not resumed again.
    worker_max_attempts: int = Field(default=3, ge=1)
    # How often an idle worker looks for queued or abandoned jobs, and polls for cancellation.
    worker_poll_seconds: float = Field(default=2.0, gt=0.0)
    # POST /api/landscapes per client IP per hour (plan 14.2's cost circuit-breaker).
    landscape_rate_limit_per_hour: int = Field(default=10, ge=1)
    # Longest accepted topic text; bounds the slug, which names data/out/<slug>.json.
    topic_max_length: int = Field(default=200, ge=1, le=1000)

    # ---- External metadata (Phase 1) ----
    s2_api_key: str = ""
    # arXiv asks API clients to identify themselves; a contact address goes in the UA.
    arxiv_contact_email: str = ""
    # NFR1: never go below 3 s between requests. Validated, not just defaulted.
    arxiv_min_interval_seconds: float = Field(default=3.0, ge=3.0)

    # ---- Pipeline tuning (Phase 3+) ----
    max_candidates: int = Field(default=150, ge=1)
    top_k: int = Field(default=40, ge=1)
    mmr_lambda: float = Field(default=0.7, ge=0.0, le=1.0)
    max_cost_inr_per_job: float = Field(default=25.0, ge=0.0)
    cache_ttl_days: int = Field(default=1, ge=0)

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
