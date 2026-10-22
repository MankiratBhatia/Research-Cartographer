from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml
from eval import label_review as lr
from eval import run_eval
from eval.pools import EvalDataError, freeze_pool, load_gold, save_pool
from sqlalchemy.orm import Session

from app.ml.embedder import Embedder
from tests.test_embedder import FakeBackend
from tests.test_rank_pipeline import GRPO_QUERIES, seed_topic

VOCAB = ["algo", "theory"]


@pytest.fixture
def review(db_session: Session, tmp_path: Path) -> tuple[Path, lr.Meta, Path]:
    """A review sheet for a 5-paper topic. Returns (csv path, meta, review dir)."""
    seed_topic(db_session, "GRPO", 5, GRPO_QUERIES)
    csv_file, count = lr.init_review(
        db_session, "GRPO", tmp_path, must_include=["2401.00001"], subtopic_vocab=VOCAB
    )
    assert count == 5
    return csv_file, lr.read_meta(lr.meta_path("grpo", tmp_path)), tmp_path


def suggestions(grade: int = 2, tag: str | None = "algo") -> dict:
    return {
        f"2401.{n:05d}": {"grade": grade, "subtopic": tag, "reason": f"reason {n}"}
        for n in range(1, 6)
    }


def approve(csv_file: Path, *ids: str, **edits: dict[str, str]) -> None:
    rows = lr.read_sheet(csv_file)
    for row in rows:
        pid = lr._bare_id(row["paper_id"])
        if pid in ids or not ids:
            row["status"] = "approved"
            row.update(edits.get(pid, {}))
    lr.write_sheet(csv_file, rows)


# ================================================================== init
def test_init_writes_a_sheet_with_every_paper_and_empty_decision_columns(review):
    csv_file, meta, _ = review
    rows = lr.read_sheet(csv_file)

    assert [r["paper_id"] for r in rows] == [f"arXiv:2401.{n:05d}" for n in range(1, 6)]
    first = rows[0]
    assert first["arxiv_url"] == "https://arxiv.org/abs/2401.00001"
    assert first["title"] == "Paper number 1" and first["abstract"] == "Abstract of paper 1."
    assert first["published"] == "2024-01-02"
    for column in lr.COLUMNS[5:]:
        assert {r[column] for r in rows} == {""}  # no suggestion, no decision, not approved
    assert meta.must_include == ["2401.00001"] and meta.subtopic_vocab == VOCAB


def test_init_refuses_to_overwrite_and_validates_its_inputs(
    db_session: Session, tmp_path: Path, review
):
    with pytest.raises(EvalDataError, match="already exists"):
        lr.init_review(db_session, "GRPO", review[2])
    with pytest.raises(EvalDataError, match="not in the grpo pool"):
        lr.init_review(db_session, "GRPO", tmp_path / "other", must_include=["9999.99999"])
    with pytest.raises(EvalDataError, match="unique"):
        lr.init_review(db_session, "GRPO", tmp_path / "dup", subtopic_vocab=["a", "a"])


def test_paper_ids_survive_a_spreadsheet_round_trip_as_text(review):
    csv_file, _, _ = review
    raw = csv_file.read_text(encoding="utf-8-sig")
    assert "arXiv:2401.00001" in raw  # a non-numeric cell, so Excel cannot turn it into 2401.1
    assert lr._bare_id("arXiv:2410.10000") == "2410.10000" == lr._bare_id("2410.10000")


