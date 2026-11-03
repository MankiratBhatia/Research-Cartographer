"""The topic-frame builder (protocol section 4, step 6), with a mocked arXiv and a fake model.
Offline."""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from eval.topic_frame import (
    EDGE_TOPICS,
    TEST_SEEDS_PER_CATEGORY,
    FrameError,
    FrameOptions,
    accept_phrase,
    build_frame,
    coined_names,
    month_query,
    months_before,
    specs,
)
from eval.topic_runner import EvalSafetyError, SpendLedger

from app.extraction.extractor import PaperText
from app.llm.types import LLMRequest, ProviderReply, TokenUsage
from tests.test_arxiv_client import FakeClock, make_client
from tests.test_llm_client import Clock
from tests.test_topic_runner import settings

FREEZE = date(2026, 11, 3)
PER_MONTH = 3  # papers per category and month in the mock; position 2 is a cross-listing


def word_for(n: int) -> str:
    letters = ""
    n += 26
    while n:
        n, r = divmod(n, 26)
        letters = chr(97 + r) + letters
    return f"zx{letters}"


class MockArxiv:
    """Serves count queries and single-paper draws; ids are stable per (category, month, pos)."""

    def __init__(self, cross_list_all: bool = False, only_month: str | None = None) -> None:
        self.ids: dict[tuple[str, str, int], int] = {}
        self.cross_list_all = cross_list_all
        self.only_month = only_month  # when set, every other month is empty

    def feed(self, request: httpx.Request) -> httpx.Response:
        params = parse_qs(request.url.query.decode())
        query, start = params["search_query"][0], int(params["start"][0])
        category = re.search(r"cat:(\S+)", query).group(1)  # type: ignore[union-attr]
        month = re.search(r"\[(\d{6})", query).group(1)  # type: ignore[union-attr]
        n = self.ids.setdefault((category, month, start), len(self.ids))
        word = word_for(n)
        primary = "stat.ML" if self.cross_list_all or start == 2 else category
        # With only_month: one month with plenty of papers, every other month empty.
        single = 30 if month == self.only_month else 0
        total = PER_MONTH if self.only_month is None else single
        entry = f"""
  <entry>
    <id>http://arxiv.org/abs/{month[2:]}.{n:05d}v1</id>
    <title>Robustness of graph models in {word} settings</title>
    <summary>We study graph neural network robustness in {word} settings. Our analysis covers
    attacks and defences for message passing models across many benchmarks.</summary>
    <published>2025-01-01T00:00:00Z</published>
    <arxiv:primary_category term="{primary}"/>
    <category term="{category}"/>
  </entry>"""
        body = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
      xmlns:arxiv="http://arxiv.org/schemas/atom">
  <opensearch:totalResults>{total}</opensearch:totalResults>{entry}
