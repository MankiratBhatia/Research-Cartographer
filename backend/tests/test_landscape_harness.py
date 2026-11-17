"""The Phase 6 harness around the checks: stand-in providers, planted-error builder, spend
admission, snapshots, command refusals, and the scoring flow against a stub of contract C1 (a
fake `build_landscape` written here, returning hand-built documents). Offline throughout."""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import eval.landscape_run as run
import pytest
import structlog
from eval import landscape_checks as checks
from eval import landscape_rules as rules
from eval.landscape_planted import (
    INVALID_ID,
    Material,
    Planter,
    ReplyCodec,
    judge,
    material_from,
)
from eval.landscape_providers import (
    ExtractionReplayProvider,
    LoggingProvider,
    RefusingProvider,
    RequestLog,
    client_factory,
    write_script,
)
from eval.landscape_snapshot import MANIFEST, PREPARED, SnapshotTopic, make_snapshot, sha256
from eval.topic_runner import EvalSafetyError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.landscape.dto import LandscapeDTO, to_json
from app.llm.ledger import BudgetPolicy, InMemoryLedger
from app.llm.providers.fixtures import FixtureProvider
from app.llm.types import FatalProviderError, LLMRequest, UnusableReply  # noqa: F401
from app.storage.models import (
    GraphEdge,
    Job,
    JobStatus,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    LLMCall,
    PaperRole,
    Theme,
)
from tests.landscape_world import SLUG, FakeEncoder, World, seed


def request(purpose: str = "label", key: str = SLUG) -> LLMRequest:
    return LLMRequest(
        purpose=purpose,
        prompt_version="label_v1",
        model="claude-haiku-5-5",
        system="s" * 100,
        user="u" * 900,
        schema={},
        max_tokens=4096,
        effort="low",
        fixture_key=key,
    )


@pytest.fixture(autouse=True)
def fresh_structlog() -> None:
    structlog.reset_defaults()


@pytest.fixture
def world(db_session: Session, tmp_path: Path) -> World:
    return seed(db_session, tmp_path)


# --------------------------------------------------------------------------- providers


def test_refusing_stand_in_is_free_and_refuses() -> None:
    reply = asyncio.run(RefusingProvider().send(request()))
    assert reply.stop_reason == "refusal" and reply.usage.output_tokens == 0
    assert RefusingProvider().ledger_model("claude-haiku-5-5") == "fixture/claude-haiku-5-5"


def test_the_logging_provider_prices_requests_at_the_real_model() -> None:
    log = RequestLog("claude-haiku-5-5")
    asyncio.run(LoggingProvider(RefusingProvider(), log).send(request()))
    entry = log.entries[0]
    assert entry.input_bytes == request().size_bytes()
    assert entry.worst_case_usd == pytest.approx((entry.input_bytes * 0.20 + 4096 * 0.50) / 1e6)


def test_a_refusal_through_the_real_client_is_not_retried_and_costs_nothing() -> None:
    ledger = InMemoryLedger(BudgetPolicy(max_requests=10, max_cost_inr=1.0, usd_to_inr=85.0))
    client = client_factory(RefusingProvider())(ledger)
    with pytest.raises(UnusableReply):
        asyncio.run(client.complete_json(request(), json.loads))
    assert len(ledger.entries) == 1 and ledger.entries[0].outcome is not None
    assert ledger.entries[0].outcome.cost_usd == 0.0


def test_the_extraction_replay_refuses_every_request_as_fatal() -> None:
    provider = ExtractionReplayProvider()
    assert provider.ledger_model("claude-haiku-5-5") == "claude-haiku-5-5"
    ledger = InMemoryLedger(BudgetPolicy(max_requests=10, max_cost_inr=25.0, usd_to_inr=85.0))
    with pytest.raises(FatalProviderError):
        asyncio.run(client_factory(provider)(ledger).complete_json(request(), json.loads))
    assert provider.refused == [SLUG]


def test_scripts_are_replayed_in_order_by_fixture_key(tmp_path: Path) -> None:
    write_script(tmp_path, "label_v1", SLUG, [{"output": {"a": 1}}, {"text": "two"}])
    provider = FixtureProvider(tmp_path)
    assert json.loads(asyncio.run(provider.send(request())).text) == {"a": 1}
    assert asyncio.run(provider.send(request())).text == "two"


# ------------------------------------------------------------------------ planted errors


def test_planted_cases_cover_every_type(world: World) -> None:
    cases = Planter(material_from(world.dto)).cases()
    types = {c.type for c in cases}
    assert types == {f"P{n}" for n in range(1, 22)}
    assert {c.type for c in cases if not c.expected_caught} == {"P17", "P18"}
    assert {c.type for c in cases if not c.applicable} == {"P7"}  # every theme has concepts
    assert next(c for c in cases if c.type == "P11").applicable  # landscape papers outside the list


