from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest

from app.core.topic import QuerySpec
from app.ingestion.arxiv_client import (
    ARXIV_ENDPOINT,
    RATE_LIMIT_BACKOFF_SECONDS,
    RETRY_AFTER_CAP_SECONDS,
    ArxivClient,
    ArxivHTTPError,
    ArxivParseError,
    ArxivQueryError,
    RateLimiter,
    parse_atom,
    split_arxiv_id,
)
from app.ingestion.cache import ResponseCache

FIXTURES = Path(__file__).parent / "fixtures"
RAG_XML = (FIXTURES / "arxiv_rag.xml").read_text(encoding="utf-8")
EMPTY_XML = (FIXTURES / "arxiv_empty.xml").read_text(encoding="utf-8")
MALFORMED_XML = (FIXTURES / "arxiv_malformed.xml").read_text(encoding="utf-8")
UA = "research-cartographer/test (mailto:test@example.com)"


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


def make_client(
    handler: httpx.MockTransport | None,
    clock: FakeClock,
    cache: ResponseCache | None = None,
) -> ArxivClient:
    return ArxivClient(
        user_agent=UA,
        cache=cache,
        limiter=RateLimiter(3.0, clock=clock.time, sleep=clock.sleep),
        http_client=httpx.AsyncClient(transport=handler),
        sleep=clock.sleep,
    )


def ok(body: str = RAG_XML) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(200, text=body))


# --------------------------------------------------------------------------- parser
def test_parse_fixture_fifty_entries_with_correct_fields():
    feed = parse_atom(RAG_XML)
    assert len(feed.papers) == 50
    assert feed.total_results and feed.total_results >= 50
    assert not feed.warnings
    for paper in feed.papers:
        assert "v" not in paper.id.split(".")[-1] or "/" in paper.id  # version stripped
        assert paper.version and paper.version >= 1
        assert paper.title and "\n" not in paper.title
        assert paper.abstract and "\n" not in paper.abstract
        assert paper.authors
        assert paper.primary_category in paper.categories
        assert paper.published_at and paper.updated_at
        assert paper.published_at.tzinfo is not None
        assert paper.published_at <= paper.updated_at
        assert paper.abs_url == f"https://arxiv.org/abs/{paper.id}v{paper.version}"
        assert paper.pdf_url and paper.pdf_url.startswith("http") and "/pdf/" in paper.pdf_url
    assert len({p.id for p in feed.papers}) == 50


def test_parse_first_entry_exact_values():
    first = parse_atom(RAG_XML).papers[0]
    assert first.id == "2512.17194"
    assert first.version == 1
    assert first.title.startswith("MMRAG-RFT: Two-stage Reinforcement Fine-tuning")


def test_optional_fields_extracted_when_present():
    feed = parse_atom(RAG_XML)
    assert any(p.doi for p in feed.papers)
    assert any(p.comment for p in feed.papers)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://arxiv.org/abs/2005.11401v4", ("2005.11401", 4)),
        ("https://arxiv.org/abs/2005.11401", ("2005.11401", None)),
        ("http://arxiv.org/abs/hep-th/9901001v2", ("hep-th/9901001", 2)),
        ("2005.11401v10", ("2005.11401", 10)),
    ],
)
def test_split_arxiv_id(raw: str, expected: tuple[str, int | None]):
    assert split_arxiv_id(raw) == expected


def test_malformed_xml_raises_typed_error():
    with pytest.raises(ArxivParseError):
        parse_atom(MALFORMED_XML)


def test_non_atom_xml_raises_typed_error():
    with pytest.raises(ArxivParseError):
        parse_atom("<html><body>rate limited</body></html>")


def test_arxiv_in_band_error_entry_raises_query_error():
    body = (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        "<id>http://arxiv.org/api/errors#incorrect_id_format</id>"
        "<title>Error</title><summary>bad syntax</summary></entry></feed>"
    )
    with pytest.raises(ArxivQueryError, match="bad syntax"):
        parse_atom(body)