def test_sheets_saved_with_semicolons_still_load(review, tmp_path: Path):
    csv_file, _, _ = review
    text = csv_file.read_text(encoding="utf-8-sig")
    semi = tmp_path / "semi.csv"
    rows = lr.read_sheet(csv_file)
    import csv as csvmod

    with semi.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csvmod.DictWriter(handle, fieldnames=lr.COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    assert lr.read_sheet(semi) == rows and "," in text


def test_a_sheet_missing_columns_is_rejected(tmp_path: Path):
    bad = tmp_path / "bad.csv"
    bad.write_text("paper_id,title\narXiv:1,x\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="missing columns"):
        lr.read_sheet(bad)


# ================================================================ suggest
def test_suggestions_fill_only_the_ai_columns(review):
    csv_file, meta, _ = review
    report = lr.merge_suggestions(csv_file, meta, suggestions(grade=3, tag="theory"))

    assert (report.applied, report.skipped_approved, report.missing) == (5, [], [])
    for row in lr.read_sheet(csv_file):
        assert (row["ai_grade"], row["ai_subtopic"]) == ("3", "theory")
        assert row["ai_reason"].startswith("reason")
        assert (row["my_grade"], row["my_subtopic"], row["status"]) == ("", "", "")


def test_merging_never_changes_human_columns_or_approved_rows(review):
    csv_file, meta, _ = review
    lr.merge_suggestions(csv_file, meta, suggestions(grade=2))
    approve(csv_file, "2401.00002", **{"2401.00002": {"my_grade": "3", "my_subtopic": "theory"}})

    report = lr.merge_suggestions(csv_file, meta, suggestions(grade=0, tag=None))

    assert report.skipped_approved == ["2401.00002"] and report.applied == 4
    rows = {lr._bare_id(r["paper_id"]): r for r in lr.read_sheet(csv_file)}
    assert (rows["2401.00002"]["ai_grade"], rows["2401.00002"]["my_grade"]) == ("2", "3")
    assert rows["2401.00002"]["status"] == "approved"
    assert rows["2401.00001"]["ai_grade"] == "0" and rows["2401.00001"]["status"] == ""


def test_partial_suggestions_report_which_papers_are_missing(review):
    csv_file, meta, _ = review
    partial = {k: v for k, v in suggestions().items() if k != "2401.00004"}
    assert lr.merge_suggestions(csv_file, meta, partial).missing == ["2401.00004"]


def test_invalid_suggestions_are_rejected_together_and_nothing_is_written(review):
    csv_file, meta, _ = review
    before = csv_file.read_bytes()
    bad = {
        "2401.00001": {"grade": 7, "subtopic": "algo", "reason": "x"},
        "2401.00002": {"grade": 2, "subtopic": "nope", "reason": "x"},
        "2401.00003": {"grade": 2, "subtopic": None, "reason": "x"},
        "2401.00004": {"grade": 2, "subtopic": "algo", "reason": ""},
        "2401.00005": {"grade": 2, "subtopic": "algo", "reason": "r" * 400},
        "9999.99999": {"grade": 1, "subtopic": "algo", "reason": "x"},
    }
    with pytest.raises(EvalDataError) as excinfo:
        lr.merge_suggestions(csv_file, meta, bad)
    message = str(excinfo.value)
    for fragment in (
        "grade 7",
        "'nope'",
        "needs a subtopic",
        "reason is required",
        "longer than",
        "9999.99999: not in the pool",
    ):
        assert fragment in message
    assert csv_file.read_bytes() == before


def test_suggestion_ids_may_carry_the_arxiv_prefix_and_off_topic_needs_no_subtopic(review):
    csv_file, meta, _ = review
    lr.merge_suggestions(
        csv_file, meta, {"arXiv:2401.00001": {"grade": 0, "subtopic": None, "reason": "off topic"}}
    )
    assert lr.read_sheet(csv_file)[0]["ai_grade"] == "0"


# ================================================================== status
def test_status_counts_suggestions_edits_and_approvals(review):
    csv_file, meta, _ = review
    lr.merge_suggestions(csv_file, meta, suggestions())
    approve(csv_file, "2401.00001", "2401.00002", **{"2401.00002": {"my_grade": "3"}})

    assert lr.review_status(csv_file) == {
        "papers": 5,
        "with_suggestion": 5,
        "approved": 2,
        "approved_with_edits": 1,
        "pending": 3,
    }


# ================================================================== import
def test_unapproved_ai_suggestions_are_never_used(review):
    csv_file, meta, tmp = review
    lr.merge_suggestions(csv_file, meta, suggestions(grade=3))
    approve(csv_file, "2401.00001")

    report = lr.import_labels(csv_file, meta, tmp / "gold.yaml")
    gold = load_gold(tmp / "gold.yaml")

    assert (report.approved, report.pending, report.complete) == (1, 4, False)
    assert gold.grades() == {"2401.00001": 3}  # the other four suggestions were ignored
    assert gold.unlabelled([f"2401.{n:05d}" for n in range(1, 6)]) == [
        f"2401.{n:05d}" for n in range(2, 6)
    ]


def test_approving_as_is_uses_the_suggestion_and_editing_overrides_it(review):
    csv_file, meta, tmp = review
    lr.merge_suggestions(csv_file, meta, suggestions(grade=2, tag="algo"))
    approve(
        csv_file,
        **{
            "2401.00003": {"my_grade": "3", "my_subtopic": "theory"},
            "2401.00004": {"my_grade": "0"},
        },
    )

    report = lr.import_labels(csv_file, meta, tmp / "gold.yaml")
    gold = load_gold(tmp / "gold.yaml")

    assert report.complete and report.approved == 5
    assert gold.grades() == {
        "2401.00001": 2,
        "2401.00002": 2,
        "2401.00003": 3,
        "2401.00004": 0,
        "2401.00005": 2,
    }
    assert gold.subtopics["2401.00003"] == "theory" and gold.subtopics["2401.00001"] == "algo"
    assert gold.must_include == ["2401.00001"] and gold.subtopic_vocab == VOCAB


def test_grades_typed_as_floats_by_a_spreadsheet_are_accepted(review):
    csv_file, meta, tmp = review
    lr.merge_suggestions(csv_file, meta, suggestions())
    approve(csv_file, **{"2401.00001": {"my_grade": "3.0"}})
    lr.import_labels(csv_file, meta, tmp / "gold.yaml")
    assert load_gold(tmp / "gold.yaml").grades()["2401.00001"] == 3


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        ({"my_grade": "9"}, "must be one of"),
        ({"my_grade": "two"}, "not a number"),
        ({"my_subtopic": "nonsense"}, "not in the vocabulary"),
    ],
)
def test_import_reports_bad_approved_rows_and_writes_nothing(review, edit, expected):
    csv_file, meta, tmp = review
    lr.merge_suggestions(csv_file, meta, suggestions())
    approve(csv_file, "2401.00001", **{"2401.00001": edit})
    with pytest.raises(EvalDataError, match=expected):
        lr.import_labels(csv_file, meta, tmp / "gold.yaml")
    assert not (tmp / "gold.yaml").exists()


