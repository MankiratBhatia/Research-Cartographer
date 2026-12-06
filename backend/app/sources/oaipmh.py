"""A paper's licence from arXiv's OAI-PMH interface.

One `GetRecord` with `metadataPrefix=arXiv` on `oaipmh.arxiv.org`, through the shared arXiv
limiter. The `<license>` element is a URL (2504.19754 gives CC BY 4.0,
`http://creativecommons.org/licenses/by/4.0/`); a record without one, or with a value that
is not an http(s) URL of at most 300 characters, is recorded as `unknown` and treated like
the default arXiv licence (`docs/SOURCES_POLICY.md`, section 3).

Dependency rule: may import only `app.sources.*`, `app.config`, `app.ingestion.cache`,
`app.ingestion.arxiv_client`.
"""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx

from app.config import Settings, get_settings
from app.ingestion.arxiv_client import RateLimiter, get_default_limiter
from app.ingestion.cache import ResponseCache
from app.sources.http import HostGate, InvalidResponse, PoliteFetcher, SourceError
from app.sources.text import normalise_text

OAI_ENDPOINT = "https://oaipmh.arxiv.org/oai"
UNKNOWN_LICENCE = "unknown"
MAX_LICENCE_CHARS = 300
_URL = re.compile(r"^https?://[^\s]+$")
_OAI = "{http://www.openarchives.org/OAI/2.0/}"
_ARXIV = "{http://arxiv.org/OAI/arXiv/}"


class RecordNotFound(SourceError):
    """OAI-PMH answered with an error (for example `idDoesNotExist`)."""


def parse_licence(xml_text: str) -> str:
    """The `<license>` URL of a `GetRecord` response, or `unknown` when the record has none.

    Raises `InvalidResponse` for a body that is not an OAI-PMH response and `RecordNotFound`
    for an OAI-PMH error."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise InvalidResponse("malformed OAI-PMH XML") from exc
    if root.tag != f"{_OAI}OAI-PMH":
        raise InvalidResponse("not an OAI-PMH response")
    error = root.find(f"{_OAI}error")
    if error is not None:
        raise RecordNotFound(f"OAI-PMH error {error.get('code', 'unknown')!r}")
    record = root.find(f"{_OAI}GetRecord/{_OAI}record")
    if record is None:
        raise InvalidResponse("the OAI-PMH response holds no record")
    node = record.find(f"{_OAI}metadata/{_ARXIV}arXiv/{_ARXIV}license")
    value = normalise_text(node.text or "") if node is not None else ""
    if len(value) > MAX_LICENCE_CHARS or not _URL.match(value):
        return UNKNOWN_LICENCE  # missing, too long or not a URL
    return value


def _validated(body: str) -> str:
    parse_licence(body)  # raises for a body that is not a usable record
    return body


class OaiPmhClient:
    def __init__(
        self,
        *,
        user_agent: str,
        limiter: RateLimiter | None = None,
        gate: HostGate | None = None,
        cache: ResponseCache | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        endpoint: str = OAI_ENDPOINT,
    ) -> None:
        self._endpoint = endpoint
        self._fetcher = PoliteFetcher(
            user_agent=user_agent,
            limiter=limiter or get_default_limiter(),
            gate=gate,
            cache=cache,
            http_client=http_client,
            sleep=sleep,
            accept="application/xml",
        )

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, *, gate: HostGate | None = None
    ) -> OaiPmhClient:
        s = settings or get_settings()
        return cls(
            user_agent=s.arxiv_user_agent,
            limiter=get_default_limiter(s.arxiv_min_interval_seconds),
            gate=gate,
            cache=ResponseCache(
                Path(s.cache_dir) / "oaipmh", s.fulltext_cache_ttl_days * 86400, suffix=".xml"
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

    async def __aenter__(self) -> OaiPmhClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def paper_licence(self, arxiv_id: str) -> str:
        """The licence URL of `arxiv_id`, or `unknown`."""
        params: dict[str, str | int] = {
            "verb": "GetRecord",
            "identifier": f"oai:arXiv.org:{arxiv_id}",
            "metadataPrefix": "arXiv",
        }
        body = await self._fetcher.get(self._endpoint, params, _validated)
        return parse_licence(body)
