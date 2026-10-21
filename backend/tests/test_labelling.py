from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from eval import labelling as lb
from eval.checker import RuleChecker
from eval.pools import EvalDataError, load_gold
from eval.topics import TopicProfile, load_profile
from sqlalchemy.orm import Session

from tests.test_rank_pipeline import seed_topic

VOCAB = ["algo", "theory"]
PROFILE_YAML = {
    "topic": "GRPO",
    "kind": "method",
    "subtopic_vocab": VOCAB,
    "foundational": [
        {
            "id": "2401.00001",
            "status": "confirmed",
            "confirmed_by": "human",
            "source": "survey Table 2",
        },
        {"id": "2401.00002", "status": "proposed", "source": "maybe"},
    ],
}


def pid(n: int) -> str:
    return f"2401.{n:05d}"


def entry(role: str, subtopic: str | None = None, conf: str = "high", alt: str | None = None, n=1):
    return {
        "role": role,
        "confidence": conf,
        "subtopic": subtopic,
        "alt_role": alt,
        "quote": f"Abstract of paper {n}",
    }


# paper -> (pass 1, pass 2)
PLAN = {
    1: (entry("core", "algo", n=1), entry("core", "algo", n=1)),  # agreed
    2: (entry("applied", "theory", n=2), entry("applied", "theory", n=2)),  # agreed
    3: (entry("core", "algo", n=3), entry("applied", "algo", n=3)),  # roles differ
    4: (entry("mention", n=4), entry("mention", conf="low", alt="related", n=4)),  # low confidence
    5: (entry("core", "algo", n=5), entry("core", "theory", n=5)),  # subtopic differs
    6: (entry("off_topic", n=6), entry("off_topic", n=6)),  # agreed
}


def pass_data(number: int) -> dict:
    return {pid(n): pair[number - 1] for n, pair in PLAN.items()}


@pytest.fixture
def profile(tmp_path: Path) -> TopicProfile:
    path = tmp_path / "profiles" / "grpo.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(PROFILE_YAML), encoding="utf-8")
    return load_profile(path)


@pytest.fixture
def sheet(db_session: Session, tmp_path: Path) -> Path:
    seed_topic(db_session, "GRPO", 6)
    path, count = lb.init_labels(db_session, "GRPO", tmp_path / "labels")
    assert count == 6
    return path


def labelled(sheet: Path, profile: TopicProfile) -> Path:
    lb.merge_pass(sheet, profile, 1, pass_data(1))
    lb.merge_pass(sheet, profile, 2, pass_data(2))
    return sheet


def triaged(sheet: Path, profile: TopicProfile, audit_size: int = 3) -> Path:
    labelled(sheet, profile)
    lb.run_triage(sheet, audit_size=audit_size, seed=0)
    return sheet


def edit(sheet: Path, **per_paper: dict[str, str]) -> None:
    rows = lb._read(sheet)
    for row in rows:
        row.update(per_paper.get(lb._bare_id(row["paper_id"]), {}))
    lb.write_csv(sheet, lb.COLUMNS, rows)


def rows_by_id(sheet: Path) -> dict[str, dict[str, str]]:
    return {lb._bare_id(r["paper_id"]): r for r in lb._read(sheet)}


# ==================================================================== init
def test_init_lists_every_paper_with_empty_labels_and_never_overwrites(
    db_session: Session, sheet: Path
):
    rows = lb._read(sheet)
    assert [r["paper_id"] for r in rows] == [f"arXiv:{pid(n)}" for n in range(1, 7)]
    assert rows[0]["arxiv_url"] == "https://arxiv.org/abs/2401.00001"
    for column in lb.COLUMNS[5:]:
        assert {r[column] for r in rows} == {""}
    with pytest.raises(EvalDataError, match="already exists"):
        lb.init_labels(db_session, "GRPO", sheet.parent)