def test_approving_a_row_with_no_grade_or_no_subtopic_is_an_error(review):
    csv_file, meta, tmp = review
    approve(csv_file, "2401.00001")  # approved without any suggestion or edit
    with pytest.raises(EvalDataError, match="no grade"):
        lr.import_labels(csv_file, meta, tmp / "gold.yaml")

    approve(csv_file, "2401.00001", **{"2401.00001": {"my_grade": "2"}})
    with pytest.raises(EvalDataError, match="no subtopic"):
        lr.import_labels(csv_file, meta, tmp / "gold.yaml")


def test_import_refuses_to_overwrite_hand_made_gold_but_updates_its_own_file(review):
    csv_file, meta, tmp = review
    lr.merge_suggestions(csv_file, meta, suggestions())
    approve(csv_file, "2401.00001")
    hand_made = tmp / "gold.yaml"
    hand_made.write_text("topic: mine\nrelevance: {}\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="not generated by this tool"):
        lr.import_labels(csv_file, meta, hand_made)
    assert hand_made.read_text() == "topic: mine\nrelevance: {}\n"

    hand_made.unlink()
    lr.import_labels(csv_file, meta, hand_made)
    approve(csv_file, "2401.00002")
    assert lr.import_labels(csv_file, meta, hand_made).approved == 2  # regenerated in place


def test_must_include_ids_must_be_in_the_sheet(review):
    csv_file, meta, tmp = review
    wrong = lr.Meta(meta.topic, ["9999.99999"], meta.subtopic_vocab)
    with pytest.raises(EvalDataError, match="must-include ids not in the sheet"):
        lr.import_labels(csv_file, wrong, tmp / "gold.yaml")


def test_ids_with_trailing_zeros_are_quoted_so_they_survive_yaml(review):
    csv_file, meta, tmp = review
    rows = lr.read_sheet(csv_file)
    rows[0]["paper_id"] = "arXiv:2410.10000"
    for row in rows:
        row.update(status="approved", my_grade="2", my_subtopic="algo")
    lr.write_sheet(csv_file, rows)
    odd = lr.Meta(meta.topic, ["2410.10000"], meta.subtopic_vocab)

    lr.import_labels(csv_file, odd, tmp / "gold.yaml")

    gold = load_gold(tmp / "gold.yaml")
    assert "2410.10000" in gold.relevance and gold.must_include == ["2410.10000"]


def test_unquoted_float_ids_in_a_gold_file_are_rejected_not_silently_mangled(tmp_path: Path):
    path = tmp_path / "g.yaml"
    path.write_text("must_include: [2410.10000]\npapers: {}\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="must be quoted"):
        load_gold(path)
    path.write_text("papers:\n  2410.10000: {grade: 2, subtopic: null}\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="must be quoted"):
        load_gold(path)


# ===================================================================== CLI
def test_cli_suggest_status_and_import_round_trip(review, capsys):
    csv_file, meta, tmp = review
    suggestion_file = tmp / "s.json"
    suggestion_file.write_text(json.dumps(suggestions()), encoding="utf-8")
    base = ["--review-dir", str(tmp)]

    assert lr.main([*base, "suggest", "grpo", str(suggestion_file)]) == 0
    assert "merged 5 suggestions" in capsys.readouterr().out
    assert lr.main([*base, "status", "grpo"]) == 0
    assert re.search(r"approved:\s+0", capsys.readouterr().out)
    approve(csv_file)
    assert lr.main([*base, "import", "grpo", "--gold-dir", str(tmp / "gold")]) == 0
    assert "5 human labels" in capsys.readouterr().out
    assert (tmp / "gold" / "grpo.yaml").exists()


def test_cli_reports_errors_without_a_traceback(review, capsys):
    _, _, tmp = review
    bad = tmp / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert lr.main(["--review-dir", str(tmp), "suggest", "grpo", str(bad)]) == 1
    assert lr.main(["--review-dir", str(tmp), "status", "missing-topic"]) == 1
    assert "error:" in capsys.readouterr().err


# ============================================ whole workflow into the evaluation
def test_approved_labels_flow_through_to_the_four_variant_report(
    db_session: Session, review, tmp_path: Path
):
    csv_file, meta, review_dir = review
    lr.merge_suggestions(csv_file, meta, suggestions(grade=2, tag="algo"))
    approve(csv_file, **{"2401.00002": {"my_grade": "3", "my_subtopic": "theory"}})
    gold_dir, pools_dir = tmp_path / "gold", tmp_path / "pools"
    lr.import_labels(csv_file, meta, gold_dir / "grpo.yaml")
    embedder = Embedder("BAAI/bge-small-en-v1.5", backend=FakeBackend())
    save_pool(freeze_pool(db_session, "GRPO", embedder), pools_dir)

    report_path = tmp_path / "out" / "report.json"
    code = run_eval.main(
        ["--pools-dir", str(pools_dir), "--gold-dir", str(gold_dir), "--report", str(report_path)]
    )

    assert code == 0
    report = json.loads(report_path.read_text())
    fix = report["fix_comparison"]
    assert fix["variants"] == ["current", "foundations", "centred_mmr", "both"]
    assert set(fix["mean"]["current"]) >= {
        "ndcg@20",
        "precision@40",
        "subtopic_coverage@40",
        "foundational_recall@40",
    }
    assert set(fix["per_topic"]["grpo"]["current"]["must_include_ranks"]) == {"2401.00001"}
    assert yaml.safe_load((gold_dir / "grpo.yaml").read_text())["must_include"] == ["2401.00001"]


def test_unapproved_labels_leave_the_topic_out_of_the_evaluation(
    db_session: Session, review, tmp_path: Path
):
    csv_file, meta, _ = review
    lr.merge_suggestions(csv_file, meta, suggestions())
    approve(csv_file, "2401.00001")  # four rows still unapproved
    gold_dir, pools_dir = tmp_path / "gold", tmp_path / "pools"
    lr.import_labels(csv_file, meta, gold_dir / "grpo.yaml")
    embedder = Embedder("BAAI/bge-small-en-v1.5", backend=FakeBackend())
    save_pool(freeze_pool(db_session, "GRPO", embedder), pools_dir)

    topics, skipped = run_eval.load_topics(pools_dir, gold_dir)

    assert topics == {} and "4 of 5 papers not graded" in skipped["grpo"]


# ================================================== CSV robustness (regression)
NASTY = [
    'Uses "quoted" words, commas; semicolons\tand tabs',
    'Triple """near-misses""" and a trailing quote"',
    "Line one\nline two\r\nline three",
    "Unicode: naïve – “smart quotes” – 日本語 –   line separator",
    "= leading equals, +plus, @at",
    "",
]


def nasty_rows() -> list[dict[str, str]]:
    return [
        {
            **dict.fromkeys(lr.COLUMNS, ""),
            "paper_id": f"arXiv:2401.{n:05d}",
            "title": f"Title {n}",
            "abstract": text,
            "ai_reason": text,
        }
        for n, text in enumerate(NASTY, start=1)
    ]


def test_sheet_round_trips_text_with_quotes_commas_newlines_and_unicode(tmp_path: Path):
    path = tmp_path / "s.csv"
    rows = nasty_rows()
    lr.write_sheet(path, rows)
    assert lr.read_sheet(path) == rows


def test_semicolon_sheets_with_quotes_round_trip_too(tmp_path: Path):
    import csv as csvmod

    path = tmp_path / "semi.csv"
    rows = nasty_rows()
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csvmod.DictWriter(handle, fieldnames=lr.COLUMNS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    assert lr.read_sheet(path) == rows


def test_merging_suggestions_does_not_alter_abstracts_or_your_columns(review):
    csv_file, meta, _ = review
    rows = lr.read_sheet(csv_file)
    rows[0]["abstract"] = 'He said """hello""", then left; "quoted, text"'
    rows[1]["my_grade"], rows[1]["status"] = "3", "approved"
    lr.write_sheet(csv_file, rows)

    lr.merge_suggestions(csv_file, meta, suggestions())

    after = lr.read_sheet(csv_file)
    assert after[0]["abstract"] == rows[0]["abstract"]
    for before, now in zip(rows, after, strict=True):
        for column in ("paper_id", "title", "abstract", "my_grade", "my_subtopic", "status"):
            assert now[column] == before[column]


def test_a_damaged_sheet_with_extra_fields_is_refused(tmp_path: Path):
    path = tmp_path / "bad.csv"
    header = ",".join(lr.COLUMNS)
    path.write_text(
        f"{header}\n" + ",".join(["x"] * (len(lr.COLUMNS) + 2)) + "\n", encoding="utf-8"
    )
    with pytest.raises(EvalDataError, match="malformed"):
        lr.read_sheet(path)


# ================================================================ second pass + focus
def pass_two(grades: dict[str, tuple[int, str | None]]) -> dict:
    return {pid: {"grade": g, "subtopic": tag} for pid, (g, tag) in grades.items()}


def prepared(review, *, first=None, second=None):
    """Sheet with both AI passes filled in. By default the passes agree everywhere."""
    csv_file, meta, tmp = review
    base = {f"2401.{n:05d}": (2, "algo") for n in range(1, 6)}
    first_labels = {**base, **(first or {})}
    second_labels = {**first_labels, **(second or {})}
    lr.merge_suggestions(
        csv_file,
        meta,
        {pid: {"grade": g, "subtopic": t, "reason": "r"} for pid, (g, t) in first_labels.items()},
    )
    lr.merge_second_pass(csv_file, meta, pass_two(second_labels))
    return csv_file, meta, tmp


def focus_of(csv_file: Path) -> dict[str, str]:
    return {lr._bare_id(r["paper_id"]): r["focus"] for r in lr.read_sheet(csv_file)}


def test_second_pass_fills_only_the_ai2_columns(review):
    csv_file, meta, _ = review
    lr.merge_suggestions(csv_file, meta, suggestions())
    approve(csv_file, "2401.00001")
    before = lr.read_sheet(csv_file)

    count = lr.merge_second_pass(csv_file, meta, pass_two({"2401.00002": (3, "theory")}))

    assert count == 1
    after = lr.read_sheet(csv_file)
    assert (after[1]["ai2_grade"], after[1]["ai2_subtopic"]) == ("3", "theory")
    for b, a in zip(before, after, strict=True):
        for column in lr.COLUMNS[:11]:
            assert a[column] == b[column]


def test_second_pass_needs_no_reason_but_validates_grades_and_tags(review):
    csv_file, meta, _ = review
    with pytest.raises(EvalDataError, match="grade 9"):
        lr.merge_second_pass(csv_file, meta, pass_two({"2401.00001": (9, "algo")}))
    with pytest.raises(EvalDataError, match="'nope'"):
        lr.merge_second_pass(csv_file, meta, pass_two({"2401.00001": (2, "nope")}))


def test_sheets_made_before_the_new_columns_still_load(tmp_path: Path):
    old = tmp_path / "old.csv"
    old.write_text(",".join(lr.COLUMNS[:11]) + "\narXiv:1,u,d,t,a,,,,,,\n", encoding="utf-8")
    row = lr.read_sheet(old)[0]
    assert (row["ai2_grade"], row["focus"]) == ("", "")


def test_focus_marks_top_40_extremes_and_disagreements_for_review(review):
    first = {"2401.00001": (3, "algo"), "2401.00002": (0, None)}
    second = {"2401.00003": (1, "algo"), "2401.00004": (2, "theory")}  # grade / subtopic differ
    csv_file, _, _ = prepared(review, first=first, second=second)

    report = lr.assign_focus(csv_file, {"2401.00005"}, audit_size=0)

    assert focus_of(csv_file) == dict.fromkeys(focus_of(csv_file), lr.FOCUS_REVIEW)
    assert report.reasons == {
        "grade 0 or 3": 2,
        "AI passes disagree": 2,
        "in a variant's top 40": 1,
    }


def test_focus_samples_the_audit_from_the_rest_reproducibly(review):
    csv_file, _, _ = prepared(review)
    lr.assign_focus(csv_file, {"2401.00001"}, audit_size=2, seed=7)
    first = focus_of(csv_file)

    assert list(first.values()).count(lr.FOCUS_REVIEW) == 1
    assert list(first.values()).count(lr.FOCUS_AUDIT) == 2
    assert list(first.values()).count(lr.FOCUS_OTHER) == 2
    assert first["2401.00001"] == lr.FOCUS_REVIEW  # never sampled for audit

    lr.assign_focus(csv_file, {"2401.00001"}, audit_size=2, seed=7)
    assert focus_of(csv_file) == first  # same seed, same sample


def test_focus_needs_both_passes_and_refuses_once_review_has_started(review):
    csv_file, meta, _ = review
    lr.merge_suggestions(csv_file, meta, suggestions())
    with pytest.raises(EvalDataError, match="second-pass"):
        lr.assign_focus(csv_file, set())

    csv_file, _, _ = prepared(review)
    approve(csv_file, "2401.00001")
    with pytest.raises(EvalDataError, match="already started"):
        lr.assign_focus(csv_file, set())
    lr.assign_focus(csv_file, set(), force=True)  # explicit override only


def test_status_shows_focus_groups_after_assignment(review):
    csv_file, _, _ = prepared(review)
    lr.assign_focus(csv_file, {"2401.00001"}, audit_size=2, seed=1)
    status = lr.review_status(csv_file)
    assert (status["must-review"], status["audit-sample"], status["other"]) == (1, 2, 2)
    assert status["audit_corrections"] == 0


# ======================================================================== audit
def audit_rows(*, reviewed: int, corrected: int = 0, grade_edit: bool = True) -> list[dict]:
    rows = []
    for n in range(4):
        row = dict.fromkeys(lr.COLUMNS, "")
        row.update(paper_id=f"arXiv:{n}", focus=lr.FOCUS_AUDIT, ai_grade="2", ai_subtopic="algo")
        if n < reviewed:
            row["status"] = "approved"
        if n < corrected:
            row.update(my_grade="1") if grade_edit else row.update(my_subtopic="theory")
        rows.append(row)
    return rows


def test_audit_passes_only_when_every_sample_row_was_reviewed_with_few_corrections():
    assert lr.audit_result(audit_rows(reviewed=4), 1).passed
    assert lr.audit_result(audit_rows(reviewed=4, corrected=1), 1).passed
    assert not lr.audit_result(audit_rows(reviewed=4, corrected=2), 1).passed
    partial = lr.audit_result(audit_rows(reviewed=3), 1)
    assert not partial.passed and "3/4" in partial.detail
    assert not lr.audit_result([], 1).passed  # no sample, nothing was checked


def test_a_subtopic_change_counts_only_for_papers_graded_two_or_three():
    assert (
        lr.audit_result(audit_rows(reviewed=4, corrected=2, grade_edit=False), 1).disagreements == 2
    )
    low = audit_rows(reviewed=4, corrected=2, grade_edit=False)
    for row in low:
        row["ai_grade"] = "1"
    assert lr.audit_result(low, 1).disagreements == 0


# ====================================================== import with --accept-audited
def audited_sheet(review, *, corrections: int = 0):
    """5 papers: 1 must-review, 2 audit-sample, 2 other. Review + audit approved."""
    csv_file, meta, tmp = prepared(review)
    lr.assign_focus(csv_file, {"2401.00001"}, audit_size=2, seed=3)
    focus = focus_of(csv_file)
    done = [p for p, f in focus.items() if f in (lr.FOCUS_REVIEW, lr.FOCUS_AUDIT)]
    audit_ids = [p for p, f in focus.items() if f == lr.FOCUS_AUDIT]
    edits = {pid: {"my_grade": "1"} for pid in audit_ids[:corrections]}
    approve(csv_file, *done, **edits)
    return csv_file, meta, tmp, focus


def test_accepting_audited_labels_records_their_source_and_the_audit(review):
    csv_file, meta, tmp, focus = audited_sheet(review)

    report = lr.import_labels(csv_file, meta, tmp / "g.yaml", accept_audited=True)
    gold = load_gold(tmp / "g.yaml")

    assert (report.approved, report.ai_audited, report.complete) == (3, 2, True)
    assert gold.provenance() == {"human": 3, "ai-audited": 2, "evidence-verified": 0}
    for pid, group in focus.items():
        assert gold.source(pid) == ("ai-audited" if group == lr.FOCUS_OTHER else "human")
    assert gold.audit == {"sample": 2, "reviewed": 2, "corrections": 0, "max_corrections": 1}
    assert gold.unlabelled(list(focus)) == []


def test_too_many_audit_corrections_blocks_the_shortcut_and_names_the_reason(review):
    csv_file, meta, tmp, _ = audited_sheet(review, corrections=2)
    with pytest.raises(EvalDataError, match="audit has not passed.*2 corrected"):
        lr.import_labels(csv_file, meta, tmp / "g.yaml", accept_audited=True)
    assert not (tmp / "g.yaml").exists()
    lr.import_labels(csv_file, meta, tmp / "g.yaml", accept_audited=True, max_audit_disagreements=2)


def test_an_unfinished_audit_blocks_the_shortcut(review):
    csv_file, meta, tmp = prepared(review)
    lr.assign_focus(csv_file, set(), audit_size=2, seed=3)
    with pytest.raises(EvalDataError, match="0/2 audit rows reviewed"):
        lr.import_labels(csv_file, meta, tmp / "g.yaml", accept_audited=True)


def test_accept_audited_needs_focus_to_have_run(review):
    (
        csv_file,
        meta,
        tmp,
    ) = prepared(review)
    with pytest.raises(EvalDataError, match="run `focus`"):
        lr.import_labels(csv_file, meta, tmp / "g.yaml", accept_audited=True)


def test_without_the_flag_unreviewed_rows_stay_ungraded_even_after_an_audit(review):
    csv_file, meta, tmp, focus = audited_sheet(review)
    report = lr.import_labels(csv_file, meta, tmp / "g.yaml")
    gold = load_gold(tmp / "g.yaml")
    assert (report.approved, report.ai_audited, report.complete) == (3, 0, False)
    others = [p for p, f in focus.items() if f == lr.FOCUS_OTHER]
    assert gold.unlabelled(list(focus)) == others


def test_an_unreviewed_must_review_row_is_never_filled_from_the_ai(review):
    csv_file, meta, tmp = prepared(review)
    lr.assign_focus(csv_file, {"2401.00001"}, audit_size=4, seed=3)  # 1 review + 4 audit
    audit_ids = [p for p, f in focus_of(csv_file).items() if f == lr.FOCUS_AUDIT]
    approve(csv_file, *audit_ids)  # the audit is reviewed, but the must-review row is not

    report = lr.import_labels(csv_file, meta, tmp / "g.yaml", accept_audited=True)

    assert (report.complete, report.pending) == (False, 1)
    assert "2401.00001" in load_gold(tmp / "g.yaml").unlabelled(
        [f"2401.{n:05d}" for n in range(1, 6)]
    )


def test_changed_suggestions_after_focus_are_caught_at_import(review):
    csv_file, meta, tmp, focus = audited_sheet(review)
    other = next(p for p, f in focus.items() if f == lr.FOCUS_OTHER)
    rows = lr.read_sheet(csv_file)
    for row in rows:
        if lr._bare_id(row["paper_id"]) == other:
            row["ai_grade"] = "0"  # the first pass changed after the AI passes were compared
    lr.write_sheet(csv_file, rows)
    with pytest.raises(EvalDataError, match="AI passes differ now"):
        lr.import_labels(csv_file, meta, tmp / "g.yaml", accept_audited=True)


def test_gold_sources_are_validated(tmp_path: Path):
    path = tmp_path / "g.yaml"
    path.write_text('papers:\n  "1": {grade: 2, subtopic: null, source: robot}\n', encoding="utf-8")
    with pytest.raises(EvalDataError, match="source"):
        load_gold(path)
