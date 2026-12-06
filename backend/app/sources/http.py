"""Polite HTTP for the new fetchers (arXiv HTML, OAI-PMH, OpenAlex, Wikipedia).

Rules (`docs/SOURCES_POLICY.md`, section 5):

- every attempt passes through the host's rate limiter; all arXiv hosts share one limiter,
  the ingestion client's default limiter;
- hosts form **groups**: every `*.arxiv.org` host is the one group `arxiv` (arXiv's limit
  applies to the client, not to each host); any other host is its own group;
- a 403 or 429 raises `SourceRefused` and stops that host group for the rest of the run (the
  `HostGate` shared by the run's fetchers): later calls raise at once and send nothing;
- 5xx responses and transport errors (timeouts included) are retried with backoff, as in
  Phase 1: 3 attempts, sleeping 4 s and then 8 s, or longer when a 503 carries a
  `Retry-After` in seconds (capped at 300 s);
- **circuit breaker:** after `BREAKER_FAILURES` consecutive documents of a host group failed
  that way, the group is stopped for the run (`HostUnavailable`); a success resets the count;
- a 404 raises `NotFound`; any other 4xx raises `SourceHTTPError` with no retry;
- redirects are followed by hand, at most twice, only on the same host and scheme, and each
  hop passes through the limiter;
- a body larger than the fetcher's `max_bytes` (default `MAX_BODY_BYTES`) is refused;
- a valid response is cached on disk (`ResponseCache`); a cached valid body sends nothing. A
  404 is cached as a marker that expires after `NOT_FOUND_TTL_SECONDS` (7 days), whatever the
  cache's own TTL, so arXiv's HTML backfill is picked up.

The clock, sleep function and HTTP transport are injectable, so everything is testable
offline without real waiting.

Dependency rule: may import only `app.sources.*`, `app.ingestion.cache`,
`app.ingestion.arxiv_client`.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TypeVar

import httpx
import structlog

from app.ingestion.arxiv_client import RateLimiter
from app.ingestion.cache import ResponseCache

log = structlog.get_logger(__name__)

T = TypeVar("T")

MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 4.0  # sleeps 4 s, then 8 s, between the 3 attempts (as Phase 1)
RETRY_AFTER_CAP_SECONDS = 300.0  # as Phase 1
REQUEST_TIMEOUT_SECONDS = 30.0
MAX_BODY_BYTES = 15 * 1024 * 1024
MAX_REDIRECTS = 2
BREAKER_FAILURES = 3  # consecutive failed documents (5xx or timeout) that stop a host group
NOT_FOUND_TTL_SECONDS = 7 * 86400
ARXIV_GROUP = "arxiv"
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_NOT_FOUND_PREFIX = "\x00not-found\x00"


# --------------------------------------------------------------------------- errors
class SourceError(Exception):
    """Base class of every fetch or parse failure of an outside source."""


class SourceHTTPError(SourceError):
    """An HTTP failure that persisted through the retries, or was not retryable."""

    def __init__(
        self, message: str, status_code: int | None = None, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class HostStopped(SourceHTTPError):
    """The host group is stopped for the rest of the run; nothing was sent."""

    def __init__(self, group: str, reason: str, status_code: int | None = None) -> None:
        super().__init__(f"{group} is stopped for this run ({reason})", status_code)
        self.group = group
        self.host = group


class SourceRefused(HostStopped):
    """The host answered 403 or 429: its group is stopped for the rest of the run."""

    def __init__(self, group: str, status_code: int | None) -> None:
        super().__init__(group, f"refused, HTTP {status_code}", status_code)


class HostUnavailable(HostStopped):
    """The circuit breaker stopped the host group after consecutive 5xx or timeouts."""

    def __init__(self, group: str) -> None:
        super().__init__(group, f"{BREAKER_FAILURES} consecutive failed documents")


class NotFound(SourceHTTPError):
    """HTTP 404."""


class InvalidResponse(SourceError):
    """A 200 response whose body is not what the endpoint returns, or is too large (never
    cached)."""


def host_group(host: str) -> str:
    host = host.lower().rstrip(".")
    return ARXIV_GROUP if host == "arxiv.org" or host.endswith(".arxiv.org") else host


# ------------------------------------------------------------------------ host gate
@dataclass
class HostGate:
    """The host groups stopped during this run. Share one gate between a run's fetchers."""

    stopped: dict[str, str] = field(default_factory=dict)  # group -> reason
    _refusals: dict[str, int | None] = field(default_factory=dict)
    _failures: dict[str, int] = field(default_factory=dict)

    def is_stopped(self, group: str) -> bool:
        return group in self.stopped

    def check(self, group: str) -> None:
        if group not in self.stopped:
            return
        if group in self._refusals:
            raise SourceRefused(group, self._refusals[group])
        raise HostUnavailable(group)

    def refuse(self, group: str, status: int | None) -> None:
        if group not in self.stopped:
            log.warning("source_host_refused", group=group, status=status)
            self.stopped[group] = f"refused, HTTP {status}"
            self._refusals[group] = status

    def failed(self, group: str) -> None:
        """One more document of `group` failed with 5xx or a timeout after its retries."""
        self._failures[group] = self._failures.get(group, 0) + 1
        if self._failures[group] >= BREAKER_FAILURES and group not in self.stopped:
            log.warning("source_host_breaker_open", group=group)
            self.stopped[group] = f"{BREAKER_FAILURES} consecutive failed documents"

    def succeeded(self, group: str) -> None:
        self._failures[group] = 0


