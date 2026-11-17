"""Phase 6 evaluation commands (docs/EVALUATION_PROTOCOL_PHASE_6.md, sections 6 to 9, 14, 15).

    python -m eval.landscape_run snapshot --split dev --app-copy PATH [--yes]   # step 3/4 inputs
    python -m eval.landscape_run snapshot --split heldout [--yes]               # step 8 inputs
    python -m eval.landscape_run dev --run-id ID [--yes]                        # development
    python -m eval.landscape_run score-heldout [--yes]                          # step 8, once
    python -m eval.landscape_run paid-dev --round N [--yes]                     # P1: PAID
    python -m eval.landscape_run paid-extract --app-copy PATH [--yes]            # X: PAID
    python -m eval.landscape_run paid-heldout [--yes]                           # P2: PAID, once
    python -m eval.landscape_run score-paid [--yes]                             # step 9, once

Without `--yes` each prints its plan and does nothing. Every command is offline except the
three paid ones, which call the Anthropic API only (never arXiv); they refuse to start unless
the Phase 6 spend ledger (`data/eval/phase6/spend.json`, section 15) admits them, and they need
`USD_TO_INR`, an API key and the owner's approval of that step. `HF_HUB_OFFLINE=1` is required
by every command. Everything is written under `data/eval/phase6/`; `data/app.db` is refused.

The stage is reached only through `bind_stage` (contract C1), so a later rename costs a line.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import REPO_ROOT, Settings  # noqa: E402
from app.landscape.dto import LandscapeDTO, to_json  # noqa: E402
from app.llm.pricing import worst_case_usd  # noqa: E402
from app.llm.providers import Provider  # noqa: E402
from app.llm.providers.fixtures import FixtureProvider  # noqa: E402
from app.llm.types import LLMRequest, ProviderError, ProviderReply, TokenUsage  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from app.storage.models import LLMCall  # noqa: E402
from eval import landscape_checks as checks  # noqa: E402
from eval import landscape_metrics as metrics  # noqa: E402
from eval import landscape_rules as rules  # noqa: E402
from eval.landscape_planted import (  # noqa: E402
    MaterialError,
    PlantedCase,
    Planter,
    ReplyCodec,
    judge,
    material_from,
)
from eval.landscape_providers import (  # noqa: E402
    LoggingProvider,
    RefusingProvider,
    RequestLog,
    client_factory,
    write_script,
)
from eval.landscape_snapshot import (  # noqa: E402
    MANIFEST,
    PHASE6_ROOT,
    PREPARED,
    SnapshotTopic,
    copy_file,
    make_snapshot,
    prepare_snapshot,
    prepared_topics,
    sha256,
)
from eval.topic_runner import (  # noqa: E402
    EVAL_ROOT,
    EvalSafetyError,
    RecordingLedger,
    RecordingProvider,
    SpendLedger,
    git_state,
    safe_database_url,
)

RUNS_DIR = EVAL_ROOT / "runs"
DEV_RUN, HELDOUT_RUN = "pilot-3", "test-1"
DEV_APP_TOPICS = (
    "rag",
    "grpo",
    "mi",
)  # P6-D4; grpo and mi only once extracted (step X)
DEV_DIR = PHASE6_ROOT / "dev"
HELDOUT_DIR = PHASE6_ROOT / "heldout"
HELDOUT_SCORE = PHASE6_ROOT / "heldout-score"
PAID_DEV = PHASE6_ROOT / "paid-dev"
PAID_HELDOUT = PHASE6_ROOT / "paid-heldout"
PAID_SCORE = PHASE6_ROOT / "paid-score"
SPEND_PATH = PHASE6_ROOT / "spend.json"
RESULT = "result.json"
S14_TOPICS = 3

# Section 15.
LANDSCAPE_CAP_INR = 25.0
P1_SUBCAP_INR = 8.0
X_CAP_INR = 30.0
P2_LANDSCAPES = 13
C_REF_DEFAULT_INR = 0.45
LABEL_BYTES_ESTIMATE, OVERVIEW_BYTES_ESTIMATE = 24_000, 16_000
REQUESTS_PER_SECTION = 8  # 2 logical calls x 4 attempts
LANDSCAPE_STEPS = ("P1", "P2")

# Section 5.2, written before any held-out data was opened.
HELDOUT_GROUPS: dict[str, str] = {
    **dict.fromkeys(
        (
            "cs-cl-1",
            "cs-cl-3",
            "cs-lg-1",
            "cs-lg-3",
            "cs-ai-2",
            "cs-ai-3",
            "cs-cv-1",
            "cs-cv-3",
            "edge-ambiguous",
            "edge-acronym",
            "edge-broad",
            "edge-neighbour",
        ),
        "in_scope",
    ),
    "edge-out-of-scope": "out_of_scope",
    **dict.fromkeys(("cs-cl-4", "cs-lg-2", "cs-cv-4"), "too_few"),
    **dict.fromkeys(
        ("cs-cl-2", "cs-lg-4", "cs-ai-1", "cs-ai-4", "cs-cv-2", "edge-nonsense"),
        "no_papers",
    ),
}


class RunRefused(RuntimeError):
    """A run would break a protocol rule (offline mode, scored once, budget, codec)."""


# --------------------------------------------------------------------------- the stage


@dataclass(frozen=True)
class Stage:
    """Contract C1, bound late. `build(topic_text, session, *, settings, make_client, embedder,
    force)` returns a report with `.landscape_id`, `.dto` and `.reused`; `load(topic_text,
    session)` returns the current `LandscapeDTO`."""

    build: Callable[..., Awaitable[Any]]
    load: Callable[..., LandscapeDTO]
    error: type[Exception]
    insufficient: type[Exception]
    not_ready: type[Exception]


def bind_stage() -> Stage:
    """The only place the evaluator reaches the landscape stage (`app.pipeline.landscape`)."""
    module: Any = importlib.import_module("app.pipeline.landscape")
    return Stage(
        build=module.build_landscape,
        load=module.load_landscape,
        error=module.LandscapeError,
        insufficient=module.InsufficientCoverage,
        not_ready=module.LandscapeNotReady,
    )


# ------------------------------------------------------------------------ the record


def require_offline() -> None:
    if os.environ.get("HF_HUB_OFFLINE") != "1":
        raise RunRefused("set HF_HUB_OFFLINE=1: the embedder must never download (section 2.1)")


def _sha(path: Path) -> str | None:
    return sha256(path) if path.is_file() else None


def system_record(settings: Settings) -> dict[str, Any]:
    """Section 2.1."""
    prompts = REPO_ROOT / "backend" / "app" / "llm" / "prompts"
    return {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git": git_state(),
        "prompts_sha256": {
            name: _sha(prompts / f"{name}.txt")
            for name in ("label_v1", "overview_v1", "extract_v3")
        },
        "landscape_model": settings.landscape_model,
        "landscape_max_tokens": settings.landscape_max_tokens,
        "landscape_effort": settings.landscape_effort,
        "constants": {
            "k_range": [rules.K_MIN, rules.K_MAX],
            "min_usable": settings.landscape_min_usable_papers,
            "strip_limit": rules.STRIP_LIMIT,
            "title_word_cap": rules.TITLE_WORD_CAP,
            "open_problem_threshold": settings.open_problem_threshold,
            "open_problems_shown": rules.OPEN_PROBLEMS_SHOWN,
        },
        "evaluator_constants_match_settings": (
            settings.landscape_min_usable_papers == rules.MIN_USABLE
            and settings.open_problem_threshold == rules.OPEN_PROBLEM_THRESHOLD
        ),
        "ranking_yaml_sha256": _sha(REPO_ROOT / "config" / "ranking.yaml"),
        "concept_aliases_sha256": _sha(REPO_ROOT / "data" / "concept_aliases.yaml"),
        "concept_merge_threshold": settings.concept_merge_threshold,
        "embedding_model": settings.embedding_model,
        "hf_hub_offline": os.environ.get("HF_HUB_OFFLINE") == "1",
        "seeds": {
            "bootstrap": rules.SEED,
            "resamples": rules.RESAMPLES,
            "shuffles": list(rules.SHUFFLE_SEEDS),
        },
        "reply_codec": {**asdict(ReplyCodec())},
    }


def run_settings(base: Settings, database: Path, data_dir: Path, *, root: Path) -> Settings:
    if base.usd_to_inr is None:
        raise RunRefused("USD_TO_INR must be set: costs and worst cases are reported in INR")
    url = safe_database_url(database, root=root)
    if not data_dir.resolve().is_relative_to(root.resolve()):
        raise EvalSafetyError(f"{data_dir} is outside {root}")
    return base.model_copy(
        update={"database_url": url, "data_dir": data_dir, "use_llm_fixtures": False}
    )


def _write(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")


def _claim(path: Path, payload: Mapping[str, Any], what: str) -> None:
    """Create `path` before the work it records, so the work happens once."""
    if path.exists():
        raise RunRefused(f"{path} exists: {what} is run once")
    _write(path, {"status": "started", **payload})


# ------------------------------------------------------------------------- the topics


def frame_topics(run_dir: Path, groups: Mapping[str, str] | None) -> list[SnapshotTopic]:
    record = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
    return [
        SnapshotTopic(
            t["id"],
            t["text"],
            (groups or {}).get(t["id"], "development" if groups is None else "unlisted"),
        )
        for t in record["topics"]
    ]


def app_topics() -> list[SnapshotTopic]:
    return [SnapshotTopic(slug, slug, "development") for slug in DEV_APP_TOPICS]


# ------------------------------------------------------------------ one B0 landscape


@dataclass
class Workspace:
    """One scoring database (a copy of a prepared snapshot) and its output directory."""

    database: Path
    data_dir: Path
    settings: Settings

    def out_file(self, slug: str) -> Path:
        return self.data_dir / "out" / f"{slug}.json"


def workspace(
    prepared: Path, directory: Path, name: str, base: Settings, *, root: Path
) -> Workspace:
    database = directory / f"{name}.db"
    copy_file(prepared, database, root=root)
    data_dir = directory / f"data-{name}"
    return Workspace(database, data_dir, run_settings(base, database, data_dir, root=root))


def _slug(text: str) -> str:
    from app.core.topic import expand_topic

    return expand_topic(text).slug


def _live_out(slug: str) -> tuple[bool, float | None]:
    path = REPO_ROOT / "data" / "out" / f"{slug}.json"
    return path.exists(), path.stat().st_mtime if path.exists() else None


@dataclass
class BuildOutcome:
    dto: LandscapeDTO | None
    reused: bool | None
    error: BaseException | None
    inputs: checks.BuildInputs | None
    before: checks.DbState
    after: checks.DbState
    requests: list[dict[str, Any]]
    seconds: float
    wrote_outside: bool


async def build(
    stage: Stage,
    session: Session,
    text: str,
    ws: Workspace,
    provider: Provider,
    log: RequestLog,
    embedder: Any,
    *,
    force: bool,
    settings_update: Mapping[str, Any] | None = None,
) -> BuildOutcome:
    slug = _slug(text)
    inputs = checks.capture_inputs(session, slug)
    topic = checks.topic_row(session, slug)
    before = checks.db_state(session, topic.id if topic else None)
    live = _live_out(slug)
    mark = log.mark()
    settings = ws.settings.model_copy(update=dict(settings_update or {}))
    started = time.monotonic()
    dto: LandscapeDTO | None = None
    reused: bool | None = None
    error: BaseException | None = None
    try:
        report = await stage.build(
            text,
            session,
            settings=settings,
            make_client=client_factory(LoggingProvider(provider, log)),
            embedder=embedder,
            force=force,
        )
        dto, reused = report.dto, bool(report.reused)
    except Exception as exc:  # noqa: BLE001 - every failure is recorded and judged
        session.rollback()
        error = exc
    seconds = time.monotonic() - started
    after = checks.db_state(session, topic.id if topic else None)
    return BuildOutcome(
        dto,
        reused,
        error,
        inputs,
        before,
        after,
        log.as_dicts(mark),
        seconds,
        _live_out(slug) != live,
    )


def _error_info(stage: Stage, error: BaseException | None) -> dict[str, Any] | None:
    if error is None:
        return None
    return {
        "type": type(error).__name__,
        "message": str(error)[:500],
        "typed": isinstance(error, stage.error),
        "usable": getattr(error, "usable", None),
        "minimum": getattr(error, "minimum", None),
    }


def run_checks(
    stage: Stage,
    session: Session,
    text: str,
    topic_id: str,
    ws: Workspace,
    outcome: BuildOutcome,
    encoder: Any,
) -> tuple[dict[str, Any], LandscapeDTO | None]:
    """S1 to S10, S13, S16, S18 and S19 on one built landscape."""
    assert outcome.dto is not None and outcome.inputs is not None
    loaded = stage.load(text, session)
    found: list[checks.CheckResult] = [
        checks.check_s1(loaded),
        checks.check_s2(loaded, session),
        checks.check_s3(loaded, session),
        checks.check_s4(loaded),
        checks.check_s5(loaded),
        checks.check_s6(loaded),
        checks.check_s7(loaded, session),
        checks.check_s8(
            loaded, session, outcome.inputs, encoder, ws.settings.open_problem_threshold
        ),
        checks.check_s9(loaded, session, outcome.inputs),
        checks.check_s10(
            loaded,
            session,
            outcome.inputs,
            landscape_model=ws.settings.landscape_model,
            topic_text=text,
            reserved_worst_inr=0.0,
        ),
        checks.check_s13(
            session,
            loaded,
            outcome.inputs,
            [i for i, _, _ in outcome.before.landscapes],
        ),
    ]
    s16 = checks.check_s16(loaded, ws.out_file(loaded.slug))
    if outcome.dto != loaded:
        s16.failures.append("the document the stage returned differs from the reloaded one")
        s16.passed = False
    if outcome.wrote_outside:
        s16.failures.append("the build wrote to data/out outside the evaluation root")
        s16.passed = False
    found.append(s16)
    found += [checks.check_s18(loaded), checks.check_s19(loaded, outcome.inputs)]
    return {c.id: asdict(c) for c in found}, loaded


# ----------------------------------------------------------------- a scoring run


@dataclass
class ScoringOptions:
    s14_topics: int = S14_TOPICS
    planted: bool = True
    codec: ReplyCodec = field(default_factory=ReplyCodec)
    in_scope: tuple[str, ...] = ()
    root: Path = EVAL_ROOT


async def score(
    stage: Stage,
    sources: Sequence[tuple[Path, Sequence[SnapshotTopic]]],
    out_dir: Path,
    base: Settings,
    embedder: Any,
    options: ScoringOptions,
) -> dict[str, Any]:
    """Zero-spend scoring of every topic of every prepared snapshot (sections 6.2, 6.3, 7)."""
    topics_out: list[dict[str, Any]] = []
    planted_out: list[dict[str, Any]] = []
    abstention: list[checks.AbstentionCase] = []
    s14: list[dict[str, Any]] = []
    s11: dict[str, Any] = {}
    log = RequestLog(base.landscape_model)
    rate = float(base.usd_to_inr or 0.0)
    for n, (snapshot, topics) in enumerate(sources):
        prepared = {p.id: p for p in prepared_topics(snapshot)}
        a = workspace(snapshot / PREPARED, out_dir, f"{n}-a", base, root=options.root)
        b = workspace(snapshot / PREPARED, out_dir, f"{n}-b", base, root=options.root)
        c = workspace(snapshot / PREPARED, out_dir, f"{n}-c", base, root=options.root)
        first: dict[str, LandscapeDTO] = {}
        s14_done = sum(1 for x in s14 if x["case"].endswith("label"))
        for ws_name, ws in (("a", a), ("b", b)):
            engine = make_engine(ws.settings.database_url)
            try:
                with Session(engine) as session:
                    for topic in topics:
                        outcome = await build(
                            stage,
                            session,
                            topic.text,
                            ws,
                            RefusingProvider(),
                            log,
                            embedder,
                            force=False,
                        )
                        if ws_name == "b":
                            if outcome.dto is not None and topic.id in first:
                                s11[topic.id] = asdict(
                                    checks.check_s11(first[topic.id], outcome.dto)
                                )
                            continue
                        row = _topic_row(stage, topic, prepared.get(topic.id), outcome)
                        abstention.append(_abstention(stage, topic, outcome))
                        if outcome.dto is not None:
                            row["checks"], loaded = run_checks(
                                stage,
                                session,
                                topic.text,
                                topic.id,
                                ws,
                                outcome,
                                embedder,
                            )
                            first[topic.id] = outcome.dto
                            row["dto"] = json.loads(to_json(loaded)) if loaded else None
                            row["s12"] = await _rerun(stage, session, topic.text, ws, log, embedder)
                            if s14_done < options.s14_topics:
                                s14 += await _fatal_cases(
                                    stage, session, topic.text, ws, log, embedder
                                )
                                s14_done += 1
                        row["landscape_worst_inr"] = metrics.landscape_worst_inr(
                            outcome.requests, rate
                        )
                        topics_out.append(row)
            finally:
                engine.dispose()
        if options.planted:
            planted_out += await _planted(
                stage,
                c,
                topics,
                first,
                log,
                embedder,
                options.codec,
                out_dir / f"planted-{n}",
            )
    built = [t for t in topics_out if t.get("checks")]
    in_scope = [t["topic"] for t in built if t["topic"] in set(options.in_scope)] or [
        t["topic"] for t in built
    ]
    return {
        "topics": topics_out,
        "S11": s11,
        "S14": s14,
        "S15": asdict(checks.check_s15(abstention)),
        "planted": planted_out,
        "summary": {
            "structural": metrics.structural_summary(built, in_scope),
            "S11_passed": sum(1 for v in s11.values() if v["passed"]),
            "S11_compared": len(s11),
            "S14_passed": sum(1 for v in s14 if v["passed"]),
            "S14_cases": len(s14),
            "planted": metrics.planted_summary(planted_out),
            "latency_b0": metrics.latency([t["seconds"] for t in built]),
            "reply_codec_provisional": options.codec.provisional,
        },
        "requests": log.as_dicts(),
    }


def _topic_row(
    stage: Stage, topic: SnapshotTopic, prepared: Any, outcome: BuildOutcome
) -> dict[str, Any]:
    return {
        "topic": topic.id,
        "text": topic.text,
        "group": topic.group,
        "prepared": asdict(prepared) if prepared is not None else None,
        "usable": len(outcome.inputs.usable) if outcome.inputs else None,
        "error": _error_info(stage, outcome.error),
        "requests": len(outcome.requests),
        "seconds": outcome.seconds,
        "wrote_outside": outcome.wrote_outside,
    }


def _abstention(stage: Stage, topic: SnapshotTopic, outcome: BuildOutcome) -> checks.AbstentionCase:
    info = _error_info(stage, outcome.error) or {}
    return checks.AbstentionCase(
        topic_id=topic.id,
        group=topic.group,
        usable=len(outcome.inputs.usable) if outcome.inputs else None,
        error_type=info.get("type"),
        error_usable=info.get("usable"),
        error_minimum=info.get("minimum"),
        requests_added=outcome.after.llm_calls - outcome.before.llm_calls,
        landscapes_added=len(outcome.after.landscapes) - len(outcome.before.landscapes),
        typed=bool(info.get("typed")),
    )


async def _rerun(
    stage: Stage,
    session: Session,
    text: str,
    ws: Workspace,
    log: RequestLog,
    embedder: Any,
) -> dict[str, Any]:
    again = await build(stage, session, text, ws, RefusingProvider(), log, embedder, force=False)
    result = checks.check_s12(again.before, again.after, reused=again.reused)
    if again.error is not None:
        result.failures.append(f"the re-run failed: {type(again.error).__name__}")
        result.passed = False
    return asdict(result)


class FatalOn:
    """Refuses every request, except those of one section, which get a fatal provider error
    (S14). No codec is needed: the other section takes its fallback."""

    name = "fatal-on"

    def __init__(self, section: str) -> None:
        self.section = section

    def ledger_model(self, model: str) -> str:
        return f"fixture/{model}"

    async def send(self, request: LLMRequest) -> ProviderReply:
        if request.purpose.startswith(self.section):
            raise ProviderError("client_error", "injected fatal provider error", retryable=False)
        return ProviderReply("", "refusal", TokenUsage(0, 0))


async def _fatal_cases(
    stage: Stage,
    session: Session,
    text: str,
    ws: Workspace,
    log: RequestLog,
    embedder: Any,
) -> list[dict[str, Any]]:
    out = []
    for section in ("label", "overview"):
        outcome = await build(stage, session, text, ws, FatalOn(section), log, embedder, force=True)
        result = checks.check_s14(
            outcome.before,
            outcome.after,
            raised=outcome.error,
            case=f"{_slug(text)}: fatal on {section}",
        )
        out.append({**asdict(result), "case": f"{_slug(text)}: fatal on {section}"})
    return out


async def _planted(
    stage: Stage,
    ws: Workspace,
    topics: Sequence[SnapshotTopic],
    first: Mapping[str, LandscapeDTO],
    log: RequestLog,
    embedder: Any,
    codec: ReplyCodec,
    directory: Path,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    engine = make_engine(ws.settings.database_url)
    try:
        with Session(engine) as session:
            for topic in topics:
                dto = first.get(topic.id)
                if dto is None:
                    continue
                base = await build(
                    stage,
                    session,
                    topic.text,
                    ws,
                    RefusingProvider(),
                    log,
                    embedder,
                    force=False,
                )
                if base.error is not None:
                    out.append(
                        {
                            "topic": topic.id,
                            "case": "-",
                            "type": "-",
                            "applicable": False,
                            "expected_caught": True,
                            "handled_as_expected": None,
                            "detail": f"B0 failed: {base.error}",
                        }
                    )
                    continue
                try:
                    cases = Planter(material_from(dto), codec).cases()
                except MaterialError as exc:
                    out.append(
                        {
                            "topic": topic.id,
                            "case": "-",
                            "type": "-",
                            "applicable": False,
                            "expected_caught": True,
                            "handled_as_expected": None,
                            "detail": str(exc),
                        }
                    )
                    continue
                for case in cases:
                    out.append(
                        await run_case(
                            stage,
                            session,
                            topic,
                            ws,
                            case,
                            dto,
                            log,
                            embedder,
                            directory / topic.id / case.id.replace(":", "-"),
                        )
                    )
    finally:
        engine.dispose()
    return out


async def run_case(
    stage: Stage,
    session: Session,
    topic: SnapshotTopic,
    ws: Workspace,
    case: PlantedCase,
    material_dto: LandscapeDTO,
    log: RequestLog,
    embedder: Any,
    directory: Path,
) -> dict[str, Any]:
    if not case.applicable:
        return asdict(judge(case, topic.id, None, None))
    slug = material_dto.slug
    write_script(
        directory,
        material_dto.provenance.label_prompt_version,
        slug,
        case.label_replies,
    )
    write_script(
        directory,
        material_dto.provenance.overview_prompt_version,
        slug,
        case.overview_replies,
    )
    outcome = await build(
        stage,
        session,
        topic.text,
        ws,
        FixtureProvider(directory),
        log,
        embedder,
        force=True,
        settings_update=case.settings_update,
    )
    error = f"{type(outcome.error).__name__}: {outcome.error}" if outcome.error else None
    row = asdict(judge(case, topic.id, outcome.dto, error))
    row["planted"] = dict(case.planted)
    if case.expect_failure:
        s14 = checks.check_s14(outcome.before, outcome.after, raised=outcome.error, case=case.id)
        row["handled_as_expected"] = bool(s14.passed)
        row["detail"] = "; ".join([*s14.failures, str(error)])
    elif outcome.dto is not None:
        row["diagnostic_checks"] = {
            c.id: c.passed
            for c in (
                checks.check_s4(outcome.dto),
                checks.check_s5(outcome.dto),
                checks.check_s6(outcome.dto),
                checks.check_s18(outcome.dto),
            )
        }
    return row


# ------------------------------------------------------------------------- the spend


class Phase6Spend(SpendLedger):
    """The Phase 6 ledger (section 15), separate from Phase 4's. Entries carry their step."""

    def __init__(self, path: Path = SPEND_PATH) -> None:
        super().__init__(path, LANDSCAPE_CAP_INR)

    def spent_by(self, steps: Sequence[str]) -> float:
        return sum(
            float(e["known_inr"]) + float(e["unknown_worst_inr"])
            for e in self.entries()
            if e.get("step") in steps
        )

    def landscape_remaining(self) -> float:
        return LANDSCAPE_CAP_INR - self.spent_by(LANDSCAPE_STEPS)

    def extraction_remaining(self) -> float:
        return X_CAP_INR - self.spent_by(("X",))

    def c_ref(self) -> float:
        """The highest P1 landscape cost, unknown costs at their worst case; 0.45 without P1."""
        costs = [
            float(e["known_inr"]) + float(e["unknown_worst_inr"])
            for e in self.entries()
            if e.get("step") == "P1"
        ]
        return max(costs) if costs else C_REF_DEFAULT_INR


