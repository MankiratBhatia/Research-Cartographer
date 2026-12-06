"""arXiv full text: fetch a paper's HTML (LaTeXML output) and parse it into passages.

`fetch_html` requests `https://export.arxiv.org/html/<id>v<version>` (never `arxiv.org`)
through the shared arXiv limiter and the response cache. A 404 raises `NoHtmlVersion` (the
paper stays abstract-only); 403 and 429 raise `SourceRefused` and stop the host for the run;
5xx and timeouts back off as in Phase 1.

`parse_latexml` is pure. Version `latexml_v1`; a change to what it returns needs a new
version, so stored papers are parsed again.

- **Kept:** section headings (as `section_path`, outermost first, e.g.
  "3 Methodology > 3.1 RQ#1: Early or Late Chunking?"), the abstract, paragraphs, figure and
  table captions, list items.
- **Math:** replaced by its `alttext` wrapped in `$…$` (the TeX annotation when there is no
  `alttext`), so quotes stay verbatim against the stored text.
- **Citations and references:** kept as their visible text ("[12]", "Figure 1").
- **Dropped:** footnotes and their marks, equation numbers, list bullets, the front matter
  (authors, keywords, dates), the table of contents, navigation and page chrome, graphics,
  code listings, LaTeXML error marks, and the cell grids of tables (their captions stay).
  Inside a figure only the captions are read.
- **Bibliography:** parsed into `BibEntry` items (title and year best effort, arXiv id when
  present), not into passages.
- A section that raises while being read is skipped and counted (`sections_skipped`); its
  partial passages are discarded, never guessed.
- Memory bounds: a page over `HTML_MAX_BYTES` (15 MB), a document over
  `dom.MAX_ELEMENTS` elements or `document.MAX_PASSAGES` passages is rejected whole
  (`InvalidResponse` / `DocumentTooLarge`), never partly stored.

Dependency rule: may import only `app.sources.*`, `app.config`, `app.ingestion.cache`,
`app.ingestion.arxiv_client`.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.config import Settings, get_settings
from app.ingestion.arxiv_client import RateLimiter, get_default_limiter
from app.ingestion.cache import ResponseCache
from app.sources.document import (
    BibEntry,
    ParsedDocument,
    PassageCollector,
    PassageKindName,
    RawPassage,
    assemble,
)
from app.sources.dom import DocumentTooLarge, Element, parse_html
from app.sources.http import (
    HostGate,
    InvalidResponse,
    NotFound,
    PoliteFetcher,
    SourceError,
    sha256_text,
)
from app.sources.text import normalise_text

PARSER_VERSION = "latexml_v1"
HTML_BASE = "https://export.arxiv.org/html/"
HTML_MAX_BYTES = 15 * 1024 * 1024  # a larger page is rejected as invalid, never truncated

_SECTION_CLASSES = (
    "ltx_part",
    "ltx_chapter",
    "ltx_section",
    "ltx_subsection",
    "ltx_subsubsection",
    "ltx_paragraph",
    "ltx_subparagraph",
    "ltx_appendix",
    "ltx_abstract",
    "ltx_acknowledgements",
)
_SKIP_CLASSES = (
    "ltx_note",
    "ltx_note_mark",
    "ltx_tag_note",
    "ltx_page_navbar",
    "ltx_page_header",
    "ltx_page_footer",
    "ltx_page_logo",
    "ltx_TOC",
    "ltx_toclist",
    "ltx_authors",
    "ltx_dates",
    "ltx_keywords",
    "ltx_classification",
    "ltx_pagination",
    "ltx_tag_item",
    "ltx_tag_equation",
    "ltx_eqn_eqno",
    "ltx_tabular",
    "ltx_bibliography",
    "ltx_graphics",
    "ltx_listing",
    "ltx_ERROR",
    "ltx_rdf",
)
_SKIP_TAGS = frozenset(
    {
        "head",
        "title",
        "script",
        "style",
        "noscript",
        "template",
        "nav",
        "header",
        "footer",
        "dialog",
        "form",
        "button",
        "input",
        "select",
        "textarea",
        "iframe",
        "svg",
        "object",
        "img",
        "picture",
        "video",
        "audio",
        "canvas",
    }
)
_EQUATION_TABLES = ("ltx_equation", "ltx_equationgroup", "ltx_eqn_table")
_BLOCK_TAGS = frozenset(
    {"div", "section", "blockquote", "table", "tbody", "thead", "tr", "td", "th", "dt", "pre"}
)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_VERSIONED_ID = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z][a-z\-]*(?:\.[A-Z]{2})?/\d{7})$")
_ARXIV_IN_URL = re.compile(
    r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5}|[a-z][a-z\-]*(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?",
    re.IGNORECASE,
)
_ARXIV_IN_TEXT = re.compile(r"\barXiv\s*[:.]?\s*(\d{4}\.\d{4,5})(?:v\d+)?", re.IGNORECASE)
_YEAR = re.compile(r"(?<![\d.])((?:19|20)\d{2})[a-z]?(?![\d]|\.\d)")
_YEAR_IN_PARENS = re.compile(r"\(((?:19|20)\d{2})[a-z]?\)")


class NoHtmlVersion(SourceError):
    """arXiv has no HTML for this paper version (HTTP 404): it stays abstract-only."""


@dataclass(frozen=True)
class FetchedHtml:
    arxiv_id: str
    version: int
    url: str
    html: str
    sha256: str  # of the raw document as fetched


def html_url(arxiv_id: str, version: int) -> str:
    return f"{HTML_BASE}{arxiv_id}v{version}"


def _looks_like_latexml(body: str) -> str:
    if "ltx_document" not in body and "ltx_page_main" not in body:
        raise InvalidResponse("the response is not LaTeXML HTML")
    return body


class ArxivHtmlClient:
    """Fetches arXiv HTML full text politely (one shared arXiv limiter)."""

    def __init__(
        self,
        *,
        user_agent: str,
        limiter: RateLimiter | None = None,
        gate: HostGate | None = None,
        cache: ResponseCache | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._fetcher = PoliteFetcher(
            user_agent=user_agent,
            limiter=limiter or get_default_limiter(),
            gate=gate,
            cache=cache,
            http_client=http_client,
            sleep=sleep,
            clock=clock,
            accept="text/html",
            max_bytes=HTML_MAX_BYTES,
        )

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, *, gate: HostGate | None = None
    ) -> ArxivHtmlClient:
        s = settings or get_settings()
        return cls(
            user_agent=s.arxiv_user_agent,
            limiter=get_default_limiter(s.arxiv_min_interval_seconds),
            gate=gate,
            cache=ResponseCache(
                Path(s.cache_dir) / "arxiv_html", s.fulltext_cache_ttl_days * 86400, suffix=".html"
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

    async def __aenter__(self) -> ArxivHtmlClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def fetch_html(self, arxiv_id: str, version: int) -> FetchedHtml:
        """The HTML of one paper version. Raises `NoHtmlVersion`, `SourceRefused` or
        `SourceHTTPError`."""
        if not _VERSIONED_ID.match(arxiv_id) or version < 1:
            raise ValueError(f"not an arXiv id and version: {arxiv_id!r} v{version}")
        url = html_url(arxiv_id, version)
        try:
            body = await self._fetcher.get(url, None, _looks_like_latexml)
        except NotFound as exc:
            raise NoHtmlVersion(f"arXiv has no HTML for {arxiv_id}v{version}") from exc
        return FetchedHtml(arxiv_id, version, url, body, sha256_text(body))


# --------------------------------------------------------------------------- parser
def _math_text(node: Element) -> str:
    alt = node.attrs.get("alttext", "").strip()
    if not alt:
        for annotation in node.find_all("annotation"):
            if annotation.attrs.get("encoding") == "application/x-tex":
                alt = "".join(c for c in annotation.children if isinstance(c, str)).strip()
                break
    return f"${alt}$" if alt else ""


def _plain(node: Element) -> str:
    """The visible text of `node`, with the same drops as the body (for headings and titles)."""
    parts: list[str] = []

    def visit(el: Element) -> None:
        for child in el.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag in _SKIP_TAGS or child.has_class(*_SKIP_CLASSES):
                continue
            elif child.tag == "math":
                parts.append(_math_text(child))
            elif child.tag == "br":
                parts.append(" ")
            else:
                visit(child)

    visit(node)
    return normalise_text("".join(parts))


class _LatexmlWalker:
    def __init__(self) -> None:
        self.out = PassageCollector()
        self.skipped = 0
        self.empty = 0

    def visit(self, node: Element) -> None:
        for child in node.children:
            if isinstance(child, str):
                self.out.add(child)
            else:
                self.element(child)

    def element(self, el: Element) -> None:
        tag = el.tag
        if tag in _SKIP_TAGS or el.has_class(*_SKIP_CLASSES):
            return
        if tag == "math":
            self.out.add(_math_text(el))
        elif el.has_class(*_SECTION_CLASSES) and not self.out.inside:
            self.section(el)
        elif tag in _HEADINGS:
            return  # headings are read by `section`; a stray one is not body text
        elif tag == "figure":
            self.out.flush()
            for caption in el.find_all("figcaption"):
                self.container(caption, "caption")
        elif tag == "figcaption":
            self.container(el, "caption")
        elif tag == "table" and not el.has_class(*_EQUATION_TABLES):
            return  # a table's cell grid; its caption is read with the figure
        elif tag in ("ul", "ol", "dl"):
            self.out.flush()
            self.visit(el)
        elif tag in ("li", "dd"):
            self.container(el, "list_item")
        elif (el.has_class("ltx_para") or tag == "p") and not self.out.inside:
            self.container(el, "paragraph")
        elif tag == "br" or tag in _BLOCK_TAGS or tag == "p" or el.has_class("ltx_para"):
            self.out.add(" ")
            self.visit(el)
            self.out.add(" ")
        else:
            self.visit(el)

    def container(self, el: Element, kind: PassageKindName) -> None:
        self.out.open(kind)
        self.visit(el)
        self.out.close()

    def section(self, el: Element) -> None:
        state = self.out.state()
        before = len(self.out.passages)
        try:
            heading = next(
                (c for c in el.elements() if c.tag in _HEADINGS and c.has_class("ltx_title")),
                None,
            )
            self.out.path.append(_plain(heading) if heading is not None else "")
            for child in el.children:
                if child is heading:
                    continue
                if isinstance(child, str):
                    self.out.add(child)
                else:
                    self.element(child)
            self.out.flush()
            self.out.path.pop()
        except DocumentTooLarge:
            raise  # a memory bound rejects the whole document
        except Exception:  # a section that cannot be read is skipped and counted, not guessed
            self.out.restore(state)
            self.skipped += 1
            return
        if len(self.out.passages) == before:
            self.empty += 1


def _bib_entry(item: Element) -> BibEntry:
    tag = item.find(cls="ltx_tag_bibitem")
    label = _plain(tag) if tag is not None else ""
    blocks = [_plain(b) for b in item.find_all(cls="ltx_bibblock")]
    blocks = [b for b in blocks if b]
    text = " ".join(blocks) if blocks else _plain(item)
    hrefs = " ".join(a.attrs.get("href", "") for a in item.find_all("a"))
    match = _ARXIV_IN_URL.search(hrefs) or _ARXIV_IN_URL.search(text)
    arxiv_id = match.group(1) if match else None
    if arxiv_id is None and (in_text := _ARXIV_IN_TEXT.search(text)):
        arxiv_id = in_text.group(1)
    return BibEntry(
        key=item.attrs.get("id", ""),
        label=label,
        text=text,
        title=_bib_title(blocks),
        year=_bib_year(text),
        arxiv_id=arxiv_id,
    )


def _bib_title(blocks: list[str]) -> str | None:
    """Best effort: the second block when LaTeXML split the entry (authors, title, venue);
    else the text after the author list in the Springer style ("Name, A.: Title (2024)")."""
    if len(blocks) >= 2:
        return blocks[1].rstrip(" .,") or None
    if blocks and ".: " in blocks[0]:
        rest = blocks[0].split(".: ", 1)[1]
        title = re.split(r"\s\((?:19|20)\d{2}[a-z]?\)|\.\s", rest, maxsplit=1)[0]
        return title.rstrip(" .,") or None
    return None


def _bib_year(text: str) -> int | None:
    if match := _YEAR_IN_PARENS.search(text):
        return int(match.group(1))
    years = _YEAR.findall(text)
    return int(years[-1]) if years else None


def parse_latexml(html: str) -> ParsedDocument:
    """Parse arXiv's LaTeXML HTML into the canonical text, passages and bibliography."""
    root = parse_html(html)
    article = (
        root.find("article", "ltx_document")
        or root.find(cls="ltx_document")
        or root.find(cls="ltx_page_content")
        or root.find("body")
        or root
    )
    title_node = article.find(cls="ltx_title_document")
    title = _plain(title_node) if title_node is not None else None

    walker = _LatexmlWalker()
    walker.visit(article)
    walker.out.flush()

    bibliography: list[BibEntry] = []
    bib = article.find(cls="ltx_bibliography")
    if bib is not None:
        bibliography = [_bib_entry(item) for item in bib.find_all("li", "ltx_bibitem")]

    passages: list[RawPassage] = walker.out.passages
    return assemble(
        title or None,
        passages,
        parser_version=PARSER_VERSION,
        bibliography=bibliography,
        sections_skipped=walker.skipped,
        sections_empty=walker.empty,
    )
