"""Polite, rate-limited async arXiv client and Atom parser.

Politeness rules (IMPLEMENTATION_PLAN.md NFR1 / section 7.2): at least 3 s between
requests via one shared limiter, single connection, descriptive User-Agent,
retry with backoff on 5xx/timeouts, raw responses cached on disk.

The clock, sleep function and HTTP transport are injectable so the whole module is
testable offline without real waiting.
"""

from __future__ import annotations

import asyncio
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
import structlog

from app.config import Settings, get_settings
from app.core.topic import QuerySpec, build_expansion_query, build_queries, expand_topic
from app.ingestion.acronyms import looks_like_acronym, mine_expansions
from app.ingestion.cache import ResponseCache
from app.ingestion.dedupe import dedupe_papers
from app.ingestion.models import AuthorDTO, PaperDTO, SearchResult
from app.ingestion.text_clean import normalise_abstract, normalise_title

log = structlog.get_logger(__name__)

# https, not http: arXiv redirects http to https, so an http endpoint makes every request two
# hits and doubles the rate the limiter thinks it is keeping (which got us HTTP 429s).
ARXIV_ENDPOINT = "https://export.arxiv.org/api/query"
MIN_INTERVAL_SECONDS = 3.0
MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 4.0  # 5xx/timeouts: sleeps 4 s, 8 s between the 3 attempts
# A 429 means arXiv is throttling us, which takes far longer than a few seconds to clear: wait
# 30 s, 60 s, then 120 s (4 attempts in all), or longer if Retry-After asks for it (capped).
RATE_LIMIT_BACKOFF_SECONDS = (30.0, 60.0, 120.0)
RETRY_AFTER_CAP_SECONDS = 300.0
REQUEST_TIMEOUT_SECONDS = 30.0
ID_LIST_BATCH = 50  # ids per `id_list` query (fetch_ids)

_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"
_OPENSEARCH = "{http://a9.com/-/spec/opensearch/1.1/}"
_VERSIONED = re.compile(r"(?P<id>.+?)v(?P<version>\d+)")


# --------------------------------------------------------------------------- errors
class ArxivError(Exception):
    """Base class for all ingestion failures."""


class ArxivParseError(ArxivError):
    """The response body is not a valid arXiv Atom feed."""


class ArxivQueryError(ArxivError):
    """arXiv answered 200 but with an error entry (e.g. malformed query syntax)."""


class ArxivHTTPError(ArxivError):
    """HTTP failure that persisted through all retries (or was not retryable)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


# ------------------------------------------------------------------- rate limiter
class RateLimiter:
    """Serialises callers and enforces a minimum gap between request starts.

    One lock + a monotonic timestamp; no `sleep(3)` at call sites.
    """

    def __init__(
        self,
        min_interval: float = MIN_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._last: float | None = None

    async def wait(self) -> None:
        async with self._lock:
            if self._last is not None:
                remaining = self._last + self.min_interval - self._clock()
                if remaining > 0:
                    await self._sleep(remaining)
            self._last = self._clock()


_default_limiter: RateLimiter | None = None


def get_default_limiter(min_interval: float = MIN_INTERVAL_SECONDS) -> RateLimiter:
    """Process-wide limiter: arXiv's limit is per IP, so all clients must share one."""
    global _default_limiter
    if _default_limiter is None:
        _default_limiter = RateLimiter(min_interval)
    return _default_limiter


# ------------------------------------------------------------------------- parser
@dataclass
class ParsedFeed:
    papers: list[PaperDTO] = field(default_factory=list)
    total_results: int | None = None
    warnings: list[str] = field(default_factory=list)


def _text(entry: ET.Element, tag: str) -> str | None:
    node = entry.find(tag)
    if node is None or node.text is None:
        return None
    return node.text


def _optional(entry: ET.Element, tag: str) -> str | None:
    value = _text(entry, tag)
    cleaned = normalise_abstract(value) if value else ""
    return cleaned or None


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip())
    except ValueError:
        return None


