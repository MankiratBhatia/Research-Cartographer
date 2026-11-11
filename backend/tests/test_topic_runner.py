"""The evaluation runner, end to end with fakes: arXiv is a mock transport, the model is
scripted, the embedder is fake, and everything lives under a temporary evaluation root."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import structlog
from eval.topic_runner import (
    LIVE_DATABASE,
    BudgetCapReached,
    EvalSafetyError,
    RunOptions,
    RunPaths,
    SpendLedger,
    TopicSpec,
    run_topics,
    safe_database_url,
)

from app.config import REPO_ROOT, Settings
from app.ingestion.arxiv_client import RateLimiter
from app.llm.prompts.registry import EXTRACTION_PROMPT_VERSION
from app.llm.providers.fixtures import FixtureProvider
from app.llm.types import ProviderError
from app.ml.embedder import Embedder
from tests.test_arxiv_client import FakeClock, ok
from tests.test_embedder import FakeBackend
from tests.test_extractor import GOOD, Recording
from tests.test_llm_client import Clock, reply
from tests.test_rank_pipeline import CONFIG
from tests.test_rank_pipeline import MODEL as EMBEDDING_MODEL

K = 3
RAG = TopicSpec(id="rag", text="rag", kind="seed", split="pilot")
RAG_LONG = TopicSpec(
    id="rag-long", text="retrieval augmented generation", kind="seed", split="pilot"
)


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"usd_to_inr": 80.0, "llm_concurrency": 1, **overrides}
    return Settings(_env_file=None, **values)


def options(root: Path, provider: Recording, **overrides: Any) -> RunOptions:
    clock = FakeClock()
    values: dict[str, Any] = {
        "provider": provider,
        "arxiv_transport": ok(),
        "arxiv_limiter": RateLimiter(3.0, clock=clock.time, sleep=clock.sleep),
        "embedder": Embedder(EMBEDDING_MODEL, backend=FakeBackend()),
        "ranking_config": CONFIG,
        "llm_sleep": Clock().sleep,
        "k": K,
        "root": root,
        **overrides,
    }
    return RunOptions(**values)


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


# ------------------------------------------------------------------------- safety


def test_the_database_must_live_under_the_evaluation_root(tmp_path: Path):
    root = tmp_path / "eval"
    assert safe_database_url(root / "runs" / "r" / "eval.db", root=root).endswith("eval.db")
    with pytest.raises(EvalSafetyError, match="outside"):
        safe_database_url(tmp_path / "elsewhere.db", root=root)


def test_the_live_database_is_refused_however_it_is_reached():
    with pytest.raises(EvalSafetyError, match="live database"):
        safe_database_url(LIVE_DATABASE, root=REPO_ROOT / "data")
    sneaky = REPO_ROOT / "data" / "eval" / ".." / "app.db"
    with pytest.raises(EvalSafetyError):
        safe_database_url(sneaky, root=REPO_ROOT / "data" / "eval")


async def test_spending_needs_an_exchange_rate(tmp_path: Path):
    with pytest.raises(EvalSafetyError, match="USD_TO_INR"):
        await run_topics(
            [RAG],
            run_id="r",
            settings=settings(usd_to_inr=None),
            options=options(tmp_path, Recording([reply(GOOD)])),
        )


@pytest.mark.parametrize("bad", ["", "../escape", ".hidden", "a/b"])
async def test_run_ids_must_be_plain_names(tmp_path: Path, bad: str):
    with pytest.raises(EvalSafetyError, match="run id"):
        await run_topics(
            [RAG],
            run_id=bad,
            settings=settings(),
            options=options(tmp_path, Recording([reply(GOOD)])),
        )


# --------------------------------------------------------------------- a full run


async def test_a_topic_is_ingested_extracted_rerun_and_fully_recorded(tmp_path: Path):
    root = tmp_path / "eval"
    provider = Recording([reply(GOOD)])
    secret = settings(anthropic_api_key="sk-secret-value")
    (result,) = await run_topics(
        [RAG], run_id="pilot", settings=secret, options=options(root, provider)
    )
    paths = RunPaths(root / "runs" / "pilot")

    assert "error" not in result and "stopped" not in result
    assert result["ingest"]["unique_count"] == 50 and result["ingest"]["requests_made"] >= 1
    assert result["extract"]["requests"] == K and len(result["extract"]["rows"]) == K
    assert result["rerun"]["requests"] == 0  # the protocol's zero-call check
    assert result["extract"]["rank_seconds"] >= 0 and result["extract"]["extract_seconds"] >= 0
    assert lines(paths.results) == [json.loads(json.dumps(result, default=str))]

    record = json.loads(paths.record.read_text())
    assert (
        record["prompt_version"] == EXTRACTION_PROMPT_VERSION and len(record["prompt_sha256"]) == 64
    )
    assert len(record["git"]["commit"]) == 40 and len(record["ranking_config_sha256"]) == 64
    assert record["topics"][0]["id"] == "rag"
    assert "sk-secret-value" not in paths.record.read_text()
    assert record["settings"]["database_url"].endswith("eval.db")

    responses = sorted((paths.arxiv / "rag").glob("*.json"))
    assert len(responses) == result["ingest"]["requests_made"]
    first = json.loads(responses[0].read_text())
    assert (
        first["status"] == 200 and "export.arxiv.org" in first["url"] and "<feed" in first["body"]
    )

    assert len(lines(paths.reservations)) == K
    assert all(line["worst_case_usd"] > 0 for line in lines(paths.reservations))


async def test_recorded_replies_replay_exactly_through_the_fixture_provider(tmp_path: Path):
    root = tmp_path / "eval"
    provider = Recording([reply(GOOD)])
    await run_topics([RAG], run_id="pilot", settings=settings(), options=options(root, provider))

    replay = FixtureProvider(RunPaths(root / "runs" / "pilot").replies)
    for request in provider.requests:
        replayed = await replay.send(request)
        assert replayed.text == GOOD and replayed.stop_reason == "end_turn"


async def test_every_request_is_charged_once_to_the_spend_ledger(tmp_path: Path):
    root = tmp_path / "eval"
    (result,) = await run_topics(
        [RAG], run_id="pilot", settings=settings(), options=options(root, Recording([reply(GOOD)]))
    )
    spend = SpendLedger(root / "spend.json")
    (entry,) = spend.entries()  # the rerun sent nothing, so it charged nothing
    assert entry["job_id"] == result["extract"]["job_id"] and entry["stage"] == "extract"
    assert entry["known_inr"] == pytest.approx(result["extract"]["cost_inr"])
    assert entry["known_inr"] == pytest.approx(K * (1200 * 0.10 + 800 * 0.50) / 1e6 * 80)
    assert entry["unknown_worst_inr"] == 0.0


# ---------------------------------------------------------------- failures and caps


async def test_a_failed_topic_is_recorded_charged_at_worst_case_and_the_run_goes_on(
    tmp_path: Path,
):
    root = tmp_path / "eval"
    fatal = ProviderError("client_error", "401", retryable=False, http_status=401)
    provider = Recording([fatal, reply(GOOD)])
    first, second = await run_topics(
        [RAG, RAG_LONG], run_id="pilot", settings=settings(), options=options(root, provider)
    )

    assert first["error"]["type"] == "FatalProviderError" and "extract" not in first
    assert "error" not in second and second["extract"]["requests"] == K

    entries = SpendLedger(root / "spend.json").entries()
    failed = [e for e in entries if e["topic_id"] == "rag"]
    (worst,) = lines(RunPaths(root / "runs" / "pilot").reservations)[:1]
    assert failed[0]["unknown_requests"] == 1 and failed[0]["known_inr"] == 0.0
    assert failed[0]["unknown_worst_inr"] == pytest.approx(worst["worst_case_usd"] * 80)
    # The refused request was recorded too, so replay reproduces the failure.
    replies = sorted(RunPaths(root / "runs" / "pilot").replies.rglob("*.json"))
    assert any("error" in r["responses"][0] for r in (json.loads(p.read_text()) for p in replies))


async def test_the_run_stops_before_an_extraction_the_budget_cannot_cover(tmp_path: Path):
    root = tmp_path / "eval"
    spend_path = root / "spend.json"
    SpendLedger(spend_path, cap_inr=26.0).add(
        {
            "run_id": "earlier",
            "topic_id": "x",
            "stage": "extract",
            "job_id": "j",
            "known_inr": 1.5,
            "unknown_worst_inr": 0.0,
            "unknown_requests": 0,
            "recorded_at": "t",
        }
    )
    provider = Recording([reply(GOOD)])
    results = await run_topics(
        [RAG, RAG_LONG],
        run_id="pilot",
        settings=settings(),
        options=options(root, provider, cap_inr=26.0),
    )

    (stopped,) = results  # the second topic is never started
    assert stopped["stopped"]["reason"] == "budget" and "24.50" in stopped["stopped"]["message"]
    assert provider.requests == []  # nothing was sent; the free ingest did run
    assert stopped["ingest"]["unique_count"] == 50
    assert SpendLedger(spend_path, cap_inr=26.0).spent() == pytest.approx(1.5)


def test_the_cap_check_is_inclusive_and_never_overspends(tmp_path: Path):
    spend = SpendLedger(tmp_path / "spend.json", cap_inr=50.0)
    spend.require(50.0, "full budget")
    spend.add(
        {
            "run_id": "r",
            "topic_id": "t",
            "stage": "extract",
            "job_id": "j",
            "known_inr": 25.0,
            "unknown_worst_inr": 0.01,
            "unknown_requests": 1,
            "recorded_at": "t",
        }
    )
    with pytest.raises(BudgetCapReached):
        spend.require(25.0, "next job")


async def test_an_existing_run_is_never_overwritten_and_resuming_skips_done_topics(
    tmp_path: Path,
):
    root = tmp_path / "eval"
    await run_topics(
        [RAG], run_id="pilot", settings=settings(), options=options(root, Recording([reply(GOOD)]))
    )
    with pytest.raises(EvalSafetyError, match="already exists"):
        await run_topics(
            [RAG],
            run_id="pilot",
            settings=settings(),
            options=options(root, Recording([reply(GOOD)])),
        )
    again = Recording([reply(GOOD)])
    resumed = await run_topics(
        [RAG, RAG_LONG],
        run_id="pilot",
        settings=settings(),
        options=options(root, again),
        resume=True,
    )
    assert [r["topic"]["id"] for r in resumed] == ["rag-long"]
    assert again.requests == []  # same pool: every insight is already cached in the run
    assert len(lines(RunPaths(root / "runs" / "pilot").results)) == 2
    assert len(SpendLedger(root / "spend.json").entries()) == 1  # nothing charged twice