class BudgetRefused(RunRefused):
    """The Phase 6 spend ledger does not admit the next paid unit of work."""


def landscape_worst_estimate_inr(settings: Settings) -> float:
    """Section 15's worst case for one landscape, at the contract's sizes and `max_tokens`."""
    if settings.usd_to_inr is None:
        raise RunRefused("USD_TO_INR must be set")
    model, tokens = settings.landscape_model, settings.landscape_max_tokens
    usd = REQUESTS_PER_SECTION * (
        worst_case_usd(model, LABEL_BYTES_ESTIMATE, tokens)
        + worst_case_usd(model, OVERVIEW_BYTES_ESTIMATE, tokens)
    )
    return usd * settings.usd_to_inr


def admit_landscape(spend: Phase6Spend, step: str, worst_inr: float) -> float:
    """Admission of one paid landscape (section 15). Returns the job cap to run it under, so the
    job's own ledger can never pass the remaining budget."""
    if step not in LANDSCAPE_STEPS:
        raise BudgetRefused(f"unknown landscape step {step}")
    remaining = spend.landscape_remaining()
    if remaining < worst_inr:
        raise BudgetRefused(
            f"{step}: INR {remaining:.2f} of {LANDSCAPE_CAP_INR:.2f} left, one landscape may "
            f"cost up to INR {worst_inr:.2f}"
        )
    if step == "P1" and spend.spent_by(("P1",)) >= P1_SUBCAP_INR:
        raise BudgetRefused(f"P1 has spent its INR {P1_SUBCAP_INR:.2f} sub-cap")
    return remaining


