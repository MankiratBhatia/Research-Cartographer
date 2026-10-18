from __future__ import annotations

import urllib.parse

import httpx
import pytest

from app.core.topic import build_expansion_query, load_aliases
from app.ingestion.acronyms import find_definitions, looks_like_acronym, mine_expansions
from app.ingestion.models import PaperDTO
from tests.test_arxiv_client import FakeClock, make_client


def paper(i: int, abstract: str, title: str = "A paper") -> PaperDTO:
    return PaperDTO(id=f"2401.{i:05d}", title=title, abstract=abstract)


# ---------------------------------------------------------------- looks_like_acronym
@pytest.mark.parametrize("topic", ["GRPO", "grpo", "RoPE", "T5", "KTO", "SAM"])
def test_looks_like_acronym_true(topic: str):
    assert looks_like_acronym(topic)


@pytest.mark.parametrize("topic", ["retrieval augmented generation", "a", "12345", "x" * 11])
def test_looks_like_acronym_false(topic: str):
    assert not looks_like_acronym(topic)


# ------------------------------------------------------------------ find_definitions
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "We propose Group Relative Policy Optimization (GRPO), a critic-free method.",
            ("GRPO", "Group Relative Policy Optimization"),
        ),
        (
            "Segment Anything Model (SAM) is a promptable segmenter.",
            ("SAM", "Segment Anything Model"),
        ),
        (
            "We study Kahneman-Tversky Optimization (KTO) for alignment.",
            ("KTO", "Kahneman-Tversky Optimization"),
        ),
        (
            "Rotary Position Embedding (RoPE) encodes positions.",
            ("RoPE", "Rotary Position Embedding"),
        ),
        (  # reversed form: ACR (Long Form)
            "GRPO (Group Relative Policy Optimization) reduces memory.",
            ("GRPO", "Group Relative Policy Optimization"),
        ),
        (  # extra leading words must not leak into the long form
            "In this work, we introduce a new Group Relative Policy Optimization (GRPO).",
            ("GRPO", "Group Relative Policy Optimization"),
        ),
    ],
)
def test_find_definitions_extracts_pair(text: str, expected: tuple[str, str]):
    assert expected in find_definitions(text)


@pytest.mark.parametrize(
    "text",
    [
        "The results (see below) are strong.",  # lowercase prose in brackets
        "We train for ten epochs (GRPO).",  # letters of GRPO do not match the words
        "Table (1) shows accuracy.",
        "We grow KTaO$_3$ (KTO) films.",  # material formula, not an expansion
        "We grow KTaO3 (KTO) films.",
        "A model (A) and another (B).",  # too short
        "",
    ],
)
def test_find_definitions_rejects_non_definitions(text: str):
    assert find_definitions(text) == []


# ------------------------------------------------------------------ mine_expansions
GRPO_DEF = "We use Group Relative Policy Optimization (GRPO) to train the model."


def test_mine_counts_distinct_papers_and_applies_support_threshold():
    papers = [paper(i, GRPO_DEF) for i in range(3)] + [
        paper(10, "We define Great Rapid Policy Opt (GRPO) once."),
    ]
    assert mine_expansions("GRPO", papers) == [("Group Relative Policy Optimization", 3)]


def test_mine_below_min_support_returns_nothing():
    papers = [paper(i, GRPO_DEF) for i in range(2)]
    assert mine_expansions("GRPO", papers) == []


def test_mine_counts_each_paper_once_even_if_repeated():
    repeated = f"{GRPO_DEF} {GRPO_DEF} {GRPO_DEF}"
    assert mine_expansions("GRPO", [paper(1, repeated)]) == []


def test_mine_merges_case_and_hyphen_variants():
    papers = [
        paper(1, "Rotary Position Embedding (RoPE) a."),
        paper(2, "Rotary Position Embedding (RoPE) b."),
        paper(3, "Rotary Position-Embedding (RoPE) c."),
    ]
    assert mine_expansions("rope", papers) == [("Rotary Position Embedding", 3)]


def test_mine_ignores_other_acronyms():
    papers = [paper(i, GRPO_DEF) for i in range(5)]
    assert mine_expansions("KTO", papers) == []


def test_mine_reads_titles_too():
    papers = [
        paper(i, "No definition here.", title="Segment Anything Model (SAM) for X")
        for i in range(3)
    ]
    assert mine_expansions("SAM", papers) == [("Segment Anything Model", 3)]


