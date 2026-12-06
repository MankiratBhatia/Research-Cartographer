"""Allow-listed Wikipedia articles at a pinned revision (Teaching references).

Fetching uses the MediaWiki Action API on `en.wikipedia.org`, never page scraping:

1. `action=query&prop=revisions&rvprop=ids&titles=<title>` gives the current revision id
   (never cached: it is how a re-pin learns of a new revision);
2. `action=parse&oldid=<rev>&prop=text` gives that fixed revision's HTML, cached by revision
   with no expiry (a revision never changes).

Wikimedia's User-Agent policy requires contact information, so the client refuses to exist
without one (`WikimediaContactMissing`, policy S-2). At most one request a second (its own
limiter). A 403 or 429 stops the host for the run.

`parse_wiki` is pure, version `wiki_v1`: paragraphs and list items under their section
headings. Dropped: infoboxes, tables, navigation boxes, references and citation marks,
hatnotes, images, edit links, and every section from "See also", "References", "Notes",
"External links", "Further reading" and the like. Math keeps its TeX (`$…$`).

Dependency rule: may import only `app.sources.*`, `app.config`, `app.ingestion.cache`,
`app.ingestion.arxiv_client`.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings, get_settings
from app.ingestion.arxiv_client import RateLimiter
from app.ingestion.cache import ResponseCache
from app.sources.document import ParsedDocument, PassageCollector, PassageKindName, assemble
from app.sources.dom import Element, parse_html
from app.sources.http import HostGate, InvalidResponse, PoliteFetcher, SourceError, sha256_text
from app.sources.text import normalise_text

PARSER_VERSION = "wiki_v1"
API_ENDPOINT = "https://en.wikipedia.org/w/api.php"
ARTICLE_BASE = "https://en.wikipedia.org/wiki/"
LICENCE = "https://creativecommons.org/licenses/by-sa/4.0/"
MIN_INTERVAL_SECONDS = 1.0  # policy section 5: at most one request a second

_EXCLUDED_SECTIONS = frozenset(
    {
        "see also",
        "references",
        "notes",
        "notes and references",
        "footnotes",
        "citations",
        "sources",
        "bibliography",
        "works cited",
        "further reading",
        "external links",
        "explanatory notes",
    }
)
_SKIP_TAGS = frozenset(
    {
        "table",
        "style",
        "script",
        "noscript",
        "link",
        "meta",
        "figure",
        "img",
        "audio",
        "video",
        "svg",
        "map",
        "gallery",
    }
)
_SKIP_CLASSES = (
    "infobox",
    "navbox",
    "vertical-navbox",
    "navbox-styles",
    "sidebar",
    "reflist",
    "references",
    "reference",
    "mw-references-wrap",
    "mw-ref",
    "mw-cite-backlink",
    "mw-editsection",
    "hatnote",
    "shortdescription",
    "toc",
    "thumb",
    "metadata",
    "ambox",
    "sistersitebox",
    "noprint",
    "mw-empty-elt",
    "portalbox",
    "refbegin",
    "gallery",
    "navigation-not-searchable",
    "mwe-math-fallback-image-inline",
    "mwe-math-fallback-image-display",
)
_HEADINGS = {"h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
_BLOCK_TAGS = frozenset({"div", "section", "blockquote", "dl", "pre", "center"})


class WikimediaContactMissing(SourceError):
    """No Wikimedia contact is set (`WIKIMEDIA_CONTACT`): fetching is refused (policy S-2)."""


class ArticleMissing(SourceError):
    """The title has no article, or the API answered with an error."""


@dataclass(frozen=True)
class FetchedArticle:
    requested_title: str
    title: str  # as the API gives it (after redirects)
    revision: int
    url: str  # the article URL of the requested title (stable across revisions)
    html: str
    sha256: str  # of the raw parse HTML


def article_url(title: str) -> str:
    return ARTICLE_BASE + quote(title.strip().replace(" ", "_"), safe="()_,'-.:")


def _json(body: str) -> Mapping[str, Any]:
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise InvalidResponse("malformed MediaWiki JSON") from exc
    if not isinstance(data, Mapping):
        raise InvalidResponse("not a MediaWiki response")
    if isinstance(data.get("error"), Mapping):
        raise ArticleMissing(f"MediaWiki error {data['error'].get('code', 'unknown')!r}")
    return data


def parse_revision(body: str) -> tuple[str, int]:
    """(title, current revision id) from a `prop=revisions` query (formatversion 2)."""
    data = _json(body)
    pages = data.get("query", {}).get("pages") if isinstance(data.get("query"), Mapping) else None
    if not isinstance(pages, list) or not pages or not isinstance(pages[0], Mapping):
        raise InvalidResponse("no page in the MediaWiki query response")
    page = pages[0]
    if page.get("missing") or page.get("invalid"):
        raise ArticleMissing("the article does not exist")
    revisions = page.get("revisions")
    if not isinstance(revisions, list) or not revisions or not isinstance(revisions[0], Mapping):
        raise InvalidResponse("no revision in the MediaWiki query response")
    revid = revisions[0].get("revid")
    title = page.get("title")
    if not isinstance(revid, int) or isinstance(revid, bool) or revid < 1:
        raise InvalidResponse("the revision id is not a positive integer")
    if not isinstance(title, str) or not title.strip():
        raise InvalidResponse("the page has no title")
    return normalise_text(title), revid


def parse_parse(body: str) -> tuple[str, int, str]:
    """(title, revision id, HTML) from an `action=parse` response (formatversion 2)."""
    data = _json(body)
    parsed = data.get("parse")
    if not isinstance(parsed, Mapping):
        raise InvalidResponse("no `parse` object in the response")
    title, revid, html = parsed.get("title"), parsed.get("revid"), parsed.get("text")
    if isinstance(html, Mapping):  # formatversion 1 shape
        html = html.get("*")
    if not isinstance(title, str) or not isinstance(html, str):
        raise InvalidResponse("the parse response has no title or text")
    if not isinstance(revid, int) or isinstance(revid, bool) or revid < 1:
        raise InvalidResponse("the parse response has no revision id")
    return normalise_text(title), revid, html


class WikipediaClient:
    def __init__(
        self,
        *,
        user_agent: str | None,
        limiter: RateLimiter | None = None,
        gate: HostGate | None = None,
        cache: ResponseCache | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        endpoint: str = API_ENDPOINT,
    ) -> None:
        if not user_agent:
            raise WikimediaContactMissing(
                "Wikipedia fetching is refused: set WIKIMEDIA_CONTACT (an e-mail address or a "
                "project URL) for the User-Agent Wikimedia requires (docs/SOURCES_POLICY.md S-2)"
            )
        self._endpoint = endpoint
        self._fetcher = PoliteFetcher(
            user_agent=user_agent,
            limiter=limiter or RateLimiter(MIN_INTERVAL_SECONDS),
            gate=gate,
            cache=cache,
            http_client=http_client,
            sleep=sleep,
            accept="application/json",
        )

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, *, gate: HostGate | None = None
    ) -> WikipediaClient:
        s = settings or get_settings()
        return cls(
            user_agent=s.wikimedia_user_agent,
            gate=gate,
            # Keyed by revision: a revision's HTML never changes, so it never expires.
            cache=ResponseCache(Path(s.cache_dir) / "wikipedia", math.inf, suffix=".json"),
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

    async def __aenter__(self) -> WikipediaClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def current_revision(self, title: str) -> tuple[str, int]:
        """(resolved title, current revision id). Never cached."""
        params: dict[str, str | int] = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "ids",
            "titles": title,
            "redirects": 1,
            "format": "json",
            "formatversion": 2,
        }
        return await self._fetcher.get(self._endpoint, params, parse_revision, use_cache=False)

    async def fetch_revision(self, title: str, revision: int) -> FetchedArticle:
        """The HTML of one fixed revision (cached by revision)."""
        params: dict[str, str | int] = {
            "action": "parse",
            "oldid": revision,
            "prop": "text",
            "format": "json",
            "formatversion": 2,
        }

        def validate(body: str) -> str:
            _, revid, _ = parse_parse(body)
            if revid != revision:
                raise InvalidResponse("the parse response is for another revision")
            return body

        body = await self._fetcher.get(self._endpoint, params, validate)
        resolved, revid, html = parse_parse(body)
        return FetchedArticle(title, resolved, revid, article_url(title), html, sha256_text(html))


# --------------------------------------------------------------------------- parser
class _WikiWalker:
    def __init__(self) -> None:
        self.out = PassageCollector()
        self.excluded_from: int | None = None

    def visit(self, node: Element) -> None:
        for child in node.children:
            if isinstance(child, str):
                if self.excluded_from is None:
                    self.out.add(child)
            else:
                self.element(child)

    def heading(self, el: Element, level: int) -> None:
        self.out.flush()
        text = _heading_text(el)
        if self.excluded_from is not None and level <= self.excluded_from:
            self.excluded_from = None
        if self.excluded_from is None and text.casefold() in _EXCLUDED_SECTIONS:
            self.excluded_from = level
        del self.out.path[max(level - 2, 0) :]
        while len(self.out.path) < level - 2:
            self.out.path.append("")
        self.out.path.append(text)

    def element(self, el: Element) -> None:
        tag = el.tag
        if tag in _HEADINGS:
            self.heading(el, _HEADINGS[tag])
            return
        if tag in _SKIP_TAGS or el.has_class(*_SKIP_CLASSES):
            return
        if tag == "sup" and el.has_class("reference"):
            return
        if tag == "math":
            alt = el.attrs.get("alttext", "").strip()
            if alt and self.excluded_from is None:
                self.out.add(f"${alt}$")
            return
        if self.excluded_from is not None:
            self.visit(el)  # still look for the next heading
            return
        if tag == "p" and not self.out.inside:
            self.container(el, "paragraph")
        elif tag in ("li", "dd", "dt"):
            self.container(el, "list_item")
        elif tag in ("ul", "ol", "dl"):
            self.out.flush()
            self.visit(el)
        elif tag in ("br", "p") or tag in _BLOCK_TAGS:
            self.out.add(" ")
            self.visit(el)
            self.out.add(" ")
        else:
            self.visit(el)

    def container(self, el: Element, kind: PassageKindName) -> None:
        self.out.open(kind)
        self.visit(el)
        self.out.close()


def _heading_text(el: Element) -> str:
    parts: list[str] = []

    def visit(node: Element) -> None:
        for child in node.children:
            if isinstance(child, str):
                parts.append(child)
            elif not child.has_class("mw-editsection") and child.tag not in ("style", "script"):
                visit(child)

    visit(el)
    return normalise_text("".join(parts))


def parse_wiki(html: str, *, title: str | None = None) -> ParsedDocument:
    """Parse the HTML of an `action=parse` response into the canonical text and passages."""
    root = parse_html(html)
    body = root.find(cls="mw-parser-output") or root
    walker = _WikiWalker()
    walker.visit(body)
    walker.out.flush()
    return assemble(title, walker.out.passages, parser_version=PARSER_VERSION)