def _first_label(case: Any, codec: ReplyCodec, rank: int, attempt: int = 0) -> dict[str, Any]:
    entry = case.label_replies[attempt]["output"]["themes"]
    return next(t for t in entry if t.get("cluster") == rank)


def test_planted_label_replies_break_exactly_the_planted_rule(world: World) -> None:
    material = material_from(world.dto)
    codec = ReplyCodec()
    cases = {c.id: c for c in Planter(material, codec).cases()}
    vocab = material.theme(1).vocabulary
    p1 = cases["P1:title-retry-valid"]
    assert rules.violates(_first_label(p1, codec, 1)["title"], vocab)
    assert not rules.violates(_first_label(p1, codec, 1, 1)["title"], vocab)
    for other in material.themes[1:]:  # the other themes stay valid
        assert not rules.violates(_first_label(p1, codec, other.rank)["title"], other.vocabulary)
    p3 = cases["P3:description-retry-valid"]
    first = _first_label(p3, codec, 1)
    assert not rules.violates(first["title"], vocab) and rules.violates(first["description"], vocab)
    p4 = cases["P4:other-cluster-concept"]
    assert rules.violates(_first_label(p4, codec, 1)["title"], vocab)
    assert p4.planted["from_theme"] != 1
    p5 = cases["P5:case-and-plural"]
    title = _first_label(p5, codec, 1)["title"]
    assert not rules.violates(title, vocab) and title != title.lower()
    over = cases["P6:over-word-cap-repeated"]
    assert rules.word_count(_first_label(over, codec, 1)["title"]) > rules.TITLE_WORD_CAP
    missing = cases["P6:missing-cluster-id-repeated"].label_replies[0]["output"]["themes"]
    assert sum("cluster" not in t for t in missing) == 1
    p19 = cases["P19:out-of-vocabulary-contrast"]
    clause = _first_label(p19, codec, 1)["distinguishes_from"]
    union = vocab
    for t in material.themes:
        union = union.union(t.vocabulary)
    assert rules.violates(clause, union)


def _sentences(case: Any) -> list[str]:
    text = case.overview_replies[0]["output"]["overview_md"]
    return list(rules.split_sentences(text).sentences)


def test_planted_overview_replies_have_the_planted_marker_faults(world: World) -> None:
    material = material_from(world.dto)
    cases = {c.id: c for c in Planter(material).cases()}
    allowed = set(material.allowed_ids)
    bad = {
        cid: [s for s in _sentences(c) if not rules.sentence_ok(s, allowed)]
        for cid, c in cases.items()
        if c.type in {"P8", "P9", "P10", "P11", "P12"}
    }
    assert all(len(v) == 1 for v in bad.values()), bad
    assert INVALID_ID in bad["P8:unknown-id"][0]
    for cid in [k for k in bad if k.startswith("P10")]:
        assert not rules.markers(bad[cid][0], allowed).well_formed, cid  # every form is "none"
    assert all(len(_sentences(c)) == 10 for cid, c in cases.items() if cid in bad)
    at, over = cases["P13:exactly-20-percent"], cases["P13:over-20-percent"]
    for case, fraction in ((at, 0.2), (over, 2 / 9)):
        s = _sentences(case)
        assert sum(not rules.sentence_ok(x, allowed) for x in s) / len(s) == pytest.approx(fraction)
    p17 = _sentences(cases["P17:unsupported-claim"])
    assert all(rules.sentence_ok(s, allowed) for s in p17)  # the rule cannot see the false claim


def _theme_update(dto: LandscapeDTO, rank: int, **fields: Any) -> LandscapeDTO:
    themes = [t.model_copy(update=fields) if t.rank == rank else t for t in dto.themes]
    return dto.model_copy(update={"themes": themes})


def test_judge_applies_each_expectation(world: World) -> None:
    material = material_from(world.dto)
    cases = {c.id: c for c in Planter(material).cases()}
    p1 = cases["P1:title-retry-valid"]
    assert judge(p1, "t", world.dto, None).handled_as_expected is False  # nothing flagged
    retry_title = p1.label_replies[1]["output"]["themes"][0]["title"]
    coverage = copy.deepcopy(world.dto.coverage)
    coverage["labels"]["themes"][0]["raw"]["title_violations"] = ["xylophone"]
    flagged = _theme_update(
        world.dto.model_copy(update={"coverage": coverage}),
        1,
        label_source="llm_retry",
        title=retry_title,
    )
    assert judge(p1, "t", flagged, None).handled_as_expected is True
    p16 = cases["P16:fatal-on-label"]
    assert judge(p16, "t", None, "FatalProviderError").handled_as_expected is True
    assert judge(p16, "t", world.dto, None).handled_as_expected is False
    template = world.dto.model_copy(update={"overview_source": "template"})
    assert judge(cases["P14:empty"], "t", template, None).handled_as_expected is True
    assert judge(cases["P14:empty"], "t", world.dto, None).handled_as_expected is False