def test_bad_entry_skipped_with_warning_not_fatal():
    body = (
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<entry><id>http://arxiv.org/abs/1.1v1</id><title>No abstract</title></entry>"
        "<entry><id>http://arxiv.org/abs/2.2v1</id><title>Fine</title>"
        "<summary>ok</summary></entry></feed>"
    )
    feed = parse_atom(body)
    assert [p.id for p in feed.papers] == ["2.2"]
    assert len(feed.warnings) == 1


def test_empty_feed_is_valid():
    feed = parse_atom(EMPTY_XML)
    assert feed.papers == [] and feed.total_results == 0


# ----------------------------------------------------------------------- rate limiter
async def test_rate_limiter_spaces_calls_with_fake_clock():
    clock = FakeClock()
    limiter = RateLimiter(3.0, clock=clock.time, sleep=clock.sleep)
    stamps = []
    for _ in range(4):
        await limiter.wait()
        stamps.append(clock.now)
    gaps = [b - a for a, b in zip(stamps, stamps[1:], strict=False)]
    assert all(gap >= 3.0 for gap in gaps)
    assert clock.sleeps == [3.0, 3.0, 3.0]  # first call is free


async def test_rate_limiter_only_sleeps_remaining_time():
    clock = FakeClock()
    limiter = RateLimiter(3.0, clock=clock.time, sleep=clock.sleep)
    await limiter.wait()
    clock.now += 2.0  # caller did 2 s of other work
    await limiter.wait()
    assert clock.sleeps == [pytest.approx(1.0)]


async def test_client_requests_are_at_least_3s_apart():
    clock = FakeClock()
    times: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        times.append(clock.now)
        return httpx.Response(200, text=EMPTY_XML)

    client = make_client(httpx.MockTransport(handler), clock)
    await client.fetch(QuerySpec("a"))
    await client.fetch(QuerySpec("b"))
    assert times[1] - times[0] >= 3.0


async def test_concurrent_callers_are_serialised_and_spaced():
    import asyncio

    clock = FakeClock()
    times: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        times.append(clock.now)
        return httpx.Response(200, text=EMPTY_XML)

    client = make_client(httpx.MockTransport(handler), clock)
    await asyncio.gather(*(client.fetch(QuerySpec(f"q{i}")) for i in range(4)))
    assert all(b - a >= 3.0 for a, b in zip(times, times[1:], strict=False))


# ------------------------------------------------------------------------------ retry
async def test_retry_500_then_200_succeeds_with_backoff_and_spacing():
    clock = FakeClock()
    calls: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(clock.now)
        return httpx.Response(500) if len(calls) == 1 else httpx.Response(200, text=RAG_XML)

    client = make_client(httpx.MockTransport(handler), clock)
    feed = await client.fetch(QuerySpec("rag"))
    assert len(feed.papers) == 50
    assert len(calls) == 2
    assert calls[1] - calls[0] >= 4.0  # backoff honoured (and >= 3 s limiter gap)


async def test_three_500s_raise_typed_error():
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(503)

    client = make_client(httpx.MockTransport(handler), clock)
    with pytest.raises(ArxivHTTPError) as info:
        await client.fetch(QuerySpec("rag"))
    assert count == 3
    assert info.value.status_code == 503
    assert clock.sleeps.count(4.0) >= 1 and 8.0 in clock.sleeps


async def test_timeout_is_retried():
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        if count == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, text=EMPTY_XML)

    client = make_client(httpx.MockTransport(handler), clock)
    await client.fetch(QuerySpec("rag"))
    assert count == 2


def test_endpoint_is_https_so_requests_are_not_doubled_by_a_redirect():
    assert ARXIV_ENDPOINT.startswith("https://")


