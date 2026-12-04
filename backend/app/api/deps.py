"""Request dependencies: the session, the settings and the landscape rate limiter.

Everything comes from `app.state`, which `app.main.create_app` fills: the settings the app was
built with, the session factory over the engine built from those settings, and the
`Limits`. Tests build an app over their own database by passing their own settings.

The rate limits (plan 14.2's cost circuit-breaker) count only requests that create a new,
paid job: a cache hit or a request that joins a running job costs nothing and is not
counted. There are two (`Limits`): per connecting address, and one for all addresses
together, which bounds the hourly spend however many addresses a client uses. Both are
in-process and in-memory: they reset when the process restarts and are per process, which
suits the single API process of the MVP (plan section 16). It keys on the
connecting address only; `X-Forwarded-For` is never trusted, because any client can send it
(behind a proxy, the proxy must be configured to pass the real address, Phase 10).

Layering: api.
"""

from __future__ import annotations

import enum
import hashlib
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.orm import Session

from app.config import Settings

WINDOW_SECONDS = 3600.0
# Checkpoint key under which a job keeps the sha256 of its cancel token (never the token).
CANCEL_KEY = "cancel"


def cancel_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


_PRUNE_AT = 10_000  # keys kept before expired ones are swept


class RateLimiter:
    """A sliding window of `limit` acquisitions per key per `window` seconds."""

    def __init__(
        self,
        limit: int,
        window: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self.limit, self.window, self._clock = limit, window, clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def try_acquire(self, key: str) -> float | None:
        """Record one acquisition for `key` and return None, or return the seconds until one
        is allowed again (nothing recorded)."""
        with self._lock:
            now = self._clock()
            hits = self._expire(key, now)
            if len(hits) >= self.limit:
                return max(1.0, hits[0] + self.window - now)
            hits.append(now)
            if len(self._hits) > _PRUNE_AT:
                self._sweep(now)
            return None

    def refund(self, key: str) -> None:
        """Undo the latest acquisition for `key` (the job it paid for was not created)."""
        with self._lock:
            hits = self._hits.get(key)
            if hits:
                hits.pop()
            if hits is not None and not hits:
                del self._hits[key]

    def _expire(self, key: str, now: float) -> deque[float]:
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        return hits

    def _sweep(self, now: float) -> None:
        for key in list(self._hits):
            if not self._expire(key, now):
                del self._hits[key]


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_session(request: Request) -> Iterator[Session]:
    """One session per request; a route commits what it writes."""
    with request.app.state.sessions() as session:
        yield session


class LimitScope(enum.StrEnum):
    """Which of the two limits refused a new job."""

    PER_ADDRESS = "per_address"
    OVERALL = "overall"


@dataclass(frozen=True)
class Refusal:
    """A refused new job: the limit that refused it and the seconds until one is allowed."""

    scope: LimitScope
    wait: float


@dataclass(frozen=True)
class Limits:
    """The two limits on new paid jobs: per address, and for all addresses together."""

    per_address: RateLimiter
    overall: RateLimiter

    def try_acquire(self, address: str) -> Refusal | None:
        """Record one new job for `address` under both limits and return None, or return the
        `Refusal` of the first limit that is full (nothing recorded). The address's own limit
        is checked first, so when both are full the refusal names the address."""
        wait = self.per_address.try_acquire(address)
        if wait is not None:
            return Refusal(LimitScope.PER_ADDRESS, wait)
        wait = self.overall.try_acquire(OVERALL)
        if wait is not None:
            self.per_address.refund(address)
            return Refusal(LimitScope.OVERALL, wait)
        return None

    def refund(self, address: str) -> None:
        self.per_address.refund(address)
        self.overall.refund(OVERALL)


OVERALL = "*"


def get_limits(request: Request) -> Limits:
    limits: Limits = request.app.state.limits
    return limits


def client_address(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"