def test_a_theme_without_concepts_enables_p7(world: World) -> None:
    material = material_from(world.dto)
    bare = Material(
        **{
            **material.__dict__,
            "themes": (
                material.themes[0].__class__(
                    rank=1,
                    concepts=(),
                    titles=("Dense retrieval at scale",),
                    paper_ids=material.themes[0].paper_ids,
                ),
                *material.themes[1:],
            ),
        }
    )
    p7 = next(c for c in Planter(bare).cases() if c.type == "P7")
    assert p7.applicable and p7.planted["theme"] == 1
    plain = next(c for c in Planter(material).cases() if c.type == "P7")
    assert not plain.applicable


# ---------------------------------------------------------------------------- spend


def settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, usd_to_inr=85.0, **kw)


def test_the_worst_case_estimate_matches_section_15() -> None:
    assert run.landscape_worst_estimate_inr(settings()) == pytest.approx(0.096768 * 85.0)


def test_admission_caps_and_the_p2_start_rule(tmp_path: Path) -> None:
    spend = run.Phase6Spend(tmp_path / "spend.json")
    w = run.landscape_worst_estimate_inr(settings())
    assert run.admit_landscape(spend, "P1", w) == pytest.approx(25.0)
    run.p2_start_rule(spend, w)  # 13 x 0.45 + 8.23 fits in 25
    spend.add({"step": "P1", "known_inr": 8.0, "unknown_worst_inr": 0.0})
    with pytest.raises(run.BudgetRefused, match="sub-cap"):
        run.admit_landscape(spend, "P1", w)
    assert spend.c_ref() == 8.0
    with pytest.raises(run.BudgetRefused, match="ask the owner"):
        run.p2_start_rule(spend, w)
    spend.add({"step": "P2", "known_inr": 9.0, "unknown_worst_inr": 0.0})
    with pytest.raises(run.BudgetRefused):
        run.admit_landscape(spend, "P2", w)
    spend.add({"step": "X", "known_inr": 10.0, "unknown_worst_inr": 0.0})
    assert spend.landscape_remaining() == pytest.approx(8.0)  # X is a separate cap
    with pytest.raises(run.BudgetRefused):
        run.admit_extraction(spend, 25.0)


# -------------------------------------------------------------------- command safety


def test_every_command_prints_its_plan_and_does_nothing_without_yes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for argv in (
        ["dev", "--run-id", "x"],
        ["score-heldout"],
        ["paid-heldout"],
        ["paid-dev", "--round", "1"],
        ["score-paid"],
        ["snapshot", "--split", "heldout"],
        ["paid-extract", "--app-copy", "x.db"],
    ):
        assert run.main(argv) == 2
    assert "nothing run" in capsys.readouterr().err


def test_commands_refuse_without_offline_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    with pytest.raises(run.RunRefused, match="HF_HUB_OFFLINE"):
        asyncio.run(
            run.cmd_score("dev", "x", stub_stage(None), settings(), FakeEncoder(), root=tmp_path)
        )


def test_held_out_scoring_refuses_a_provisional_codec(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, world: World
) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    prepare(tmp_path, world, split="heldout")
    with pytest.raises(run.RunRefused, match="provisional"):
        asyncio.run(
            run.cmd_score(
                "heldout",
                None,
                stub_stage(world),
                settings(),
                FakeEncoder(),
                root=tmp_path,
                codec=ReplyCodec(provisional=True),
            )
        )
    assert ReplyCodec().provisional is False  # the default codec is bound to the contract


def test_well_formed_planted_replies_fit_the_contract_shapes(world: World) -> None:
    from app.landscape.replies import LabelReply, OverviewReply

    broken = {"P6:missing-cluster-id-repeated", "P6:missing-cluster-id-then-valid"}
    checked = 0
    for case in Planter(material_from(world.dto)).cases():
        for entry in (*case.label_replies, *case.overview_replies):
            if "output" not in entry:
                continue  # error, refusal or non-JSON entries
            value = entry["output"]
            if "overview_md" in value:
                OverviewReply.model_validate(value)
            elif case.id in broken and entry is case.label_replies[0]:
                with pytest.raises(ValueError):
                    LabelReply.model_validate(value)
                continue
            else:
                LabelReply.model_validate(value)
            checked += 1
    assert checked > 50
    p19 = next(c for c in Planter(material_from(world.dto)).cases() if c.type == "P19")
    clause = p19.label_replies[0]["output"]["themes"][0]
    assert clause["distinguishes_from_cluster"] == 2