async def test_429_is_retried_with_long_backoff_then_succeeds():
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(429) if count < 3 else httpx.Response(200, text=EMPTY_XML)

    client = make_client(httpx.MockTransport(handler), clock)
    await client.fetch(QuerySpec("rag"))
    assert count == 3
    backoffs = [s for s in clock.sleeps if s != 3.0]  # drop the limiter's spacing
    assert backoffs == list(RATE_LIMIT_BACKOFF_SECONDS[:2])


async def test_persistent_429_gives_up_after_the_long_schedule():
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(429)

    client = make_client(httpx.MockTransport(handler), clock)
    with pytest.raises(ArxivHTTPError) as info:
        await client.fetch(QuerySpec("rag"))
    assert count == len(RATE_LIMIT_BACKOFF_SECONDS) + 1
    assert info.value.status_code == 429
    backoffs = [s for s in clock.sleeps if s != 3.0]
    assert backoffs == list(RATE_LIMIT_BACKOFF_SECONDS)  # no pointless sleep after the last


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("90", 90.0),  # longer than the schedule: honoured
        ("5", RATE_LIMIT_BACKOFF_SECONDS[0]),  # shorter: the schedule wins
        ("100000", RETRY_AFTER_CAP_SECONDS),  # absurd: capped
        ("Wed, 21 Oct 2026 07:28:00 GMT", RATE_LIMIT_BACKOFF_SECONDS[0]),  # date form ignored
    ],
)
async def test_429_retry_after_header(header: str, expected: float):
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        if count == 1:
            return httpx.Response(429, headers={"retry-after": header})
        return httpx.Response(200, text=EMPTY_XML)

    client = make_client(httpx.MockTransport(handler), clock)
    await client.fetch(QuerySpec("rag"))
    assert expected in clock.sleeps


async def test_client_error_not_retried():
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(400)

    client = make_client(httpx.MockTransport(handler), clock)
    with pytest.raises(ArxivHTTPError):
        await client.fetch(QuerySpec("bad"))
    assert count == 1


async def test_malformed_response_raises_parse_error_and_is_not_cached(tmp_path: Path):
    clock = FakeClock()
    cache = ResponseCache(tmp_path, ttl_seconds=3600)
    client = make_client(ok(MALFORMED_XML), clock, cache)
    with pytest.raises(ArxivParseError):
        await client.fetch(QuerySpec("x"))
    assert list(tmp_path.glob("*.xml")) == []


async def test_user_agent_and_params_sent():
    clock = FakeClock()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=EMPTY_XML)

    client = make_client(httpx.MockTransport(handler), clock)
    await client.fetch(QuerySpec('abs:"rag"', max_results=25, sort_by="submittedDate"))
    request = seen[0]
    assert request.headers["User-Agent"] == UA
    assert request.url.params["search_query"] == 'abs:"rag"'
    assert request.url.params["max_results"] == "25"
    assert request.url.params["sortBy"] == "submittedDate"


# ----------------------------------------------------------------------------- cache
async def test_cache_hit_avoids_request(tmp_path: Path):
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(200, text=RAG_XML)

    cache = ResponseCache(tmp_path, ttl_seconds=3600)
    client = make_client(httpx.MockTransport(handler), clock, cache)
    await client.fetch(QuerySpec("rag"))
    feed = await client.fetch(QuerySpec("rag"))
    assert count == 1 and client.cache_hits == 1 and len(feed.papers) == 50


async def test_cache_key_distinguishes_sort_order(tmp_path: Path):
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(200, text=EMPTY_XML)

    client = make_client(
        httpx.MockTransport(handler), clock, ResponseCache(tmp_path, ttl_seconds=3600)
    )
    await client.fetch(QuerySpec("rag"))
    await client.fetch(QuerySpec("rag", sort_by="submittedDate"))
    assert count == 2