def p2_start_rule(spend: Phase6Spend, worst_inr: float) -> None:
    need = P2_LANDSCAPES * spend.c_ref() + worst_inr
    if spend.landscape_remaining() < need:
        raise BudgetRefused(
            f"P2 needs INR {need:.2f} (13 x {spend.c_ref():.2f} + {worst_inr:.2f}); "
            f"INR {spend.landscape_remaining():.2f} left: ask the owner"
        )


def admit_extraction(spend: Phase6Spend, per_job_cap_inr: float) -> float:
    remaining = spend.extraction_remaining()
    if remaining < per_job_cap_inr:
        raise BudgetRefused(
            f"X: INR {remaining:.2f} of {X_CAP_INR:.2f} left, one extraction job may cost up to "
            f"INR {per_job_cap_inr:.2f}"
        )
    return remaining


def _job_spend(
    session: Session, job_ids: Sequence[str], reservations: Path, rate: float
) -> tuple[float, float, int]:
    import uuid

    calls = session.scalars(
        select(LLMCall).where(LLMCall.job_id.in_([uuid.UUID(j) for j in job_ids]))
    ).all()
    worst: dict[int, float] = {}
    if reservations.exists():
        for line in reservations.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            worst[entry["reservation_id"]] = entry["worst_case_usd"]
    known = sum(c.cost_inr or 0.0 for c in calls)
    unknown = [c for c in calls if c.cost_usd is None]
    missing = [c.id for c in unknown if c.id not in worst]
    if missing:
        raise RuntimeError(f"no recorded worst case for unknown-cost requests {missing}")
    return known, sum(worst[c.id] for c in unknown) * rate, len(unknown)