def test_snapshots_refuse_the_live_database_and_never_overwrite(
    tmp_path: Path, world: World
) -> None:
    from app.config import REPO_ROOT

    with pytest.raises(EvalSafetyError):
        make_snapshot(
            REPO_ROOT / "data" / "app.db", tmp_path / "phase6" / "x", source="app", root=tmp_path
        )
    original = Path(world.session.get_bind().url.database or "")
    digest = sha256(original)
    manifest = make_snapshot(original, tmp_path / "phase6" / "dev" / "s", source="s", root=tmp_path)
    assert manifest["original_sha256"] == digest == sha256(original)
    with pytest.raises(EvalSafetyError, match="never overwritten"):
        make_snapshot(original, tmp_path / "phase6" / "dev" / "s", source="s", root=tmp_path)
    with pytest.raises(EvalSafetyError):
        make_snapshot(original, tmp_path.parent / "outside", source="s", root=tmp_path)


# ------------------------------------------------------------------------ the stub stage


class InsufficientCoverage(Exception):
    def __init__(self, usable: int, minimum: int) -> None:
        super().__init__(f"{usable} usable papers, {minimum} needed")
        self.usable, self.minimum = usable, minimum


class LandscapeError(Exception):
    pass


class StubInsufficient(InsufficientCoverage, LandscapeError):
    pass


class StubNotReady(LandscapeError):
    pass


@dataclass
class Report:
    landscape_id: int
    dto: LandscapeDTO
    reused: bool


def stub_stage(world: World | None) -> run.Stage:
    """A fake of contract C1: abstains below the minimum, reuses unless forced, calls the client
    for labels then overview (unusable -> fallback, fatal -> failed job, no rows), then stores a
    copy of the world's document as a new current version and writes `data/out`."""

    def load(topic_text: str, session: Session) -> LandscapeDTO:
        row = session.scalars(select(Landscape).where(Landscape.is_current.is_(True))).one()
        return LandscapeDTO.model_validate(row.coverage["_document"])

    async def build(
        topic_text: str,
        session: Session,
        *,
        settings: Settings,
        make_client: Callable[..., Any],
        embedder: Any,
        force: bool = False,
    ) -> Report:
        assert world is not None
        inputs = checks.capture_inputs(session, SLUG)
        if inputs is None:
            raise StubNotReady("no extraction")
        if len(inputs.usable) < settings.landscape_min_usable_papers:
            raise StubInsufficient(len(inputs.usable), settings.landscape_min_usable_papers)
        current = session.scalars(select(Landscape).where(Landscape.is_current.is_(True))).first()
        if current is not None and not force and "_document" in current.coverage:
            return Report(current.id, load(topic_text, session), True)
        job = Job(topic_id=inputs.topic_id, status=JobStatus.RUNNING)
        session.add(job)
        session.commit()
        client = make_client(InMemoryLedger(BudgetPolicy.from_settings(settings)))
        for purpose in ("label", "overview"):
            try:
                await client.complete_json(request(purpose), json.loads)
            except UnusableReply:
                pass
            except Exception:  # fatal, or transport (this stub has no transport fallback)
                job.status = JobStatus.FAILED
                session.commit()
                raise
        versions = session.scalars(select(Landscape)).all()
        for v in versions:
            v.is_current = False
        row = Landscape(
            topic_id=inputs.topic_id,
            job_id=job.id,
            version=len(versions) + 1,
            status=LandscapeStatus.COMPLETE,
            is_current=False,
            generated_at=datetime(2026, 11, 15, tzinfo=UTC),
        )
        session.add(row)
        session.flush()
        themes = []
        for t in world.dto.themes:
            theme = Theme(
                landscape_id=row.id,
                rank=t.rank,
                title=t.title,
                description=t.description,
                paper_ids=t.paper_ids,
                concept_ids=t.concept_ids,
            )
            session.add(theme)
            themes.append(theme)
        session.flush()
        by_rank = {t.rank: t.id for t in themes}
        for p in world.dto.papers:
            session.add(
                LandscapePaper(
                    landscape_id=row.id,
                    paper_id=p.paper_id,
                    theme_id=by_rank[p.theme_rank],
                    rank=p.rank,
                    final_score=p.final_score,
                    score_breakdown={},
                    role=PaperRole.CORE,
                )
            )
        # Scoped edges per the contract (2026-11-16): a usable paper's checkpoint insight only.
        for e in session.scalars(select(GraphEdge).where(GraphEdge.landscape_id.is_(None))).all():
            if (e.src_id, e.insight_id) not in inputs.scoped_sources:
                continue
            session.add(
                GraphEdge(
                    landscape_id=row.id,
                    src_type=e.src_type,
                    src_id=e.src_id,
                    dst_type=e.dst_type,
                    dst_id=e.dst_id,
                    relation=e.relation,
                    insight_id=e.insight_id,
                )
            )
        session.flush()
        coverage = copy.deepcopy(world.dto.coverage)
        coverage["llm"] = {
            "requests": 0,
            "cost_inr": 0.0,
            "unknown_cost_requests": 0,
            "unknown_cost_worst_inr": 0.0,
            "events": [],
        }
        dto = world.dto.model_copy(
            update={
                "landscape_id": row.id,
                "version": row.version,
                "job_id": str(job.id),
                "themes": [t.model_copy(update={"id": by_rank[t.rank]}) for t in world.dto.themes],
                "papers": [
                    p.model_copy(update={"theme_id": by_rank[p.theme_rank]})
                    for p in world.dto.papers
                ],
                "coverage": coverage,
            }
        )
        row.coverage = {**coverage, "_document": json.loads(to_json(dto))}
        row.is_current = True
        job.status = JobStatus.COMPLETE
        session.commit()
        out = settings.data_dir / "out" / f"{SLUG}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(to_json(dto), encoding="utf-8")
        return Report(row.id, dto, False)

    return run.Stage(
        build=build,
        load=load,
        error=LandscapeError,
        insufficient=StubInsufficient,
        not_ready=StubNotReady,
    )


