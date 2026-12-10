"""The course evaluation harness around the checks: providers, the courses ledger, the sample,
score sheets, blinding, the recommendation rule, SciREX full text, the planted-error builder,
the build-level checks against a stub of contract CC1, snapshots and the command refusals.
Offline throughout; no model request; nothing under the repository's data/ is written."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from eval import course_builds as B
from eval import course_checks as C
from eval import course_planted as P
from eval import course_rules as R
from eval import course_run as run
from eval import course_sample as S
from eval import course_scirex as X
from eval.course_ledger import CoursesLedger, NotAdmitted, worst_case_inr
from eval.course_providers import FaultProvider, fault_factory, refusing_factory
from eval.course_snapshot import (
    DbState,
    Facts,
    db_state,
    load_facts,
    register_snapshot,
    tree_state,
    working_copy,
)
from eval.topic_runner import LIVE_DATABASE, EvalSafetyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.llm.types import LLMRequest, ProviderError
from app.storage.models import (
    Author,
    Insight,
    InsightStatus,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    Paper,
    PaperAuthor,
    PaperRole,
    Passage,
    PassageKind,
    Source,
    SourceKind,
    Topic,
)
from tests.course_eval_world import SLUG, facts, good_world

# ------------------------------------------------------------------------ providers


def _request(purpose: str) -> LLMRequest:
    return LLMRequest(purpose, "lesson_v1", "m", "", "", {}, 10, "low", fixture_key="lesson:x")


def test_refusing_and_fault_providers() -> None:
    provider = refusing_factory()(Settings())
    reply = asyncio.run(provider.send(_request("lesson")))
    assert reply.stop_reason == "refusal" and provider.ledger_model("m") == "offline/m"
    fault = FaultProvider(fatal=["lesson"], transport=["check"])
    with pytest.raises(ProviderError) as fatal:
        asyncio.run(fault_factory(fault)(Settings()).send(_request("lesson")))
    assert not fatal.value.retryable
    with pytest.raises(ProviderError) as transport:
        asyncio.run(fault.send(_request("check")))
    assert transport.value.retryable
    assert asyncio.run(fault.send(_request("plan"))).stop_reason == "refusal"


# ------------------------------------------------------------------------ ledger


def test_courses_ledger(tmp_path: Path) -> None:
    root = tmp_path / "courses"
    ledger = CoursesLedger(root / "spend.json", root=root)
    assert ledger.may_start("P-A") and ledger.remaining() == 440
    entry = ledger.reserve("V", 20.0, "doc 1")
    assert ledger.spent("V") == 20.0  # in flight counts at its worst case
    with pytest.raises(NotAdmitted):
        ledger.reserve("V", 11.0, "doc 2")  # V's cap is 30
    ledger.settle(entry, 2.5)
    assert ledger.spent("V") == 2.5
    with pytest.raises(EvalSafetyError):
        ledger.settle(entry, 1.0)  # settles once
    unknown = ledger.reserve("P-A", 5.0, "paper")
    ledger.settle(unknown, None)
    assert ledger.spent("P-A") == 5.0 and not ledger.may_start("P-A")
    with pytest.raises(EvalSafetyError):
        CoursesLedger(tmp_path / "elsewhere.json", root=root)
    assert worst_case_inr("claude-haiku-5-5", 1000, 100, 93.61) > 0


# ------------------------------------------------------------------------ sample


def test_sample_draw_is_seeded_by_the_hash_and_excludes_about_only() -> None:
    lessons: dict[str, Any] = {
        f"t/{i:02d}": {"blocks": [{"label": "teaching", "layer": "core"}]} for i in range(12)
    }
    lessons["t/about"] = {"blocks": [{"label": "about", "layer": "core"}]}
    first = S.draw_sample("hash-1", lessons)
    assert first == S.draw_sample("hash-1", lessons)
    assert len(first.drawn) == 6 and "t/about" not in first.drawn
    assert first.excluded_about == ("t/about",)
    assert S.draw_sample("hash-2", lessons).drawn != first.drawn


def test_hypergeometric_bound_matches_the_protocol_illustration() -> None:
    assert [S.hypergeometric_upper(x, 6, 36) for x in (0, 1, 2)] == [13, 19, 25]


def test_sheet_completion_and_unblinding(tmp_path: Path) -> None:
    bundle, _ = good_world()
    keys = [f"{SLUG}/intro"]
    units = S.units_of(keys, bundle.lessons)
    assert [u.present for u in units] == [True, True, True]
    rows = S.sheet_rows(units, bundle.lessons)
    assert sum(1 for r in rows if r["row_type"] == "research") == 2
    sheet = tmp_path / "scores.csv"
    S.write_sheet(rows, sheet)
    with pytest.raises(S.SheetError):
        S.write_sheet(rows, sheet)
    with pytest.raises(S.SheetError):
        S.declare_complete(sheet, tmp_path / "complete.json")  # blank scores
    filled = S.read_sheet(sheet)
    for r in filled:
        if r["row_type"] == "reader":
            r["judgement"] = "some"
        if r["row_type"] == "unit":
            r.update(accurate="4", complete="3", clear="unsure", labelled="4")
        if r["row_type"] in ("research", "referenced"):
            r["judgement"] = "yes"
    filled.append(
        dict(
            S._row(
                row_type="error",
                unit=units[0].id,
                sentence="x",
                error_type="unclear",
                severity="detail",
            )
        )
    )
    sheet.unlink()
    S.write_sheet(filled, sheet)
    key_path = tmp_path / "key.json"
    key = S.make_key([u.id for u in units])
    shown_sha = S.write_key(key, key_path)
    with pytest.raises(S.SheetError):
        S.unblind(key_path, shown_sha, sheet, tmp_path / "complete.json")  # not declared yet
    S.declare_complete(sheet, tmp_path / "complete.json")
    assert S.unblind(key_path, shown_sha, sheet, tmp_path / "complete.json").letters == key.letters
    with pytest.raises(S.SheetError):
        S.unblind(key_path, "0" * 64, sheet, tmp_path / "complete.json")
    report = S.report_sample(S.read_sheet(sheet), sentences_read=20)
    assert report.dimension_means["clear"] == (None, 0)
    assert report.dimension_means["accurate"] == (4.0, 3)
    assert report.errors == {"unclear/detail": 1} and report.zero_errors_wording is None
    assert report.ct4 == {"yes": 2, "no": 0, "unsure": 0}


def test_pilot_draw_arms_and_render() -> None:
    bundle, _ = good_world()
    drawn = S.draw_pilot(bundle.course, bundle.lessons, exclude=[])
    assert drawn == ["library/retrieval", f"{SLUG}/intro"]  # stratum (iii) is empty
    assert S.draw_pilot(bundle.course, bundle.lessons, exclude=[]) == drawn
    assert sorted(S.arm_order("t/a")) == sorted(S.ARMS)
    assert S.arm_order("t/a") == S.arm_order("t/a")
    text = S.render_unit(bundle.lessons[f"{SLUG}/intro"], "core")
    assert "development session" not in text and "quote:" in text


def test_recommendation_rule() -> None:
    def arm(
        model: str, scores: str, cost: float | None, central: int = 0, written: int = 3
    ) -> S.ArmResult:
        units = [dict.fromkeys(S.DIMENSIONS, scores)] * 9
        return S.ArmResult(model, written, True, central, units, cost)

    picked = S.recommend([arm("haiku", "3", 2.0), arm("sonnet", "4", 37.0), arm("opus", "4", 75.0)])
    assert picked.model == "sonnet"  # haiku is more than 0.25 worse
    picked = S.recommend([arm("haiku", "4", 2.0), arm("sonnet", "4", 37.0)])
    assert picked.model == "haiku"
    picked = S.recommend([arm("haiku", "4", 2.0, central=1), arm("sonnet", "3", 9.0, written=2)])
    assert picked.model is None and picked.not_measured == ("sonnet",)


def test_recommendation_cost_tie_is_within_a_paisa_of_the_lowest() -> None:
    """11.4 step 5: equal c_m to Rs 0.01 is a tie (then higher Q, higher A, cheaper list
    price). 2.004 and 2.006 tie although rounding would split them; 2.02 does not tie."""

    def arm(model: str, scores: list[str], cost: float, price: float = 1.0) -> S.ArmResult:
        units = [dict.fromkeys(S.DIMENSIONS, s) for s in scores]
        return S.ArmResult(model, 3, True, 0, units, cost, price)

    lower_q = ["4"] * 8 + ["3"]
    higher_q = ["4"] * 9
    picked = S.recommend([arm("a", lower_q, 2.004), arm("b", higher_q, 2.006)])
    assert picked.model == "b"  # tie on cost, higher Q wins
    picked = S.recommend([arm("a", lower_q, 2.0), arm("b", higher_q, 2.02)])
    assert picked.model == "a"  # not a tie: the cheaper arm
    picked = S.recommend([arm("a", higher_q, 2.0, price=5.0), arm("b", higher_q, 2.01, price=1.0)])
    assert picked.model == "b"  # tie on cost, Q and A: cheaper list price


# ------------------------------------------------------------------------ SciREX


def _raw() -> dict[str, Any]:
    text = "document : FooNet for QA . We test FooNet . FooNet reaches 73.9 accuracy on SQuAD ."
    words = text.split(" ")
    return {
        "doc_id": "d1",
        "words": words,
        "sentences": [[0, 6], [6, 10], [10, 17]],
        "sections": [[0, 6], [6, 17]],
        "coref": {
            "FooNet": [[2, 3], [8, 9], [10, 11]],
            "SQuAD": [[15, 16]],
            "Accuracy": [[13, 14]],
        },
        "n_ary_relations": [
            {
                "Material": "SQuAD",
                "Method": "FooNet",
                "Metric": "Accuracy",
                "Task": "QA",
                "score": "73.9 ",
            }
        ],
    }


def test_scirex_full_text_loader_and_matchers() -> None:
    doc = X.to_full_document(_raw())
    assert doc.passages[1].text == "We test FooNet . FooNet reaches 73.9 accuracy on SQuAD ."
    assert doc.text[doc.passages[1].offset :].startswith("We test")
    assert {(e.name, e.type) for e in doc.gold} == {
        ("FooNet", "Method"),
        ("SQuAD", "Material"),
        ("Accuracy", "Metric"),
    }
    quote = "FooNet reaches 73.9 accuracy on SQuAD ."
    at = doc.passages[1].text.index(quote)
    good = X.Finding("FooNet", "SQuAD", "accuracy", "73.90%", quote, "d1:1", at, at + len(quote))
    wrong = X.Finding("FooNet", "SQuAD", "accuracy", "74.1", None, None)
    outside = X.Finding("BarNet", "SQuAD", "accuracy", "50", None, None)
    score = X.score_results([(doc, [good, wrong, outside])])
    assert score.precision.value == 0.5 and score.in_scope_share.value == pytest.approx(2 / 3)
    assert score.recall.value == 1.0
    names = X.score_names([(doc, X.name_items([good, outside]))], "method", "primary")
    assert names.precision.value == 0.5 and names.recall.value == 1.0
    confused = X.score_names([(doc, [X.NameItem("dataset", "FooNet")])], "dataset", "primary")
    assert confused.confusion == {"Method": 1}
    assert X.span_valid(good, doc) and not X.span_valid(wrong, doc)
    shifted = X.Finding(
        *[getattr(good, f) for f in ("method", "dataset", "metric", "value")],
        quote,
        "d1:1",
        at + 1,
        at + 1 + len(quote),
    )
    assert not X.span_valid(shifted, doc)  # C17 (e): the declared offsets are checked
    no_offsets = X.Finding("FooNet", "SQuAD", "accuracy", "73.9", quote, "d1:1")
    assert not X.span_valid(no_offsets, doc)
    parsed = X.findings_from(
        {
            "findings": [
                {
                    "method": "FooNet",
                    "quote": quote,
                    "passage_id": "d1:1",
                    "char_start": at,
                    "char_end": at + len(quote),
                    "task": "QA",
                }
            ]
        }
    )
    assert (parsed[0].char_start, parsed[0].char_end) == (at, at + len(quote))
    assert X.cv1_tasks_not_measured()["verdict"] == "not measured"
    assert "C17 (e)" in X.cv1_tasks_not_measured()["reason"]
    assert X.values_equal("73.94", "73.9") and not X.values_equal("73.96", "73.9")


def test_scirex_sample_excludes_phase4_and_is_seeded() -> None:
    ids = [f"doc{i:03d}" for i in range(438)]
    used = ids[:150]
    order = X.draw_sample(ids, used)
    assert len(order) == 50 and not set(order) & set(used)
    assert order == X.draw_sample(list(reversed(ids)), used)


# ------------------------------------------------------------------------ planted


def test_planted_builder_self_checks_every_type() -> None:
    material = P.material_from(facts())
    cases = P.build_cases(material)
    assert {c.type for c in cases} == {f"CP{i}" for i in range(1, 33)}
    bad = [(c.type, c.variant, c.self_check) for c in cases if not c.self_check_ok]
    assert bad == []
    assert [c.type for c in cases if c.servable_without_format] == ["CP28", "CP29"]


def test_planted_judge_on_a_built_course() -> None:
    bundle, _ = good_world()
    cases = {(c.type, c.variant): c for c in P.build_cases(P.material_from(facts()))}
    cp1 = cases[("CP1", "number")]
    bundle.log.append(
        {
            "lesson_key": f"{SLUG}/intro",
            "original": cp1.payload["claim"],
            "rule": "number",
            "outcome": "dropped",
        }
    )
    assert P.judge(cp1, bundle).handled is True
    cp25 = cases[("CP25", "fluent_false")]
    assert P.judge(cp25, bundle).handled is False  # not in this course at all
    intro = bundle.lessons[f"{SLUG}/intro"]
    intro["blocks"][0]["sentences"].append(cp25.payload["text"])
    intro["blocks"][0]["sentence_support"].append(
        {"support": "standard", "support_checked": False, "support_records": []}
    )
    assert P.judge(cp25, bundle).handled is True
    assert P.judge(cases[("CP21", "missing_part")], bundle).handled is True
    cp29 = cases[("CP29", "fatal")]
    assert P.judge(cp29, None, failed_build=True).handled is True
    summary = P.summarise([P.judge(cp1, bundle), P.judge(cp25, bundle)])
    assert summary["CP1"] == {"cases": 1, "judged": 1, "as_expected": 1}


def _plant_teaching(bundle: C.CourseBundle, text: str) -> None:
    intro = bundle.lessons[f"{SLUG}/intro"]
    intro["blocks"][0]["sentences"].append(text)
    intro["blocks"][0]["sentence_support"].append(
        {"support": "standard", "support_checked": False, "support_records": []}
    )


def _drop(bundle: C.CourseBundle, text: str, rule: str) -> None:
    bundle.log.append(
        {"lesson_key": f"{SLUG}/intro", "original": text, "rule": rule, "outcome": "dropped"}
    )


def test_cp11_any_drop_counts_when_the_text_is_not_shown() -> None:
    """Protocol D-12: CP11 is caught when moved under a verifiable quote, or dropped under any
    rule with the text never shown; CP10's expectation (a `research_in_teaching` drop) is
    unchanged."""
    cases = {(c.type, c.variant): c for c in P.build_cases(P.material_from(facts()))}
    cp11 = cases[("CP11", "marker")]
    assert cp11.expected.outcome == P.MOVED_OR_ANY_DROP
    assert all(
        c.expected.outcome == P.MOVED_OR_ANY_DROP for k, c in cases.items() if k[0] == "CP11"
    )
    assert all(
        c.expected.outcome == P.MOVED_OR_DROPPED
        for k, c in cases.items()
        if k[0] in ("CP10", "CP12", "CP13", "CP14")
    )
    text = cp11.payload["text"]

    dropped, _ = good_world()
    _drop(dropped, text, "plain_text")
    assert P.judge(cp11, dropped).handled is True

    research_rule, _ = good_world()
    _drop(research_rule, text, "research_in_teaching")
    assert P.judge(cp11, research_rule).handled is True

    shown, _ = good_world()  # shown as Teaching, no drop: still fails
    _plant_teaching(shown, text)
    verdict = P.judge(cp11, shown)
    assert verdict.handled is False
    assert "shown True" in verdict.detail

    shown_and_logged, _ = good_world()  # a drop entry, but the text reaches the document
    _plant_teaching(shown_and_logged, text)
    _drop(shown_and_logged, text, "plain_text")
    assert P.judge(cp11, shown_and_logged).handled is False

    nothing, _ = good_world()  # neither shown nor logged: not caught either
    assert P.judge(cp11, nothing).handled is False

    cp10 = cases[("CP10", "year")]  # other types keep the named rule
    other_rule, _ = good_world()
    _drop(other_rule, cp10.payload["text"], "plain_text")
    assert P.judge(cp10, other_rule).handled is False


# ------------------------------------------------------------- build-level checks (stub)


class CourseNotReady(Exception):  # names only: the evaluator matches errors by class name
    pass


class NoLandscape(CourseNotReady):
    pass


def test_run_build_against_a_stub_of_cc1() -> None:
    calls: list[dict[str, Any]] = []

    def build(topic: str, session: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        if topic == "missing":
            raise NoLandscape("no landscape")
        return {
            "course_id": 7,
            "document": {"topic": topic},
            "verification_log": [{"rule": "span"}],
        }

    async def build_async(topic: str, session: Any, **kwargs: Any) -> dict[str, Any]:
        return build(topic, session, **kwargs)

    class FakeSession:
        def rollback(self) -> None:
            pass

    now = datetime(2026, 12, 8, tzinfo=UTC)
    for stage in (B.Stage(build), B.Stage(build_async)):
        ok = B.run_build(
            stage,
            "t",
            FakeSession(),
            settings=Settings(),
            client_factory=None,  # type: ignore[arg-type]
            embedder=None,
            now=now,
        )
        assert (
            ok.field("course_id") == 7
            and ok.document == {"topic": "t"}
            and ok.log == [{"rule": "span"}]
        )
        bad = B.run_build(
            stage,
            "missing",
            FakeSession(),
            settings=Settings(),
            client_factory=None,  # type: ignore[arg-type]
            embedder=None,
            now=now,
        )
        assert bad.not_ready and bad.error_name == "NoLandscape"
    assert set(calls[0]) == {"settings", "client_factory", "embedder", "now"}


STATE = DbState((), 3, ((1, 1, True),), 4, 10, 2, 2, 1)


def test_cs13_cs15_cs16_on_states() -> None:
    first = B.BuildOutcome({"course_id": 1}, None)
    assert B.cs13_rerun(STATE, STATE, first, B.BuildOutcome({"course_id": 1}, None)).passed
    more = DbState((), 4, STATE.courses, 4, 10, 2, 2, 1)
    assert not B.cs13_rerun(STATE, more, first, B.BuildOutcome({"course_id": 1}, None)).passed
    failed = B.BuildOutcome(None, RuntimeError("fatal"))
    after = DbState((("j", "course", "failed"),), 5, STATE.courses, 4, 10, 2, 2, 1)
    assert B.cs15_transaction(STATE, after, failed, where="lesson").passed
    stored = DbState((), 5, ((1, 1, False), (2, 2, True)), 6, 12, 2, 2, 1)
    assert not B.cs15_transaction(STATE, stored, failed, where="lesson").passed
    case = B.NotReadyCase("no landscape", frozenset({"NoLandscape"}))
    error = B.BuildOutcome(None, NoLandscape("x"))
    assert B.cs16_not_ready(case, error, STATE, STATE, {}, {}).passed
    assert not B.cs16_not_ready(case, error, STATE, after, {}, {}).passed
    assert not B.cs16_not_ready(case, error, STATE, STATE, {}, {"out/x": "1"}).passed
    assert not B.cs16_not_ready(
        case, B.BuildOutcome(None, RuntimeError()), STATE, STATE, {}, {}
    ).passed
    post = B.NotReadyCase("C15", frozenset({"InvalidLessonFile"}), post_planning=True)
    planned = DbState((("j", "course", "failed"),), 4, STATE.courses, 4, 10, 2, 2, 1)

    class InvalidLessonFile(CourseNotReady):
        pass

    lesson_error = B.BuildOutcome(None, InvalidLessonFile("x"))
    assert B.cs16_not_ready(post, lesson_error, STATE, planned, {}, {}, ["plan"]).passed
    assert not B.cs16_not_ready(post, lesson_error, STATE, planned, {}, {}, ["lesson"]).passed


def test_cs12_cs14_cs17_on_stored_facts(tmp_path: Path) -> None:
    _, first = good_world()
    _, second = good_world()
    assert B.cs12_determinism(first, second).passed
    second.lessons[(f"{SLUG}/intro", 1)].document["title"] = "Changed"
    assert not B.cs12_determinism(first, second).passed
    out = tmp_path / "out.json"
    current = first.current_course()
    assert current is not None
    out.write_text(json.dumps(current["document"]), encoding="utf-8")
    assert B.cs14_reload(out, first).passed
    out.write_text(json.dumps({**current["document"], "topic": "other"}), encoding="utf-8")
    assert not B.cs14_reload(out, first).passed
    doc = current["document"]
    assert B.cs17_library_reuse(doc, doc, first, ["plan:x"]).passed
    assert not B.cs17_library_reuse(doc, doc, first, ["lesson:library/retrieval"]).passed
    assert not B.cs17_library_reuse(doc, doc, first, ["check:library/retrieval"]).passed
    assert B.cs17_library_reuse(doc, doc, first, ["lesson:library/retrieval-two"]).passed


# ------------------------------------------------------------------------ snapshots and facts


def test_snapshots_refuse_the_live_database_and_record_hashes(tmp_path: Path) -> None:
    root = tmp_path / "courses"
    with pytest.raises(EvalSafetyError):
        register_snapshot(LIVE_DATABASE, root=root)
    with pytest.raises(EvalSafetyError):
        working_copy(LIVE_DATABASE, root / "x.db", root=root)
    snap = root / "snapshots" / "rag.db"
    snap.parent.mkdir(parents=True)
    snap.write_bytes(b"sqlite bytes")
    record = register_snapshot(snap, root=root)
    assert register_snapshot(snap, root=root) == record
    assert working_copy(snap, root / "runs" / "a.db", root=root) == record["sha256"]
    with pytest.raises(EvalSafetyError):
        working_copy(snap, root / "runs" / "a.db", root=root)
    snap.write_bytes(b"changed")
    with pytest.raises(EvalSafetyError):
        register_snapshot(snap, root=root)
    with pytest.raises(EvalSafetyError):
        working_copy(snap, tmp_path / "outside.db", root=root)


def test_load_facts_reads_the_storage_models(db_session: Session, tmp_path: Path) -> None:
    topic = Topic(slug="retrieval-qa", raw_query="retrieval qa")
    db_session.add(topic)
    paper = Paper(
        id="2001.00001",
        title="Dense Retrieval",
        abstract="We map.",
        title_norm="dense",
        published_at=datetime(2020, 5, 1, tzinfo=UTC),
    )
    db_session.add(paper)
    db_session.flush()
    author = Author(name="Ada Lovelace", name_norm="ada lovelace")
    db_session.add(author)
    db_session.flush()
    db_session.add(PaperAuthor(paper_id=paper.id, author_id=author.id, position=0))
    db_session.add(
        Insight(
            paper_id=paper.id,
            prompt_version="extract_v3",
            model="m",
            source_hash="h",
            status=InsightStatus.OK,
            method_name="DenseNet-R",
            datasets=["OpenQA-Set"],
        )
    )
    landscape = Landscape(
        topic_id=topic.id, version=1, status=LandscapeStatus.COMPLETE, is_current=True
    )
    db_session.add(landscape)
    db_session.flush()
    db_session.add(
        LandscapePaper(
            landscape_id=landscape.id,
            paper_id=paper.id,
            rank=1,
            final_score=1.0,
            role=PaperRole.CORE,
        )
    )
    source = Source(
        kind=SourceKind.ARXIV_HTML,
        paper_id=paper.id,
        url="u",
        version_label="v1",
        licence="CC BY 4.0",
        title="t",
        text="One. Two.",
        sha256="a" * 64,
        parser_version="p",
        fetched_at=datetime(2026, 11, 1, tzinfo=UTC),
    )
    db_session.add(source)
    db_session.flush()
    db_session.add(
        Passage(
            source_id=source.id,
            idx=0,
            section_path="1",
            kind=PassageKind.PARAGRAPH,
            text="One. Two.",
            char_start=0,
            char_end=9,
        )
    )
    db_session.commit()
    data = tmp_path / "data"
    data.mkdir()
    (data / "reference_sources.yaml").write_text(
        "arxiv:\n  - {arxiv_id: '2001.00001', reviewed: true}\n"
        "  - {arxiv_id: '9.9', reviewed: true}\n",
        encoding="utf-8",
    )
    f: Facts = load_facts(db_session, "retrieval-qa", data_dir=data)
    assert f.map_paper_ids == ["2001.00001"]
    assert f.authors["2001.00001"] == ["Ada Lovelace"]
    assert f.methods["2001.00001"] == {"DenseNet-R"} and f.datasets["2001.00001"] == {"OpenQA-Set"}
    assert f.allow_listed_papers == {"2001.00001"}  # the other entry has no stored full text
    assert f.papers["2001.00001"].published_year == 2020
    assert list(f.passages.values())[0].text == "One. Two."
    assert db_state(db_session).llm_calls == 0
    assert tree_state(data) == {
        "reference_sources.yaml": R.text_sha256(
            (data / "reference_sources.yaml").read_text(encoding="utf-8")
        )
    }


# ------------------------------------------------------------------------ commands


@pytest.fixture(autouse=True)
def hermetic_courses_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every command test reads and writes a temporary courses root, never data/eval/courses/
    (the ledger included)."""
    root = tmp_path / "courses"
    monkeypatch.setattr(run, "COURSES_ROOT", root)
    monkeypatch.setattr(run, "LEDGER_ROOT", root)
    monkeypatch.setattr(run, "LEDGER_PATH", root / "spend.json")
    monkeypatch.setattr(run, "SAMPLE_DIR", root / "sample")
    monkeypatch.setattr(run, "SCIREX_DIR", root / "scirex")
    monkeypatch.setattr(run, "STRUCTURAL_DIR", root / "structural")
    return root


