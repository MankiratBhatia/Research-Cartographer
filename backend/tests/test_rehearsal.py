"""The free rehearsal: development topics only, a local stand-in model, no cost."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from eval.rehearsal import StandInModel, main, rehearsal_settings, rehearse
from eval.topic_runner import EvalSafetyError, SpendLedger

from app.llm.types import LLMRequest
from tests.test_extractor import Recording
from tests.test_llm_client import reply
from tests.test_topic_runner import options, settings


async def test_only_development_topics_can_be_rehearsed(tmp_path: Path):
    with pytest.raises(EvalSafetyError, match="only development topics"):
        await rehearse(
            "graph neural networks",
            run_id="r",
            settings=settings(),
            options=options(tmp_path, Recording([reply("{}")])),
        )
    assert not (tmp_path / "runs").exists()


async def test_a_rehearsal_runs_and_reports_with_the_stand_in_at_no_cost(tmp_path: Path):
    outcome = await rehearse(
        "rag", run_id="r", settings=settings(), options=options(tmp_path, Recording([reply("{}")]))
    )
    result, report = outcome["result"], outcome["report"]
    assert isinstance(result, dict) and isinstance(report, dict)
    assert "error" not in result and result["rerun"]["requests"] == 0
    assert result["extract"]["cost_inr"] == 0.0
    assert report["evidence_level"] == "diagnostic"
    # A rehearsal report must never read like evaluation results.
    assert report["rehearsal"] is True and report["note"].startswith("REHEARSAL")
    assert {j["verdict"] for j in report["judgements"]} == {
        "not applicable (rehearsal: a local stand-in replaced the model)"
    }
    markdown = (tmp_path / "runs" / "r" / "report.md").read_text()
    assert markdown.startswith("# REHEARSAL, not evaluation data") and "met (" not in markdown
    metrics = {m["name"]: m["overall"]["value"] for m in report["metrics"]}
    assert metrics["groundedness"] == pytest.approx(1.0)  # the stand-in quotes real text
    record = json.loads((tmp_path / "runs" / "r" / "record.json").read_text())
    assert record["rehearsal"] is True and "not Claude" in record["model_note"]
    assert all(e["known_inr"] == 0.0 for e in SpendLedger(tmp_path / "spend.json").entries())


async def test_the_stand_in_quotes_the_abstract_and_costs_nothing():
    request = LLMRequest(
        purpose="extract",
        prompt_version="extract_v1",
        model="claude-haiku-5-5",
        system="",
        user=(
            "<paper>\nTitle: T\n\nAbstract: We study sparse retrieval for open domain "
            "question answering here.\n</paper>"
        ),
        schema={},
        max_tokens=10,
        effort="low",
        paper_id="p",
    )
    answer = await StandInModel().send(request)
    data = json.loads(answer.text)
    assert data["problem"]["evidence"] == [
        "We study sparse retrieval for open domain question answering here."
    ]
    assert (answer.usage.input_tokens, answer.usage.output_tokens) == (0, 0)


def test_a_placeholder_rate_is_used_only_when_none_is_set():
    assert rehearsal_settings(settings(usd_to_inr=None)).usd_to_inr == 1.0
    assert rehearsal_settings(settings(usd_to_inr=84.0)).usd_to_inr == 84.0


def test_the_command_only_prints_its_plan_without_yes(capsys: pytest.CaptureFixture[str]):
    assert main(["rag"]) == 2
    out, err = capsys.readouterr()
    assert "no API calls, no cost" in out and "nothing run" in err