</feed>"""
        return httpx.Response(200, text=body)


class PhraseModel:
    """Writes "graph robustness <unique word>"; every third phrase uses words the paper lacks."""

    name = "phrases"

    def __init__(self) -> None:
        self.requests: list[LLMRequest] = []

    def ledger_model(self, model: str) -> str:
        return model

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.requests.append(request)
        word = re.search(r"\b(zx[a-z]+)\b", request.user).group(1)  # type: ignore[union-attr]
        phrase = f"graph robustness {word}"
        if len(self.requests) % 3 == 0:
            phrase = "quantum teleportation protocols"
        return ProviderReply(json.dumps({"topic": phrase}), "end_turn", TokenUsage(400, 30))


def options(root: Path, arxiv: MockArxiv | None = None, **overrides: object) -> FrameOptions:
    clock = FakeClock()
    values: dict[str, object] = {
        "arxiv": make_client(httpx.MockTransport((arxiv or MockArxiv()).feed), clock),
        "provider": PhraseModel(),
        "llm_sleep": Clock().sleep,
        "root": root,
        **overrides,
    }
    return FrameOptions(**values)  # type: ignore[arg-type]


# --------------------------------------------------------------------- the window


def test_the_window_is_the_24_full_months_before_the_freeze():
    months = months_before(FREEZE)
    assert len(months) == 24 and months[0] == (2024, 11) and months[-1] == (2026, 10)


def test_month_queries_cover_whole_months():
    assert (
        month_query("cs.CL", 2024, 2)
        == "cat:cs.CL AND submittedDate:[202402010000 TO 202402292359]"
    )


# ---------------------------------------------------------------- phrase acceptance


PAPER = PaperText(
    "2501.00001",
    "SparseRAG: Retrieval-Augmented Generation with Sparse Indexes",
    "We propose SparseRAG, a retrieval-augmented generator for open-domain question answering. "
    "It builds on LLaMA2 and indexes passages with learned sparse vectors.",
)


def test_names_the_paper_coins_are_found():
    coined = coined_names(PAPER)
    assert {"sparserag", "llama2"} <= coined
    assert "retrieval" not in coined and "generation" not in coined


@pytest.mark.parametrize(
    ("phrase", "reason"),
    [
        ("retrieval", "1 words"),
        ("sparse retrieval for open domain question answering", "7 words"),
        ("dense passage retrieval", "not in the title or abstract"),
        ("SparseRAG question answering", "coins"),
        ("LLaMA2 sparse vectors", "coins"),
        ("retrieval augmented generation", "duplicates topic 'rag'"),
    ],
)
def test_phrases_breaking_a_rule_are_rejected(phrase: str, reason: str):
    reasons = accept_phrase(phrase, PAPER, {"rag"})
    assert any(reason in r for r in reasons), reasons


def test_a_phrase_built_from_the_papers_words_is_accepted():
    assert accept_phrase("open-domain question answering", PAPER, {"rag"}) == []
    assert accept_phrase("learned sparse vectors", PAPER, {"rag"}) == []
    # The rule is literal: "passage" is not "passages".
    assert accept_phrase("sparse passage retrieval", PAPER, {"rag"}) != []


# -------------------------------------------------------------------- the frame


async def test_a_frame_has_four_test_topics_per_category_two_pilots_and_the_edges(tmp_path: Path):
    root = tmp_path / "eval"
    frame = await build_frame(
        frame_id="f1", freeze=FREEZE, seed=7, settings=settings(), options=options(root)
    )

    seeds = [t for t in frame.topics if t["kind"] == "seed"]
    test_by_category = Counter(t["category"] for t in seeds if t["split"] == "test")
    assert set(test_by_category.values()) == {TEST_SEEDS_PER_CATEGORY}
    pilots = [t for t in seeds if t["split"] == "pilot"]
    assert len(pilots) == 2 and len({t["category"] for t in pilots}) == 2
    assert len({t["seed_paper_id"] for t in seeds}) == len(seeds)  # no paper used twice
    assert len({t["id"] for t in frame.topics}) == len(frame.topics)
    assert [t for t in frame.topics if t["kind"] != "seed"] == [{**t.__dict__} for t in EDGE_TOPICS]

    # Cross-listings were redrawn, rejected phrases recorded with reasons and replaced.
    assert any(not d["kept"] and d["primary_category"] == "stat.ML" for d in frame.draws)
    rejected = [p for p in frame.phrases if not p["accepted"]]
    assert rejected and all(p["reasons"] for p in rejected)
    assert all(t["text"] != "quantum teleportation protocols" for t in seeds)
    assert all(len(c) == 24 for c in frame.month_counts.values())

    folder = root / "frames" / "f1"
    assert json.loads((folder / "frame.json").read_text())["frame_id"] == "f1"
    assert list((folder / "replies").rglob("*.json"))
    (entry,) = SpendLedger(root / "spend.json").entries()
    assert entry["stage"] == "topic_phrase" and entry["known_inr"] > 0
    assert frame.cost_inr["known"] == pytest.approx(entry["known_inr"])


async def test_the_frame_is_reproducible_for_a_seed(tmp_path: Path):
    first = await build_frame(
        frame_id="a", freeze=FREEZE, seed=11, settings=settings(), options=options(tmp_path / "1")
    )
    second = await build_frame(
        frame_id="b", freeze=FREEZE, seed=11, settings=settings(), options=options(tmp_path / "2")
    )
    assert first.topics == second.topics and first.draws == second.draws


async def test_specs_round_trip_for_the_runner(tmp_path: Path):
    root = tmp_path / "eval"
    await build_frame(
        frame_id="f1", freeze=FREEZE, seed=7, settings=settings(), options=options(root)
    )
    loaded = specs(root / "frames" / "f1" / "frame.json")
    assert {s.split for s in loaded} == {"pilot", "test"}
    assert all(s.seed_paper_id and s.category for s in loaded if s.kind == "seed")


async def test_a_category_that_never_yields_enough_topics_stops_the_frame(tmp_path: Path):
    root = tmp_path / "eval"
    with pytest.raises(FrameError, match="not reached"):
        await build_frame(
            frame_id="f1",
            freeze=FREEZE,
            seed=7,
            settings=settings(),
            options=options(root, MockArxiv(cross_list_all=True)),
        )
    assert SpendLedger(root / "spend.json").entries()  # the attempt is still charged


async def test_existing_frames_and_a_missing_rate_are_refused(tmp_path: Path):
    root = tmp_path / "eval"
    (root / "frames" / "f1").mkdir(parents=True)
    with pytest.raises(EvalSafetyError, match="already exists"):
        await build_frame(
            frame_id="f1", freeze=FREEZE, seed=1, settings=settings(), options=options(root)
        )
    with pytest.raises(EvalSafetyError, match="USD_TO_INR"):
        await build_frame(
            frame_id="f2",
            freeze=FREEZE,
            seed=1,
            settings=settings(usd_to_inr=None),
            options=options(root),
        )


async def test_months_are_drawn_in_proportion_to_their_paper_counts(tmp_path: Path):
    # Only one month has papers, so every draw must come from it.
    frame = await build_frame(
        frame_id="f1",
        freeze=FREEZE,
        seed=5,
        settings=settings(),
        options=options(tmp_path / "eval", MockArxiv(only_month="202503")),
    )
    assert {d["month"] for d in frame.draws} == {"2025-03"}
    assert all(sum(c.values()) == 30 for c in frame.month_counts.values())