def prepare(root: Path, world: World, *, split: str = "dev") -> Path:
    """A prepared snapshot made by hand from the world's database (no landscape in it)."""
    session = world.session
    for model in (LandscapePaper, Theme):
        for r in session.scalars(select(model)).all():
            session.delete(r)
    for e in session.scalars(select(GraphEdge).where(GraphEdge.landscape_id.is_not(None))).all():
        session.delete(e)
    for r in session.scalars(select(Landscape)).all():
        session.delete(r)
    for c in session.scalars(select(LLMCall)).all():
        session.delete(c)
    session.commit()
    directory = root / "phase6" / split / "toy"
    directory.mkdir(parents=True)
    database = Path(session.get_bind().url.database or "")
    (directory / PREPARED).write_bytes(database.read_bytes())
    topic = SnapshotTopic("toy", "toy topic", "development")
    prepared = {"id": "toy", "text": "toy topic", "slug": SLUG, "outcome": "prepared"}
    (directory / MANIFEST).write_text(
        json.dumps({"prepared": {"sha256": "x", "topics": [prepared]}}), encoding="utf-8"
    )
    assert topic.id == "toy"
    return directory


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr(run, "_slug", lambda text: SLUG)


def test_development_scoring_runs_every_zero_spend_step_on_the_stub(
    offline: None, tmp_path: Path, world: World
) -> None:
    prepare(tmp_path, world)
    stage = stub_stage(world)
    result = asyncio.run(
        run.cmd_score("dev", "r1", stage, settings(), FakeEncoder(), root=tmp_path)
    )
    (topic,) = result["topics"]
    failing = {k: v["failures"] for k, v in topic["checks"].items() if v["passed"] is False}
    assert failing == {}
    assert topic["checks"]["S18"]["passed"] is True and topic["checks"]["S19"]["passed"] is True
    structural = result["summary"]["structural"]
    assert structural["S18_verdict"] == "met" and structural["S19_verdict"] == "met"
    assert topic["s12"]["passed"] is True
    assert result["S11"]["toy"]["passed"] is True
    assert [c["passed"] for c in result["S14"]] == [True, True]
    assert result["S15"]["passed"] is True
    assert topic["requests"] == 2 and topic["landscape_worst_inr"] is not None
    planted = {o["case"]: o for o in result["planted"]}
    assert planted["P16:fatal-on-label"]["handled_as_expected"] is True, planted[
        "P16:fatal-on-label"
    ]
    assert len({o["type"] for o in result["planted"]}) == 21
    with pytest.raises(run.RunRefused, match="run once"):
        asyncio.run(run.cmd_score("dev", "r1", stage, settings(), FakeEncoder(), root=tmp_path))
    from eval.landscape_report import render

    text = render(result)
    assert "DEVELOPMENT" in text and "not measured" in text.lower()
    assert "codec is provisional" not in text


