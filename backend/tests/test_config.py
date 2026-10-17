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
