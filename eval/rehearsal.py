"""A free rehearsal of the evaluation on real data: `python -m eval.rehearsal rag --yes`.

It exercises the real runner, pipeline and report against live arXiv and the real embedding
model, so problems show up before any money is spent, but replaces Claude with a local stand-in
(`StandInModel`) that never contacts any API and costs nothing. Its output is **not evaluation
data**: it lives in its own folder (`data/eval-rehearsal/`, with its own spend ledger, never the
protocol's), and only development topics may be rehearsed, so no test topic is ever seen early.

The stand-in quotes the first sentence of each abstract as its evidence, so claims really
ground; every number it produces measures the plumbing, not extraction quality.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import REPO_ROOT, Settings  # noqa: E402
from app.core.topic import expand_topic  # noqa: E402
from app.llm.types import LLMRequest, ProviderReply, TokenUsage  # noqa: E402
from eval.run_report import write_report  # noqa: E402
from eval.topic_frame import DEV_SLUGS  # noqa: E402
from eval.topic_runner import EvalSafetyError, RunOptions, TopicSpec, run_topics  # noqa: E402

REHEARSAL_ROOT = REPO_ROOT / "data" / "eval-rehearsal"
QUOTE_WORDS = 12


class StandInModel:
    """A local stand-in for Claude: no network, no cost. Quotes the start of the abstract."""

    name = "stand-in"

    def ledger_model(self, model: str) -> str:
        return model

    async def send(self, request: LLMRequest) -> ProviderReply:
        abstract = request.user.split("Abstract: ", 1)[-1].rsplit("\n</paper>", 1)[0]
        words = abstract.split()
        quote = " ".join(words[:QUOTE_WORDS])
        claim = {"text": "What the paper studies", "evidence": [quote]}
        output = {
            "problem": claim if len(words) >= 5 else None,
            "method_name": None,
            "method_summary": None,
            "contributions": [claim] if len(words) >= 5 else [],
            "techniques": [],
            "tasks": [],
            "datasets": [],
            "metrics": [],
            "limitations": [],
            "builds_on": [],
            "paper_type": "method",
            "novelty_claim": None,
            "confidence": 0.5,
        }
        # Zero tokens: the stand-in costs nothing, so the rehearsal's spend is a known 0.
        return ProviderReply(json.dumps(output), "end_turn", TokenUsage(0, 0))


def rehearsal_settings(settings: Settings) -> Settings:
    """The real settings, with a placeholder exchange rate when none is set: every cost in a
    rehearsal is a known 0, so the rate never turns into a real amount."""
    if settings.usd_to_inr is not None:
        return settings
    return settings.model_copy(update={"usd_to_inr": 1.0})


async def rehearse(
    topic: str,
    *,
    run_id: str,
    settings: Settings,
    options: RunOptions | None = None,
) -> dict[str, object]:
    slug = expand_topic(topic).slug
    if slug not in DEV_SLUGS:
        raise EvalSafetyError(
            f"only development topics may be rehearsed ({', '.join(DEV_SLUGS)}); "
            f"'{topic}' resolves to '{slug}'"
        )
    base = options or RunOptions()
    opts = RunOptions(
        provider=StandInModel(),
        arxiv_transport=base.arxiv_transport,
        arxiv_limiter=base.arxiv_limiter,
        embedder=base.embedder,
        ranking_config=base.ranking_config,
        llm_sleep=base.llm_sleep,
        k=base.k,
        root=base.root if options is not None else REHEARSAL_ROOT,
        extra_record={"rehearsal": True, "model_note": "local stand-in, not Claude"},
    )
    spec = TopicSpec(id=slug, text=topic, kind="seed", split="pilot")
    (result,) = await run_topics(
        [spec], run_id=run_id, settings=rehearsal_settings(settings), options=opts
    )
    report = write_report(run_id, root=opts.root)
    return {"result": result, "report": report}


def main(argv: Sequence[str] | None = None) -> int:
    from app.config import get_settings

    parser = argparse.ArgumentParser(description="Rehearse the evaluation for free on a dev topic.")
    parser.add_argument("topic", help=f"a development topic: {', '.join(DEV_SLUGS)}")
    parser.add_argument("--run-id", default="rehearsal-1")
    parser.add_argument("--yes", action="store_true", help="actually run (arXiv; no API, no cost)")
    args = parser.parse_args(argv)
    print(
        f"rehearsal of '{args.topic}' into {REHEARSAL_ROOT / 'runs' / args.run_id}: live arXiv, "
        "the real embedding model, a local stand-in instead of Claude (no API calls, no cost)"
    )
    if not args.yes:
        print("\nnothing run: re-run with --yes", file=sys.stderr)
        return 2
    try:
        outcome = asyncio.run(rehearse(args.topic, run_id=args.run_id, settings=get_settings()))
    except EvalSafetyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    result = outcome["result"]
    assert isinstance(result, dict)
    print(json.dumps({k: v for k, v in result.items() if k != "extract"}, indent=2, default=str))
    if "extract" in result:
        print(
            f"extract: {result['extract']['requests']} requests, "
            f"{result['extract']['seconds']:.1f} s (rank {result['extract']['rank_seconds']:.1f} s)"
        )
    print(f"report: {REHEARSAL_ROOT / 'runs' / args.run_id / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
