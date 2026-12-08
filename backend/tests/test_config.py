"""Tests for application configuration."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings


def test_settings_loads_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Environment variables override defaults."""
    monkeypatch.setenv("ENVIRONMENT", "ci")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("TOP_K", "12")

    get_settings.cache_clear()
    settings = get_settings()

    assert settings.environment == "ci"
    assert settings.log_level == "DEBUG"
    assert settings.top_k == 12


def test_settings_applies_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset optional variables fall back to documented defaults."""
    monkeypatch.delenv("TOP_K", raising=False)
    monkeypatch.delenv("MMR_LAMBDA", raising=False)

    settings = Settings(_env_file=None)

    assert settings.top_k == 40
    assert settings.mmr_lambda == 0.7
    assert settings.max_candidates == 150


def test_log_level_is_case_insensitive() -> None:
    """`info` from the environment is accepted as `INFO`."""
    settings = Settings(_env_file=None, log_level="debug")
    assert settings.log_level == "DEBUG"


def test_allowed_origins_parsed_into_list() -> None:
    """The comma-separated origins string becomes a clean list."""
    settings = Settings(
        _env_file=None,
        allowed_origins="http://a.test, http://b.test ,",
    )
    assert settings.allowed_origins_list == ["http://a.test", "http://b.test"]


def test_invalid_mmr_lambda_rejected() -> None:
    """Out-of-range values fail loudly at load time, not at use time."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mmr_lambda=1.5)


def test_settings_is_cached() -> None:
    """get_settings returns the same instance within a process."""
    get_settings.cache_clear()
    assert get_settings() is get_settings()


def test_llm_defaults() -> None:
    """Phase 4 LLM settings: approved defaults, and no invented exchange rate."""
    settings = Settings(_env_file=None)
    assert settings.extraction_model == "claude-haiku-5-5"
    assert settings.extraction_effort == "low"
    assert settings.extraction_max_tokens == 8192
    assert settings.llm_request_timeout_seconds == 60.0
    assert settings.llm_concurrency == 5
    assert settings.max_llm_requests_per_job == 60
    assert settings.use_llm_fixtures is False
    assert settings.usd_to_inr is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("usd_to_inr", 0),
        ("usd_to_inr", -84.0),
        ("llm_concurrency", 0),
        ("max_llm_requests_per_job", 0),
        ("extraction_effort", "max"),
        ("llm_request_timeout_seconds", 0),
    ],
)
def test_invalid_llm_settings_rejected(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_usd_to_inr_loads_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USD_TO_INR", "84.5")
    get_settings.cache_clear()
    assert get_settings().usd_to_inr == 84.5


@pytest.mark.parametrize(
    "field",
    [
        "deep_extraction_model",
        "course_planner_model",
        "course_writer_model",
        "course_checker_model",
    ],
)
@pytest.mark.parametrize("prefix", ["fixture/", "offline/"])
def test_each_a4_5_model_field_refuses_a_free_prefix(field: str, prefix: str) -> None:
    """A4.5's model fields name ledger identities priced at 0 if they carry a free prefix: each
    must be listed in `Settings._no_free_model_prefix`."""
    with pytest.raises(ValidationError, match="may not start with"):
        Settings(_env_file=None, **{field: f"{prefix}claude-haiku-5-5"})  # type: ignore[call-arg]
    assert getattr(Settings(_env_file=None, **{field: "m"}), field) == "m"  # type: ignore[call-arg]
