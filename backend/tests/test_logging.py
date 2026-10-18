"""Tests for structured logging."""

from __future__ import annotations

import json

import pytest

from app.logging_conf import bind_job_id, clear_log_context, configure_logging, get_logger


def test_logs_are_json_with_job_id(capsys: pytest.CaptureFixture[str]) -> None:
    """Each line is a JSON object carrying level and the bound job_id."""
    configure_logging("INFO")
    bind_job_id("job-123")
    try:
        get_logger("test").info("hello", k=1)
    finally:
        clear_log_context()

    record = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert record["event"] == "hello"
    assert record["level"] == "info"
    assert record["job_id"] == "job-123"
    assert record["k"] == 1