def new_http_client() -> httpx.AsyncClient:
    """One connection per client, no automatic redirects (followed by hand, through the
    limiter)."""
    return httpx.AsyncClient(
        timeout=REQUEST_TIMEOUT_SECONDS,
        limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
        follow_redirects=False,
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None  # the HTTP-date form is ignored; the default backoff is used
    return seconds if seconds >= 0 else None


# -------------------------------------------------------------------------- fetcher
class PoliteFetcher:
    """GETs for one host family, with the limiter, the gate, retries and the cache."""

    def __init__(
        self,
        *,
        user_agent: str,
        limiter: RateLimiter,
        gate: HostGate | None = None,
        cache: ResponseCache | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
        accept: str = "*/*",
        max_bytes: int = MAX_BODY_BYTES,
    ) -> None:
        self._user_agent = user_agent
        self._limiter = limiter
        self.gate = gate or HostGate()
        self._cache = cache
        self._owns_http = http_client is None
        self._http = http_client or new_http_client()
        self._sleep = sleep
        self._clock = clock
        self._accept = accept
        self._max_bytes = max_bytes
        self.requests_made = 0
        self.cache_hits = 0

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def get(
        self,
        url: str,
        params: Mapping[str, str | int] | None,
        validate: Callable[[str], T],
        *,
        use_cache: bool = True,
    ) -> T:
        """The validated body of `url`, from the cache when it holds a valid copy.

        `validate` parses the body and raises `InvalidResponse` (or any `SourceError`) when it
        is not what the endpoint returns; only a body that validates is cached. A 404 is
        cached as a marker for `NOT_FOUND_TTL_SECONDS`.
        """
        query = dict(params or {})
        key = ResponseCache.make_key(url, *(f"{k}={query[k]}" for k in sorted(query)))
        cache = self._cache if use_cache else None
        if cache is not None:
            cached = cache.get(key)
            if cached is not None and cached.startswith(_NOT_FOUND_PREFIX):
                stamp = cached[len(_NOT_FOUND_PREFIX) :]
                fresh = stamp.replace(".", "", 1).isdigit() and (
                    self._clock() - float(stamp) < NOT_FOUND_TTL_SECONDS
                )
                if fresh:
                    self.cache_hits += 1
                    raise NotFound(f"HTTP 404 for {url} (cached)", 404)
            elif cached is not None:
                try:
                    value = validate(cached)
                except SourceError:
                    log.warning("source_cache_entry_invalid", url=url)
                else:
                    self.cache_hits += 1
                    return value
        try:
            body = await self._send(url, query)
        except NotFound:
            if cache is not None:
                cache.put(key, f"{_NOT_FOUND_PREFIX}{self._clock():.0f}")
            raise
        value = validate(body)
        if cache is not None:
            cache.put(key, body)
        return value

    async def _send(self, url: str, params: dict[str, str | int]) -> str:
        host = httpx.URL(url).host
        group = host_group(host)
        last: SourceHTTPError | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self.gate.check(group)
            try:
                body = await self._attempt(url, params, host, group)
            except (HostStopped, NotFound):
                raise
            except SourceHTTPError as exc:
                retryable = exc.status_code is None or exc.status_code >= 500
                if not retryable:
                    raise
                last = exc
            else:
                self.gate.succeeded(group)
                return body
            if attempt < MAX_ATTEMPTS:
                delay = BACKOFF_BASE_SECONDS * 2 ** (attempt - 1)
                if last.retry_after is not None:
                    delay = max(delay, min(last.retry_after, RETRY_AFTER_CAP_SECONDS))
                log.warning("source_retry", host=host, attempt=attempt, delay=delay)
                await self._sleep(delay)
        assert last is not None
        self.gate.failed(group)
        raise SourceHTTPError(
            f"{host}: request failed after {MAX_ATTEMPTS} attempts: {last}", last.status_code
        ) from last

    async def _attempt(self, url: str, params: dict[str, str | int], host: str, group: str) -> str:
        target = httpx.URL(url, params=params)
        for _hop in range(MAX_REDIRECTS + 1):
            await self._limiter.wait()
            self.requests_made += 1
            headers = {"User-Agent": self._user_agent, "Accept": self._accept}
            try:
                async with self._http.stream("GET", target, headers=headers) as response:
                    status = response.status_code
                    if status == 200:
                        return await _read_capped(response, self._max_bytes)
                    location = response.headers.get("location")
                    retry_after = _retry_after(response.headers.get("retry-after"))
            except httpx.TransportError as exc:  # includes timeouts
                raise SourceHTTPError(f"{host}: transport error ({type(exc).__name__})") from exc
            if status in (403, 429):
                self.gate.refuse(group, status)
                raise SourceRefused(group, status)
            if status == 404:
                raise NotFound(f"HTTP 404 from {host}", 404)
            if status in _REDIRECTS and location:
                following = target.join(location)
                if following.host != target.host or following.scheme != target.scheme:
                    raise SourceHTTPError(f"{host}: redirect to another host refused", status)
                target = following
                continue
            raise SourceHTTPError(
                f"HTTP {status} from {host}",
                status,
                retry_after=retry_after if status == 503 else None,
            )
        raise SourceHTTPError(f"{host}: too many redirects")


async def _read_capped(response: httpx.Response, max_bytes: int) -> str:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > max_bytes:
            raise InvalidResponse(f"response larger than {max_bytes} bytes")
        chunks.append(chunk)
    encoding = response.charset_encoding or "utf-8"
    try:
        return b"".join(chunks).decode(encoding, errors="replace")
    except LookupError:  # an unknown charset name
        return b"".join(chunks).decode("utf-8", errors="replace")
