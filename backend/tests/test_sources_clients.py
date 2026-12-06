"""Learning step A3: the source clients over recorded and hand-written responses.

Licence (OAI-PMH), OpenAlex batching and arXiv-id resolution, the foundations rule,
Wikipedia pinning and refusal, and politeness: one limiter for every arXiv host, 403/429
stopping the new fetchers' host, the API client keeping its 429 backoff, 5xx backoff, and
cache hits sending nothing. No socket is opened (the autouse fixture blocks them).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from app.config import Settings
from app.ingestion.arxiv_client import (
    ArxivClient,
    RateLimiter,
    get_default_limiter,
)
from app.ingestion.cache import ResponseCache
from app.sources.arxiv_html import HTML_MAX_BYTES, ArxivHtmlClient, NoHtmlVersion
from app.sources.citations import (
    MAX_YEAR_GAP,
    RULE_VERSION,
    FoundationCandidate,
    WorkKey,
    merge_resolved,
    same_work,
    select_foundations,
)
from app.sources.http import (
    BREAKER_FAILURES,
    NOT_FOUND_TTL_SECONDS,
    HostGate,
    HostUnavailable,
    InvalidResponse,
    SourceError,
    SourceHTTPError,
    SourceRefused,
)
from app.sources.oaipmh import (
    MAX_LICENCE_CHARS,
    UNKNOWN_LICENCE,
    OaiPmhClient,
    RecordNotFound,
    parse_licence,
)
from app.sources.openalex import (
    BATCH_SIZE,
    MAX_REFERENCES,
    OpenAlexClient,
    arxiv_id_of,
    parse_results,
    parse_work,
)
from app.sources.wikipedia import (
    LICENCE,
    PARSER_VERSION,
    WikimediaContactMissing,
    WikipediaClient,
    article_url,
    parse_wiki,
)
from tests.sources_helpers import (
    OAI_CC_BY,
    OAI_DEFAULT,
    OPENALEX_BY_DOI,
    OPENALEX_BY_ID,
    RECORDED_HTML,
    FakeClock,
    Recorder,
    json_response,
    latexml_page,
    oai_record,
    wiki_parse,
    wiki_query,
)
from tests.test_arxiv_client import RAG_XML

UA = "research-cartographer/test"


def limiter(clock: FakeClock, interval: float = 3.0) -> RateLimiter:
    return RateLimiter(interval, clock=clock.time, sleep=clock.sleep)


def html_client(
    rec: Recorder,
    clock: FakeClock,
    *,
    gate: HostGate | None = None,
    cache: ResponseCache | None = None,
    shared: RateLimiter | None = None,
) -> ArxivHtmlClient:
    return ArxivHtmlClient(
        user_agent=UA,
        limiter=shared or limiter(clock),
        gate=gate,
        cache=cache,
        http_client=rec.client(),
        sleep=clock.sleep,
        clock=clock.time,
    )


def oai_client(
    rec: Recorder,
    clock: FakeClock,
    *,
    gate: HostGate | None = None,
    shared: RateLimiter | None = None,
) -> OaiPmhClient:
    return OaiPmhClient(
        user_agent=UA,
        limiter=shared or limiter(clock),
        gate=gate,
        http_client=rec.client(),
        sleep=clock.sleep,
    )


# ----------------------------------------------------------------------------- licence
def test_licences_from_recorded_records_and_a_missing_field() -> None:
    assert parse_licence(OAI_CC_BY) == "http://creativecommons.org/licenses/by/4.0/"
    assert parse_licence(OAI_DEFAULT) == "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"
    without = OAI_DEFAULT.replace(
        "<license>http://arxiv.org/licenses/nonexclusive-distrib/1.0/</license>", ""
    )
    assert parse_licence(without) == UNKNOWN_LICENCE == "unknown"


@pytest.mark.parametrize(
    "value",
    [
        "all rights reserved",
        "javascript:alert(1)",
        "http://example.org/a b",
        "https://example.org/" + "x" * MAX_LICENCE_CHARS,
    ],
)
def test_a_licence_that_is_not_a_short_url_is_unknown(value: str) -> None:
    assert parse_licence(oai_record(value)) == UNKNOWN_LICENCE


def test_a_licence_url_at_the_cap_is_kept() -> None:
    url = "https://example.org/" + "x" * (MAX_LICENCE_CHARS - len("https://example.org/"))
    assert len(url) == MAX_LICENCE_CHARS
    assert parse_licence(oai_record(url)) == url


def test_an_oai_error_is_a_typed_failure() -> None:
    error = (
        '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
        '<error code="idDoesNotExist">No matching identifier</error></OAI-PMH>'
    )
    with pytest.raises(RecordNotFound):
        parse_licence(error)


async def test_paper_licence_sends_one_get_record() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(200, text=OAI_CC_BY), clock)
    async with oai_client(rec, clock) as client:
        assert await client.paper_licence("2504.19754") == (
            "http://creativecommons.org/licenses/by/4.0/"
        )
    (request,) = rec.requests
    assert request.url.host == "oaipmh.arxiv.org"
    assert dict(request.url.params) == {
        "verb": "GetRecord",
        "identifier": "oai:arXiv.org:2504.19754",
        "metadataPrefix": "arXiv",
    }
    assert request.headers["user-agent"] == UA


# ----------------------------------------------------------------------- arXiv HTML
async def test_fetch_html_uses_the_export_host_and_the_version() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(200, text=RECORDED_HTML), clock)
    async with html_client(rec, clock) as client:
        page = await client.fetch_html("2504.19754", 1)
    assert str(rec.requests[0].url) == "https://export.arxiv.org/html/2504.19754v1"
    assert page.url == "https://export.arxiv.org/html/2504.19754v1"
    assert len(page.sha256) == 64 and page.html == RECORDED_HTML


async def test_a_404_is_no_html_version_and_is_remembered_in_the_cache(tmp_path: Path) -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(404, text="not found"), clock)
    cache = ResponseCache(tmp_path, 3600, suffix=".html")
    async with html_client(rec, clock, cache=cache) as client:
        with pytest.raises(NoHtmlVersion):
            await client.fetch_html("2005.11401", 4)
        with pytest.raises(NoHtmlVersion):
            await client.fetch_html("2005.11401", 4)
    assert len(rec.requests) == 1


async def test_the_no_html_marker_expires_after_seven_days(tmp_path: Path) -> None:
    clock = FakeClock()
    answers = iter(
        [httpx.Response(404), httpx.Response(404), httpx.Response(200, text=RECORDED_HTML)]
    )
    rec = Recorder(lambda r: next(answers), clock)
    cache = ResponseCache(tmp_path, 90 * 86400, suffix=".html")  # the full-text TTL is longer
    async with html_client(rec, clock, cache=cache) as client:
        with pytest.raises(NoHtmlVersion):
            await client.fetch_html("2005.11401", 4)
        clock.now += NOT_FOUND_TTL_SECONDS - 1
        with pytest.raises(NoHtmlVersion):
            await client.fetch_html("2005.11401", 4)  # still remembered: nothing sent
        assert len(rec.requests) == 1
        clock.now += 2
        with pytest.raises(NoHtmlVersion):
            await client.fetch_html("2005.11401", 4)  # expired: asked again
        assert len(rec.requests) == 2
        clock.now += NOT_FOUND_TTL_SECONDS + 1
        page = await client.fetch_html("2005.11401", 4)  # arXiv backfilled the HTML
    assert page.html == RECORDED_HTML and len(rec.requests) == 3


async def test_an_html_body_over_the_cap_is_invalid_and_never_cached(tmp_path: Path) -> None:
    clock = FakeClock()
    assert HTML_MAX_BYTES == 15 * 1024 * 1024
    big = RECORDED_HTML + " " * (HTML_MAX_BYTES + 1 - len(RECORDED_HTML.encode()))
    rec = Recorder(lambda r: httpx.Response(200, text=big), clock)
    cache = ResponseCache(tmp_path, 3600, suffix=".html")
    async with html_client(rec, clock, cache=cache) as client:
        with pytest.raises(InvalidResponse, match="larger than"):
            await client.fetch_html("2504.19754", 1)
    assert list(tmp_path.iterdir()) == [] and len(rec.requests) == 1


async def test_a_page_that_is_not_latexml_is_refused_and_never_cached(tmp_path: Path) -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(200, text="<html>maintenance</html>"), clock)
    cache = ResponseCache(tmp_path, 3600, suffix=".html")
    async with html_client(rec, clock, cache=cache) as client:
        with pytest.raises(SourceError):
            await client.fetch_html("2504.19754", 1)
    assert list(tmp_path.iterdir()) == []


async def test_an_invalid_id_is_refused_before_any_request() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(200, text=RECORDED_HTML), clock)
    async with html_client(rec, clock) as client:
        with pytest.raises(ValueError):
            await client.fetch_html("../../etc/passwd", 1)
    assert rec.requests == []


async def test_a_redirect_to_another_host_is_not_followed() -> None:
    clock = FakeClock()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("v1"):
            return httpx.Response(302, headers={"location": "https://evil.example/html"})
        return httpx.Response(200, text=RECORDED_HTML)

    rec = Recorder(respond, clock)
    async with html_client(rec, clock) as client:
        with pytest.raises(SourceHTTPError, match="another host"):
            await client.fetch_html("2504.19754", 1)
    assert rec.hosts() == ["export.arxiv.org"]  # not retried, never sent to the other host


async def test_a_same_host_redirect_passes_through_the_limiter() -> None:
    clock = FakeClock()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/html/2504.19754v1":
            return httpx.Response(301, headers={"location": "/html/2504.19754v1/"})
        return httpx.Response(200, text=RECORDED_HTML)

    rec = Recorder(respond, clock)
    async with html_client(rec, clock) as client:
        await client.fetch_html("2504.19754", 1)
    assert [r.url.path for r in rec.requests] == ["/html/2504.19754v1", "/html/2504.19754v1/"]
    assert rec.times[1] - rec.times[0] >= 3.0


# -------------------------------------------------------------------------- politeness
async def test_every_arxiv_host_shares_one_limiter() -> None:
    clock = FakeClock()
    shared = limiter(clock)

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oaipmh.arxiv.org":
            return httpx.Response(200, text=OAI_CC_BY)
        if request.url.path.startswith("/html/"):
            return httpx.Response(200, text=RECORDED_HTML)
        return httpx.Response(200, text=RAG_XML)

    rec = Recorder(respond, clock)
    html = html_client(rec, clock, shared=shared)
    oai = oai_client(rec, clock, shared=shared)
    api = ArxivClient(user_agent=UA, limiter=shared, http_client=rec.client(), sleep=clock.sleep)
    await html.fetch_html("2504.19754", 1)
    await oai.paper_licence("2504.19754")
    await api.fetch_ids(["2512.17194"])
    await html.fetch_html("2005.11401", 4)
    gaps = [b - a for a, b in zip(rec.times, rec.times[1:], strict=False)]
    assert len(rec.requests) == 4 and all(g >= 3.0 for g in gaps)
    assert {r.url.host for r in rec.requests} == {"export.arxiv.org", "oaipmh.arxiv.org"}


def test_from_settings_gives_every_arxiv_client_the_default_limiter(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, cache_dir=tmp_path)  # type: ignore[call-arg]
    default = get_default_limiter()
    html = ArxivHtmlClient.from_settings(settings)
    oai = OaiPmhClient.from_settings(settings)
    api = ArxivClient.from_settings(settings)
    assert html._fetcher._limiter is default
    assert oai._fetcher._limiter is default
    assert api._limiter is default
    openalex = OpenAlexClient.from_settings(settings)
    assert openalex._fetcher._limiter is not default


@pytest.mark.parametrize("status", [403, 429])
async def test_a_refusal_stops_every_arxiv_host_for_the_run_but_not_others(status: int) -> None:
    clock = FakeClock()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "export.arxiv.org":
            return httpx.Response(status, headers={"retry-after": "1"})
        if request.url.host == "api.openalex.org":
            return json_response(OPENALEX_BY_DOI)
        return httpx.Response(200, text=OAI_CC_BY)

    rec = Recorder(respond, clock)
    gate = HostGate()
    html = html_client(rec, clock, gate=gate)
    oai = oai_client(rec, clock, gate=gate)
    with pytest.raises(SourceRefused):
        await html.fetch_html("2504.19754", 1)
    with pytest.raises(SourceRefused):
        await html.fetch_html("2005.11401", 4)  # sent nothing
    with pytest.raises(SourceRefused):
        await oai.paper_licence("2504.19754")  # another arXiv host: sent nothing either
    async with openalex(rec, clock, gate) as other:
        assert (await other.works_for_arxiv_ids(["2504.19754"])).works  # not an arXiv host
    assert rec.hosts() == ["export.arxiv.org", "api.openalex.org"]
    assert gate.stopped == {"arxiv": f"refused, HTTP {status}"}
    assert clock.sleeps == []  # a refusal is never retried


async def test_an_oai_refusal_stops_html_too() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(429), clock)
    gate = HostGate()
    with pytest.raises(SourceRefused):
        await oai_client(rec, clock, gate=gate).paper_licence("2504.19754")
    with pytest.raises(SourceRefused):
        await html_client(rec, clock, gate=gate).fetch_html("2504.19754", 1)
    assert rec.hosts() == ["oaipmh.arxiv.org"]


@pytest.mark.parametrize(("header", "expected"), [("20", 20.0), ("1000", 300.0)])
async def test_a_503_retry_after_is_honoured_and_capped(header: str, expected: float) -> None:
    clock = FakeClock()
    answers = iter(
        [httpx.Response(503, headers={"retry-after": header}), httpx.Response(200, text=OAI_CC_BY)]
    )
    rec = Recorder(lambda r: next(answers), clock)
    async with oai_client(rec, clock) as client:
        await client.paper_licence("2504.19754")
    assert len(rec.requests) == 2
    assert expected in clock.sleeps and 4.0 not in clock.sleeps


async def test_a_500_retry_after_is_ignored() -> None:
    clock = FakeClock()
    answers = iter(
        [httpx.Response(500, headers={"retry-after": "200"}), httpx.Response(200, text=OAI_CC_BY)]
    )
    rec = Recorder(lambda r: next(answers), clock)
    async with oai_client(rec, clock) as client:
        await client.paper_licence("2504.19754")
    assert 200.0 not in clock.sleeps and 4.0 in clock.sleeps


async def test_the_breaker_stops_a_host_group_after_three_failed_documents() -> None:
    clock = FakeClock()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "export.arxiv.org":
            raise httpx.ReadTimeout("slow")
        return httpx.Response(502)

    rec = Recorder(respond, clock)
    gate = HostGate()
    html = html_client(rec, clock, gate=gate)
    oai = oai_client(rec, clock, gate=gate)
    with pytest.raises(SourceHTTPError, match="after 3 attempts"):
        await html.fetch_html("2401.00001", 1)  # a timeout
    with pytest.raises(SourceHTTPError, match="after 3 attempts"):
        await oai.paper_licence("2401.00002")  # a 5xx on another arXiv host: same group
    assert not gate.stopped
    with pytest.raises(SourceHTTPError, match="after 3 attempts"):
        await html.fetch_html("2401.00003", 1)
    assert gate.stopped == {"arxiv": f"{BREAKER_FAILURES} consecutive failed documents"}
    sent = len(rec.requests)
    assert sent == 3 * BREAKER_FAILURES
    with pytest.raises(HostUnavailable):
        await html.fetch_html("2401.00004", 1)
    with pytest.raises(HostUnavailable):
        await oai.paper_licence("2401.00004")
    assert len(rec.requests) == sent


async def test_a_success_resets_the_breaker() -> None:
    clock = FakeClock()
    answers = iter(
        [httpx.Response(502)] * 6
        + [httpx.Response(200, text=OAI_CC_BY)]
        + [httpx.Response(502)] * 6
    )
    rec = Recorder(lambda r: next(answers), clock)
    gate = HostGate()
    async with oai_client(rec, clock, gate=gate) as client:
        for paper in ("2401.00001", "2401.00002"):
            with pytest.raises(SourceHTTPError):
                await client.paper_licence(paper)
        await client.paper_licence("2401.00003")
        for paper in ("2401.00004", "2401.00005"):
            with pytest.raises(SourceHTTPError):
                await client.paper_licence(paper)
    assert not gate.stopped and len(rec.requests) == 13


async def test_the_api_client_keeps_its_429_backoff_for_id_lookups() -> None:
    clock = FakeClock()
    answers = iter([httpx.Response(429), httpx.Response(200, text=RAG_XML)])
    rec = Recorder(lambda r: next(answers), clock)
    api = ArxivClient(
        user_agent=UA, limiter=limiter(clock), http_client=rec.client(), sleep=clock.sleep
    )
    papers = await api.fetch_ids(["2512.17194"])
    assert [p.id for p in papers] == ["2512.17194"]
    assert clock.sleeps[0] == 30.0 and len(rec.requests) == 2


async def test_5xx_and_timeouts_back_off_then_succeed() -> None:
    clock = FakeClock()
    answers: list[httpx.Response | Exception] = [
        httpx.Response(503),
        httpx.ReadTimeout("slow"),
        httpx.Response(200, text=OAI_CC_BY),
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    rec = Recorder(respond, clock)
    async with oai_client(rec, clock) as client:
        await client.paper_licence("2504.19754")
    assert len(rec.requests) == 3
    assert [s for s in clock.sleeps if s in (4.0, 8.0)] == [4.0, 8.0]


async def test_persistent_5xx_gives_up_after_three_attempts() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(502), clock)
    async with oai_client(rec, clock) as client:
        with pytest.raises(SourceHTTPError, match="after 3 attempts"):
            await client.paper_licence("2504.19754")
    assert len(rec.requests) == 3


async def test_cache_hits_send_nothing(tmp_path: Path) -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(200, text=RECORDED_HTML), clock)
    cache = ResponseCache(tmp_path, 3600, suffix=".html")
    async with html_client(rec, clock, cache=cache) as client:
        await client.fetch_html("2504.19754", 1)
        await client.fetch_html("2504.19754", 1)
        assert (client.requests_made, client.cache_hits) == (1, 1)
    assert len(rec.requests) == 1
    assert all(p.suffix == ".html" for p in tmp_path.iterdir())


def test_the_response_cache_keeps_its_xml_default_and_can_never_expire(tmp_path: Path) -> None:
    old = ResponseCache(tmp_path, 10, clock=lambda: 0.0)
    old.put("k", "<feed/>")
    assert (tmp_path / "k.xml").exists()
    forever = ResponseCache(tmp_path, math.inf, clock=lambda: 1e15, suffix=".json")
    forever.put("w", "{}")
    assert forever.get("w") == "{}"


# ------------------------------------------------------------------- ArxivClient.fetch_ids
async def test_fetch_ids_uses_id_list_batches_and_returns_only_asked_papers() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(200, text=RAG_XML), clock)
    api = ArxivClient(
        user_agent=UA, limiter=limiter(clock), http_client=rec.client(), sleep=clock.sleep
    )
    ids = [f"2401.{i:05d}" for i in range(60)] + ["2512.17194", "2512.17194"]
    papers = await api.fetch_ids(ids)
    assert [p.id for p in papers] == ["2512.17194"]
    batches = [r.url.params["id_list"].split(",") for r in rec.requests]
    assert [len(b) for b in batches] == [50, 11]
    assert all("search_query" not in r.url.params for r in rec.requests)
    assert rec.requests[0].url.params["max_results"] == "50"


# ----------------------------------------------------------------------------- OpenAlex
def openalex(rec: Recorder, clock: FakeClock, gate: HostGate | None = None) -> OpenAlexClient:
    return OpenAlexClient(
        user_agent=UA,
        limiter=limiter(clock, 1.0),
        gate=gate,
        http_client=rec.client(),
        sleep=clock.sleep,
    )


async def test_works_by_arxiv_doi_from_a_recorded_batch() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: json_response(OPENALEX_BY_DOI), clock)
    async with openalex(rec, clock) as client:
        lookup = await client.works_for_arxiv_ids(["2504.19754", "2005.11401", "2401.99999"])
    assert set(lookup.works) == {"2504.19754", "2005.11401"}
    work = lookup.works["2504.19754"]
    assert (work.openalex_id, work.cited_by_count, work.year) == ("W4416905789", 38, 2025)
    assert len(work.referenced_works) == 16 and work.referenced_works[0].startswith("W")
    assert lookup.failed == set() and not lookup.refused
    (request,) = rec.requests
    params = request.url.params
    assert params["filter"] == "doi:10.48550/arXiv.2504.19754|10.48550/arXiv.2005.11401|" + (
        "10.48550/arXiv.2401.99999"
    )
    assert params["per_page"] == str(BATCH_SIZE)
    assert set(params["select"].split(",")) == {
        "id",
        "doi",
        "title",
        "publication_year",
        "cited_by_count",
        "referenced_works",
        "ids",
        "locations",
    }
    assert request.url.host == "api.openalex.org"


async def test_lookups_are_batched_by_50() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: json_response({"meta": {}, "results": []}), clock)
    async with openalex(rec, clock) as client:
        await client.works_for_arxiv_ids([f"2401.{i:05d}" for i in range(120)])
        await client.works([f"W{i}" for i in range(1, 52)] + ["not-an-id"])
    sizes = [len(parse_qs(r.url.query.decode())["filter"][0].split("|")) for r in rec.requests]
    assert sizes == [50, 50, 20, 50, 1]
    assert rec.requests[-1].url.params["filter"] == "openalex:W51"
    gaps = [b - a for a, b in zip(rec.times, rec.times[1:], strict=False)]
    assert all(g >= 1.0 for g in gaps)


async def test_referenced_works_resolve_arxiv_ids_and_keep_works_without_one() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: json_response(OPENALEX_BY_ID), clock)
    async with openalex(rec, clock) as client:
        lookup = await client.works(["W3015883388", "W4252076394", "W4378979140"])
    dpr = lookup.works["W3015883388"]
    assert dpr.arxiv_id == "2004.04906"  # from ids.arxiv, the DOI is the conference one
    assert dpr.doi == "10.18653/v1/2020.emnlp-main.550"
    bm25 = lookup.works["W4252076394"]
    assert (
        bm25.arxiv_id is None
        and bm25.title == "The Probabilistic Relevance Framework: BM25 and Beyond"
    )
    assert bm25.referenced_works == ()  # selected without references: a work with none


@pytest.mark.parametrize(
    ("work", "expected"),
    [
        ({"ids": {"arxiv": "https://arxiv.org/abs/2004.04906"}}, "2004.04906"),
        ({"doi": "https://doi.org/10.48550/ARXIV.2312.10997"}, "2312.10997"),
        ({"ids": {"doi": "https://doi.org/10.48550/arxiv.1611.09268"}}, "1611.09268"),
        ({"doi": "https://doi.org/10.48550/arxiv.hep-th/9901001"}, "hep-th/9901001"),
        (
            {"locations": [{"landing_page_url": "http://arxiv.org/abs/2005.11401v4"}]},
            "2005.11401",
        ),
        ({"locations": [{"landing_page_url": "https://arxiv.org/pdf/2005.11401"}]}, None),
        ({"doi": "https://doi.org/10.1561/1500000019", "locations": []}, None),
        ({"ids": "garbage", "locations": "garbage"}, None),
    ],
)
def test_arxiv_id_of(work: dict[str, object], expected: str | None) -> None:
    assert arxiv_id_of(work) == expected


def test_referenced_works_are_capped_per_paper() -> None:
    refs = [f"https://openalex.org/W{i}" for i in range(1, MAX_REFERENCES + 51)]
    work = parse_work({"id": "https://openalex.org/W999999", "referenced_works": refs})
    assert work is not None and MAX_REFERENCES == 500
    assert work.referenced_works == tuple(f"W{i}" for i in range(1, MAX_REFERENCES + 1))


def test_the_notice_in_meta_is_data_and_malformed_results_are_skipped() -> None:
    body = json.loads(OPENALEX_BY_DOI)
    assert "notice" in body["meta"]
    body["results"].append({"id": "not-openalex", "title": "x"})
    body["results"].append({"id": "https://openalex.org/W1", "cited_by_count": -5, "title": 7})
    works = parse_results(json.dumps(body))
    assert [w.openalex_id for w in works] == ["W3027879771", "W4416905789", "W1"]
    assert works[-1].cited_by_count is None and works[-1].title is None


async def test_an_openalex_refusal_stops_every_later_batch() -> None:
    clock = FakeClock()
    rec = Recorder(lambda r: httpx.Response(429), clock)
    async with openalex(rec, clock, HostGate()) as client:
        lookup = await client.works_for_arxiv_ids([f"2401.{i:05d}" for i in range(120)])
    assert lookup.refused and len(lookup.failed) == 120 and lookup.works == {}
    assert len(rec.requests) == 1 and clock.sleeps == []


# -------------------------------------------------------------------- foundations rule
def cand(wid: str, rank: int, papers: str, *also: str) -> FoundationCandidate:
    citing = frozenset(papers.split())
    return FoundationCandidate(wid, len(citing), rank, (wid, *also), citing)


def test_the_foundations_rule_counts_ranks_caps_and_breaks_ties_by_id() -> None:
    cited = {
        "p1": ["W5", "W100", "W20", "W7", "W7"],  # a repeat counts once
        "p2": ["W5", "W100", "W20", "W9"],
        "p3": ["W5", "W100", "W20", "W9"],
        "p4": ["W5", "W20", "W9"],
        "p5": ["W8"],
    }
    assert select_foundations(cited, min_citing=3, max_count=15) == [
        cand("W5", 1, "p1 p2 p3 p4"),
        cand("W20", 2, "p1 p2 p3 p4"),  # numeric order: W20 before W100
        cand("W9", 3, "p2 p3 p4"),
        cand("W100", 4, "p1 p2 p3"),
    ]
    assert [c.openalex_id for c in select_foundations(cited, min_citing=4, max_count=1)] == ["W5"]
    assert select_foundations(cited, min_citing=5, max_count=15) == []
    assert select_foundations({}, min_citing=2, max_count=15) == []
    assert RULE_VERSION == "foundations_v2" and MAX_YEAR_GAP == 2


def test_works_of_one_paper_are_grouped_by_arxiv_id_or_an_unambiguous_title() -> None:
    keys = {
        # one arXiv paper held twice by OpenAlex: the lower id represents it
        "W30": WorkKey("2005.11401", "retrieval augmented generation", 2020),
        "W12": WorkKey("2005.11401", "retrieval augmented generation", 2020),
        # the published copy: no arXiv id, same title key, a year later
        "W99": WorkKey(None, "retrieval augmented generation", 2021),
        # same title key but too many years apart: another work
        "W98": WorkKey(None, "retrieval augmented generation", 2020 + MAX_YEAR_GAP + 1),
        # a title two arXiv papers share is ambiguous: no merge
        "W40": WorkKey("1111.00001", "a survey", 2020),
        "W41": WorkKey("1111.00002", "a survey", 2020),
        "W42": WorkKey(None, "a survey", 2020),
        # works without an arXiv id are never merged with each other
        "W50": WorkKey(None, "bm25 and beyond", 2009),
        "W51": WorkKey(None, "bm25 and beyond", 2009),
        # an unknown title or year
        "W60": WorkKey(None, "", 2020),
        "W61": WorkKey(None, "retrieval augmented generation", None),
    }
    assert same_work(keys) == {
        "W30": "W12",
        "W12": "W12",
        "W99": "W12",
        "W98": "W98",
        "W40": "W40",
        "W41": "W41",
        "W42": "W42",
        "W50": "W50",
        "W51": "W51",
        "W60": "W60",
        "W61": "W12",  # an unknown year does not block a title match
    }


def test_a_paper_held_twice_is_counted_once_per_citing_map_paper() -> None:
    cited = {
        "p1": ["W30", "W5"],
        "p2": ["W30", "W99", "W5"],  # cites both copies: counted once
        "p3": ["W99", "W5"],
    }
    groups = {"W30": "W30", "W99": "W30"}
    # Each copy alone is cited by 2 map papers and misses the threshold; together, 3.
    assert select_foundations(cited, min_citing=3, max_count=15) == [cand("W5", 1, "p1 p2 p3")]
    assert select_foundations(cited, min_citing=3, max_count=15, groups=groups) == [
        cand("W5", 1, "p1 p2 p3"),
        cand("W30", 2, "p1 p2 p3", "W99"),
    ]


def test_candidates_resolved_to_one_arxiv_id_are_merged_and_ranked_again() -> None:
    candidates = [
        cand("W1", 1, "p1 p2 p3 p4"),
        cand("W2", 2, "p1 p2 p3"),
        cand("W3", 3, "p1 p2 p3", "W7"),
        cand("W4", 4, "p3 p4 p5"),
    ]
    arxiv_of = {"W1": None, "W2": "1706.03762", "W3": None, "W4": "1706.03762"}
    assert merge_resolved(candidates, arxiv_of) == [
        cand("W2", 1, "p1 p2 p3 p4 p5", "W4"),  # the union of the citing map papers
        cand("W1", 2, "p1 p2 p3 p4"),
        cand("W3", 3, "p1 p2 p3", "W7"),  # unresolved candidates are never merged
    ]
    assert merge_resolved(candidates, {}) == candidates
    # Copies whose years are too far apart are not merged, though they resolve alike.
    years = {"W2": 2015, "W4": 2015 + MAX_YEAR_GAP + 1}
    assert merge_resolved(candidates, arxiv_of, years) == candidates
    assert len(merge_resolved(candidates, arxiv_of, {"W2": 2015, "W4": 2017})) == 3


# ---------------------------------------------------------------------------- Wikipedia
def wiki(rec: Recorder, clock: FakeClock, cache: ResponseCache | None = None) -> WikipediaClient:
    return WikipediaClient(
        user_agent="research-cartographer/0.1 (mailto:owner@example.org)",
        limiter=limiter(clock, 1.0),
        cache=cache,
        http_client=rec.client(),
        sleep=clock.sleep,
    )


def test_a_blank_contact_refuses_to_build_a_client() -> None:
    with pytest.raises(WikimediaContactMissing):
        WikipediaClient(user_agent=None)
    settings = Settings(_env_file=None, wikimedia_contact="  ")  # type: ignore[call-arg]
    assert settings.wikimedia_user_agent is None
    with pytest.raises(WikimediaContactMissing):
        WikipediaClient.from_settings(settings)


async def test_the_revision_is_asked_then_that_revision_is_fetched(tmp_path: Path) -> None:
    clock = FakeClock()

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.params["action"] == "query":
            return json_response(wiki_query("Toy measure", 1234))
        return json_response(wiki_parse("Toy measure", 1234))

    rec = Recorder(respond, clock)
    cache = ResponseCache(tmp_path, math.inf, suffix=".json")
    async with wiki(rec, clock, cache) as client:
        title, revision = await client.current_revision("Toy measure")
        article = await client.fetch_revision("Toy measure", revision)
        again = await client.fetch_revision("Toy measure", revision)  # cached by revision
        await client.current_revision("Toy measure")  # never cached
    assert (title, revision) == ("Toy measure", 1234)
    assert article.url == "https://en.wikipedia.org/wiki/Toy_measure" == article_url("Toy measure")
    assert again.sha256 == article.sha256
    actions = [r.url.params["action"] for r in rec.requests]
    assert actions == ["query", "parse", "query"]
    assert rec.requests[1].url.params["oldid"] == "1234"
    assert rec.requests[0].url.params["rvprop"] == "ids"
    assert "owner@example.org" in rec.requests[0].headers["user-agent"]
    assert LICENCE == "https://creativecommons.org/licenses/by-sa/4.0/"


async def test_a_missing_article_is_a_typed_failure() -> None:
    clock = FakeClock()
    body = {"query": {"pages": [{"ns": 0, "title": "Nope", "missing": True}]}}
    rec = Recorder(lambda r: json_response(body), clock)
    async with wiki(rec, clock) as client:
        with pytest.raises(SourceError, match="does not exist"):
            await client.current_revision("Nope")


def test_the_wiki_parser_keeps_paragraphs_and_list_items_under_headings() -> None:
    doc = parse_wiki(json.loads(wiki_parse("Toy measure", 1))["parse"]["text"], title="Toy")
    assert doc.parser_version == PARSER_VERSION == "wiki_v1"
    assert [(p.section_path, p.kind, p.text) for p in doc.passages] == [
        (
            "",
            "paragraph",
            "The toy measure scores two vectors by their angle. It ranges from "
            "${\\displaystyle -1}$ to 1.",
        ),
        ("Definition", "paragraph", "It is defined for non-zero vectors."),
        ("Definition", "list_item", "First property."),
        ("Definition", "list_item", "Second property."),
        ("Definition", "list_item", "A nested one."),
        ("Definition > Variants", "paragraph", "Variants exist."),
    ]
    for p in doc.passages:
        assert doc.text[p.char_start : p.char_end] == p.text
    for dropped in (
        "Infobox",
        "table cell",
        "Another article",
        "cited book",
        "Hidden",
        "Navbox",
        "Not the other topic",
        "Hand-written test article",
        "[1]",
        "edit",
    ):
        assert dropped not in doc.text


def test_a_hand_written_latexml_page_helper_round_trips() -> None:
    from app.sources.arxiv_html import parse_latexml

    doc = parse_latexml(latexml_page(["One.", "Two."]))
    assert [p.text for p in doc.passages] == ["One.", "Two."]
    assert oai_record(None).count("license") == 0