async def test_expired_cache_entry_refetches(tmp_path: Path):
    clock = FakeClock()
    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(200, text=EMPTY_XML)

    cache = ResponseCache(tmp_path, ttl_seconds=100)
    client = make_client(httpx.MockTransport(handler), clock, cache)
    await client.fetch(QuerySpec("rag"))
    (entry,) = tmp_path.glob("*.xml")
    old = entry.stat().st_mtime - 1000
    os.utime(entry, (old, old))
    await client.fetch(QuerySpec("rag"))
    assert count == 2


async def test_ttl_zero_disables_cache(tmp_path: Path):
    clock = FakeClock()
    client = make_client(ok(EMPTY_XML), clock, ResponseCache(tmp_path, ttl_seconds=0))
    await client.fetch(QuerySpec("rag"))
    assert list(tmp_path.iterdir()) == []


async def test_corrupt_cache_entry_falls_back_to_network(tmp_path: Path):
    clock = FakeClock()
    cache = ResponseCache(tmp_path, ttl_seconds=3600)
    spec = QuerySpec("rag")
    params = {
        "search_query": spec.query, "start": 0, "max_results": spec.max_results,
        "sortBy": spec.sort_by, "sortOrder": spec.sort_order,
    }  # fmt: skip
    cache.put(ResponseCache.make_key(*(params[k] for k in sorted(params))), "<not xml")
    client = make_client(ok(RAG_XML), clock, cache)
    feed = await client.fetch(spec)
    assert len(feed.papers) == 50 and client.cache_hits == 0


# --------------------------------------------------------------------- search_papers
async def test_search_papers_dedupes_across_queries_and_caps(tmp_path: Path):
    clock = FakeClock()
    client = make_client(ok(), clock, ResponseCache(tmp_path, ttl_seconds=3600))
    result = await client.search_papers("RAG", max_results=30)
    # Same 50-entry body returned for every query: all duplicates collapse.
    assert result.raw_count == 50 * result.requests_made - 50 * result.cache_hits
    assert result.unique_count == 30
    assert len({p.id for p in result.papers}) == 30
    assert result.topic == "RAG" and result.slug == "rag"
    assert not result.warnings
    assert result.requests_made + result.cache_hits == 5


async def test_search_papers_uses_cache_on_second_run(tmp_path: Path):
    clock = FakeClock()
    cache = ResponseCache(tmp_path, ttl_seconds=3600)
    first = make_client(ok(), clock, cache)
    await first.search_papers("rag", max_results=50)
    second_clock = FakeClock()
    second = make_client(
        httpx.MockTransport(lambda r: pytest.fail("network used with warm cache")),
        second_clock,
        cache,
    )
    result = await second.search_papers("rag", max_results=50)
    assert result.requests_made == 0 and result.cache_hits >= 1
    assert second_clock.sleeps == []


async def test_search_papers_empty_result_has_warning_no_exception():
    result = await make_client(ok(EMPTY_XML), FakeClock()).search_papers("zzz qqq", 50)
    assert result.unique_count == 0
    assert any("no papers found" in w for w in result.warnings)


async def test_search_papers_partial_failure_degrades_with_warning():
    clock = FakeClock()
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        # The first query fails every attempt (3 calls); later queries succeed.
        return httpx.Response(500) if calls <= 3 else httpx.Response(200, text=RAG_XML)

    result = await make_client(httpx.MockTransport(handler), clock).search_papers("rag", 50)
    assert result.unique_count == 50
    assert any("query failed" in w for w in result.warnings)


async def test_search_papers_all_queries_failing_raises():
    client = make_client(httpx.MockTransport(lambda r: httpx.Response(500)), FakeClock())
    with pytest.raises(ArxivHTTPError):
        await client.search_papers("rag", 50)


async def test_search_papers_rejects_bad_limit():
    with pytest.raises(ValueError):
        await make_client(ok(), FakeClock()).search_papers("rag", 0)


def test_offline_guard_blocks_real_sockets():
    import socket

    with pytest.raises(RuntimeError, match="network access is forbidden"):
        socket.socket().connect(("93.184.216.34", 80))