# =============================================================== passes
def test_a_valid_pass_fills_only_its_own_columns(sheet: Path, profile: TopicProfile):
    report = lb.merge_pass(sheet, profile, 1, pass_data(1))
    assert (report.applied, report.missing) == (6, 0)
    row = rows_by_id(sheet)[pid(4)]
    assert (row["p1_role"], row["p1_conf"]) == ("mention", "high")
    assert row["p2_role"] == "" and row["my_decision"] == ""


def test_bad_passes_report_every_problem_and_write_nothing(sheet: Path, profile: TopicProfile):
    before = sheet.read_bytes()
    bad = {
        pid(1): {**entry("seminal", "algo"), "quote": "Abstract of paper 1"},
        pid(2): entry("core", "nope", n=2),
        pid(3): {**entry("core", "algo", n=3), "quote": "an invented sentence about nothing"},
        pid(4): entry("mention", conf="low", n=4),
        pid(5): {**entry("core", "algo", n=5), "quote": "too short"},
        "9999.99999": entry("core", "algo"),
    }
    with pytest.raises(EvalDataError) as excinfo:
        lb.merge_pass(sheet, profile, 1, bad)
    message = str(excinfo.value)
    for fragment in (
        "role 'seminal'",
        "not in the topic's subtopic list",
        "quote rejected (quote not found",
        "must name the alternative role",
        "at least 4 words",
        "9999.99999: not in the pool",
    ):
        assert fragment in message
    assert sheet.read_bytes() == before


def test_a_pass_number_must_be_one_or_two(sheet: Path, profile: TopicProfile):
    with pytest.raises(EvalDataError, match="1 or 2"):
        lb.merge_pass(sheet, profile, 3, {})


def test_changing_a_pass_clears_the_old_triage_and_is_blocked_once_review_starts(
    sheet: Path, profile: TopicProfile
):
    triaged(sheet, profile)
    assert rows_by_id(sheet)[pid(3)]["state"] == "uncertain"
    lb.merge_pass(sheet, profile, 2, {pid(3): entry("core", "algo", n=3)})
    assert rows_by_id(sheet)[pid(3)]["state"] == ""  # stale triage removed
    lb.run_triage(sheet, audit_size=3)
    edit(sheet, **{pid(3): {"my_decision": "decide"}})
    with pytest.raises(EvalDataError, match="review has started"):
        lb.merge_pass(sheet, profile, 1, pass_data(1))
    lb.merge_pass(sheet, profile, 1, pass_data(1), force=True)


# ==================================================================== triage
def test_triage_separates_agreed_uncertain_and_subtopic_differences(
    sheet: Path, profile: TopicProfile
):
    triaged(sheet, profile)
    rows = rows_by_id(sheet)
    assert [rows[pid(n)]["state"] for n in range(1, 7)] == [
        "agreed",
        "agreed",
        "uncertain",
        "uncertain",
        "subtopic-differs",
        "agreed",
    ]
    assert rows[pid(3)]["reasons"] == "roles differ"
    assert rows[pid(4)]["reasons"] == "pass 2 has low confidence"
    assert [r["queue"] for r in rows.values()] == ["", "", "review", "review", "review", ""]
    assert (
        "P1: core/algo" in rows[pid(3)]["summary"] and "P2: applied/algo" in rows[pid(3)]["summary"]
    )


def test_audit_is_sampled_from_agreed_papers_only_and_is_reproducible(
    sheet: Path, profile: TopicProfile
):
    labelled(sheet, profile)
    first = lb.run_triage(sheet, audit_size=2, seed=5)
    picked = {p for p, r in rows_by_id(sheet).items() if r["audit_pick"] == "audit"}
    assert first.audit_picked == 2 and picked <= {pid(1), pid(2), pid(6)}
    lb.run_triage(sheet, audit_size=2, seed=5)
    assert {p for p, r in rows_by_id(sheet).items() if r["audit_pick"] == "audit"} == picked
    assert lb.run_triage(sheet, audit_size=50).audit_picked == 3  # capped at the agreed papers


