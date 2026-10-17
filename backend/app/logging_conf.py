"""Structured logging configuration.

Configures structlog to emit one JSON object per log line, with an ISO timestamp,
a severity level, and any bound context variables (notably `job_id`).

Why JSON rather than print(): from Phase 7 the pipeline runs as multi-minute
background jobs across several stages. Machine-readable, filterable logs are the
only practical way to debug those.

Dependency rule: this module imports nothing from the application. It must not
import from app.api or any pipeline module.
"""

from __future__ import annotations

import logging
import sys

import structlog

_LEVELS: dict[str, int] = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog and the stdlib logging bridge.

    Safe to call more than once; the last call wins.

    Args:
        level: One of DEBUG, INFO, WARNING, ERROR, CRITICAL.
    """
    numeric_level = _LEVELS.get(level.upper(), logging.INFO)

    # Route stdlib logging (used by uvicorn) through the same stream and level,
    # so application and server logs do not diverge in format or verbosity.
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=numeric_level,
        force=True,
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.WriteLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a configured logger.

    Args:
        name: Usually `__name__` of the calling module.
    """
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger


def bind_job_id(job_id: str) -> None:
    """Attach a job id to every log line emitted in this execution context."""
    structlog.contextvars.bind_contextvars(job_id=job_id)


def clear_log_context() -> None:
    """Clear all bound context variables (call when a job finishes)."""
    structlog.contextvars.clear_contextvars()