# --------------------------------------------------------- expansion query planning
def test_expansion_query_is_scoped_phrase():
    spec = build_expansion_query(["Group Relative Policy Optimization"])
    assert spec.query.startswith('abs:"Group Relative Policy Optimization" AND (cat:cs.CL')
    both = build_expansion_query(["Alpha Beta", "Gamma Delta"])
    assert both.query.startswith('(abs:"Alpha Beta" OR abs:"Gamma Delta") AND ')


# ----------------------------------------------------------- client second pass
def _feed(entries: list[tuple[str, str, str]]) -> str:
    body = "".join(
        f"""<entry><id>http://arxiv.org/abs/{pid}v1</id><title>{title}</title>
<summary>{abstract}</summary><category term="cs.LG"/>
<published>2024-01-01T00:00:00Z</published><updated>2024-01-01T00:00:00Z</updated>
<arxiv:primary_category xmlns:arxiv="http://arxiv.org/schemas/atom" term="cs.LG"/>
<author><name>A {pid}</name></author></entry>"""
        for pid, title, abstract in entries
    )
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
        f"<opensearch:totalResults>{len(entries)}</opensearch:totalResults>{body}</feed>"
    )


def _handler(acronym_feed: str, long_feed: str, seen: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        query = urllib.parse.parse_qs(request.url.query.decode())["search_query"][0]
        seen.append(query)
        return httpx.Response(200, text=long_feed if "Optimization" in query else acronym_feed)

    return handler


@pytest.mark.parametrize(
    ("acronym", "long_form", "extra_paper"),
    [
        ("GRPO", "Group Relative Policy Optimization", "Optimization of GRPO-style rewards"),
        ("KTO", "Kahneman-Tversky Optimization", "Optimization with prospect theory"),
    ],
)
async def test_unknown_acronym_is_expanded_from_fetched_abstracts(
    acronym: str, long_form: str, extra_paper: str
):
    assert acronym.casefold() not in load_aliases()
    defining = [
        (f"2401.0000{i}", f"Paper {i}", f"We use {long_form} ({acronym}) for training.")
        for i in range(3)
    ]
    long_only = [("2402.00001", extra_paper, f"Only the long form {long_form} appears here.")]
    seen: list[str] = []
    handler = _handler(_feed(defining), _feed(long_only), seen)

    result = await make_client(httpx.MockTransport(handler), FakeClock()).search_papers(acronym, 50)

    assert result.learned_expansions == [(long_form, 3)]
    assert any(long_form in q for q in seen)  # extra request was made
    assert "2402.00001" in {p.id for p in result.papers}  # long-form-only paper recovered
    assert result.unique_count == 4
    assert not result.warnings


async def test_unknown_acronym_without_definitions_makes_no_extra_request():
    seen: list[str] = []
    feed = _feed([("2401.00001", "Paper", "Mentions XYZ with no definition.")])
    result = await make_client(
        httpx.MockTransport(_handler(feed, feed, seen)), FakeClock()
    ).search_papers("XYZ", 50)
    assert result.learned_expansions == []
    # Only the 4 planned queries (precise, scoped, broad, recent); no expansion request.
    assert len(seen) == result.requests_made == 4


async def test_table_acronym_does_not_trigger_mining():
    seen: list[str] = []
    feed = _feed([(f"2401.0000{i}", "P", "Reward Policy Optimization (RAG).") for i in range(4)])
    result = await make_client(
        httpx.MockTransport(_handler(feed, feed, seen)), FakeClock()
    ).search_papers("RAG", 50)
    assert result.learned_expansions == []


async def test_expansion_query_failure_degrades_to_warning():
    defining = [
        (f"2401.0000{i}", f"Paper {i}", "We use Group Relative Policy Optimization (GRPO).")
        for i in range(3)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        query = urllib.parse.parse_qs(request.url.query.decode())["search_query"][0]
        if "Policy Optimization" in query:
            return httpx.Response(400)
        return httpx.Response(200, text=_feed(defining))

    result = await make_client(httpx.MockTransport(handler), FakeClock()).search_papers("GRPO", 50)
    assert result.unique_count == 3
    assert any("expansion query failed" in w for w in result.warnings)
