"""The S3 equivalence gate (`eval/run_equivalence.py`) on synthetic run directories built in
`tmp_path`. Offline; no real run is read."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from eval.run_equivalence import (
    EquivalenceRefused,
    Expected,
    canonical_sets,
    compare_runs,
    load_expected,
    main,
)

J1 = "8a1b016610db4158a6e179f5fb0f8bcc"
J2 = "f818430482614ac7bba7cdf759384d75"
K1 = "0b5e3c7f1a2d4e6f8091a2b3c4d5e6f7"
K2 = "1c6f4d8a2b3e4f5a9102b3c4d5e6f708"
SHA = "655a41f625050829ac1fa96116946df72bbd775bfa260b521cd6fde7ea7470cf"
OTHER_SHA = "c5235920b898a9844acd4b8a3a20996c6f768b99de836476d96c92d8a8384071"


def dashed(h: str) -> str:
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


SCHEMA = [
    "create table alembic_version (version_num varchar(32) not null primary key)",
    "create table jobs (id char(32) not null primary key, status text, checkpoint json, "
    "started_at datetime, finished_at datetime, lease_expires_at datetime, created_at datetime, "
    "lease_owner varchar(64), attempts integer not null default 0)",
    "create table papers (id varchar primary key, title text, published_at datetime, "
    "source_hash char(64))",
    "create table authors (id integer primary key, name text)",
    "create table paper_embeddings (paper_id varchar primary key, vector blob)",
    "create table landscapes (id integer primary key, job_id char(32), generated_at datetime)",
    "create table themes (id integer primary key, landscape_id integer, title text)",
    "create table llm_calls (id integer primary key, job_id char(32), latency_ms integer, "
    "created_at datetime)",
]


def build(
    root: Path,
    *,
    ids: tuple[str, str] = (J1, J2),
    clock: str = "2026-11-17 10:00",
    latency: int = 5,
    seconds: float = 1.5,
    detail: str = "events {('label', 'transport'), ('overview', 'transport')}",
) -> Path:
    """A miniature Phase 6 run: one database, `result.json` and one landscape document."""
    root.mkdir(parents=True)
    a, b = ids
    con = sqlite3.connect(root / "1-a.db")
    for statement in SCHEMA:
        con.execute(statement)
    con.execute("insert into alembic_version values ('0005')")
    checkpoint = {
        "graph": {"source_job_id": dashed(a)},
        "map": {"inputs": {"label_prompt": ["label_v1", SHA]}},
    }
    for job, cp in ((a, None), (b, checkpoint)):
        con.execute(
            "insert into jobs values (?, 'complete', ?, ?, ?, ?, ?, NULL, 0)",
            (
                job,
                json.dumps(cp) if cp else None,
                f"{clock}:01.000000",
                f"{clock}:02.000000",
                f"{clock}:21.000000",
                f"{clock}:01.000000",
            ),
        )
    con.execute(
        "insert into papers values ('2401.00001', 'A paper', '2024-01-01 00:00:00.000000', ?)",
        (SHA,),
    )
    con.execute("insert into authors values (1, 'Ada Lovelace')")
    con.execute("insert into paper_embeddings values ('2401.00001', ?)", (b"\x01\x02\x03\x04",))
    con.execute("insert into landscapes values (1, ?, ?)", (b, f"{clock}:02.500000"))
    con.execute("insert into themes values (1, 1, 'Retrieval methods')")
    con.execute("insert into llm_calls values (1, ?, ?, ?)", (b, latency, f"{clock}:01.500000"))
    con.commit()
    con.close()
    result = {
        "system": {
            "recorded_at": f"{clock.replace(' ', 'T')}:30+00:00",
            "git": {"commit": "04cdcad", "tracked_changes": []},
            "prompts_sha256": {"label_v1": SHA},
        },
        "topics": [{"slug": "t", "seconds": seconds, "job": dashed(b)}],
        "planted": [{"case": "P9", "detail": detail}],
        "summary": {"latency_b0": {"n": 1, "p50": seconds, "p95": seconds}},
    }
    (root / "result.json").write_text(json.dumps(result, indent=1), "utf-8")
    out = root / "data-1-a" / "out"
    out.mkdir(parents=True)
    doc = {
        "generated_at": f"{clock.replace(' ', 'T')}:02+00:00",
        "job_id": dashed(b),
        "graph": {"meta": {"as_of": "2026-11-11T00:00:00+00:00", "alias_file_sha256": SHA}},
        "themes": [{"title": "Retrieval methods"}],
    }
    (out / "t.json").write_text(json.dumps(doc, indent=1), "utf-8")
    return root


def sql(run: Path, statement: str, args: tuple[Any, ...] = ()) -> None:
    con = sqlite3.connect(run / "1-a.db")
    con.execute(statement, args)
    con.commit()
    con.close()


def edit_json(run: Path, rel: str, fn: Callable[[Any], None]) -> None:
    path = run / rel
    doc = json.loads(path.read_text("utf-8"))
    fn(doc)
    path.write_text(json.dumps(doc, indent=1), "utf-8")


def flip(h: str) -> str:
    return h[:-1] + ("0" if h[-1] != "0" else "1")


def locations(report: dict[str, Any]) -> list[str]:
    return [d["location"] for d in report["unexplained"]]


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    return build(tmp_path / "ref"), build(tmp_path / "cand")


# --------------------------------------------------------------------------- passing pairs
def test_identical_runs_pass(pair: tuple[Path, Path]) -> None:
    report = compare_runs(*pair)
    assert report["passed"]
    assert report["unexplained_count"] == 0
    assert report["files_by_kind"] == {"sqlite": 1, "json": 2}
    assert report["jobs_condition"] == {"rows_checked": 2, "failures": 0, "passed": True}


def test_allowed_differences_pass(tmp_path: Path) -> None:
    """Another clock, other job ids (consistently), other latencies, other set order."""
    ref = build(tmp_path / "ref")
    cand = build(
        tmp_path / "cand",
        ids=(K1, K2),
        clock="2026-11-18 09:30",
        latency=7,
        seconds=2.25,
        detail="events {('overview', 'transport'), ('label', 'transport')}",
    )
    report = compare_runs(ref, cand)
    assert report["passed"], report["unexplained"]
    assert set(report["allowed_by_class"]) == {"ts", "uuid", "elapsed", "setorder"}
    assert report["uuids_remapped"] == 2


# ------------------------------------------------------------------------ mutation classes
def m_theme_title(run: Path) -> None:
    sql(run, "update themes set title = title || ' X'")


def m_job_ref(run: Path) -> None:
    sql(run, "update landscapes set job_id = ?", (J1,))


def m_prompt_hash(run: Path) -> None:
    con = sqlite3.connect(run / "1-a.db")
    (cp,) = con.execute("select checkpoint from jobs where id = ?", (J2,)).fetchone()
    doc = json.loads(cp)
    doc["map"]["inputs"]["label_prompt"][1] = flip(SHA)
    con.execute("update jobs set checkpoint = ? where id = ?", (json.dumps(doc), J2))
    con.commit()
    con.close()


def m_published(run: Path) -> None:
    sql(run, "update papers set published_at = '2019-01-01 00:00:00.000000'")


def m_embedding(run: Path) -> None:
    sql(run, "update paper_embeddings set vector = ?", (b"\x00\x02\x03\x04",))


def m_alias_sha(run: Path) -> None:
    edit_json(
        run,
        "data-1-a/out/t.json",
        lambda d: d["graph"]["meta"].update(alias_file_sha256=flip(SHA)),
    )


def m_as_of(run: Path) -> None:
    edit_json(
        run,
        "data-1-a/out/t.json",
        lambda d: d["graph"]["meta"].update(as_of="2020-01-01T00:00:00+00:00"),
    )


def m_new_index(run: Path) -> None:
    sql(run, "create index ix_extra on themes(title)")


def m_author(run: Path) -> None:
    sql(run, "update authors set name = name || ' x'")


MUTATIONS: dict[str, tuple[Callable[[Path], None], str]] = {
    "control: theme title": (m_theme_title, "1-a.db::themes.title[0]"),
    "landscapes.job_id points at another job": (m_job_ref, "1-a.db::*"),
    "prompt sha256 in checkpoint map.inputs": (
        m_prompt_hash,
        "1-a.db::jobs.checkpoint[1].map.inputs.label_prompt[1]",
    ),
    "published_at": (m_published, "1-a.db::papers.published_at[0]"),
    "embedding byte": (m_embedding, "1-a.db::paper_embeddings.vector[0]"),
    "out file alias_file_sha256": (
        m_alias_sha,
        "data-1-a/out/t.json::.graph.meta.alias_file_sha256",
    ),
    "out file graph.meta.as_of": (m_as_of, "data-1-a/out/t.json::.graph.meta.as_of"),
    "extra index": (m_new_index, "1-a.db::sqlite_master:index:ix_extra"),
    "author name": (m_author, "1-a.db::authors.name[0]"),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_each_mutation_is_caught(pair: tuple[Path, Path], name: str) -> None:
    mutate, where = MUTATIONS[name]
    mutate(pair[1])
    report = compare_runs(*pair)
    assert not report["passed"]
    assert any(Expected(where, "x").matches(loc) for loc in locations(report)), locations(report)


def test_moved_job_reference_is_a_uuid_conflict(pair: tuple[Path, Path]) -> None:
    m_job_ref(pair[1])
    report = compare_runs(*pair)
    assert any("uuid conflict" in d.get("detail", "") for d in report["unexplained"])


# ------------------------------------------------------------------------------- uuids
def test_inconsistent_uuid_remapping_fails(tmp_path: Path) -> None:
    ref = build(tmp_path / "ref")
    cand = build(tmp_path / "cand", ids=(K1, K2))
    # The landscape document now names the other job: K2 <-> J2 in the database, K1 here.
    edit_json(cand, "data-1-a/out/t.json", lambda d: d.update(job_id=dashed(K1)))
    report = compare_runs(ref, cand)
    assert not report["passed"]
    assert any("uuid conflict" in d.get("detail", "") for d in report["unexplained"])


def test_sha256_is_never_masked(pair: tuple[Path, Path]) -> None:
    sql(pair[1], "update papers set source_hash = ?", (OTHER_SHA,))
    report = compare_runs(*pair)
    assert locations(report) == ["1-a.db::papers.source_hash[0]"]
    assert report["uuid_pairs"] == 2  # only the two job ids, never a hash


# -------------------------------------------------------------------------- timestamps
def test_timestamps_masked_only_under_wall_clock_keys(pair: tuple[Path, Path]) -> None:
    ref, cand = pair
    sql(cand, "update jobs set finished_at = '2027-01-01 00:00:00.000000'")
    assert compare_runs(ref, cand)["passed"]
    # A timestamp inside a string under any other key is compared as written.
    edit_json(ref, "result.json", lambda d: d["planted"][0].update(detail="x 2026-01-01 10:00:00"))
    edit_json(cand, "result.json", lambda d: d["planted"][0].update(detail="x 2026-01-02 10:00:00"))
    report = compare_runs(ref, cand)
    assert locations(report) == ["result.json::.planted[0].detail"]


def test_wall_clock_key_holding_more_than_a_timestamp_is_real(pair: tuple[Path, Path]) -> None:
    ref, cand = pair
    edit_json(ref, "result.json", lambda d: d["system"].update(recorded_at="2026-11-17T10:00:00 a"))
    edit_json(
        cand, "result.json", lambda d: d["system"].update(recorded_at="2026-11-18T10:00:00 b")
    )
    assert locations(compare_runs(ref, cand)) == ["result.json::.system.recorded_at"]


def test_latency_count_is_not_elapsed_time(pair: tuple[Path, Path]) -> None:
    edit_json(pair[1], "result.json", lambda d: d["summary"]["latency_b0"].update(n=2))
    assert locations(compare_runs(*pair)) == ["result.json::.summary.latency_b0.n"]


# ------------------------------------------------------------------ files, tables, indexes
def test_extra_file_is_caught(pair: tuple[Path, Path]) -> None:
    (pair[1] / "notes.txt").write_text("x", "utf-8")
    (pair[0] / "data-1-a" / "out" / "gone.md").write_text("y", "utf-8")
    assert sorted(locations(compare_runs(*pair))) == [
        "data-1-a/out/gone.md::<only-in-reference>",
        "notes.txt::<only-in-candidate>",
    ]


def test_non_json_file_compared_by_bytes(pair: tuple[Path, Path]) -> None:
    (pair[0] / "log.txt").write_text("a", "utf-8")
    (pair[1] / "log.txt").write_text("b", "utf-8")
    assert locations(compare_runs(*pair)) == ["log.txt::<bytes>"]


def test_extra_table_is_caught(pair: tuple[Path, Path]) -> None:
    sql(pair[1], "create table extra (x integer)")
    assert locations(compare_runs(*pair)) == ["1-a.db::sqlite_master:table:extra"]


def test_extra_row_and_row_order_are_caught(pair: tuple[Path, Path]) -> None:
    sql(pair[1], "insert into authors values (2, 'Grace Hopper')")
    assert "1-a.db::authors#rows" in locations(compare_runs(*pair))


# ------------------------------------------------------------------------ jobs condition
@pytest.mark.parametrize(
    ("statement", "what"),
    [
        ("update jobs set lease_owner = 'worker-1'", "lease_owner"),
        ("update jobs set attempts = 1", "attempts"),
        ("update jobs set created_at = '2026-11-17 10:00:05.000000'", "created_at"),
    ],
)
def test_jobs_condition(tmp_path: Path, statement: str, what: str) -> None:
    ref, cand = build(tmp_path / "ref"), build(tmp_path / "cand")
    sql(ref, statement)  # the same values on both sides: no difference, only the condition
    sql(cand, statement)
    report = compare_runs(ref, cand)
    assert not report["passed"]
    assert report["jobs_condition"]["failures"] == 2
    assert locations(report) == [f"1-a.db::jobs-condition:{what}[{i}]" for i in (0, 1)]


def test_jobs_condition_checks_candidate_only(tmp_path: Path) -> None:
    ref, cand = build(tmp_path / "ref"), build(tmp_path / "cand")
    sql(ref, "update jobs set attempts = 1")
    report = compare_runs(ref, cand)
    assert report["jobs_condition"]["passed"]
    assert all("jobs-condition" not in loc for loc in locations(report))


def test_jobs_condition_needs_the_0005_columns(tmp_path: Path) -> None:
    ref, cand = build(tmp_path / "ref"), build(tmp_path / "cand")
    for run in (ref, cand):
        sql(run, "alter table jobs drop column lease_owner")
    assert locations(compare_runs(ref, cand)) == ["1-a.db::jobs-condition:missing-columns"]


# --------------------------------------------------------------------------- set literals
def test_nested_set_literals() -> None:
    a = "x {('a', (1, 2)), ('b', (3, 4))} y"
    assert canonical_sets(a) == canonical_sets("x {('b', (3, 4)), ('a', (1, 2))} y")
    # v4's regex kept only the inner tuples, so this changed outer element passed there.
    assert canonical_sets(a) != canonical_sets("x {('c', (1, 2)), ('b', (3, 4))} y")
    assert canonical_sets("{('a)', '}'), ('b', '{')}") == canonical_sets(
        "{('b', '{'), ('a)', '}')}"
    )
    assert canonical_sets("{(1, {3, 2}), (0, {5, 4})}") == canonical_sets(
        "{(0, {4, 5}), (1, {2, 3})}"
    )
    assert canonical_sets("{1: 'a', 2: 'b'}") != canonical_sets("{2: 'b', 1: 'a'}")


def test_set_literal_with_changed_element_is_caught(pair: tuple[Path, Path]) -> None:
    ref, cand = pair
    edit_json(ref, "result.json", lambda d: d["planted"][0].update(detail="{(('a', 1), 'b')}"))
    edit_json(cand, "result.json", lambda d: d["planted"][0].update(detail="{(('z', 1), 'b')}"))
    assert locations(compare_runs(ref, cand)) == ["result.json::.planted[0].detail"]


def test_dict_literal_order_is_not_allowed(pair: tuple[Path, Path]) -> None:
    ref, cand = pair
    edit_json(ref, "result.json", lambda d: d["planted"][0].update(detail="{1: 'a', 2: 'b'}"))
    edit_json(cand, "result.json", lambda d: d["planted"][0].update(detail="{2: 'b', 1: 'a'}"))
    assert locations(compare_runs(ref, cand)) == ["result.json::.planted[0].detail"]


# ------------------------------------------------------------------- expected differences
def test_expected_difference_is_honoured_and_reported(pair: tuple[Path, Path]) -> None:
    edit_json(pair[1], "result.json", lambda d: d["system"]["git"].update(commit="abc1234"))
    plain = compare_runs(*pair)
    assert locations(plain) == ["result.json::.system.git.commit"]
    expected = [
        Expected("result.json::.system.git.*", "provenance of the code"),
        Expected("*.db::themes.title[0]", "never matches here"),
    ]
    report = compare_runs(*pair, expected)
    assert report["passed"]
    assert report["differences_total"] == 1
    assert report["expected"] == [
        {
            "pattern": "result.json::.system.git.*",
            "reason": "provenance of the code",
            "matches": 1,
            "matched": ["result.json::.system.git.commit"],
        },
        {
            "pattern": "*.db::themes.title[0]",
            "reason": "never matches here",
            "matches": 0,
            "matched": [],
        },
    ]


def test_pattern_brackets_are_literal() -> None:
    entry = Expected("1-a.db::themes.title[0]", "r")
    assert entry.matches("1-a.db::themes.title[0]")
    assert not entry.matches("1-a.db::themes.title0")


def test_load_expected(tmp_path: Path) -> None:
    good = tmp_path / "good.yaml"
    good.write_text("note: n\nexpected:\n  - pattern: 'a::*'\n    reason: because\n", "utf-8")
    assert [(e.pattern, e.reason) for e in load_expected(good)] == [("a::*", "because")]
    assert load_expected(None) == []
    bad = tmp_path / "bad.yaml"
    bad.write_text("expected:\n  - pattern: 'a::*'\n", "utf-8")
    with pytest.raises(EquivalenceRefused):
        load_expected(bad)
    blank = tmp_path / "blank.yaml"
    blank.write_text("expected:\n  - pattern: 'a::*'\n    reason: '  '\n", "utf-8")
    with pytest.raises(EquivalenceRefused):
        load_expected(blank)


# ----------------------------------------------------------------------------------- CLI
def test_cli_plans_without_yes(pair: tuple[Path, Path], tmp_path: Path) -> None:
    root = tmp_path / "eval"
    out = root / "r.json"
    assert main([str(pair[0]), str(pair[1]), "--out", str(out)], eval_root=root) == 2
    assert not out.exists()


def test_cli_writes_report_and_exit_codes(pair: tuple[Path, Path], tmp_path: Path) -> None:
    root = tmp_path / "eval"
    args = [str(pair[0]), str(pair[1]), "--yes", "--out"]
    assert main([*args, str(root / "ok.json")], eval_root=root) == 0
    report = json.loads((root / "ok.json").read_text("utf-8"))
    assert report["passed"] and len(report["system"]["tool_sha256"]) == 64
    assert main([*args, str(root / "ok.json")], eval_root=root) == 2  # never overwritten
    assert main([*args, str(tmp_path / "outside.json")], eval_root=root) == 2
    assert not (tmp_path / "outside.json").exists()
    m_author(pair[1])
    assert main([*args, str(root / "fail.json")], eval_root=root) == 1
    assert not json.loads((root / "fail.json").read_text("utf-8"))["passed"]


def test_cli_expected_file(pair: tuple[Path, Path], tmp_path: Path) -> None:
    m_author(pair[1])
    listed = tmp_path / "expected.yaml"
    listed.write_text("expected:\n  - pattern: '*::authors.name[0]'\n    reason: test\n", "utf-8")
    root = tmp_path / "eval"
    argv = [str(pair[0]), str(pair[1]), "--yes", "--expected", str(listed), "--out"]
    assert main([*argv, str(root / "r.json")], eval_root=root) == 0
