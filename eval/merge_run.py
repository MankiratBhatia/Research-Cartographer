"""Run the Phase 5 threshold sweep and the single test scoring (protocol sections 4.7, 4.8, 5,
6, 8, 8.1 and 15). Offline: frozen pair files, the frozen alias table and the local embedder
(`HF_HUB_OFFLINE=1` is required).

    python -m eval.merge_run sweep [--yes]                  # step 6: development only
    python -m eval.merge_run score-test --t-star T [--yes]  # step 8: once, after the freeze
    python -m eval.merge_run our-topics --t-star T [--yes]  # step 8: sections 8 and 8.1, test-1

Without `--yes` each prints its plan and does nothing. `score-test` creates its output file
before scoring and refuses to run if it exists, so the test split is scored once.

`bind_resolver` is the only place the evaluator depends on `app.graph`; it is left unbound until
the main session approves that single import.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.concept_pairs import (  # noqa: E402
    FROZEN_DIR,
    MANIFEST_NAME,
    SCICO_DIR,
    SCICO_END_INCLUSIVE,
    load_frozen,
    load_jsonl,
    mention_keys,
)
from eval.merge_eval import (  # noqa: E402
    GRID,
    PRIMARY_MODE,
    SEED,
    SHUFFLE_SEEDS,
    acronym_report,
    embedding_cross_kind_merges,
    primary_mode,
    resolve_topics,
    scico_test_report,
    scirex_report,
    select_threshold,
    shift_indicators,
    sweep,
)
from eval.regression_suite import Backend, ResolverFactory  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "data" / "eval" / "phase5"
SWEEP_OUT = OUT_DIR / "sweep.json"
TEST_OUT = OUT_DIR / "test-score.json"
OUR_OUT = OUT_DIR / "our-topics.json"
OUR_COPY = OUT_DIR / "our-topics" / "eval-copy.db"  # the run database's copy (path 2)
RUNS_DIR = REPO_ROOT / "data" / "eval" / "runs"
OUR_RUN = "test-1"
ALIASES = REPO_ROOT / "data" / "concept_aliases.yaml"
DEVELOPMENT = ("scico-train", "scico-validation")


class BindingPending(RuntimeError):
    """The real resolver has not been bound in yet."""


class RunRefused(RuntimeError):
    """A run would break a protocol rule (offline mode, scored once, frozen files)."""


def bind_resolver() -> ResolverFactory:
    """The application's resolver factory. It takes an encoder backend (so the regression
    suite can record and replay it), wraps it in the application's `Embedder`, and returns
    `resolve(items, *, threshold)` with the frozen alias table bound in (contract C1). Building
    the factory loads no model. This is the evaluation's only import from `app.graph`
    (approved by the main session, 2026-11-13); everything else goes through the contract."""
    from app.graph.concepts import load_alias_table, make_resolver
    from app.ml.embedder import Embedder, get_embedder

    table = load_alias_table()  # the frozen data/concept_aliases.yaml
    model = get_embedder().model_name  # reads the setting; loads no model
    return lambda backend: make_resolver(table, Embedder(model, backend=backend))


def real_backend() -> Backend:
    """The real encoder backend (loads `bge-small-en-v1.5` from the local cache)."""
    from app.ml.embedder import get_embedder

    return get_embedder().backend


def _sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def system_record(threshold: float | None) -> dict[str, Any]:
    """Section 2.2, written with every scoring run."""
    if os.environ.get("HF_HUB_OFFLINE") != "1":
        raise RunRefused("set HF_HUB_OFFLINE=1: the embedder must never download (section 2.2)")
    from app.config import get_settings

    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=False
    ).stdout.strip()
    dirty = subprocess.run(  # tracked files only: untracked local files are not the system
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    manifest = json.loads((FROZEN_DIR / MANIFEST_NAME).read_text(encoding="utf-8"))
    return {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": commit,
        "working_tree_clean": not dirty,
        "aliases_sha256": _sha256(ALIASES),
        "threshold": threshold,
        "embedding_model": get_settings().embedding_model,
        "hf_hub_offline": True,
        "primary_mode": PRIMARY_MODE,
        "seeds": {"bootstrap_and_sampling": SEED, "shuffles": list(SHUFFLE_SEEDS)},
        "pair_files": {name: f["sha256"] for name, f in manifest["files"].items()},
    }


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def run_sweep(out: Path = SWEEP_OUT) -> dict[str, Any]:
    """Step 6: development precision and recall over the grid, and `t*` (section 4.7)."""
    if out.exists():
        raise RunRefused(
            f"{out} exists; a repeated sweep (allowed on development data only) "
            "must be written to a new file with --out"
        )
    units = [u for name in DEVELOPMENT for u in load_frozen(name)]
    record = system_record(None)
    resolve = bind_resolver()(real_backend())
    points = sweep(resolve, units, mode=primary_mode())
    selection = select_threshold(points)
    payload = {
        "system": record,
        "grid": list(GRID),
        "points": [asdict(p) for p in points],
        "selection": asdict(selection),
    }
    _write(out, payload)
    return payload


def run_test(t_star: float, out: Path = TEST_OUT) -> dict[str, Any]:
    """Step 8: the SciCo test split (scored once), SciREX, Tier 2, the trap check and the SciCo
    side of the section 8.1 indicators, all at `t*`."""
    if out.exists():
        raise RunRefused(f"{out} exists: the test split has been scored (protocol section 4.7)")
    record = system_record(t_star)
    test = load_frozen("scico-test")
    seen = mention_keys(
        [row for split in ("train", "dev") for row in load_jsonl(SCICO_DIR / f"{split}.jsonl")],
        end_inclusive=SCICO_END_INCLUSIVE,
    )
    scirex, acronyms, traps = load_frozen("scirex"), load_frozen("acronyms"), load_frozen("traps")
    factory = bind_resolver()
    _write(out, {"status": "started", "system": record})  # claims the single scoring first
    resolve = factory(real_backend())
    payload = {
        "status": "complete",
        "system": record,
        "scico_test": asdict(scico_test_report(resolve, test, t_star=t_star, seen_keys=seen)),
        "scirex": asdict(scirex_report(resolve, scirex, t_star=t_star)),
        "acronyms": asdict(acronym_report(resolve, acronyms, t_star=t_star)),
        "trap_embedding_merges": [
            [asdict(a), asdict(b)]
            for a, b in embedding_cross_kind_merges(resolve, traps[0], threshold=t_star)
        ],
        "shift_indicators_scico_test": asdict(
            shift_indicators(
                resolve_topics(
                    resolve, [[(i.label, i.kind) for i in u.items] for u in test], t_star
                ),
                t_star=t_star,
            )
        ),
    }
    _write(out, payload)
    return payload


def run_our(
    t_star: float, *, run_id: str = OUR_RUN, out: Path = OUR_OUT, copy: Path = OUR_COPY
) -> dict[str, Any]:
    """Sections 8 and 8.1 on our topics (`eval/our_topics.py`), written once. Diagnostic and
    automatic only: no precision estimate for our topics (P5-D14)."""
    if out.exists():
        raise RunRefused(f"{out} exists: our-topics is written once")
    run_dir = RUNS_DIR / run_id
    if not (run_dir / "eval.db").exists() or not (run_dir / "record.json").exists():
        raise RunRefused(f"{run_dir} has no recorded run")
    record = system_record(t_star)
    record["run_id"] = run_id
    record["run_database_sha256"] = _sha256(run_dir / "eval.db")
    factory = bind_resolver()
    from app.ml.embedder import get_embedder
    from eval.our_topics import run_our_topics

    _write(out, {"status": "started", "system": record})  # claims the single run first
    payload = run_our_topics(
        threshold=t_star,
        run_dir=run_dir,
        copy_path=copy,
        resolve=factory(real_backend()),
        embedder=get_embedder(),
    )
    result = {"status": "complete", "system": record, **payload}
    _write(out, result)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 5 sweep and test scoring (offline).")
    sub = parser.add_subparsers(dest="command", required=True)
    sweep_cmd = sub.add_parser("sweep", help="step 6: choose t* on SciCo train + validation")
    sweep_cmd.add_argument("--out", type=Path, default=SWEEP_OUT)
    sweep_cmd.add_argument("--yes", action="store_true")
    test_cmd = sub.add_parser("score-test", help="step 8: score the frozen test pairs once")
    test_cmd.add_argument("--t-star", type=float, required=True)
    test_cmd.add_argument("--out", type=Path, default=TEST_OUT)
    test_cmd.add_argument("--yes", action="store_true")
    our_cmd = sub.add_parser("our-topics", help="sections 8 and 8.1 on test-1 (diagnostic)")
    our_cmd.add_argument("--t-star", type=float, required=True)
    our_cmd.add_argument("--run", default=OUR_RUN)
    our_cmd.add_argument("--out", type=Path, default=OUR_OUT)
    our_cmd.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "sweep":
        print(f"sweep: {', '.join(DEVELOPMENT)}, mode {primary_mode()}, grid {GRID[0]}..{GRID[-1]}")
    elif args.command == "our-topics":
        print(
            f"our-topics at t* = {args.t_star} on run {args.run}: copy its database to "
            f"{OUR_COPY} (read-only backup), build every extracted topic's graph there in the "
            "frame's order (one shared concept set), count nodes and provenance, and resolve "
            "each topic's mention list for the shift indicators. No precision estimate."
        )
    else:
        print(f"score-test once at t* = {args.t_star}: SciCo test, SciREX, acronyms, traps")
    print(f"-> {args.out}")
    if not args.yes:
        print("nothing run: re-run with --yes", file=sys.stderr)
        return 2
    try:
        if args.command == "sweep":
            payload = run_sweep(args.out)
            print(json.dumps(payload["selection"], indent=2, default=str))
        elif args.command == "our-topics":
            run_our(args.t_star, run_id=args.run, out=args.out)
        else:
            run_test(args.t_star, args.out)
    except (BindingPending, RunRefused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