async def paid_landscapes(
    stage: Stage,
    step: str,
    prepared: Path,
    topics: Sequence[SnapshotTopic],
    out_dir: Path,
    base: Settings,
    embedder: Any,
    *,
    provider: Provider | None = None,
    spend: Phase6Spend | None = None,
    root: Path = EVAL_ROOT,
) -> list[dict[str, Any]]:
    """P1 or P2: one recorded, paid landscape per topic, each admitted by the ledger first."""
    from app.llm.providers import make_provider

    spend = spend or Phase6Spend()
    ws = workspace(prepared, out_dir, "paid", base, root=root)
    worst = landscape_worst_estimate_inr(ws.settings)
    if step == "P2":
        p2_start_rule(spend, worst)
    replies, reservations = out_dir / "replies", out_dir / "reservations.jsonl"
    recording = RecordingProvider(provider or make_provider(ws.settings), replies)
    log = RequestLog(base.landscape_model)
    rate = float(ws.settings.usd_to_inr or 0.0)
    results: list[dict[str, Any]] = []
    engine = make_engine(ws.settings.database_url)
    try:
        with Session(engine) as session:
            for topic in topics:
                try:
                    cap = admit_landscape(spend, step, worst)
                except BudgetRefused as stop:
                    results.append({"topic": topic.id, "stopped": str(stop)})
                    if step == "P1":
                        break
                    cap = 0.0  # P2: the remaining landscapes take the budget fallback (section 15)
                settings = ws.settings.model_copy(
                    update={"max_cost_inr_per_job": min(ws.settings.max_cost_inr_per_job, cap)}
                )
                slug = _slug(topic.text)
                inputs = checks.capture_inputs(session, slug)
                topic_row = checks.topic_row(session, slug)
                before = checks.db_state(session, topic_row.id if topic_row else None)
                mark = log.mark()
                started = time.monotonic()
                dto: LandscapeDTO | None = None
                error: BaseException | None = None
                try:
                    report = await stage.build(
                        topic.text,
                        session,
                        settings=settings,
                        make_client=client_factory(
                            LoggingProvider(recording, log),
                            concurrency=settings.llm_concurrency,
                            sleep=None,
                            wrap_ledger=lambda ledger: RecordingLedger(ledger, reservations),
                        ),
                        embedder=embedder,
                        force=True,
                    )
                    dto = report.dto
                except Exception as exc:  # noqa: BLE001 - recorded; the run goes on
                    session.rollback()
                    error = exc
                seconds = time.monotonic() - started
                after = checks.db_state(session, topic_row.id if topic_row else None)
                new_jobs = [j for j, _ in after.jobs if j not in dict(before.jobs)]
                known, unknown_worst, unknown = _job_spend(session, new_jobs, reservations, rate)
                for job in new_jobs:
                    spend.add(
                        {
                            "step": step,
                            "run_id": out_dir.name,
                            "topic_id": topic.id,
                            "job_id": job,
                            "known_inr": known if job == new_jobs[0] else 0.0,
                            "unknown_worst_inr": unknown_worst if job == new_jobs[0] else 0.0,
                            "unknown_requests": unknown if job == new_jobs[0] else 0,
                            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                        }
                    )
                results.append(
                    {
                        "topic": topic.id,
                        "group": topic.group,
                        "usable": len(inputs.usable) if inputs else None,
                        "seconds": seconds,
                        "known_inr": known,
                        "unknown_worst_inr": unknown_worst,
                        "requests": log.as_dicts(mark),
                        "error": _error_info(stage, error),
                        "dto": json.loads(to_json(dto)) if dto is not None else None,
                    }
                )
    finally:
        engine.dispose()
    return results