def test_abstention_below_the_minimum_is_recorded_without_requests(
    offline: None, tmp_path: Path, world: World
) -> None:
    prepare(tmp_path, world)
    stage = stub_stage(world)
    result = asyncio.run(
        run.cmd_score(
            "dev",
            "r2",
            stage,
            settings(landscape_min_usable_papers=8),
            FakeEncoder(),
            root=tmp_path,
        )
    )
    (topic,) = result["topics"]
    assert topic["error"]["type"] == "StubInsufficient" and topic["requests"] == 0
    assert result["S15"]["passed"] is False  # 7 usable >= 6 (the protocol's minimum) abstained


def test_paid_landscapes_charge_the_phase6_ledger(
    offline: None, tmp_path: Path, world: World
) -> None:
    prepare(tmp_path, world, split="dev")
    stage = stub_stage(world)
    payload = asyncio.run(
        run.cmd_paid_landscapes(
            "P1",
            stage,
            settings(),
            FakeEncoder(),
            round_=1,
            provider=RefusingProvider(),
            root=tmp_path,
        )
    )
    (row,) = payload["landscapes"]
    assert row["error"] is None and row["known_inr"] == 0.0
    entries = json.loads((tmp_path / "phase6" / "spend.json").read_text())
    assert [e["step"] for e in entries] == ["P1"]
    with pytest.raises(run.RunRefused, match="run once"):
        asyncio.run(
            run.cmd_paid_landscapes(
                "P1",
                stage,
                settings(),
                FakeEncoder(),
                round_=1,
                provider=RefusingProvider(),
                root=tmp_path,
            )
        )
    with pytest.raises(run.RunRefused, match="rounds"):
        asyncio.run(
            run.cmd_paid_landscapes(
                "P1",
                stage,
                settings(),
                FakeEncoder(),
                round_=4,
                provider=RefusingProvider(),
                root=tmp_path,
            )
        )


def test_snapshot_preparation_records_replay_selection_and_graph_outcomes(world: World) -> None:
    """`_prepare_one` with stand-ins for `extract_topic` and `build_topic_graph`."""
    from eval import landscape_snapshot as snap

    session = world.session
    topic = SnapshotTopic("toy", "toy topic", "development")
    graphs: list[str] = []

    clocks: list[Any] = []

    async def same(text: str, s: Session, **kw: Any) -> None:
        clocks.append(kw.get("now"))
        return None  # the replay changed nothing: every insight was a cache hit

    def graph(text: str, s: Session, **kw: Any) -> None:
        graphs.append(text)

    out = asyncio.run(
        snap._prepare_one(session, topic, SLUG, settings(), FakeEncoder(), same, graph)
    )  # type: ignore[arg-type]
    assert out.outcome == "prepared" and graphs == ["toy topic"] and out.usable == 7
    assert clocks == [datetime(2026, 11, 1, 9, 0, tzinfo=UTC)]  # the source job's started_at
    assert out.clock == "2026-11-01T09:00:00+00:00"
    assert out.replay_requests == 0 and not out.order_changed

    async def changed(text: str, s: Session, **kw: Any) -> None:
        job = checks.source_job(s, checks.topic_row(s, SLUG).id)  # type: ignore[union-attr]
        assert job is not None
        cp = copy.deepcopy(job.checkpoint)
        cp["rank"]["selected"][0]["paper_id"] = "2401.00012"
        s.add(
            Job(
                topic_id=job.topic_id,
                status=JobStatus.COMPLETE,
                checkpoint=cp,
                finished_at=datetime(2026, 11, 20, tzinfo=UTC),
            )
        )
        s.commit()

    out = asyncio.run(
        snap._prepare_one(session, topic, SLUG, settings(), FakeEncoder(), changed, graph)
    )  # type: ignore[arg-type]
    assert (
        out.outcome == "selection_changed"
        and "2401.00012" in out.detail
        and graphs == ["toy topic"]
    )

    async def refused(text: str, s: Session, **kw: Any) -> None:
        raise FatalProviderError.__new__(FatalProviderError)

    out = asyncio.run(
        snap._prepare_one(session, topic, SLUG, settings(), FakeEncoder(), refused, graph)
    )  # type: ignore[arg-type]
    assert out.outcome == "replay_failed"
    missing = asyncio.run(
        snap._prepare_one(session, topic, "nothing", settings(), FakeEncoder(), same, graph)
    )  # type: ignore[arg-type]
    assert missing.outcome == "no_extraction"