def test_audit_rows_show_a_readable_claim_for_the_reader(sheet: Path, profile: TopicProfile):
    triaged(sheet, profile)
    summary = rows_by_id(sheet)[pid(1)]["summary"]
    assert summary.startswith("Claim: core/algo (high)") and '"Abstract of paper 1"' in summary


def test_triage_reports_agreement_and_kappa(sheet: Path, profile: TopicProfile):
    labelled(sheet, profile)
    report = lb.run_triage(sheet, audit_size=0)
    assert (report.agreed, report.uncertain, report.subtopic_differs) == (3, 2, 1)
    assert report.agreement == pytest.approx(5 / 6)
    assert report.kappa is not None and 0.0 < report.kappa < 1.0


def test_triage_needs_both_passes_and_refuses_after_review_began(
    sheet: Path, profile: TopicProfile
):
    lb.merge_pass(sheet, profile, 1, pass_data(1))
    with pytest.raises(EvalDataError, match="lack a pass"):
        lb.run_triage(sheet)
    triaged(sheet, profile)
    edit(sheet, **{pid(3): {"my_decision": "cant-tell"}})
    with pytest.raises(EvalDataError, match="review has started"):
        lb.run_triage(sheet)
    lb.run_triage(sheet, force=True)


# ==================================================================== status
def test_status_tracks_review_and_audit_progress(sheet: Path, profile: TopicProfile):
    triaged(sheet, profile)
    edit(
        sheet,
        **{
            pid(3): {"my_decision": "decide"},
            pid(4): {"my_decision": "cant-tell"},
            pid(1): {"audit_supports": "yes"},
            pid(2): {"audit_supports": "no"},
        },
    )
    status = lb.labelling_status(sheet)
    assert status["states"] == {"agreed": 3, "uncertain": 2, "subtopic-differs": 1}
    assert (status["queue"], status["queue_decided"], status["queue_cant_tell"]) == (3, 1, 1)
    assert (status["audit_picked"], status["audit_yes"], status["audit_no"]) == (3, 1, 1)
    assert status["audit_pending"] == 1


# ==================================================================== import
def build(sheet: Path, profile: TopicProfile, tmp_path: Path):
    report = lb.build_gold(sheet, profile, tmp_path / "gold" / "grpo.yaml")
    return report, load_gold(report.path)