def split_arxiv_id(raw: str) -> tuple[str, int | None]:
    """`http://arxiv.org/abs/2005.11401v4` -> (`2005.11401`, 4); old-style ids supported."""
    ident = raw.strip().split("/abs/", 1)[-1]
    match = _VERSIONED.fullmatch(ident)
    if match:
        return match["id"], int(match["version"])
    return ident, None


def _parse_entry(entry: ET.Element) -> PaperDTO:
    raw_id = _text(entry, f"{_ATOM}id")
    title = _text(entry, f"{_ATOM}title")
    summary = _text(entry, f"{_ATOM}summary")
    if not raw_id or not raw_id.strip():
        raise ValueError("entry has no id")
    if not title or not normalise_title(title):
        raise ValueError("entry has no title")
    if not summary or not normalise_abstract(summary):
        raise ValueError("entry has no abstract")

    arxiv_id, version = split_arxiv_id(raw_id)

    abs_url: str | None = None
    pdf_url: str | None = None
    for link in entry.findall(f"{_ATOM}link"):
        href = link.get("href")
        if not href:
            continue
        if link.get("title") == "pdf" or link.get("type") == "application/pdf":
            pdf_url = href
        elif link.get("rel") == "alternate":
            abs_url = href

    categories = [c.get("term", "") for c in entry.findall(f"{_ATOM}category")]
    primary_node = entry.find(f"{_ARXIV}primary_category")
    primary = primary_node.get("term") if primary_node is not None else None
    authors = [
        AuthorDTO(name=normalise_abstract(name))
        for node in entry.findall(f"{_ATOM}author")
        if (name := _text(node, f"{_ATOM}name")) and normalise_abstract(name)
    ]

    return PaperDTO(
        id=arxiv_id,
        version=version,
        title=normalise_title(title),
        abstract=normalise_abstract(summary),
        authors=authors,
        primary_category=primary,
        categories=[c for c in categories if c],
        published_at=_parse_dt(_text(entry, f"{_ATOM}published")),
        updated_at=_parse_dt(_text(entry, f"{_ATOM}updated")),
        pdf_url=pdf_url,
        abs_url=abs_url,
        doi=_optional(entry, f"{_ARXIV}doi"),
        comment=_optional(entry, f"{_ARXIV}comment"),
        journal_ref=_optional(entry, f"{_ARXIV}journal_ref"),
    )


