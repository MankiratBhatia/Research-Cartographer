"""Shared helpers for the learning-source tests: a recording mock transport and builders for
hand-written MediaWiki and LaTeXML responses (no real article text is committed)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
RECORDED_HTML = (FIXTURES / "arxiv_html_2504.19754v1.html").read_text(encoding="utf-8")
OAI_CC_BY = (FIXTURES / "oaipmh_2504.19754.xml").read_text(encoding="utf-8")
OAI_DEFAULT = (FIXTURES / "oaipmh_2005.11401.xml").read_text(encoding="utf-8")
OPENALEX_BY_DOI = (FIXTURES / "openalex_works_by_doi.json").read_text(encoding="utf-8")
OPENALEX_BY_ID = (FIXTURES / "openalex_works_by_id.json").read_text(encoding="utf-8")


class FakeClock:
    """Virtual time: `sleep` advances the clock instead of waiting."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class Recorder:
    """A mock transport that records every request (with the fake time it was sent at)."""

    def __init__(
        self,
        respond: Callable[[httpx.Request], httpx.Response],
        clock: FakeClock | None = None,
    ) -> None:
        self.respond = respond
        self.clock = clock
        self.requests: list[httpx.Request] = []
        self.times: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.times.append(self.clock.now if self.clock else 0.0)
        return self.respond(request)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))

    def hosts(self) -> list[str]:
        return [r.url.host for r in self.requests]


def latexml_page(paragraphs: list[str], title: str = "A Paper") -> str:
    body = "".join(f'<div class="ltx_para"><p class="ltx_p">{p}</p></div>' for p in paragraphs)
    return (
        f'<html><body><article class="ltx_document"><h1 class="ltx_title ltx_title_document">'
        f'{title}</h1><section class="ltx_section"><h2 class="ltx_title">1 Intro</h2>{body}'
        "</section></article></body></html>"
    )


def oai_record(licence: str | None) -> str:
    element = f"<license>{licence}</license>" if licence is not None else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record><metadata>'
        f'<arXiv xmlns="http://arxiv.org/OAI/arXiv/"><id>x</id>{element}</arXiv>'
        "</metadata></record></GetRecord></OAI-PMH>"
    )


def wiki_query(title: str, revid: int) -> str:
    return json.dumps(
        {
            "batchcomplete": True,
            "query": {
                "pages": [{"pageid": 1, "ns": 0, "title": title, "revisions": [{"revid": revid}]}]
            },
        }
    )


WIKI_ARTICLE = (
    '<div class="mw-content-ltr mw-parser-output" lang="en" dir="ltr">'
    '<div class="shortdescription nomobile noexcerpt">Hand-written test article</div>'
    '<div role="note" class="hatnote navigation-not-searchable">Not the other topic.</div>'
    '<table class="infobox"><tr><td>Infobox cell</td></tr></table>'
    '<p>The <b>toy measure</b> scores two vectors by their angle.<sup id="cite_ref-1" '
    'class="reference"><a href="#cite_note-1">[1]</a></sup> It ranges from '
    '<span class="mwe-math-element"><math alttext="{\\displaystyle -1}"><mn>-1</mn></math>'
    '<img class="mwe-math-fallback-image-inline" alt="{\\displaystyle -1}"/></span> to 1.</p>'
    '<div class="mw-heading mw-heading2"><h2 id="Definition">Definition</h2>'
    '<span class="mw-editsection">[<a href="#">edit</a>]</span></div>'
    "<p>It is defined for non-zero vectors.</p>"
    "<ul><li>First property.</li><li>Second property.<ul><li>A nested one.</li></ul></li></ul>"
    '<div class="mw-heading mw-heading3"><h3 id="Variants">Variants</h3></div>'
    "<p>Variants exist.</p>"
    '<table class="wikitable"><tr><td>table cell</td></tr></table>'
    '<div class="mw-heading mw-heading2"><h2 id="See_also">See also</h2></div>'
    "<ul><li>Another article</li></ul>"
    '<div class="mw-heading mw-heading2"><h2 id="References">References</h2></div>'
    '<div class="reflist"><ol class="references"><li>A cited book.</li></ol></div>'
    '<div class="mw-heading mw-heading3"><h3 id="Sources">Sources</h3></div>'
    "<p>Hidden under References.</p>"
    '<div class="navbox"><table><tr><td>Navbox entry</td></tr></table></div>'
    "</div>"
)


def wiki_parse(title: str, revid: int, html: str = WIKI_ARTICLE) -> str:
    return json.dumps({"parse": {"title": title, "pageid": 1, "revid": revid, "text": html}})


def json_response(body: Any, status: int = 200) -> httpx.Response:
    text = body if isinstance(body, str) else json.dumps(body)
    return httpx.Response(status, text=text, headers={"content-type": "application/json"})