def test_nothing_is_forced_into_a_grade_before_review(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    triaged(sheet, profile)
    report, gold = build(sheet, profile, tmp_path)

    assert gold.roles == {pid(1): "core", pid(2): "applied", pid(5): "core", pid(6): "off_topic"}
    assert gold.grades() == {pid(1): 3, pid(2): 2, pid(5): 3, pid(6): 0}
    assert gold.plausible == {pid(3): ["core", "applied"], pid(4): ["mention", "related"]}
    assert gold.sources[pid(3)] == "unreviewed" and gold.source(pid(1)) == "evidence-verified"
    assert gold.subtopics[pid(5)] is None  # same role, subtopic still pending
    assert (report.graded, report.uncertain, report.human, report.evidence_verified) == (4, 2, 0, 4)
    assert gold.kind == "method" and gold.subtopic_vocab == VOCAB


def test_human_decisions_replace_uncertainty_and_cant_tell_stays_uncertain(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    triaged(sheet, profile)
    edit(
        sheet,
        **{
            pid(3): {"my_decision": "decide", "my_role": "applied", "my_subtopic": "theory"},
            pid(4): {"my_decision": "cant-tell"},
            pid(5): {"my_decision": "decide", "my_subtopic": "theory"},
        },
    )
    _, gold = build(sheet, profile, tmp_path)

    assert gold.roles[pid(3)] == "applied" and gold.subtopics[pid(3)] == "theory"
    assert gold.source(pid(3)) == "human"
    assert gold.plausible == {pid(4): ["mention", "related"]}
    assert gold.sources[pid(4)] == "human-cant-tell"
    assert gold.subtopics[pid(5)] == "theory" and gold.source(pid(5)) == "human"


def test_a_failed_audit_overrides_the_agreement_and_needs_the_right_role(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    triaged(sheet, profile)
    edit(sheet, **{pid(1): {"audit_supports": "no"}})
    with pytest.raises(EvalDataError, match="give the right role"):
        build(sheet, profile, tmp_path)
    edit(sheet, **{pid(1): {"my_role": "mention"}})
    _, gold = build(sheet, profile, tmp_path)
    assert gold.roles[pid(1)] == "mention" and gold.source(pid(1)) == "human"
    assert gold.labelling["audit"] == {"sample": 3, "yes": 0, "no": 1, "cant_tell": 0, "pending": 2}


def test_audit_yes_and_cant_tell_keep_the_agreed_label(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    triaged(sheet, profile)
    edit(sheet, **{pid(1): {"audit_supports": "yes"}, pid(2): {"audit_supports": "cant-tell"}})
    _, gold = build(sheet, profile, tmp_path)
    assert gold.roles[pid(1)] == "core" and gold.roles[pid(2)] == "applied"
    assert gold.labelling["audit"]["yes"] == 1 and gold.labelling["audit"]["cant_tell"] == 1


@pytest.mark.parametrize(
    ("edits", "fragment"),
    [
        ({"my_decision": "maybe"}, "my_decision must be one of"),
        ({"my_decision": "decide"}, "my_role"),
        ({"my_decision": "decide", "my_role": "core"}, "needs a subtopic"),
        ({"my_decision": "decide", "my_role": "core", "my_subtopic": "zzz"}, "not in the topic"),
        ({"my_decision": "decide", "my_role": "bogus"}, "my_role"),
    ],
)
def test_invalid_review_entries_are_reported_and_nothing_is_written(
    sheet: Path, profile: TopicProfile, tmp_path: Path, edits, fragment
):
    triaged(sheet, profile)
    edit(sheet, **{pid(3): edits})
    with pytest.raises(EvalDataError, match=fragment):
        build(sheet, profile, tmp_path)
    assert not (tmp_path / "gold" / "grpo.yaml").exists()


def test_bad_audit_answers_are_rejected(sheet: Path, profile: TopicProfile, tmp_path: Path):
    triaged(sheet, profile)
    edit(sheet, **{pid(1): {"audit_supports": "kinda"}})
    with pytest.raises(EvalDataError, match="audit_supports must be one of"):
        build(sheet, profile, tmp_path)


def test_quality_numbers_for_the_gates_are_recorded(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    triaged(sheet, profile)
    _, gold = build(sheet, profile, tmp_path)
    info = gold.labelling
    assert info["quote_verified_rate"] == 1.0 and info["passes"] == 2
    assert info["role_agreement"] == pytest.approx(5 / 6) and info["kappa"] is not None
    assert info["queue"] == {"size": 3, "decided": 0, "cant_tell": 0}


def test_only_confirmed_foundational_papers_reach_the_gold_file(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    triaged(sheet, profile)
    _, gold = build(sheet, profile, tmp_path)
    assert gold.foundational == [pid(1)] and gold.must_include == [pid(1)]
    assert gold.foundational_confirmed_by == {pid(1): "human"}  # the proposed one is left out


def test_uncertain_papers_are_scored_as_a_range(sheet: Path, profile: TopicProfile, tmp_path: Path):
    triaged(sheet, profile)
    _, gold = build(sheet, profile, tmp_path)
    assert (gold.resolved("low").grades()[pid(3)], gold.resolved("high").grades()[pid(3)]) == (2, 3)
    assert gold.unlabelled([pid(n) for n in range(1, 7)]) == []


def test_import_never_overwrites_a_file_it_did_not_write(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    triaged(sheet, profile)
    mine = tmp_path / "gold" / "grpo.yaml"
    mine.parent.mkdir()
    mine.write_text("topic: mine\npapers: {}\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="not generated by this tool"):
        lb.build_gold(sheet, profile, mine)
    mine.unlink()
    lb.build_gold(sheet, profile, mine)
    lb.build_gold(sheet, profile, mine)  # its own file can be regenerated


def test_import_requires_triage(sheet: Path, profile: TopicProfile, tmp_path: Path):
    labelled(sheet, profile)
    with pytest.raises(EvalDataError, match="not triaged"):
        build(sheet, profile, tmp_path)


# ====================================================================== CLI
def test_cli_runs_the_whole_workflow(sheet: Path, profile: TopicProfile, tmp_path: Path, capsys):
    base = ["--labels-dir", str(sheet.parent), "--profiles-dir", str(tmp_path / "profiles")]
    for number in (1, 2):
        data = tmp_path / f"p{number}.json"
        data.write_text(json.dumps(pass_data(number)), encoding="utf-8")
        assert lb.main([*base, "pass", "grpo", str(data), "--number", str(number)]) == 0
    assert lb.main([*base, "triage", "grpo", "--audit-size", "2", "--no-checker"]) == 0
    assert "agreed 3   uncertain 2   subtopic-differs 1" in capsys.readouterr().out
    assert lb.main([*base, "status", "grpo"]) == 0
    assert lb.main([*base, "rubric", "grpo"]) == 0
    assert "core       grade 3" in capsys.readouterr().out
    assert lb.main([*base, "import", "grpo", "--gold-dir", str(tmp_path / "g")]) == 0
    assert (tmp_path / "g" / "grpo.yaml").exists()


def test_cli_reports_errors_without_a_traceback(sheet: Path, tmp_path: Path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    base = ["--labels-dir", str(sheet.parent), "--profiles-dir", str(tmp_path / "profiles")]
    assert lb.main([*base, "pass", "grpo", str(bad), "--number", "1"]) == 1
    assert "error:" in capsys.readouterr().err


# ============================================================== the independent checker
GRPO_NAMES = ["GRPO", "group relative policy optimization"]
ABOUT = "We propose a new GRPO variant. GRPO trains policies. GRPO needs groups. GRPO is stable."


def checker(phrases=GRPO_NAMES, min_mentions=4) -> RuleChecker:
    return RuleChecker(phrases, min_mentions=min_mentions)


def set_text(sheet: Path, **per_paper: dict[str, str]) -> None:
    edit(sheet, **per_paper)


def test_a_checker_that_agrees_changes_nothing_and_is_recorded(sheet: Path, profile: TopicProfile):
    labelled(sheet, profile)
    set_text(sheet, **{pid(n): {"abstract": ABOUT} for n in (1, 2, 5)})
    report = lb.run_triage(sheet, checker=checker(), audit_size=0)  # 1, 2, 5, 6 get compared
    rows = rows_by_id(sheet)

    assert rows[pid(1)]["state"] == "agreed" and rows[pid(1)]["checker"] == "relevant"
    assert rows[pid(2)]["checker"] == "relevant" and "introduces" in rows[pid(1)]["checker_note"]
    assert rows[pid(6)]["checker"] == "not-relevant"  # off_topic, and the text never names GRPO
    assert rows[pid(6)]["state"] == "agreed"
    assert (report.checker_compared, report.checker_disagreed) == (4, 0)
    assert report.checker_agreement == 1.0


def test_a_checker_disagreement_makes_a_confident_paper_uncertain_with_a_range(
    sheet: Path, profile: TopicProfile
):
    labelled(sheet, profile)
    # Paper 1 is labelled core but its text never names the topic; paper 6 is off_topic
    # but its text is clearly about GRPO.
    set_text(sheet, **{pid(6): {"abstract": ABOUT}})
    report = lb.run_triage(sheet, checker=checker(), audit_size=0)
    rows = rows_by_id(sheet)

    assert (report.checker_compared, report.checker_disagreed) == (4, 4)
    assert report.checker_agreement == 0.0
    assert rows[pid(1)]["state"] == "uncertain" and rows[pid(1)]["queue"] == "review"
    assert rows[pid(1)]["reasons"].startswith("independent checker says not-relevant")
    assert rows[pid(1)]["plausible"] == "core,mention"  # nearest role across the line
    assert rows[pid(6)]["plausible"] == "off_topic,applied"
    assert "Checker: not-relevant" in rows[pid(1)]["summary"]


def test_checker_flagged_papers_are_never_sampled_for_the_audit(sheet: Path, profile: TopicProfile):
    labelled(sheet, profile)
    set_text(sheet, **{pid(n): {"abstract": ABOUT} for n in (1, 2, 5, 6)})  # 6 will disagree
    lb.run_triage(sheet, checker=checker(), audit_size=10)
    picked = {p for p, r in rows_by_id(sheet).items() if r["audit_pick"] == "audit"}
    assert picked == {pid(1), pid(2)}


def test_without_a_checker_triage_is_unchanged(sheet: Path, profile: TopicProfile):
    labelled(sheet, profile)
    lb.run_triage(sheet, audit_size=0)
    rows = rows_by_id(sheet)
    assert {r["checker"] for r in rows.values()} == {""}
    assert rows[pid(1)]["state"] == "agreed"


def test_checker_uncertainty_flows_into_the_gold_file_as_a_range(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    labelled(sheet, profile)
    set_text(sheet, **{pid(6): {"abstract": ABOUT}})
    lb.run_triage(sheet, checker=checker(), audit_size=0)
    report, gold = build(sheet, profile, tmp_path)

    assert gold.plausible[pid(1)] == ["core", "mention"] and gold.plausible[pid(6)] == [
        "off_topic",
        "applied",
    ]
    assert (gold.resolved("low").grades()[pid(1)], gold.resolved("high").grades()[pid(1)]) == (0, 3)
    info = gold.labelling["checker"]
    assert info["name"] == "rule-based checker v1" and info["compared"] == 4
    assert info["disagreed"] == 4 and info["agreement"] == 0.0


def test_a_human_can_still_settle_a_checker_flagged_paper(
    sheet: Path, profile: TopicProfile, tmp_path: Path
):
    labelled(sheet, profile)
    lb.run_triage(sheet, checker=checker(), audit_size=0)
    edit(sheet, **{pid(1): {"my_decision": "decide", "my_role": "core", "my_subtopic": "algo"}})
    _, gold = build(sheet, profile, tmp_path)
    assert gold.roles[pid(1)] == "core" and gold.source(pid(1)) == "human"


def test_status_counts_checker_disagreements(sheet: Path, profile: TopicProfile):
    labelled(sheet, profile)
    lb.run_triage(sheet, checker=checker(), audit_size=0)
    assert lb.labelling_status(sheet)["checker_disagreed"] == 3


def test_the_triage_command_uses_the_topics_own_names_and_kind(
    sheet: Path, profile: TopicProfile, tmp_path: Path, capsys
):
    base = ["--labels-dir", str(sheet.parent), "--profiles-dir", str(tmp_path / "profiles")]
    for number in (1, 2):
        data = tmp_path / f"p{number}.json"
        data.write_text(json.dumps(pass_data(number)), encoding="utf-8")
        lb.main([*base, "pass", "grpo", str(data), "--number", str(number)])
    capsys.readouterr()
    assert lb.main([*base, "triage", "grpo", "--audit-size", "0"]) == 0
    out = capsys.readouterr().out
    assert "independent checker agrees on 1 of 4 papers (25%)" in out
    assert lb.main([*base, "triage", "grpo", "--audit-size", "0", "--no-checker"]) == 0
    assert "independent checker" not in capsys.readouterr().out