# ----------------------------------------------------------------------- paid steps


async def cmd_paid_landscapes(
    step: str,
    stage: Stage,
    base: Settings,
    embedder: Any,
    *,
    round_: int | None = None,
    provider: Provider | None = None,
    root: Path = EVAL_ROOT,
) -> dict[str, Any]:
    """P1 (development, one prompt round) or P2 (held-out, once)."""
    require_offline()
    if base.landscape_model != "claude-haiku-5-5":
        raise RunRefused("the landscape model must be claude-haiku-5-5 (A1)")
    split = "dev" if step == "P1" else "heldout"
    sources = _sources(split, root)
    if step == "P1":
        if round_ is None or not 1 <= round_ <= 3:
            raise RunRefused("P1 has at most 3 prompt rounds: --round 1, 2 or 3")
        out_root = root / "phase6" / "paid-dev" / f"round-{round_}"
    else:
        out_root = root / "phase6" / "paid-heldout"
    spend = Phase6Spend(root / "phase6" / "spend.json")
    record = system_record(base)
    _claim(
        out_root / RESULT,
        {"step": step, "system": record},
        f"paid step {step} {out_root.name}",
    )
    results: list[dict[str, Any]] = []
    for n, (directory, topics) in enumerate(sources):
        chosen = [t for t in topics if step == "P1" or t.group in ("in_scope", "out_of_scope")]
        results += await paid_landscapes(
            stage,
            step,
            directory / PREPARED,
            chosen,
            out_root / f"source-{n}",
            base,
            embedder,
            provider=provider,
            spend=spend,
            root=root,
        )
    payload = {
        "status": "complete",
        "step": step,
        "system": record,
        "landscapes": results,
    }
    _write(out_root / RESULT, payload)
    return payload


