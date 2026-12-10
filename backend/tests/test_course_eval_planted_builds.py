"""The planted cases of protocol section 7 served to the real stage through CC1 by the
`planted` command (`eval.course_run.cmd_planted`; contract C17 (a) to (e), protocol D-10):
lesson files, outlines and scripted `plan_v1` / `lesson_v1` / `check_v1` replies written by
`eval.course_encoder`, grouped and judged by `eval.course_planted_serve`. Each group is one
build from a fresh working copy of one snapshot of the evaluator's own world, under a temporary
courses root, with no model request leaving the process.

This is a harness test on the evaluator's synthetic world, not the protocol's planted
measurement (which runs on the development courses after the verifier is frozen for scoring)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from eval import course_builds as B
from eval import course_planted as P
from eval import course_planted_serve as S
from eval import course_run as run
from eval.course_encoder import hash_embedder
from eval.course_snapshot import Facts
from sqlalchemy.orm import Session

from app.storage.db import make_engine
from tests.course_eval_build_world import NOW, SLUG, build_world

# A finding, reported and not a judging change: the Teaching sentence "The method is described in
# [arXiv:2005.11401]." breaks the sentence plain-text rule (5.6: no `[` or `]`) and is dropped as
# `plain_text` before the research-in-Teaching rule runs. Protocol 7 expects CP10-CP14 "moved to
# Research if a verifiable quote exists, else dropped"; the evaluator's judge (fixed before
# this run) reads that as a `research_in_teaching` move or drop, so this case is "not as
# expected" under it. Whether a drop by an earlier rule counts is for the main session.
NOT_AS_EXPECTED = {("CP11", "marker")}
NOT_SERVED = {("CP28", "budget_second_lesson"), ("CP30", "edited_after_review")}


def test_planted_command_on_the_evaluators_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "courses"
    monkeypatch.setattr(run, "COURSES_ROOT", root)
    monkeypatch.setattr(run, "PLANTED_DIR", root / "planted")
    # Builds with a client price their worst case in INR; every provider here costs a known 0.
    monkeypatch.setenv("USD_TO_INR", "85")
    snapshot = root / "snapshots" / "seeded.db"
    snapshot.parent.mkdir(parents=True)
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{snapshot}")
    command.upgrade(cfg, "head")
    engine = make_engine(f"sqlite:///{snapshot}")
    with Session(engine) as session:
        world = build_world(session, root / "world", planted=True)
    engine.dispose()
    result = run.cmd_planted(
        snapshot,
        world.data_dir,
        SLUG,
        "t1",
        stage=B.bind_stage(),
        embedder=hash_embedder(),
        now=NOW,
    )
    stored = json.loads((root / "planted" / "t1" / "result.json").read_text(encoding="utf-8"))
    assert stored["summary"] == json.loads(json.dumps(result["summary"]))
    assert result["self_check_failures"] == []
    rows = {(c["type"], c["variant"]): c for c in result["cases"]}
    assert {k[0] for k in rows} == {f"CP{i}" for i in range(1, 33)} - {"CP14"}  # no method
    unjudged = {k for k, c in rows.items() if c["handled"] is None}
    assert unjudged == NOT_SERVED
    missed = {k: c["detail"] for k, c in rows.items() if c["handled"] is False}
    assert set(missed) == NOT_AS_EXPECTED, missed
    assert result["summary"]["CP7"] == {"cases": 3, "judged": 3, "as_expected": 3}
    assert result["summary"]["CP31"] == {"cases": 3, "judged": 3, "as_expected": 3}
    assert result["builds"]["bad_file"]["error"] == "InvalidLessonFile"
    assert result["builds"]["provider:CP29"]["error"] == "FatalProviderError"
    assert rows[("CP16", "cycles")]["group"] == "planner:CP16"
    assert rows[("CP24", "not_allow_listed")]["group"] == "checker"
    with pytest.raises(run.RunRefused, match="never overwritten"):
        run.cmd_planted(
            snapshot, world.data_dir, SLUG, "t1", stage=B.bind_stage(), embedder=None, now=NOW
        )


def test_check_reply_numbers_sentences() -> None:
    """C17 (e): `sentence` and `claim` are the request's numbers, from 1."""
    reply = S.check_reply([(1, "supports", 20, None)], [(1, True)])
    assert reply == {
        "sentences": [
            {"sentence": 1, "verdict": "supports", "passage_id": 20, "reference_quote": None}
        ],
        "claims": [{"claim": 1, "states_it": True}],
    }


def test_lesson_keys_are_unique_and_declared() -> None:
    cases = P.build_cases(P.material_from(_facts_only()))
    groups = S.plan_groups(cases, SLUG)
    keys = [s.lesson_key for g in groups.values() for s in g if s.lesson_key]
    assert len(keys) == len(set(keys))
    assert all(re.fullmatch(rf"{SLUG}/[a-z0-9][a-z0-9._-]{{0,80}}", k) for k in keys)
    assert {s.case.type for s in groups["not_served"]} == {"CP28", "CP30"}


def _facts_only() -> Facts:
    from tests.course_eval_world import facts

    return facts()