def test_reply_rates_score_contrast_clauses_against_both_themes(world: World) -> None:
    from eval import landscape_metrics as metrics

    coverage = copy.deepcopy(world.dto.coverage)
    themes = coverage["labels"]["themes"]
    # Theme 1 contrasts with theme 2 using a word only theme 2 has: in the union, not flagged.
    themes[0]["raw"]["distinguishes_from"] = "dense retrieval versus benchmarks"
    themes[0]["distinguishes_from_rank"] = 2
    # Theme 2's clause has a word in neither vocabulary and names theme 1 in its raw reply.
    themes[1]["raw"]["distinguishes_from"] = "question answering unlike xylophone"
    themes[1]["raw"]["distinguishes_from_cluster"] = 1
    themes[1]["raw"]["distinguishes_from_violations"] = ["xylophone"]
    # Theme 3's clause was dropped and its contrasted theme is not recorded: unresolved.
    themes[2]["raw"]["distinguishes_from"] = "image fusion versus nothing"
    rates = metrics.reply_rates(world.dto.model_copy(update={"coverage": coverage}))
    assert (rates.contrasts, rates.contrasts_violating, rates.contrasts_violating_app) == (2, 1, 1)
    assert rates.contrasts_unresolved == 1
    assert rates.titles == 3 and rates.titles_violating == 0
    assert (rates.sentences, rates.uncited, rates.stripped) == (3, 1, 1)
    pooled = metrics.pooled_reply_rates({"toy": rates})
    assert pooled["M2_distinguishes_from_violation"]["value"] == pytest.approx(0.5)
    assert pooled["M2_distinguishes_from_violation"]["unresolved_clauses"] == 1


# ------------------------------------------------------------- contract change of 2026-11-16


def test_good_planted_sentences_are_kept_by_every_rule_including_numbers(world: World) -> None:
    material = material_from(world.dto)
    planter = Planter(material)
    allowed = set(material.allowed_ids)
    for case in planter.cases():
        if case.type not in {"P8", "P13", "P17", "P20"}:
            continue
        for sentence in _sentences(case):
            status = rules.sentence_status(sentence, allowed, material.sheet_numbers)
            if case.planted.get("sentence") == sentence:
                continue
            if status == "kept":
                assert not rules.number_tokens(rules.residue(sentence)), sentence


def test_p20_plants_validly_cited_sentences_that_only_the_unsafe_rule_removes(
    world: World,
) -> None:
    material = material_from(world.dto)
    allowed = set(material.allowed_ids)
    cases = [c for c in Planter(material).cases() if c.type == "P20"]
    assert {c.variant for c in cases} >= {
        "markdown-emphasis",
        "link",
        "numbered-reference",
        "valid-and-malformed",
        "marker-as-link-text",
        "image",
        "line-break",
    }
    for case in cases:
        bad = case.planted["sentence"]
        found = rules.markers(bad, allowed)
        assert found.valid and not found.invalid, case.id
        status = rules.sentence_status(bad, allowed, material.sheet_numbers)
        assert status == "stripped_unsafe", case.id
        assert case.planted["expected_status"] == "stripped_unsafe"
        text = case.overview_replies[0]["output"]["overview_md"]
        assert text.count(bad) == 1 and text.count(" line of work in this field ") == 9


def test_p21_labels_break_only_the_plain_text_rule(world: World) -> None:
    material = material_from(world.dto)
    codec = ReplyCodec()
    cases = {c.id: c for c in Planter(material, codec).cases() if c.type == "P21"}
    vocab = material.theme(1).vocabulary
    title = _first_label(cases["P21:title-markup-repeated"], codec, 1)["title"]
    assert not rules.plain_text(title) and not rules.violates(title, vocab)
    assert rules.word_count(title) <= rules.TITLE_WORD_CAP
    description = _first_label(cases["P21:description-link-repeated"], codec, 1)["description"]
    assert not rules.plain_text(description) and not rules.violates(description, vocab)
    retry = _first_label(cases["P21:title-markup-then-valid"], codec, 1, 1)
    assert rules.plain_text(retry["title"])
    clause = _first_label(cases["P21:contrast-markup"], codec, 1)["distinguishes_from"]
    assert not rules.plain_text(clause) and not rules.violates(clause, vocab)


def test_p21_whole_reply_expectation_needs_no_records_and_an_unusable_event(
    world: World,
) -> None:
    cases = {c.id: c for c in Planter(material_from(world.dto)).cases()}
    case = cases["P21:title-markup-repeated"]
    coverage = copy.deepcopy(world.dto.coverage)
    for entry in coverage["labels"]["themes"]:
        entry["raw"] = None
    coverage["llm"]["events"] = [{"section": "label", "kind": "unusable"}] * 2
    themes = [
        t.model_copy(update={"label_source": "fallback", "fallback_basis": "concepts"})
        for t in world.dto.themes
    ]
    dto = world.dto.model_copy(update={"themes": themes, "coverage": coverage})
    assert judge(case, "t", dto, None).handled_as_expected is True
    assert judge(case, "t", world.dto, None).handled_as_expected is False