async def cmd_paid_extract(
    app_copy: Path,
    base: Settings,
    embedder: Any,
    *,
    provider: Provider | None = None,
    root: Path = EVAL_ROOT,
) -> dict[str, Any]:
    """X: extraction of grpo and mi on a copy of the main session's app.db copy, recorded. The
    result database is then the `--app-copy` of `snapshot --split dev`."""
    from app.llm.providers import make_provider
    from app.pipeline.extract import extract_topic
    from eval.our_topics import copy_database

    require_offline()
    out_dir = root / "phase6" / "x"
    database = out_dir / "app.db"
    _claim(out_dir / RESULT, {"step": "X"}, "paid step X")
    copy_database(app_copy, database, root=root)
    settings = run_settings(base, database, out_dir / "data", root=root)
    spend = Phase6Spend(root / "phase6" / "spend.json")
    replies, reservations = out_dir / "replies", out_dir / "reservations.jsonl"
    recording = RecordingProvider(provider or make_provider(settings), replies)
    rate = float(settings.usd_to_inr or 0.0)
    rows: list[dict[str, Any]] = []
    engine = make_engine(settings.database_url)
    try:
        with Session(engine) as session:
            for slug in ("grpo", "mi"):
                admit_extraction(spend, settings.max_cost_inr_per_job)
                before = {
                    j
                    for j, _ in checks.db_state(
                        session, getattr(checks.topic_row(session, slug), "id", None)
                    ).jobs
                }
                error: str | None = None
                try:
                    await extract_topic(
                        slug,
                        session,
                        settings=settings,
                        make_client=client_factory(
                            recording,
                            concurrency=settings.llm_concurrency,
                            sleep=None,
                            wrap_ledger=lambda ledger: RecordingLedger(ledger, reservations),
                        ),
                        embedder=embedder,
                    )
                except Exception as exc:  # noqa: BLE001 - recorded; charged below
                    session.rollback()
                    error = f"{type(exc).__name__}: {exc}"
                topic = checks.topic_row(session, slug)
                jobs = [
                    j
                    for j, _ in checks.db_state(session, topic.id if topic else None).jobs
                    if j not in before
                ]
                known, unknown_worst, unknown = _job_spend(session, jobs, reservations, rate)
                spend.add(
                    {
                        "step": "X",
                        "run_id": "x",
                        "topic_id": slug,
                        "job_id": ",".join(jobs),
                        "known_inr": known,
                        "unknown_worst_inr": unknown_worst,
                        "unknown_requests": unknown,
                        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    }
                )
                rows.append(
                    {
                        "topic": slug,
                        "known_inr": known,
                        "unknown_worst_inr": unknown_worst,
                        "error": error,
                    }
                )
    finally:
        engine.dispose()
    payload = {
        "status": "complete",
        "step": "X",
        "topics": rows,
        "database": str(database),
    }
    _write(out_dir / RESULT, payload)
    return payload


