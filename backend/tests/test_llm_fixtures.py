from __future__ import annotations

import json
import random
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.extraction.schemas import ExtractionOutput
from app.llm.client import LLMClient
from app.llm.ledger import BudgetPolicy, InMemoryLedger
from app.llm.providers.fixtures import FixtureError, FixtureProvider
from app.llm.types import LLMRequest, ProviderError, TokenUsage

GOOD: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "llm" / "good.json").read_text()
)


def request(paper_id: str | None = "2401.00001") -> LLMRequest:
    return LLMRequest(
        purpose="extract",
        prompt_version="extract_v1",
        model="claude-haiku-5-5",
        system="s",
        user="u",
        schema={},
        max_tokens=100,
        effort="low",
        paper_id=paper_id,
    )


def write(root: Path, paper_id: str, responses: list[Any]) -> None:
    folder = root / "extract_v1"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{paper_id}.json").write_text(json.dumps({"responses": responses}))


async def test_responses_play_back_in_order(tmp_path: Path):
    write(
        tmp_path,
        "2401.00001",
        [
            {"error": {"status": "overloaded", "retryable": True, "http_status": 529}},
            {"text": "{broken", "usage": {"input_tokens": 7, "output_tokens": 3}},
            {"output": GOOD, "stop_reason": "end_turn"},
        ],
    )
    fixtures = FixtureProvider(tmp_path)

    with pytest.raises(ProviderError) as caught:
        await fixtures.send(request())
    assert (caught.value.status, caught.value.retryable) == ("overloaded", True)
    second = await fixtures.send(request())
    assert second.text == "{broken"
    assert second.usage == TokenUsage(input_tokens=7, output_tokens=3)
    third = await fixtures.send(request())
    assert json.loads(third.text) == GOOD
    with pytest.raises(FixtureError, match="no response left"):
        await fixtures.send(request())


async def test_a_missing_fixture_is_an_error(tmp_path: Path):
    with pytest.raises(FixtureError, match="no recorded response"):
        await FixtureProvider(tmp_path).send(request())
    with pytest.raises(FixtureError, match="paper_id"):
        await FixtureProvider(tmp_path).send(request(paper_id=None))


async def test_a_call_without_a_paper_is_found_by_its_fixture_key(tmp_path: Path):
    write(tmp_path, "rag", [{"output": {"first": 1}}, {"output": {"second": 2}}])
    fixtures = FixtureProvider(tmp_path)
    topic_call = replace(request(paper_id=None), fixture_key="rag")
    assert fixtures.path_for(topic_call) == tmp_path / "extract_v1" / "rag.json"
    assert json.loads((await fixtures.send(topic_call)).text) == {"first": 1}
    assert json.loads((await fixtures.send(topic_call)).text) == {"second": 2}  # e.g. a retry
    with pytest.raises(FixtureError):
        fixtures.path_for(replace(request(paper_id=None), fixture_key="../secret"))


def test_the_paper_id_wins_over_a_fixture_key(tmp_path: Path):
    both = replace(request(), fixture_key="rag")
    assert FixtureProvider(tmp_path).path_for(both) == tmp_path / "extract_v1" / "2401.00001.json"


def test_the_fixture_key_is_not_part_of_what_is_sent():
    assert replace(request(), fixture_key="rag").size_bytes() == request().size_bytes()


def test_old_style_ids_map_to_a_safe_file_name(tmp_path: Path):
    path = FixtureProvider(tmp_path).path_for(request(paper_id="cs/0101001"))
    assert path == tmp_path / "extract_v1" / "cs_0101001.json"
    with pytest.raises(FixtureError):
        FixtureProvider(tmp_path).path_for(request(paper_id="../secret"))


async def test_malformed_entries_are_errors(tmp_path: Path):
    write(tmp_path, "2401.00001", [{"error": {"status": "teapot"}}, {"nothing": 1}])
    fixtures = FixtureProvider(tmp_path)
    with pytest.raises(FixtureError, match="unknown error status"):
        await fixtures.send(request())
    with pytest.raises(FixtureError, match="needs 'output'"):
        await fixtures.send(request())


async def test_through_the_client_fixtures_record_a_fixture_identity_at_zero_cost(
    tmp_path: Path,
):
    write(tmp_path, "2401.00001", [{"output": GOOD, "usage": {"output_tokens": 50}}])
    ledger = InMemoryLedger(BudgetPolicy(max_requests=5, max_cost_inr=0.0, usd_to_inr=80.0))
    client = LLMClient(FixtureProvider(tmp_path), ledger, concurrency=1, rng=random.Random(0))

    completion = await client.complete_json(request(), ExtractionOutput.model_validate_json)

    assert completion.model == "fixture/claude-haiku-5-5" and completion.cost_usd == 0.0
    entry = ledger.entries[0]
    assert entry.reservation.info.model == "fixture/claude-haiku-5-5"
    assert entry.outcome is not None and entry.outcome.cost_usd == 0.0


async def test_a_missing_fixture_through_the_client_is_settled_and_raised(tmp_path: Path):
    ledger = InMemoryLedger(BudgetPolicy(max_requests=5, max_cost_inr=1.0, usd_to_inr=80.0))
    client = LLMClient(FixtureProvider(tmp_path), ledger, concurrency=1)
    with pytest.raises(FixtureError):
        await client.complete_json(request(), ExtractionOutput.model_validate_json)
    assert ledger.in_flight == 0
    assert ledger.entries[0].outcome is not None
    assert ledger.entries[0].outcome.status == "client_error"
