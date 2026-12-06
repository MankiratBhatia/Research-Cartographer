"""OpenAlex works: citation counts, reference lists, and metadata of referenced works.

- `works_for_arxiv_ids(ids)` looks papers up by their arXiv DOI (`10.48550/arXiv.<id>`) in
  batches of 50.
- `works(openalex_ids)` fetches referenced works by OpenAlex id, in batches of 50.
- `arxiv_id_of(work)` (pure) reads a work's arXiv id from `ids.arxiv`, an arXiv DOI, or an
  `arxiv.org/abs/` landing page, else `None`.

At most one request per `openalex_min_interval_seconds` (its own limiter), cached for
`openalex_cache_ttl_days`. A 403 or 429 raises `SourceRefused` and stops OpenAlex for the run:
the batches not yet sent are reported as failed and nothing more is sent. The response's
`meta` (including its `notice` text) is data and is never acted on.

Ids are stored short (`W3015883388`), DOIs lowercase without the resolver prefix.

Dependency rule: may import only `app.sources.*`, `app.config`, `app.ingestion.cache`,
`app.ingestion.arxiv_client`.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import structlog

from app.config import Settings, get_settings
from app.ingestion.arxiv_client import RateLimiter
from app.ingestion.cache import ResponseCache
from app.sources.http import (
    HostGate,
    InvalidResponse,
    PoliteFetcher,
    SourceError,
    SourceRefused,
)
from app.sources.text import normalise_text

log = structlog.get_logger(__name__)

OPENALEX_WORKS = "https://api.openalex.org/works"
BATCH_SIZE = 50
MAX_REFERENCES = 500  # referenced works kept per work; more are truncated (and logged)
ARXIV_DOI_PREFIX = "10.48550/arxiv."
_SELECT_BY_DOI = "id,doi,title,publication_year,cited_by_count,referenced_works,ids,locations"
_SELECT_BY_ID = "id,doi,title,publication_year,cited_by_count,ids,locations"
_OPENALEX_ID = re.compile(r"^(?:https?://openalex\.org/)?(W\d+)$", re.IGNORECASE)
_ARXIV_ID = r"(\d{4}\.\d{4,5}|[a-z][a-z\-]*(?:\.[a-z]{2})?/\d{7})"
_ARXIV_ABS = re.compile(rf"arxiv\.org/abs/{_ARXIV_ID}(?:v\d+)?/?$", re.IGNORECASE)
_ARXIV_DOI = re.compile(rf"^(?:https?://(?:dx\.)?doi\.org/)?10\.48550/arxiv\.{_ARXIV_ID}$", re.I)

_limiter: RateLimiter | None = None


def get_openalex_limiter(min_interval: float) -> RateLimiter:
    """Process-wide OpenAlex limiter (its own, separate from arXiv's)."""
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter(min_interval)
    return _limiter


@dataclass(frozen=True)
class Work:
    openalex_id: str  # short form, "W3015883388"
    doi: str | None  # lowercase, no resolver prefix
    title: str | None
    year: int | None
    cited_by_count: int | None
    referenced_works: tuple[str, ...]  # short ids, in the order given, deduplicated
    arxiv_id: str | None


@dataclass
class Lookup:
    """What a batched lookup returned. `failed` holds the requested keys whose batch was not
    answered (an error or a refusal); a key absent from both `works` and `failed` was asked
    and OpenAlex has no such work."""

    works: dict[str, Work] = field(default_factory=dict)
    failed: set[str] = field(default_factory=set)
    refused: bool = False
    errors: list[str] = field(default_factory=list)


def short_openalex_id(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    match = _OPENALEX_ID.match(value.strip())
    return match.group(1).upper() if match else None


def _arxiv_from_doi(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    match = _ARXIV_DOI.match(value.strip())
    return match.group(1) if match else None


def _arxiv_from_abs(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    match = _ARXIV_ABS.search(value.strip())
    return match.group(1) if match else None


def arxiv_id_of(work: Mapping[str, Any]) -> str | None:
    """A work's arXiv id: `ids.arxiv`, then an arXiv DOI, then an `arxiv.org/abs/` landing
    page in `locations`; else `None`. Version suffixes are dropped."""
    ids = work.get("ids")
    if isinstance(ids, Mapping):
        found = _arxiv_from_abs(ids.get("arxiv")) or _arxiv_from_doi(ids.get("doi"))
        if found:
            return found
    found = _arxiv_from_doi(work.get("doi"))
    if found:
        return found
    locations = work.get("locations")
    if isinstance(locations, list):
        for location in locations:
            if isinstance(location, Mapping):
                found = _arxiv_from_abs(location.get("landing_page_url"))
                if found:
                    return found
    return None


def _doi(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    doi = value.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/"):
        if doi.startswith(prefix):
            doi = doi[len(prefix) :]
    return doi or None


def parse_work(raw: object) -> Work | None:
    """A `Work` from one result object, or None when it has no valid OpenAlex id."""
    if not isinstance(raw, Mapping):
        return None
    openalex_id = short_openalex_id(raw.get("id"))
    if openalex_id is None:
        return None
    title = raw.get("title") if isinstance(raw.get("title"), str) else None
    year = raw.get("publication_year")
    count = raw.get("cited_by_count")
    refs = raw.get("referenced_works")
    referenced = (
        tuple(dict.fromkeys(r for r in (short_openalex_id(x) for x in refs) if r))
        if isinstance(refs, list)
        else ()
    )
    if len(referenced) > MAX_REFERENCES:
        log.warning(
            "openalex_references_truncated",
            work=openalex_id,
            kept=MAX_REFERENCES,
            given=len(referenced),
        )
        referenced = referenced[:MAX_REFERENCES]
    return Work(
        openalex_id=openalex_id,
        doi=_doi(raw.get("doi")),
        title=(normalise_text(title) or None) if title else None,
        year=year if isinstance(year, int) and not isinstance(year, bool) else None,
        cited_by_count=(
            count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None
        ),
        referenced_works=referenced,
        arxiv_id=arxiv_id_of(raw),
    )


def parse_results(body: str) -> list[Work]:
    """The works of a `/works` list response. Raises `InvalidResponse` for anything else."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise InvalidResponse("malformed OpenAlex JSON") from exc
    if not isinstance(data, Mapping) or not isinstance(data.get("results"), list):
        raise InvalidResponse("not an OpenAlex list response")
    return [w for w in (parse_work(r) for r in data["results"]) if w is not None]


def _validated(body: str) -> str:
    parse_results(body)
    return body


class OpenAlexClient:
    def __init__(
        self,
        *,
        user_agent: str,
        limiter: RateLimiter,
        gate: HostGate | None = None,
        cache: ResponseCache | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        endpoint: str = OPENALEX_WORKS,
    ) -> None:
        self._endpoint = endpoint
        self._fetcher = PoliteFetcher(
            user_agent=user_agent,
            limiter=limiter,
            gate=gate,
            cache=cache,
            http_client=http_client,
            sleep=sleep,
            accept="application/json",
        )

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, *, gate: HostGate | None = None
    ) -> OpenAlexClient:
        s = settings or get_settings()
        return cls(
            user_agent=s.openalex_user_agent,
            limiter=get_openalex_limiter(s.openalex_min_interval_seconds),
            gate=gate,
            cache=ResponseCache(
                Path(s.cache_dir) / "openalex", s.openalex_cache_ttl_days * 86400, suffix=".json"
            ),
        )

    @property
    def gate(self) -> HostGate:
        return self._fetcher.gate

    @property
    def requests_made(self) -> int:
        return self._fetcher.requests_made

    @property
    def cache_hits(self) -> int:
        return self._fetcher.cache_hits

    async def aclose(self) -> None:
        await self._fetcher.aclose()

    async def __aenter__(self) -> OpenAlexClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def _list(self, filter_value: str, select: str) -> list[Work]:
        params: dict[str, str | int] = {
            "filter": filter_value,
            "select": select,
            "per_page": BATCH_SIZE,
        }
        body = await self._fetcher.get(self._endpoint, params, _validated)
        return parse_results(body)

    async def _batched(
        self,
        keys: Sequence[str],
        fetch: Callable[[list[str]], Awaitable[list[Work]]],
        key_of: Callable[[Work], str | None],
    ) -> Lookup:
        result = Lookup()
        unique = list(dict.fromkeys(keys))
        for start in range(0, len(unique), BATCH_SIZE):
            batch = unique[start : start + BATCH_SIZE]
            try:
                found = await fetch(batch)
            except SourceError as exc:
                result.failed.update(batch)
                result.errors.append(str(exc))
                result.refused = result.refused or isinstance(exc, SourceRefused)
                log.warning("openalex_batch_failed", size=len(batch), error=str(exc))
                continue
            wanted = set(batch)
            for work in sorted(found, key=lambda w: openalex_order(w.openalex_id)):
                key = key_of(work)
                if key in wanted and key not in result.works:
                    result.works[key] = work
        return result

    async def works_for_arxiv_ids(self, arxiv_ids: Sequence[str]) -> Lookup:
        """Works keyed by the arXiv id they were asked for (batched by 50 DOIs)."""

        async def fetch(batch: list[str]) -> list[Work]:
            dois = "|".join(f"10.48550/arXiv.{i}" for i in batch)
            return await self._list(f"doi:{dois}", _SELECT_BY_DOI)

        return await self._batched(list(arxiv_ids), fetch, lambda w: w.arxiv_id)

    async def works(self, openalex_ids: Sequence[str]) -> Lookup:
        """Works keyed by their short OpenAlex id (batched by 50)."""
        ids = [s for s in (short_openalex_id(i) for i in openalex_ids) if s]

        async def fetch(batch: list[str]) -> list[Work]:
            return await self._list(f"openalex:{'|'.join(batch)}", _SELECT_BY_ID)

        return await self._batched(ids, fetch, lambda w: w.openalex_id)


def openalex_order(openalex_id: str) -> tuple[int, str]:
    """Numeric order of OpenAlex ids (`W45` before `W123`), the tie-break of every rule."""
    digits = openalex_id[1:]
    return (int(digits) if digits.isdigit() else 2**63, openalex_id)
