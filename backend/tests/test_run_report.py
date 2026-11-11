"""The run report end to end: a real (faked) evaluation run, then the offline report built
from its recordings and database."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from eval.run_report import AnalysisError, load_run, write_report
from eval.topic_runner import RunPaths, TopicSpec, run_topics, safe_database_url
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.llm.types import LLMRequest, ProviderError, ProviderReply, TokenUsage
from app.storage.db import make_engine
from app.storage.models import EvidenceSpan, Insight, InsightStatus
from tests.test_topic_runner import RAG, RAG_LONG, K, options, settings


class QuotingModel:
    """A fake model that quotes the start of the abstract it is given, so its claims really
    ground in the paper (unlike a fixed reply)."""

    name = "quoting"

    def __init__(self, fail_first: bool = False) -> None:
        self.requests: list[LLMRequest] = []
        self.fail_first = fail_first

    def ledger_model(self, model: str) -> str:
        return model

    async def send(self, request: LLMRequest) -> ProviderReply:
        self.requests.append(request)
        if self.fail_first and len(self.requests) == 1:
            raise ProviderError("client_error", "401", retryable=False, http_status=401)
        abstract = request.user.split("Abstract: ", 1)[1].rsplit("\n</paper>", 1)[0]
        quote = " ".join(abstract.split()[:10])
        claim = {"text": "What the paper studies", "evidence": [quote]}
        output = {
            "problem": claim,
            "method_name": None,
            "method_summary": None,
            "contributions": [claim],
            "techniques": [],
            "tasks": [],
            "datasets": [],
            "metrics": [],
            "limitations": [],
            "builds_on": [],
            "paper_type": "method",
            "novelty_claim": None,
            "confidence": 0.7,
        }
        return ProviderReply(json.dumps(output), "end_turn", TokenUsage(1200, 800))


async def run(root: Path, specs: list[TopicSpec], model: QuotingModel) -> None:
    await run_topics(specs, run_id="pilot", settings=settings(), options=options(root, model))  # type: ignore[arg-type]


async def test_a_run_is_reported_with_every_target_and_metric(tmp_path: Path):
    root = tmp_path / "eval"
    await run(root, [RAG], QuotingModel())
    report = write_report("pilot", root=root)

    assert report["evidence_level"] == "diagnostic" and "nothing in this report" in report["note"]
    assert report["rehearsal"] is False and not report["note"].startswith("REHEARSAL")
    verdicts = {j["target"]: j["verdict"] for j in report["judgements"]}
    assert set(verdicts) == {
        "groundedness >= 0.95",
        "extraction failure rate <= 5%",
        "cost <= INR 15 per topic",
        "re-run makes 0 calls",
        "<= 90 s for 40 papers (extraction)",
    }
    assert verdicts["re-run makes 0 calls"] == "met (with confidence)"
    metrics = {m["name"]: m for m in report["metrics"]}
    assert metrics["groundedness"]["overall"]["value"] == pytest.approx(1.0)
    assert metrics["groundedness"]["overall"]["denominator"] == 2 * K  # 2 claims per paper
    assert metrics["shown_claims_per_paper"]["overall"]["value"] == pytest.approx(2.0)
    assert metrics["extraction_failure_rate"]["overall"]["value"] == 0.0
    assert report["cost_inr"][0]["known"] == pytest.approx(
        K * (1200 * 0.10 + 800 * 0.50) / 1e6 * 80
    )
    assert report["pool_sizes"] == {"rag": 50}

    folder = RunPaths(root / "runs" / "pilot").root
    markdown = (folder / "report.md").read_text()
    assert "nothing in this report is verified precision" in markdown
    assert json.loads((folder / "report.json").read_text())["run_id"] == "pilot"


async def test_failed_topics_are_listed_not_hidden(tmp_path: Path):
    root = tmp_path / "eval"
    await run(root, [RAG, RAG_LONG], QuotingModel(fail_first=True))
    report = write_report("pilot", root=root)

    assert report["topics"]["failed"] == [{"topic_id": "rag", "error": "FatalProviderError"}]
    assert report["topics"]["completed"] == 1


async def test_papers_skipped_by_budget_are_scored_as_skipped_after_the_rerun_completes_them(
    tmp_path: Path,
):
    root = tmp_path / "eval"
    model = QuotingModel()
    capped = settings(max_llm_requests_per_job=1)  # the first run sends 1 of K papers
    await run_topics([RAG], run_id="pilot", settings=capped, options=options(root, model))  # type: ignore[arg-type]
    report = write_report("pilot", root=root)  # the re-run filled the database in; no error

    metrics = {m["name"]: m for m in report["metrics"]}
    assert metrics["budget_skip_rate"]["overall"]["value"] == pytest.approx((K - 1) / K)
    # only the one paper the first run completed shows claims (2 each)
    assert metrics["shown_claims_per_paper"]["overall"]["value"] == pytest.approx(2.0 / K)
    verdicts = {j["target"]: j["verdict"] for j in report["judgements"]}
    assert verdicts["re-run makes 0 calls"] == "missed"


def _tamper(root: Path, change: str) -> None:
    paths = RunPaths(root / "runs" / "pilot")
    engine = make_engine(safe_database_url(paths.database, root=root))
    with Session(engine) as session:
        insight = session.scalars(select(Insight).where(Insight.status == InsightStatus.OK)).first()
        assert insight is not None
        if change == "span":
            session.execute(delete(EvidenceSpan).where(EvidenceSpan.id == insight.spans[0].id))
        else:
            insight.contributions = []  # the database now shows fewer claims than were kept
        session.commit()
    engine.dispose()


@pytest.mark.parametrize(
    ("change", "message"),
    [("span", "no evidence span"), ("claims", "regrounding keeps")],
)
async def test_a_database_that_disagrees_with_the_recordings_stops_the_report(
    tmp_path: Path, change: str, message: str
):
    root = tmp_path / "eval"
    await run(root, [RAG], QuotingModel())
    _tamper(root, change)

    with pytest.raises(AnalysisError, match=message):
        write_report("pilot", root=root)
    assert not (RunPaths(root / "runs" / "pilot").root / "report.json").exists()


async def test_the_report_can_be_limited_to_one_split(tmp_path: Path):
    root = tmp_path / "eval"
    test_topic = TopicSpec(
        id="rag-test", text="retrieval augmented generation", kind="seed", split="test"
    )
    await run(root, [RAG, test_topic], QuotingModel())
    report = write_report("pilot", root=root, split="test")

    assert report["split"] == "test" and report["topics"]["run"] == 1
    assert (RunPaths(root / "runs" / "pilot").root / "report-test.md").exists()


def test_a_missing_run_is_an_error(tmp_path: Path):
    with pytest.raises(AnalysisError, match="no record"):
        load_run("nope", root=tmp_path)
