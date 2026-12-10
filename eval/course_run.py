"""Course evaluation commands (docs/EVALUATION_PROTOCOL_COURSES.md, sections 6 to 9, 19, 20).

    python -m eval.course_run ledger                                          # read-only
    python -m eval.course_run register --snapshot PATH [--yes]                # sha256 record
    python -m eval.course_run structural --snapshot PATH --data-dir DIR \\
        --topic SLUG --run-id ID [--yes]                                     # CS1-CS14, zero spend
    python -m eval.course_run planted --snapshot PATH --data-dir DIR --topic SLUG \\
        --run-id ID [--yes]                                                   # CP1-CP32, zero spend
    python -m eval.course_run draw-sample --database PATH --data-dir DIR --topic SLUG \\
        --structural-run ID [--structural-run ID ...] --freeze-hash HASH [--yes]  # 9.2.2, once
    python -m eval.course_run complete-sheet [--yes]                          # 9.2.4, once
    python -m eval.course_run scirex-sample [--yes]                           # 8.2 order, offline

Every command prints its plan and does nothing without `--yes` (except `ledger`, which only
reads). Every command is offline and sends no model request: builds use the refusing stand-in
(`OfflineProvider`). There is no paid command here: the paid steps P-A, V, P-B and K are A7's,
each needs the owner's separate approval, and the courses ledger (`data/eval/courses/spend.json`)
is only read. `HF_HUB_OFFLINE=1` is required. Everything is written under `data/eval/courses/`;
`data/app.db` is refused.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.orm import Session  # noqa: E402

from app.config import REPO_ROOT, Settings  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from eval import course_rules as R  # noqa: E402
from eval.course_builds import (  # noqa: E402
    BuildOutcome,
    Stage,
    bind_stage,
    course_hash,
    cs12_determinism,
    cs13_rerun,
    cs14_reload,
    lessons_of,
    out_path,
    run_build,
)
from eval.course_checks import (  # noqa: E402
    CHECK_TITLES,
    CheckResult,
    bundle_from_facts,
    library_lesson_files,
    run_document_checks,
)
from eval.course_encoder import FileEncoder  # noqa: E402
from eval.course_ledger import SPEND_PATH, CoursesLedger  # noqa: E402
from eval.course_planted import build_cases, material_from, summarise  # noqa: E402
from eval.course_planted_serve import Served, serve_all, write_group  # noqa: E402
from eval.course_providers import (  # noqa: E402
    ClientFactory,
    FaultProvider,
    ScriptedOrRefusing,
    fault_factory,
    refusing_factory,
    scripted_or_refusing_factory,
)
from eval.course_sample import (  # noqa: E402
    SheetError,
    declare_complete,
    draw_sample,
    sheet_rows,
    units_of,
    write_draw,
    write_sheet,
)
from eval.course_snapshot import (  # noqa: E402
    COURSES_ROOT,
    db_state,
    load_facts,
    refuse_live,
    register_snapshot,
    sha256_file,
    working_copy,
)
from eval.topic_runner import EvalSafetyError, git_state, safe_database_url  # noqa: E402

SAMPLE_DIR = COURSES_ROOT / "sample"
SCIREX_DIR = COURSES_ROOT / "scirex"
STRUCTURAL_DIR = COURSES_ROOT / "structural"
PLANTED_DIR = COURSES_ROOT / "planted"
PROMPTS = ("deep_extract_v1", "plan_v1", "lesson_v1", "check_v1")
# The courses ledger the commands read (module-level so tests can point it at a temporary
# courses root; the commands never write it).
LEDGER_PATH = SPEND_PATH
LEDGER_ROOT = COURSES_ROOT
# 9.2.1 as narrowed by protocol D-11 (2026-12-10): the gate requires the verdict `pass` from
# every check the frozen course's structural runs can compute; "not measured" is not a pass.
# Five checks cannot be computed there. They are excluded from the gate and recorded as "not
# measured" beside the sample (`sample/freeze.json`), never as a pass.
FREEZE_DECISION = "D-11"
FREEZE_EXCLUDED: Mapping[str, str] = {
    "RC4": (
        "a referenced sentence has no verification-log entry, so its support passage cannot be"
        " checked against its candidates (contract C17 (f), protocol D-10)"
    ),
    "CS15": (
        "needs a fatal provider error injected during lesson writing and during checking;"
        " structural runs refuse every request, so it runs only on the evaluator's fixture world"
    ),
    "CS16": (
        "needs builds from inputs made not ready on purpose; a frozen course's snapshot is"
        " ready, so it runs only on the evaluator's fixture worlds"
    ),
    "CS17": (
        "needs two courses built from one snapshot sharing a library lesson; a structural run"
        " builds one course, so it runs only on the evaluator's fixture world"
    ),
    "CS19": "an application test (tests/test_llm_call_sites.py, protocol 6.1)",
}
FREEZE_CHECKS = tuple(
    sorted(
        (c for c in CHECK_TITLES if c not in FREEZE_EXCLUDED),
        key=lambda c: (c[:2], int(c[2:])),
    )
)


class RunRefused(RuntimeError):
    """A run would break a protocol rule."""


def require_offline() -> None:
    if os.environ.get("HF_HUB_OFFLINE") != "1":
        raise RunRefused("set HF_HUB_OFFLINE=1: the embedder must never download (section 2.1)")


def _ledger() -> CoursesLedger:
    return CoursesLedger(LEDGER_PATH, root=LEDGER_ROOT)


def _inside(path: Path, root: Path | None = None) -> Path:
    root = COURSES_ROOT if root is None else root
    refuse_live(path)
    if not path.resolve().is_relative_to(root.resolve()):
        raise EvalSafetyError(f"{path} is outside {root}")
    return path


def _sha(path: Path) -> str | None:
    return sha256_file(path) if path.is_file() else None


def system_record(settings: Settings, *, snapshot: Path | None = None) -> dict[str, Any]:
    """Protocol 2.1, as far as a zero-spend build has it."""
    prompts = REPO_ROOT / "backend" / "app" / "llm" / "prompts"
    data = Path(settings.data_dir)
    return {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git_state(),
        "prompts_sha256": {name: _sha(prompts / f"{name}.txt") for name in PROMPTS},
        "models": {
            "planner": settings.course_planner_model,
            "writer": settings.course_writer_model,
            "checker": settings.course_checker_model,
            "deep_extraction": settings.deep_extraction_model,
            "course_max_tokens": settings.course_max_tokens,
            "course_effort": settings.course_effort,
        },
        "embedding_model": settings.embedding_model,
        "constants": {
            "quote_cap": R.QUOTE_CAP_CHARS,
            "quotes_per_paper": [R.QUOTES_PER_PAPER_LESSON, R.QUOTES_PER_PAPER_COURSE],
            "standard_share_cap": R.STANDARD_SHARE_CAP,
            "many_dropped": R.MANY_DROPPED,
            "copied_run": R.COPIED_RUN,
            "retrieval_top": R.RETRIEVAL_TOP,
            "rrf_k": R.RRF_K,
            "bm25": [R.BM25_K1, R.BM25_B],
            "compute_catalogue": R.COMPUTE_CATALOGUE,
        },
        "concept_library_sha256": _sha(data / "curriculum" / "concepts.yaml"),
        "reference_sources_sha256": _sha(data / "reference_sources.yaml"),
        "topic_aliases_sha256": _sha(REPO_ROOT / "data" / "topic_aliases.yaml"),
        "snapshot_sha256": _sha(snapshot) if snapshot else None,
        "hf_hub_offline": os.environ.get("HF_HUB_OFFLINE"),
        "seed": 20261205,
        "provider": "offline (refusing stand-in)",
    }


def _settings(database: Path, data_dir: Path) -> Settings:
    return Settings(database_url=safe_database_url(database, root=COURSES_ROOT), data_dir=data_dir)


def _embedder() -> Any:
    from app.ml.embedder import get_embedder

    return get_embedder()


def build_once(
    stage: Stage,
    topic: str,
    database: Path,
    data_dir: Path,
    factory: ClientFactory | None,
    embedder: Any,
    now: datetime,
) -> tuple[BuildOutcome, Session]:
    settings = _settings(database, data_dir)
    session = Session(make_engine(settings.database_url))
    outcome = run_build(
        stage, topic, session, settings=settings, client_factory=factory, embedder=embedder, now=now
    )
    return outcome, session


def cmd_structural(
    snapshot: Path,
    data_dir: Path,
    topic: str,
    run_id: str,
    *,
    stage: Stage,
    embedder: Any,
    now: datetime,
    factory: ClientFactory | None = None,
) -> dict[str, Any]:
    """Zero-spend builds (protocol 6.3) from two working copies of one snapshot, each with its
    own copy of the file roots: CS1-CS11 and CS18 on the first build, CS13 (a second build on
    the first copy), CS14 (its output file), CS12 (the two copies)."""
    _inside(snapshot)
    _inside(data_dir)
    run_dir = _inside(STRUCTURAL_DIR / run_id)
    if run_dir.exists():
        raise RunRefused(f"{run_dir} exists: a run is never overwritten")
    factory = factory or refusing_factory()
    results: list[CheckResult] = []
    builds: dict[str, Any] = {}
    facts_by: dict[str, Any] = {}
    for name in ("a", "b"):
        database = run_dir / name / "course.db"
        working_copy(snapshot, database)
        files = run_dir / name / "data"
        shutil.copytree(data_dir, files)
        outcome, session = build_once(stage, topic, database, files, factory, embedder, now)
        builds[name] = {"error": outcome.error_name, "course_id": outcome.field("course_id")}
        if outcome.error is not None:
            session.close()
            continue
        facts = load_facts(session, topic, data_dir=files)
        facts_by[name] = facts
        if name == "a":
            current = facts.current_course()
            if current is not None:
                bundle = bundle_from_facts(
                    current["document"],
                    facts,
                    extra_log=outcome.log,
                    library_files=library_lesson_files(files),
                    model_build=False,
                )
                results.extend(run_document_checks(bundle, embedder=embedder))
                results.append(cs14_reload(out_path(_settings(database, files), topic), facts))
                builds["a"]["course_hash"] = course_hash(current["document"], facts)
                builds["a"]["lessons"] = len(lessons_of(current["document"], facts))
            before = db_state(session)
            second = run_build(
                stage,
                topic,
                session,
                settings=_settings(database, files),
                client_factory=factory,
                embedder=embedder,
                now=now,
            )
            results.append(cs13_rerun(before, db_state(session), outcome, second))
        session.close()
    if "a" in facts_by and "b" in facts_by:
        results.append(cs12_determinism(facts_by["a"], facts_by["b"]))
    payload = {
        "label": "structural, zero spend (Diagnostic level; rules kept, not content quality)",
        "topic": topic,
        "builds": builds,
        "checks": [r.as_dict() for r in results],
        "system_record": system_record(
            _settings(run_dir / "a" / "course.db", data_dir), snapshot=snapshot
        ),
    }
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "result.json").write_text(
        json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8"
    )
    return payload


def planted_factory(group: str, fixtures: Path) -> ClientFactory | None:
    """The client a planted group is built with (`eval.course_planted_serve`): none for lesson
    files alone; fault providers for CP28 and CP29; otherwise the scripted replies where
    written and a refusal for every other request. No request leaves the process."""
    if group in ("files", "bad_file"):
        return None
    if group == "provider:CP28":
        return fault_factory(FaultProvider(transport=["lesson", "lesson_repair"]))
    if group == "provider:CP29":
        return fault_factory(FaultProvider(fatal=["lesson"]))
    return scripted_or_refusing_factory(ScriptedOrRefusing(fixtures))


def cmd_planted(
    snapshot: Path,
    data_dir: Path,
    topic: str,
    run_id: str,
    *,
    stage: Stage,
    embedder: Any,
    now: datetime,
) -> dict[str, Any]:
    """Protocol section 7 at zero spend: build every planted case of `topic`'s material
    (`eval.course_planted`) through CC1, one fresh working copy of the snapshot per group, with
    `data_dir` copied without the topic's own course files (the group's inputs replace them),
    and judge each case in its own lesson. Writes `planted/<run-id>/result.json`."""
    _inside(snapshot)
    _inside(data_dir)
    run_dir = _inside(PLANTED_DIR / run_id)
    if run_dir.exists():
        raise RunRefused(f"{run_dir} exists: a run is never overwritten")
    facts_db = run_dir / "facts.db"
    working_copy(snapshot, facts_db, root=COURSES_ROOT)
    with Session(make_engine(_settings(facts_db, data_dir).database_url)) as session:
        facts = load_facts(session, topic, data_dir=data_dir)
    material = material_from(facts)
    cases = build_cases(material)
    skip = {Path("courses") / topic, Path("out")}
    counter = iter(range(10_000))
    builds: dict[str, Any] = {}

    def ignore(folder: str, names: list[str]) -> set[str]:
        rel = Path(folder).resolve().relative_to(data_dir.resolve())
        return {n for n in names if rel / n in skip}

    def build_group(group: str, served: list[Served]) -> tuple[Any, str | None]:
        here = run_dir / f"{next(counter):02d}-{group.replace(':', '-')}"
        database = here / "course.db"
        working_copy(snapshot, database, root=COURSES_ROOT)
        files = here / "data"
        shutil.copytree(data_dir, files, ignore=ignore)
        write_group(group, served, FileEncoder(files, here / "fixtures"), topic, facts, material)
        factory = planted_factory(group, here / "fixtures")
        outcome, session = build_once(stage, topic, database, files, factory, embedder, now)
        try:
            builds[group] = {"error": outcome.error_name, "cases": len(served)}
            if outcome.error is not None:
                return None, outcome.error_name
            built = load_facts(session, topic, data_dir=files)
            current = built.current_course()
            if current is None:
                return None, None
            bundle = bundle_from_facts(
                current["document"],
                built,
                extra_log=outcome.log,
                library_files=library_lesson_files(files),
                model_build=factory is not None,
            )
            return bundle, None
        finally:
            session.close()

    results = serve_all(cases, topic, build_group)
    verdicts = [v for _, v in results]
    payload = {
        "label": "planted errors, zero spend (Diagnostic of the safety net; protocol section 7)",
        "topic": topic,
        "material": {"paper_id": material.paper_id, "passage_id": material.passage_id},
        "builds": builds,
        "cases": [
            {
                "type": v.type,
                "variant": v.variant,
                "group": s.group,
                "lesson_key": s.lesson_key,
                "handled": v.handled,
                "detail": v.detail,
            }
            for s, v in results
        ],
        "summary": summarise(verdicts),
        "self_check_failures": [
            {"type": c.type, "variant": c.variant} for c in cases if not c.self_check_ok
        ],
        "system_record": {
            **system_record(_settings(facts_db, data_dir), snapshot=snapshot),
            "provider": "per group: none, fault stand-in, or scripted replies else refusal",
        },
    }
    (run_dir / "result.json").write_text(
        json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8"
    )
    return payload


def freeze_gate(
    structural_runs: Sequence[str], topic: str, freeze_hash: str
) -> tuple[list[str], dict[str, Any]]:
    """9.2.1: nothing is read before the freeze, and the freeze is "every structural check of
    6.1 passes and its course version hash is recorded", the gate's checks narrowed by D-11.
    Reads the named structural results under the courses root; returns (problems, record).
    Each run must be for `topic`; every check of FREEZE_CHECKS must appear with verdict
    `pass`, and none may fail or be "not measured"; a check excluded by D-11 is recorded as
    "not measured" with its reason, and a recorded `fail` of one still refuses (a fail is
    never set aside); any other check a run reports must pass; every run that built a course
    must have built the frozen hash."""
    problems: list[str] = []
    verdicts: dict[str, list[str]] = {}
    hashes: set[str] = set()
    for run_id in structural_runs:
        path = _inside(STRUCTURAL_DIR / run_id / "result.json")
        if not path.is_file():
            problems.append(f"structural run {run_id}: no result.json")
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("topic") != topic:
            problems.append(f"structural run {run_id}: topic {result.get('topic')!r}")
        for check in result.get("checks", []):
            verdicts.setdefault(str(check.get("id")), []).append(str(check.get("verdict")))
        built = result.get("builds", {}).get("a", {}).get("course_hash")
        if built:
            hashes.add(str(built))
    for check_id in FREEZE_CHECKS:
        got = verdicts.get(check_id)
        if not got:
            problems.append(f"{check_id}: no result in the named structural runs")
        elif any(v != "pass" for v in got):
            problems.append(f"{check_id}: verdicts {got}")
    for check_id in FREEZE_EXCLUDED:
        if "fail" in verdicts.get(check_id, []):
            problems.append(f"{check_id}: verdicts {verdicts[check_id]}")
    for extra in sorted(set(verdicts) - set(FREEZE_CHECKS) - set(FREEZE_EXCLUDED)):
        if any(v != "pass" for v in verdicts[extra]):
            problems.append(f"{extra}: verdicts {verdicts[extra]}")
    if not hashes:
        problems.append("no named structural run recorded a course hash")
    elif hashes != {freeze_hash}:
        problems.append(f"structural runs built {sorted(hashes)}, the freeze hash is {freeze_hash}")
    record = {
        "structural_runs": list(structural_runs),
        "freeze_hash": freeze_hash,
        "gate_decision": FREEZE_DECISION,
        "required_checks": list(FREEZE_CHECKS),
        "not_measured": [
            {
                "id": check_id,
                "verdict": "not measured",
                "decision": FREEZE_DECISION,
                "reason": reason,
                "verdicts_in_runs": verdicts.get(check_id, []),
            }
            for check_id, reason in FREEZE_EXCLUDED.items()
        ],
    }
    return problems, record


def cmd_draw_sample(
    database: Path,
    topic: str,
    data_dir: Path,
    *,
    structural_runs: Sequence[str],
    freeze_hash: str,
) -> dict[str, Any]:
    """9.2.2: draw from the frozen course in an evaluation database; write the draw, then the
    pre-filled score sheet. Refuses to draw twice, and refuses before the freeze (9.2.1): the
    named structural runs must pass every check the gate requires (D-11) and have built the
    recorded freeze hash, and the course drawn from must have that hash by the evaluator's
    rule. `sample/freeze.json` lists the checks D-11 excludes as "not measured". Records both the
    evaluator's hash (which seeds the draw) and the course's stored `version_hash`."""
    _inside(database)
    _inside(data_dir)
    draw_path = SAMPLE_DIR / "draw.json"
    if draw_path.exists():
        raise RunRefused("the sample was already drawn (draw.json exists)")
    problems, record = freeze_gate(structural_runs, topic, freeze_hash)
    if problems:
        raise RunRefused("the course is not frozen (9.2.1): " + "; ".join(problems))
    settings = _settings(database, data_dir)
    with Session(make_engine(settings.database_url)) as session:
        facts = load_facts(session, topic, data_dir=data_dir)
    current = facts.current_course()
    if current is None:
        raise RunRefused(f"{topic}: no current course in {database}")
    lessons = lessons_of(current["document"], facts)
    digest = course_hash(current["document"], facts)
    if digest != freeze_hash:
        raise RunRefused(f"the course's hash {digest} is not the freeze hash {freeze_hash}")
    stored = current["document"].get("version_hash")
    freeze = {
        **record,
        "course_version_hash": digest,
        "stored_version_hash": stored,
        "hashes_agree": stored == digest,
    }
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    (SAMPLE_DIR / "freeze.json").write_text(json.dumps(freeze, indent=2) + "\n", encoding="utf-8")
    draw = draw_sample(digest, lessons)
    write_draw(draw, draw_path)
    write_sheet(sheet_rows(units_of(draw.drawn, lessons), lessons), SAMPLE_DIR / "scores.csv")
    return {**freeze, "drawn": list(draw.drawn)}


def cmd_scirex_sample() -> dict[str, Any]:
    from eval.course_scirex import draw_sample as scirex_draw
    from eval.course_scirex import load_release

    target = SCIREX_DIR / "sample.json"
    if target.exists():
        raise RunRefused("the SciREX order was already drawn")
    release = REPO_ROOT / "data" / "eval_external" / "scirex" / "release_data"
    record = REPO_ROOT / "data" / "eval" / "runs" / "scirex-2" / "record.json"
    if not record.is_file() or not release.is_dir():
        raise RunRefused("needs the SciREX release and Phase 4's scirex-2 record")
    phase4 = json.loads(record.read_text(encoding="utf-8"))
    used = set(phase4["calibration_ids"]) | set(phase4["heldout_ids"])
    ids = [str(d["doc_id"]) for d in load_release(release)]
    order = scirex_draw(ids, used)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"seed": 20261205, "eligible": len(set(ids) - used), "order": order}
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def _plan(command: str, args: argparse.Namespace) -> str:
    ledger = _ledger().summary()
    lines = [f"course evaluation: {command}", "network: none; model requests: none; spend: INR 0"]
    lines.append(
        f"courses ledger: INR {ledger['remaining_inr']:.2f} of {ledger['total_cap_inr']:.2f} left"
    )
    if command == "structural":
        lines.append(
            f"two zero-spend builds of {args.topic} from {args.snapshot} (refusing stand-in), "
            f"written to {STRUCTURAL_DIR / args.run_id}"
        )
    elif command == "planted":
        lines.append(
            f"planted errors CP1-CP32 of {args.topic} from {args.snapshot}: one zero-spend build"
            " per group (no client, the refusing stand-in, fault providers or scripted replies"
            f" written by the evaluator), written to {PLANTED_DIR / args.run_id}"
        )
    elif command == "draw-sample":
        lines.append(
            f"draw 6 lessons of the frozen {args.topic} course into {SAMPLE_DIR} (once), after"
            f" checking structural runs {args.structural_runs} and freeze hash {args.freeze_hash}"
        )
        lines.append(
            f"gate ({FREEZE_DECISION}): {', '.join(FREEZE_CHECKS)} must pass;"
            f" {', '.join(FREEZE_EXCLUDED)} are recorded as not measured"
        )
    elif command == "complete-sheet":
        lines.append(f"declare {SAMPLE_DIR / 'scores.csv'} complete and record its sha256 (once)")
    elif command == "scirex-sample":
        lines.append(
            f"draw the 50-document SciREX order into {SCIREX_DIR} (once; reads files only)"
        )
    elif command == "register":
        lines.append(f"record the sha256 of {args.snapshot}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Course evaluation (offline, zero spend).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ledger")
    reg = sub.add_parser("register")
    reg.add_argument("--snapshot", type=Path, required=True)
    structural = sub.add_parser("structural")
    structural.add_argument("--snapshot", type=Path, required=True)
    structural.add_argument("--data-dir", type=Path, required=True)
    structural.add_argument("--topic", required=True)
    structural.add_argument("--run-id", required=True)
    planted = sub.add_parser("planted")
    planted.add_argument("--snapshot", type=Path, required=True)
    planted.add_argument("--data-dir", type=Path, required=True)
    planted.add_argument("--topic", required=True)
    planted.add_argument("--run-id", required=True)
    draw = sub.add_parser("draw-sample")
    draw.add_argument("--database", type=Path, required=True)
    draw.add_argument("--data-dir", type=Path, required=True)
    draw.add_argument("--topic", required=True)
    draw.add_argument("--structural-run", action="append", required=True, dest="structural_runs")
    draw.add_argument("--freeze-hash", required=True)
    sub.add_parser("complete-sheet")
    sub.add_parser("scirex-sample")
    for p in sub.choices.values():
        p.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "ledger":
        print(json.dumps(_ledger().summary(), indent=2))
        return 0
    print(_plan(args.command, args))
    if not args.yes:
        print("nothing run: re-run with --yes", file=sys.stderr)
        return 2
    try:
        require_offline()
        if args.command == "register":
            print(json.dumps(register_snapshot(args.snapshot), indent=2))
        elif args.command == "structural":
            result = cmd_structural(
                args.snapshot,
                args.data_dir,
                args.topic,
                args.run_id,
                stage=bind_stage(),
                embedder=_embedder(),
                now=datetime.now(UTC),
            )
            for check in result["checks"]:
                print(f"{check['id']:<5} {check['verdict']:<5} {check['title']}")
        elif args.command == "planted":
            result = cmd_planted(
                args.snapshot,
                args.data_dir,
                args.topic,
                args.run_id,
                stage=bind_stage(),
                embedder=_embedder(),
                now=datetime.now(UTC),
            )
            for type_, row in sorted(result["summary"].items(), key=lambda r: int(r[0][2:])):
                print(f"{type_:<5} {row['as_expected']}/{row['judged']} judged of {row['cases']}")
        elif args.command == "draw-sample":
            drawn = cmd_draw_sample(
                args.database,
                args.topic,
                args.data_dir,
                structural_runs=args.structural_runs,
                freeze_hash=args.freeze_hash,
            )
            print(json.dumps(drawn, indent=2))
        elif args.command == "complete-sheet":
            digest = declare_complete(SAMPLE_DIR / "scores.csv", SAMPLE_DIR / "complete.json")
            print(f"score sheet sha256 {digest}")
        elif args.command == "scirex-sample":
            payload = cmd_scirex_sample()
            print(f"{len(payload['order'])} documents drawn from {payload['eligible']}")
    except (RunRefused, EvalSafetyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    except SheetError as error:
        print(f"score sheet: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