def parse_atom(xml_text: str) -> ParsedFeed:
    """Parse an arXiv Atom response.

    Raises:
        ArxivParseError: body is not well-formed XML / not an Atom feed.
        ArxivQueryError: arXiv returned its in-band error entry.

    Individual unusable entries are skipped with a warning rather than failing the
    whole feed. An empty feed is valid.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ArxivParseError(f"malformed XML: {exc}") from exc
    if root.tag != f"{_ATOM}feed":
        raise ArxivParseError(f"unexpected root element {root.tag!r}, expected Atom feed")

    feed = ParsedFeed()
    total = root.findtext(f"{_OPENSEARCH}totalResults")
    if total and total.strip().isdigit():
        feed.total_results = int(total)

    for entry in root.findall(f"{_ATOM}entry"):
        entry_id = (_text(entry, f"{_ATOM}id") or "").strip()
        if "/api/errors" in entry_id:
            detail = normalise_abstract(_text(entry, f"{_ATOM}summary") or "unknown error")
            raise ArxivQueryError(f"arXiv rejected the query: {detail}")
        try:
            feed.papers.append(_parse_entry(entry))
        except ValueError as exc:
            feed.warnings.append(f"skipped entry {entry_id or '<no id>'}: {exc}")
    return feed


def _parse_retry_after(value: str | None) -> float | None:
    """Seconds from a Retry-After header given in seconds; None if absent or not a number
    (the HTTP-date form is ignored and the default backoff is used)."""
    if value is None:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


# -------------------------------------------------------------------------- client
class ArxivClient:
    """Fetches and parses arXiv search results, politely."""

    def __init__(
        self,
        *,
        user_agent: str,
        cache: ResponseCache | None = None,
        limiter: RateLimiter | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        endpoint: str = ARXIV_ENDPOINT,
    ) -> None:
        self._cache = cache
        self._limiter = limiter or get_default_limiter()
        self._sleep = sleep
        self._endpoint = endpoint
        self._owns_http = http_client is None
        # One client, no connection pool fan-out: arXiv asks for a single connection.
        self._http = http_client or httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT_SECONDS,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
            follow_redirects=True,
        )
        self._user_agent = user_agent
        self.requests_made = 0
        self.cache_hits = 0

    @classmethod
    def from_settings(cls, settings: Settings | None = None, **overrides: object) -> ArxivClient:
        s = settings or get_settings()
        cache = ResponseCache(Path(s.cache_dir) / "arxiv", s.cache_ttl_days * 86400)
        kwargs: dict[str, object] = {
            "user_agent": s.arxiv_user_agent,
            "cache": cache,
            "limiter": get_default_limiter(s.arxiv_min_interval_seconds),
        }
        kwargs.update(overrides)
        return cls(**kwargs)  # type: ignore[arg-type]

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> ArxivClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def _get(self, params: dict[str, str | int]) -> str:
        """GET with rate limiting and retry. Every attempt passes through the limiter.

        5xx and transport errors get `MAX_ATTEMPTS` attempts with short backoff; a 429 gets
        `len(RATE_LIMIT_BACKOFF_SECONDS) + 1` attempts with long backoff. Other 4xx: no retry."""
        last_error: ArxivHTTPError | None = None
        attempt = 0
        while True:
            attempt += 1
            await self._limiter.wait()
            self.requests_made += 1
            retry_after: float | None = None
            try:
                response = await self._http.get(
                    self._endpoint, params=params, headers={"User-Agent": self._user_agent}
                )
            except httpx.TransportError as exc:  # includes timeouts
                last_error = ArxivHTTPError(f"transport error: {exc!r}")
            else:
                status = response.status_code
                if status == 200:
                    return response.text
                last_error = ArxivHTTPError(f"HTTP {status} from arXiv", status_code=status)
                if status < 500 and status != 429:
                    raise last_error  # a client error will not fix itself on retry
                if status == 429:
                    retry_after = _parse_retry_after(response.headers.get("retry-after"))
            rate_limited = last_error.status_code == 429
            limit = len(RATE_LIMIT_BACKOFF_SECONDS) + 1 if rate_limited else MAX_ATTEMPTS
            if attempt >= limit:
                break
            if rate_limited:
                delay = RATE_LIMIT_BACKOFF_SECONDS[attempt - 1]
                if retry_after is not None:
                    delay = max(delay, min(retry_after, RETRY_AFTER_CAP_SECONDS))
            else:
                delay = BACKOFF_BASE_SECONDS * 2 ** (attempt - 1)
            log.warning("arxiv_retry", attempt=attempt, delay=delay, error=str(last_error))
            await self._sleep(delay)
        raise ArxivHTTPError(
            f"arXiv request failed after {attempt} attempts: {last_error}",
            status_code=last_error.status_code,
        ) from last_error

    async def fetch(self, spec: QuerySpec, start: int = 0) -> ParsedFeed:
        """Fetch one query, from cache when fresh. Only valid responses are cached."""
        params: dict[str, str | int] = {
            "search_query": spec.query,
            "start": start,
            "max_results": spec.max_results,
            "sortBy": spec.sort_by,
            "sortOrder": spec.sort_order,
        }
        key = ResponseCache.make_key(*(params[k] for k in sorted(params)))
        return await self._fetch_params(params, key)

    async def _fetch_params(self, params: dict[str, str | int], key: str) -> ParsedFeed:
        if self._cache and (cached := self._cache.get(key)) is not None:
            try:
                feed = parse_atom(cached)
            except ArxivError:
                log.warning("arxiv_cache_entry_invalid", key=key)  # fall through to network
            else:
                self.cache_hits += 1
                return feed

        body = await self._get(params)
        feed = parse_atom(body)
        if self._cache:
            self._cache.put(key, body)
        return feed

    async def fetch_ids(self, ids: Sequence[str]) -> list[PaperDTO]:
        """The latest version of each arXiv id, through `id_list` queries of at most
        `ID_LIST_BATCH` ids: the same limiter, retries (a 429 keeps its long backoff) and cache
        as a search. Ids arXiv does not return are simply absent; papers come back in the
        order of `ids`. Learning step A3 uses it for foundation papers not yet stored."""
        wanted = list(dict.fromkeys(i.strip() for i in ids if i and i.strip()))
        found: dict[str, PaperDTO] = {}
        for start in range(0, len(wanted), ID_LIST_BATCH):
            batch = wanted[start : start + ID_LIST_BATCH]
            params: dict[str, str | int] = {
                "id_list": ",".join(batch),
                "start": 0,
                "max_results": len(batch),
            }
            key = ResponseCache.make_key("id_list", *(params[k] for k in sorted(params)))
            feed = await self._fetch_params(params, key)
            asked = set(batch)
            for paper in feed.papers:
                if paper.id in asked and paper.id not in found:
                    found[paper.id] = paper
        return [found[i] for i in wanted if i in found]

    async def search_papers(self, topic: str, max_results: int | None = None) -> SearchResult:
        """Run the planned queries for `topic` and return deduplicated papers.

        `max_results` caps the final unique list (default: `Settings.max_candidates`).
        Queries are merged in plan order (relevance first) before truncating. A failing
        query is recorded as a warning; only if *every* query fails is an error raised.
        """
        limit = max_results if max_results is not None else get_settings().max_candidates
        if limit < 1:
            raise ValueError("max_results must be >= 1")

        expanded = expand_topic(topic)
        specs = [
            QuerySpec(s.query, min(s.max_results, limit), s.sort_by, s.sort_order)
            for s in build_queries(topic)
        ]
        requests_before, hits_before = self.requests_made, self.cache_hits

        result = SearchResult(
            topic=expanded.display,
            slug=expanded.slug,
            queries=list(dict.fromkeys(s.query for s in specs)),
        )
        collected: list[PaperDTO] = []
        failures: list[ArxivError] = []
        for spec in specs:
            try:
                feed = await self.fetch(spec)
            except ArxivError as exc:
                failures.append(exc)
                result.warnings.append(f"query failed ({spec.sort_by}) {spec.query!r}: {exc}")
                log.warning("arxiv_query_failed", query=spec.query, error=str(exc))
                continue
            collected.extend(feed.papers)
            result.warnings.extend(feed.warnings)

        if failures and len(failures) == len(specs):
            raise failures[-1]

        # Second pass: an acronym missing from the alias table is expanded using
        # definitions ("Long Form (ACR)") found in the papers we just fetched.
        if expanded.acronym is None and looks_like_acronym(expanded.display):
            learned = mine_expansions(expanded.display, dedupe_papers(collected).papers)
            result.learned_expansions = learned
            if learned:
                spec = build_expansion_query([phrase for phrase, _ in learned])
                spec = QuerySpec(spec.query, min(spec.max_results, limit))
                result.queries.append(spec.query)
                try:
                    collected.extend((await self.fetch(spec)).papers)
                except ArxivError as exc:
                    result.warnings.append(f"expansion query failed {spec.query!r}: {exc}")
                    log.warning("arxiv_query_failed", query=spec.query, error=str(exc))

        result.raw_count = len(collected)
        result.papers = dedupe_papers(collected).papers[:limit]
        result.requests_made = self.requests_made - requests_before
        result.cache_hits = self.cache_hits - hits_before
        if not result.papers:
            result.warnings.append(f"no papers found for topic {expanded.display!r}")
        log.info(
            "arxiv_search_done",
            topic=expanded.display,
            raw=result.raw_count,
            unique=result.unique_count,
            requests=result.requests_made,
            cache_hits=result.cache_hits,
        )
        return result


async def search_papers(topic: str, max_results: int | None = None) -> SearchResult:
    """Convenience entry point: `await search_papers("rag", 150)`."""
    async with ArxivClient.from_settings() as client:
        return await client.search_papers(topic, max_results)