async def cmd_score_paid(
    stage: Stage, base: Settings, embedder: Any, *, root: Path = EVAL_ROOT
) -> dict[str, Any]:
    """Step 9, offline, once: M1 to M8 and M10 on P2's recorded replies, S4 to S6 and S18 on
    the model-written documents, S11 by replaying the recordings through `FixtureProvider` on a
    fresh copy, and B0 against B1 on the deterministic sections."""
    require_offline()
    paid_root = root / "phase6" / "paid-heldout"
    paid = json.loads((paid_root / RESULT).read_text(encoding="utf-8"))
    if paid.get("status") != "complete":
        raise RunRefused("P2 has not completed")
    b0 = json.loads((root / "phase6" / "heldout-score" / RESULT).read_text(encoding="utf-8"))
    b0_docs = {
        t["topic"]: LandscapeDTO.model_validate(t["dto"]) for t in b0["topics"] if t.get("dto")
    }
    out_dir = root / "phase6" / "paid-score"
    _claim(out_dir / RESULT, {"system": system_record(base)}, "P2 scoring")
    in_scope = {k for k, v in HELDOUT_GROUPS.items() if v == "in_scope"}
    rows: dict[str, Any] = {}
    rates: dict[str, metrics.ReplyRates] = {}
    seconds: list[float] = []
    log = RequestLog(base.landscape_model)
    sources = _sources("heldout", root)
    for n, (directory, topics) in enumerate(sources):
        ws = workspace(directory / PREPARED, out_dir, f"replay-{n}", base, root=root)
        replies = paid_root / f"source-{n}" / "replies"
        provider = FixtureProvider(replies)
        engine = make_engine(ws.settings.database_url)
        try:
            with Session(engine) as session:
                for entry in paid["landscapes"]:
                    topic = next((t for t in topics if t.id == entry["topic"]), None)
                    if topic is None or entry.get("dto") is None:
                        continue
                    dto = LandscapeDTO.model_validate(entry["dto"])
                    replay = await build(
                        stage,
                        session,
                        topic.text,
                        ws,
                        provider,
                        log,
                        embedder,
                        force=True,
                    )
                    row: dict[str, Any] = {
                        "S4": asdict(checks.check_s4(dto)),
                        "S5": asdict(checks.check_s5(dto)),
                        "S6": asdict(checks.check_s6(dto)),
                        "S18": asdict(checks.check_s18(dto)),
                        "requests": len(entry.get("requests", [])),
                        "known_inr": entry.get("known_inr"),
                        "unknown_worst_inr": entry.get("unknown_worst_inr"),
                    }
                    row["S11_replay"] = (
                        asdict(checks.check_s11(dto, replay.dto))
                        if replay.dto is not None
                        else {
                            "passed": False,
                            "failures": [f"replay failed: {replay.error}"],
                        }
                    )
                    if topic.id in b0_docs:
                        row["S11_b0_vs_b1"] = asdict(
                            checks.check_s11(b0_docs[topic.id], dto, sections="deterministic")
                        )
                    rows[topic.id] = row
                    if topic.id in in_scope:
                        rates[topic.id] = metrics.reply_rates(dto)
                        seconds.append(float(entry["seconds"]))
        finally:
            engine.dispose()
    payload = {
        "status": "complete",
        "topics": rows,
        "rates_in_scope": metrics.pooled_reply_rates(rates),
        "per_topic_rates": {k: asdict(v) for k, v in rates.items()},
        "M10_latency": metrics.latency(seconds),
    }
    _write(out_dir / RESULT, payload)
    return payload


def run_paid(
    command: str, args: argparse.Namespace, stage: Stage, base: Settings, embedder: Any
) -> int:
    if command == "paid-dev":
        asyncio.run(cmd_paid_landscapes("P1", stage, base, embedder, round_=args.round))
    elif command == "paid-heldout":
        asyncio.run(cmd_paid_landscapes("P2", stage, base, embedder))
    elif command == "paid-extract":
        if args.app_copy is None:
            raise RunRefused("paid-extract needs --app-copy")
        asyncio.run(cmd_paid_extract(args.app_copy, base, embedder))
    else:
        asyncio.run(cmd_score_paid(stage, base, embedder))
    return 0


# -------------------------------------------------------------------------- commands


def _embedder() -> Any:
    from app.ml.embedder import get_embedder

    return get_embedder()


def _settings() -> Settings:
    from app.config import get_settings

    return get_settings()


async def cmd_snapshot(
    split: str,
    app_copy: Path | None,
    base: Settings,
    embedder: Any,
    *,
    root: Path = EVAL_ROOT,
) -> dict[str, Any]:
    require_offline()
    if base.usd_to_inr is None:
        raise RunRefused("USD_TO_INR must be set (the extraction replay's budget is in INR)")
    phase6 = root / "phase6"
    done: dict[str, Any] = {}
    if split == "dev":
        sources: list[tuple[str, Path, list[SnapshotTopic]]] = [
            (
                DEV_RUN,
                root / "runs" / DEV_RUN / "eval.db",
                frame_topics(root / "runs" / DEV_RUN, None),
            )
        ]
        if app_copy is not None:
            sources.append(("app", app_copy, app_topics()))
        base_dir = phase6 / "dev"
    else:
        run = root / "runs" / HELDOUT_RUN
        sources = [(HELDOUT_RUN, run / "eval.db", frame_topics(run, HELDOUT_GROUPS))]
        base_dir = phase6 / "heldout"
    for name, original, topics in sources:
        directory = base_dir / name
        make_snapshot(original, directory, source=name, root=root)
        outcomes = await prepare_snapshot(
            directory, topics, settings=base, embedder=embedder, root=root
        )
        done[name] = [asdict(o) for o in outcomes]
    return done