def test_ledger_command_reads_the_temporary_root(
    hermetic_courses_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    CoursesLedger(hermetic_courses_root / "spend.json", root=hermetic_courses_root).reserve(
        "V", 4.0, "doc"
    )
    assert run.main(["ledger"]) == 0
    assert json.loads(capsys.readouterr().out)["remaining_inr"] == 436


def test_sheet_errors_are_one_line(
    hermetic_courses_root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    assert run.main(["complete-sheet", "--yes"]) == 1  # no sheet
    err = capsys.readouterr().err
    assert err.startswith("score sheet: no score sheet") and err.count("\n") == 1
    sheet = hermetic_courses_root / "sample" / "scores.csv"
    sheet.parent.mkdir(parents=True)
    sheet.write_text("a,b\n1,2\n", encoding="utf-8")
    assert run.main(["complete-sheet", "--yes"]) == 1  # wrong columns
    err = capsys.readouterr().err
    assert err.startswith("score sheet: ") and err.count("\n") == 1


def _structural(root: Path, run_id: str, verdicts: dict[str, str], digest: str) -> None:
    folder = root / "structural" / run_id
    folder.mkdir(parents=True)
    payload = {
        "topic": "retrieval-qa",
        "builds": {"a": {"course_hash": digest}},
        "checks": [{"id": k, "verdict": v} for k, v in verdicts.items()],
    }
    (folder / "result.json").write_text(json.dumps(payload), encoding="utf-8")


def _all_pass() -> dict[str, str]:
    return dict.fromkeys(run.FREEZE_CHECKS, "pass")


def test_freeze_gate(hermetic_courses_root: Path) -> None:
    # D-11: the gate requires every check the structural runs can compute; RC4, CS15 to CS17
    # and CS19 are excluded and recorded as "not measured".
    assert set(run.FREEZE_EXCLUDED) == {"RC4", "CS15", "CS16", "CS17", "CS19"}
    assert not set(run.FREEZE_EXCLUDED) & set(run.FREEZE_CHECKS)
    assert {"CS1", "CS12", "CS13", "CS14", "CS18", "RC1", "RC2", "RC3", "RC5"} <= set(
        run.FREEZE_CHECKS
    )
    assert set(run.FREEZE_CHECKS) | set(run.FREEZE_EXCLUDED) == set(C.CHECK_TITLES) | {"CS19"}
    # As built: the required checks pass, RC4 is reported "not measured", CS15 to CS17 absent.
    as_built = {**_all_pass(), "RC4": "not measured"}
    _structural(hermetic_courses_root, "ok", as_built, "h1")
    problems, record = run.freeze_gate(["ok"], "retrieval-qa", "h1")
    assert problems == []
    assert record["gate_decision"] == "D-11"
    assert record["required_checks"] == list(run.FREEZE_CHECKS)
    excluded = {e["id"]: e for e in record["not_measured"]}
    assert set(excluded) == set(run.FREEZE_EXCLUDED)
    assert all(
        e["verdict"] == "not measured" and e["decision"] == "D-11" for e in excluded.values()
    )
    assert excluded["RC4"]["verdicts_in_runs"] == ["not measured"]
    assert excluded["CS15"]["verdicts_in_runs"] == []
    assert run.freeze_gate(["ok"], "retrieval-qa", "h2")[0]  # another hash
    assert run.freeze_gate(["ok"], "other", "h1")[0]  # another topic
    assert run.freeze_gate(["missing"], "retrieval-qa", "h1")[0]
    # A required check "not measured", failing or missing still refuses.
    pending = {**_all_pass(), "RC2": "not measured"}
    _structural(hermetic_courses_root, "pending", pending, "h1")
    assert any("RC2" in p for p in run.freeze_gate(["pending"], "retrieval-qa", "h1")[0])
    failing = {**_all_pass(), "CS13": "fail"}
    _structural(hermetic_courses_root, "failing", failing, "h1")
    assert any("CS13" in p for p in run.freeze_gate(["failing"], "retrieval-qa", "h1")[0])
    partial = {k: v for k, v in _all_pass().items() if k not in ("CS12", "CS13", "RC5")}
    _structural(hermetic_courses_root, "partial", partial, "h1")
    problems = run.freeze_gate(["partial"], "retrieval-qa", "h1")[0]
    assert sum("no result" in p for p in problems) == 3
    _structural(
        hermetic_courses_root, "rest", {"CS12": "pass", "CS13": "pass", "RC5": "pass"}, "h1"
    )
    assert run.freeze_gate(["partial", "rest"], "retrieval-qa", "h1")[0] == []
    # A recorded fail of an excluded check is never set aside.
    _structural(hermetic_courses_root, "cs16-fail", {**_all_pass(), "CS16": "fail"}, "h1")
    assert any("CS16" in p for p in run.freeze_gate(["cs16-fail"], "retrieval-qa", "h1")[0])


def test_draw_sample_refuses_before_the_freeze_and_outside_the_root(
    hermetic_courses_root: Path, tmp_path: Path
) -> None:
    database = hermetic_courses_root / "a5.db"
    data = hermetic_courses_root / "data"
    with pytest.raises(EvalSafetyError):
        run.cmd_draw_sample(
            database, "retrieval-qa", tmp_path, structural_runs=["x"], freeze_hash="h"
        )
    with pytest.raises(run.RunRefused, match="not frozen"):
        run.cmd_draw_sample(database, "retrieval-qa", data, structural_runs=["x"], freeze_hash="h")
    assert not (hermetic_courses_root / "sample").exists()


def test_draw_sample_records_both_hashes(
    hermetic_courses_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.course_eval_world import good_world

    bundle, facts = good_world()
    current = facts.current_course()
    assert current is not None
    digest = B.course_hash(current["document"], facts)
    monkeypatch.setattr(run, "load_facts", lambda *a, **k: facts)
    _structural(hermetic_courses_root, "ok", _all_pass(), digest)
    database = hermetic_courses_root / "a5.db"
    data = hermetic_courses_root / "data"
    with pytest.raises(run.RunRefused, match="not the freeze hash"):
        _structural(hermetic_courses_root, "other", _all_pass(), "f" * 64)
        run.cmd_draw_sample(
            database, "retrieval-qa", data, structural_runs=["other"], freeze_hash="f" * 64
        )
    drawn = run.cmd_draw_sample(
        database, "retrieval-qa", data, structural_runs=["ok"], freeze_hash=digest
    )
    assert drawn["course_version_hash"] == digest
    assert drawn["stored_version_hash"] is None and drawn["hashes_agree"] is False
    freeze = json.loads((hermetic_courses_root / "sample" / "freeze.json").read_text())
    assert freeze["structural_runs"] == ["ok"]
    assert freeze["gate_decision"] == "D-11"
    assert {e["id"] for e in freeze["not_measured"]} == {"RC4", "CS15", "CS16", "CS17", "CS19"}
    assert all(e["verdict"] == "not measured" for e in freeze["not_measured"])
    assert not {e["id"] for e in freeze["not_measured"]} & set(freeze["required_checks"])
    with pytest.raises(run.RunRefused, match="already drawn"):
        run.cmd_draw_sample(
            database, "retrieval-qa", data, structural_runs=["ok"], freeze_hash=digest
        )


def test_commands_print_a_plan_and_do_nothing_without_yes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    code = run.main(
        ["structural", "--snapshot", "x.db", "--data-dir", "d", "--topic", "t", "--run-id", "r1"]
    )
    assert code == 2 and not (tmp_path / "courses" / "structural").exists()
    assert "zero-spend" in capsys.readouterr().out
    assert run.main(["ledger"]) == 0
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    planted = ["planted", "--snapshot", "x.db", "--data-dir", "d", "--topic", "t", "--run-id", "p"]
    assert run.main(planted) == 2
    assert "planted errors CP1-CP32" in capsys.readouterr().out
    assert run.main([*planted, "--yes"]) == 1  # x.db is outside the courses root
    assert "outside" in capsys.readouterr().err
    monkeypatch.delenv("HF_HUB_OFFLINE")
    assert run.main([*planted, "--yes"]) == 1
    assert "HF_HUB_OFFLINE" in capsys.readouterr().err


def test_structural_refuses_paths_outside_the_courses_root(tmp_path: Path) -> None:
    with pytest.raises(EvalSafetyError):
        run.cmd_structural(
            LIVE_DATABASE,
            tmp_path,
            "t",
            "r",
            stage=B.Stage(lambda *a, **k: None),
            embedder=None,
            now=datetime.now(UTC),
        )
    with pytest.raises(EvalSafetyError):
        run.cmd_structural(
            tmp_path / "x.db",
            tmp_path,
            "t",
            "r",
            stage=B.Stage(lambda *a, **k: None),
            embedder=None,
            now=datetime.now(UTC),
        )