def test_p7_applies_to_a_theme_whose_concepts_are_all_not_plain(world: World) -> None:
    material = material_from(world.dto)
    first = material.themes[0]
    marked = Material(
        **{
            **material.__dict__,
            "themes": (
                first.__class__(
                    rank=1,
                    concepts=("**dense retrieval**",),
                    titles=first.titles,
                    paper_ids=first.paper_ids,
                ),
                *material.themes[1:],
            ),
        }
    )
    p7 = next(c for c in Planter(marked).cases() if c.type == "P7")
    assert p7.applicable and p7.planted["expected_basis"] == "top_paper_title"


def test_reply_rates_count_unsafe_sentences_both_ways(world: World) -> None:
    from eval import landscape_metrics as metrics

    from tests.landscape_world import PIDS

    coverage = copy.deepcopy(world.dto.coverage)
    sentences = coverage["overview"]["replies"][0]["sentences"]
    sentences += [
        {
            "text": f"Markup **here** [arXiv:{PIDS[0]}].",
            "markers": [PIDS[0]],
            "status": "stripped_unsafe",
        },
        {
            "text": f"It counts 98765 papers [arXiv:{PIDS[0]}].",
            "markers": [PIDS[0]],
            "status": "stripped_unsafe",
        },
        {
            "text": f"Joined [arXiv:{PIDS[0]}][arXiv:{PIDS[2]}].",
            "markers": [PIDS[0], PIDS[2]],
            "status": "kept",
        },
    ]
    sentences += [
        {
            "text": f"It was cited 17 times [arXiv:{PIDS[0]}].",  # 17 is in the sheet text
            "markers": [PIDS[0]],
            "status": "stripped_unsafe",
        },
    ]
    rates = metrics.reply_rates(world.dto.model_copy(update={"coverage": coverage}))
    # Evaluator: markup, 98765 (not in the sheet) and the joined markers are unsafe; the
    # sheet's 17 is kept. Application: markup, 98765 and 17 unsafe; joined kept.
    assert (rates.sentences, rates.unsafe, rates.unsafe_app) == (7, 3, 3)
    assert rates.stripped == 4  # unsafe counts as stripped (M6)
    assert rates.contract_failures == []
    sentence_rows = [d for d in rates.disagreements if d["field"] == "sentence"]
    assert sentence_rows == [
        {
            "field": "sentence",
            "text": f"Joined [arXiv:{PIDS[0]}][arXiv:{PIDS[2]}].",
            "evaluator": "stripped_unsafe",
            "application": "kept",
        },
        {
            "field": "sentence",
            "text": f"It was cited 17 times [arXiv:{PIDS[0]}].",
            "evaluator": "kept",
            "application": "stripped_unsafe",
        },
    ]
    pooled = metrics.pooled_reply_rates({"toy": rates})
    assert pooled["M6u_unsafe_sentence"]["value"] == pytest.approx(3 / 7)
    assert pooled["M6u_unsafe_sentence"]["application"]["value"] == pytest.approx(3 / 7)
    assert pooled["M6u_unsafe_sentence"]["status_disagreements"] == 2
    assert pooled["contract_failures"] == {}


def test_without_the_sheet_rates_and_material_fail_loudly(world: World) -> None:
    from eval import landscape_metrics as metrics
    from eval.landscape_planted import MaterialError

    coverage = copy.deepcopy(world.dto.coverage)
    del coverage["overview"]["sheet"]
    bare = world.dto.model_copy(update={"coverage": coverage})
    rates = metrics.reply_rates(bare)
    assert rates.contract_failures == [checks.MISSING_SHEET]
    assert metrics.pooled_reply_rates({"toy": rates})["contract_failures"] == {
        "toy": [checks.MISSING_SHEET]
    }
    with pytest.raises(MaterialError, match="sheet"):
        material_from(bare)
    coverage = copy.deepcopy(world.dto.coverage)
    coverage["overview"]["allowed_ids"] = coverage["overview"]["allowed_ids"][::-1]
    with pytest.raises(MaterialError, match="differ from the fact sheet"):
        material_from(world.dto.model_copy(update={"coverage": coverage}))


def test_planted_material_reads_ids_and_numbers_from_the_sheet(world: World) -> None:
    from tests.landscape_world import ALLOWED

    material = material_from(world.dto)
    assert list(material.allowed_ids) == ALLOWED
    assert {"17", "2023", "2025", "8", "1", "2", "3", "4"} <= material.sheet_numbers