def _sources(split: str, root: Path) -> list[tuple[Path, list[SnapshotTopic]]]:
    base_dir = root / "phase6" / ("dev" if split == "dev" else "heldout")
    out = []
    for directory in (
        sorted(p for p in base_dir.iterdir() if (p / MANIFEST).exists())
        if base_dir.exists()
        else []
    ):
        topics = [
            SnapshotTopic(
                p.id,
                p.text,
                (HELDOUT_GROUPS.get(p.id, "unlisted") if split == "heldout" else "development"),
            )
            for p in prepared_topics(directory)
        ]
        out.append((directory, topics))
    if not out:
        raise RunRefused(
            f"no prepared {split} snapshot under {base_dir}: run the snapshot step first"
        )
    return out


async def cmd_score(
    split: str,
    run_id: str | None,
    stage: Stage,
    base: Settings,
    embedder: Any,
    *,
    root: Path = EVAL_ROOT,
    codec: ReplyCodec | None = None,
) -> dict[str, Any]:
    require_offline()
    codec = codec or ReplyCodec()
    sources = _sources(split, root)
    if split == "heldout":
        if codec.provisional:
            raise RunRefused(
                "the reply codec is provisional: bind it to the contract's label_v1 and "
                "overview_v1 schemas before the single held-out scoring"
            )
        out_dir = root / "phase6" / "heldout-score"
        in_scope = tuple(k for k, v in HELDOUT_GROUPS.items() if v == "in_scope")
    else:
        if not run_id:
            raise RunRefused("a development scoring run needs --run-id")
        out_dir = root / "phase6" / "dev-score" / run_id
        in_scope = ()
    record = system_record(base)
    record["snapshots"] = {
        str(d): json.loads((d / MANIFEST).read_text(encoding="utf-8"))
        .get("prepared", {})
        .get("sha256")
        for d, _ in sources
    }
    _claim(
        out_dir / RESULT,
        {"split": split, "system": record},
        f"{split} scoring {out_dir.name}",
    )
    payload = await score(
        stage,
        sources,
        out_dir,
        base,
        embedder,
        ScoringOptions(in_scope=in_scope, codec=codec, root=root),
    )
    result = {"status": "complete", "split": split, "system": record, **payload}
    _write(out_dir / RESULT, result)
    return result


def _plan(command: str, args: argparse.Namespace) -> str:
    plans = {
        "snapshot": (
            f"snapshot --split {getattr(args, 'split', '')}: copy the recorded database(s) "
            f"read-only under {DEV_DIR if getattr(args, 'split', '') == 'dev' else HELDOUT_DIR}, "
            "record sha256, "
            "replay each topic's extraction from its cached insights (0 requests; any request "
            "refused), check the selection is unchanged, build graphs in frame order. Offline."
        ),
        "dev": (
            f"development scoring {getattr(args, 'run_id', '')}: B0 builds (refusing stand-in), "
            "S1-S19, planted P1-P21, S14 on 3 topics. Offline, zero spend."
        ),
        "score-heldout": (
            f"held-out scoring ONCE into {HELDOUT_SCORE}: B0 builds, S1-S19, planted P1-P21. "
            "Offline, zero spend. Refuses if run before."
        ),
        "paid-dev": (
            "PAID P1: real landscape calls on development topics, recorded; admitted by the "
            "Phase 6 ledger (cap INR 25, P1 sub-cap INR 8). Anthropic API only."
        ),
        "paid-extract": (
            "PAID X: extraction of grpo and mi on a copy of the app.db copy, recorded; admitted "
            "against the INR 30 X cap. Anthropic API only."
        ),
        "paid-heldout": (
            "PAID P2: 13 held-out landscapes, recorded, once; P2 start rule of section 15. "
            "Anthropic API only."
        ),
        "score-paid": "offline scoring of P2's recorded replies ONCE: M1-M8, M10, S4-S6, S18, S11.",
    }
    return plans[command]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 6 evaluation (offline unless marked PAID).")
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot")
    snap.add_argument("--split", choices=["dev", "heldout"], required=True)
    snap.add_argument(
        "--app-copy", type=Path, help="a copy of data/app.db made by the main session"
    )
    dev = sub.add_parser("dev")
    dev.add_argument("--run-id", required=True)
    sub.add_parser("score-heldout")
    paid_dev = sub.add_parser("paid-dev")
    paid_dev.add_argument("--round", type=int, required=True)
    paid_x = sub.add_parser("paid-extract")
    paid_x.add_argument("--app-copy", type=Path, required=True)
    sub.add_parser("paid-heldout")
    sub.add_parser("score-paid")
    for p in sub.choices.values():
        p.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv)
    print(_plan(args.command, args))
    if not args.yes:
        print("nothing run: re-run with --yes", file=sys.stderr)
        return 2
    try:
        if args.command == "snapshot":
            done = asyncio.run(cmd_snapshot(args.split, args.app_copy, _settings(), _embedder()))
            for name, rows in done.items():
                for row in rows:
                    print(f"{name:<8} {row['id']:<22} {row['outcome']:<18} {row['detail']}")
        elif args.command in ("dev", "score-heldout"):
            split = "dev" if args.command == "dev" else "heldout"
            result = asyncio.run(
                cmd_score(
                    split,
                    getattr(args, "run_id", None),
                    bind_stage(),
                    _settings(),
                    _embedder(),
                )
            )
            print(json.dumps(result["summary"]["structural"]["by_check"], indent=2))
        else:
            return run_paid(args.command, args, bind_stage(), _settings(), _embedder())
    except (RunRefused, EvalSafetyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
