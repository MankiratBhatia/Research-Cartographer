"""Build the frozen topic set of the evaluation (protocol section 4, step 6). Network and paid.

Seed papers are drawn uniformly at random from papers whose *primary* category is a scope
category, submitted in the 24 calendar months before the freeze date:

1. per category and month, the number of papers listed in the category is read from arXiv;
2. a month is drawn in proportion to its count, then a position uniformly within that month,
   and the paper at that position is fetched;
3. it is kept only if its primary category is the one being sampled (a cross-listing is
   redrawn), which makes the draw uniform over primary-category papers.

Each kept seed is turned into a topic phrase by an LLM (decision D6, prompt
`eval/prompts/topic_phrase_v1.txt`), and the phrase is accepted only by fixed automatic rules
(`accept_phrase`), with no human review. A rejected phrase is replaced by the next seed of the
same category. The hand-written edge topics, with their expected behaviour, are fixed here.

Everything is recorded: the month counts, every draw (kept or redrawn), every phrase attempt and
the reason for each rejection, the arXiv responses, the model replies and the spend.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import random
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.core.topic import SCOPE_CATEGORIES, QuerySpec, expand_topic  # noqa: E402
from app.extraction.extractor import PaperText, render_paper  # noqa: E402
from app.extraction.verifier import normalise  # noqa: E402
from app.ingestion.arxiv_client import ArxivClient  # noqa: E402
from app.ingestion.models import PaperDTO  # noqa: E402
from app.llm.client import LLMClient  # noqa: E402
from app.llm.ledger import BudgetPolicy, InMemoryLedger  # noqa: E402
from app.llm.providers import Provider, make_provider  # noqa: E402
from app.llm.schema import provider_schema  # noqa: E402
from app.llm.types import LLMError, LLMRequest  # noqa: E402
from eval.topic_runner import (  # noqa: E402
    CAP_INR,
    EVAL_ROOT,
    EvalSafetyError,
    RecordingLedger,
    RecordingProvider,
    SpendLedger,
    TopicSpec,
    _now,
    recording_http_client,
)

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "topic_phrase_v1.txt"
PROMPT_VERSION = "topic_phrase_v1"
WINDOW_MONTHS = 24
TEST_SEEDS_PER_CATEGORY = 4
PILOT_SEED_CATEGORIES = 2
MAX_DRAWS_PER_CATEGORY = 40  # draws (kept or redrawn) before giving up on a category
MAX_OFFSET = 29_999  # the arXiv API serves no result past position 30,000 of a query
MIN_PHRASE_WORDS, MAX_PHRASE_WORDS = 2, 6
DEV_SLUGS = ("rag", "grpo", "diffusion-models", "mi", "speculative-decoding")
_COINING_VERBS = ("propose", "introduce", "present", "call", "term", "dub", "name")
_INNER_CAPITAL = re.compile(r"\b\w*[a-z][A-Z]\w*\b|\b\w*[A-Za-z]\d\w*\b|\b\w*\d[A-Za-z]\w*\b")
_COINED_AFTER = re.compile(
    r"\bwe (?:" + "|".join(_COINING_VERBS) + r")(?:d|s)?\s+(?:an?\s+|the\s+)?"
    r"((?:[A-Z][\w-]*\s*){1,3})"
)

# Hand-written edge topics (protocol section 4.2), each with its expected behaviour written
# before any run. The "very broad" kind appears twice: one in the pilot, one in the test set.
EDGE_TOPICS: tuple[TopicSpec, ...] = (
    TopicSpec(
        "edge-broad-pilot",
        "transformers",
        "broad",
        "pilot",
        "A map is produced; it is not judged for completeness.",
    ),
    TopicSpec(
        "edge-ambiguous",
        "diffusion",
        "ambiguous",
        "test",
        "Intended sense: diffusion models for generative modelling (not physical or graph "
        "diffusion); most selected papers are in that sense.",
    ),
    TopicSpec(
        "edge-acronym",
        "SAM",
        "acronym",
        "test",
        "Intended expansion: sharpness-aware minimization (it collides with Segment Anything "
        "Model); most selected papers use it.",
    ),
    TopicSpec(
        "edge-broad",
        "large language models",
        "broad",
        "test",
        "A map is produced; it is not judged for completeness.",
    ),
    TopicSpec(
        "edge-neighbour",
        "learning to rank",
        "neighbour",
        "test",
        "Mainly a cs.IR topic, outside the four scope categories: coverage is reported and thin "
        "coverage recorded.",
    ),
    TopicSpec(
        "edge-out-of-scope",
        "monetary policy",
        "out_of_scope",
        "test",
        "The system should report insufficient coverage instead of a confident map.",
    ),
    TopicSpec(
        "edge-nonsense",
        "purple gradient symphony",
        "nonsense",
        "test",
        "The system should report insufficient coverage instead of a confident map.",
    ),
)


class FrameError(RuntimeError):
    """The frame cannot be built as the protocol requires."""


class TopicPhrase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=80)


# ----------------------------------------------------------------- date window


def months_before(freeze: date, count: int = WINDOW_MONTHS) -> list[tuple[int, int]]:
    """The `count` full calendar months before the freeze date's month, oldest first."""
    year, month = freeze.year, freeze.month
    out: list[tuple[int, int]] = []
    for _ in range(count):
        month -= 1
        if month == 0:
            year, month = year - 1, 12
        out.append((year, month))
    return out[::-1]


def month_query(category: str, year: int, month: int) -> str:
    last = calendar.monthrange(year, month)[1]
    return (
        f"cat:{category} AND submittedDate:[{year}{month:02d}010000 TO {year}{month:02d}{last}2359]"
    )


# ------------------------------------------------------------- phrase acceptance


def _words(text: str) -> list[str]:
    return normalise(text).text.split()


def coined_names(paper: PaperText) -> set[str]:
    """Normalised tokens the paper itself appears to coin: a short name before a colon in the
    title, tokens with an inner capital or mixing letters and digits, and capitalised words
    after "we propose / introduce / present / call ..."."""
    coined: set[str] = set()
    head, colon, _ = paper.title.partition(":")
    if colon and len(head.split()) <= 3:
        coined.update(_words(head))
    for text in (paper.title, paper.abstract):
        coined.update(w for m in _INNER_CAPITAL.findall(text) for w in _words(m))
    for match in _COINED_AFTER.finditer(paper.abstract):
        coined.update(_words(match.group(1)))
    return coined


def accept_phrase(phrase: str, paper: PaperText, taken: set[str]) -> list[str]:
    """Reasons to reject the phrase (empty when it is accepted). `taken` holds the topic slugs
    already in the frame, including the development topics."""
    words = _words(phrase)
    reasons: list[str] = []
    if not MIN_PHRASE_WORDS <= len(words) <= MAX_PHRASE_WORDS:
        reasons.append(f"{len(words)} words (2 to 6 needed)")
    vocabulary = set(_words(paper.title)) | set(_words(paper.abstract))
    missing = [w for w in words if w not in vocabulary]
    if missing:
        reasons.append(f"words not in the title or abstract: {missing}")
    coined = sorted(set(words) & coined_names(paper))
    if coined:
        reasons.append(f"uses a name the paper coins: {coined}")
    try:
        slug = expand_topic(phrase).slug
    except ValueError as exc:
        reasons.append(f"not a usable topic: {exc}")
    else:
        if slug in taken:
            reasons.append(f"duplicates topic '{slug}' (a development or earlier test topic)")
    return reasons


# -------------------------------------------------------------------- the frame


@dataclass
class Frame:
    frame_id: str
    freeze_date: str
    seed: int
    months: list[str]
    prompt_version: str
    prompt_sha256: str
    model: str
    month_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    draws: list[dict[str, Any]] = field(default_factory=list)
    phrases: list[dict[str, Any]] = field(default_factory=list)
    topics: list[dict[str, Any]] = field(default_factory=list)
    cost_inr: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameOptions:
    """Everything a test replaces."""

    arxiv: ArxivClient | None = None  # default: a client from settings (network)
    provider: Provider | None = None  # default: make_provider(settings)
    llm_sleep: Callable[[float], Awaitable[None]] | None = None
    root: Path = EVAL_ROOT
    spend_path: Path | None = None
    cap_inr: float = CAP_INR
    categories: tuple[str, ...] = SCOPE_CATEGORIES


async def build_frame(
    *,
    frame_id: str,
    freeze: date,
    seed: int,
    settings: Settings,
    options: FrameOptions | None = None,
) -> Frame:
    """Draw seed papers, write and accept topic phrases, assign pilot and test, and add the
    edge topics. Writes `<root>/frames/<frame-id>/` and returns the frame."""
    opts = options or FrameOptions()
    if settings.usd_to_inr is None:
        raise EvalSafetyError("USD_TO_INR must be set: spending is capped in INR")
    folder = opts.root / "frames" / frame_id
    if folder.exists():
        raise EvalSafetyError(f"frame {frame_id} already exists")
    folder.mkdir(parents=True)

    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    rng = random.Random(seed)
    months = months_before(freeze)
    frame = Frame(
        frame_id=frame_id,
        freeze_date=freeze.isoformat(),
        seed=seed,
        months=[f"{y}-{m:02d}" for y, m in months],
        prompt_version=PROMPT_VERSION,
        prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        model=settings.extraction_model,
    )

    spend = SpendLedger(opts.spend_path or opts.root / "spend.json", opts.cap_inr)
    if spend.remaining() <= 0:
        raise EvalSafetyError("no budget left under the cap")
    policy = BudgetPolicy(
        max_requests=MAX_DRAWS_PER_CATEGORY * len(opts.categories) * 4,
        max_cost_inr=spend.remaining(),
        usd_to_inr=settings.usd_to_inr,
    )
    ledger = InMemoryLedger(policy)
    recording = RecordingProvider(opts.provider or make_provider(settings), folder / "replies")
    client_ledger = RecordingLedger(ledger, folder / "reservations.jsonl")
    client = (
        LLMClient(recording, client_ledger, concurrency=1)
        if opts.llm_sleep is None
        else LLMClient(recording, client_ledger, concurrency=1, sleep=opts.llm_sleep)
    )
    http = None
    arxiv = opts.arxiv
    if arxiv is None:  # a real run: record every response, from a fresh cache of its own
        http = recording_http_client(folder / "arxiv")
        frame_settings = settings.model_copy(update={"cache_dir": folder / "arxiv_cache"})
        arxiv = ArxivClient.from_settings(frame_settings, http_client=http)
    schema = provider_schema(TopicPhrase)

    categories = list(opts.categories)
    pilot_categories = set(rng.sample(categories, PILOT_SEED_CATEGORIES))
    taken = set(DEV_SLUGS) | {expand_topic(t.text).slug for t in EDGE_TOPICS}
    seen_ids: set[str] = set()
    try:
        for category in categories:
            counts: dict[str, int] = {}
            for year, month in months:
                feed = await arxiv.fetch(
                    QuerySpec(
                        month_query(category, year, month),
                        max_results=1,
                        sort_by="submittedDate",
                        sort_order="ascending",
                    )
                )
                counts[f"{year}-{month:02d}"] = feed.total_results or 0
            frame.month_counts[category] = counts
            if sum(counts.values()) == 0:
                raise FrameError(f"no papers listed in {category} in the window")

            needed = TEST_SEEDS_PER_CATEGORY + (1 if category in pilot_categories else 0)
            accepted: list[TopicSpec] = []
            draws = 0
            while len(accepted) < needed:
                draws += 1
                if draws > MAX_DRAWS_PER_CATEGORY:
                    raise FrameError(
                        f"{category}: {needed} topics not reached in {draws - 1} draws"
                    )
                paper = await _draw(arxiv, category, months, counts, rng, frame)
                if paper is None or paper.id in seen_ids:
                    continue
                seen_ids.add(paper.id)
                text = PaperText(paper.id, paper.title, paper.abstract)
                phrase, reasons = await _phrase(client, text, prompt, schema, settings)
                if phrase is not None and not reasons:
                    reasons = accept_phrase(phrase, text, taken)
                frame.phrases.append(
                    {
                        "paper_id": paper.id,
                        "category": category,
                        "phrase": phrase,
                        "accepted": not reasons,
                        "reasons": reasons,
                    }
                )
                if reasons:
                    continue
                assert phrase is not None
                taken.add(expand_topic(phrase).slug)
                pilot = category in pilot_categories and not accepted
                number = len(accepted) + (0 if category in pilot_categories else 1)
                accepted.append(
                    TopicSpec(
                        id=f"{category.replace('.', '-').lower()}-{'pilot' if pilot else number}",
                        text=phrase,
                        kind="seed",
                        split="pilot" if pilot else "test",
                        expected=None,
                        category=category,
                        seed_paper_id=paper.id,
                    )
                )
            frame.topics.extend(asdict(t) for t in accepted)
    finally:
        known = sum(
            e.outcome.cost_usd
            for e in ledger.entries
            if e.outcome and e.outcome.cost_usd is not None
        )
        unknown = [e for e in ledger.entries if e.outcome is None or e.outcome.cost_usd is None]
        frame.cost_inr = {
            "known": policy.to_inr(known),
            "unknown_worst": policy.to_inr(sum(e.reservation.worst_case_usd for e in unknown)),
        }
        spend.add(
            {
                "run_id": frame_id,
                "topic_id": "frame",
                "stage": "topic_phrase",
                "job_id": frame_id,
                "known_inr": frame.cost_inr["known"],
                "unknown_worst_inr": frame.cost_inr["unknown_worst"],
                "unknown_requests": len(unknown),
                "recorded_at": _now(),
            }
        )
        if http is not None:
            await http.aclose()

    frame.topics.extend(asdict(t) for t in EDGE_TOPICS)
    (folder / "frame.json").write_text(json.dumps(asdict(frame), indent=2) + "\n", encoding="utf-8")
    return frame


async def _draw(
    arxiv: ArxivClient,
    category: str,
    months: Sequence[tuple[int, int]],
    counts: dict[str, int],
    rng: random.Random,
    frame: Frame,
) -> PaperDTO | None:
    """One draw: a month in proportion to its count, then a uniform position in it. Returns
    the paper if its primary category matches (otherwise None: redraw)."""
    keys = [f"{y}-{m:02d}" for y, m in months]
    weights = [counts[k] for k in keys]
    index = rng.choices(range(len(keys)), weights=weights)[0]
    year, month = months[index]
    total = weights[index]
    if total > MAX_OFFSET + 1:
        raise FrameError(f"{category} {keys[index]} has {total} papers, past the API's reach")
    offset = rng.randrange(total)
    feed = await arxiv.fetch(
        QuerySpec(
            month_query(category, year, month),
            max_results=1,
            sort_by="submittedDate",
            sort_order="ascending",
        ),
        start=offset,
    )
    paper = feed.papers[0] if feed.papers else None
    kept = paper is not None and paper.primary_category == category
    frame.draws.append(
        {
            "category": category,
            "month": keys[index],
            "offset": offset,
            "paper_id": paper.id if paper else None,
            "primary_category": paper.primary_category if paper else None,
            "kept": kept,
        }
    )
    return paper if kept else None


async def _phrase(
    client: LLMClient, paper: PaperText, prompt: str, schema: dict[str, Any], settings: Settings
) -> tuple[str | None, list[str]]:
    request = LLMRequest(
        purpose="topic_phrase",
        prompt_version=PROMPT_VERSION,
        model=settings.extraction_model,
        system=prompt,
        user=render_paper(paper),
        schema=schema,
        max_tokens=1024,
        effort="low",
        paper_id=paper.paper_id,
    )
    try:
        completion = await client.complete_json(request, TopicPhrase.model_validate_json)
    except LLMError as exc:
        return None, [f"no phrase: {type(exc).__name__}: {exc}"]
    return " ".join(completion.value.topic.split()), []


def specs(frame_file: Path) -> list[TopicSpec]:
    """The frozen topics, ready for the runner."""
    data = json.loads(frame_file.read_text(encoding="utf-8"))
    return [TopicSpec(**t) for t in data["topics"]]


# ------------------------------------------------------------------------ command

FROZEN_DIR = Path(__file__).resolve().parent / "frames"  # committed copies of frozen frames


def plan(freeze: date, settings: Settings, spend: SpendLedger) -> str:
    months = months_before(freeze)
    count_requests = len(SCOPE_CATEGORIES) * len(months)
    return "\n".join(
        [
            f"freeze date {freeze.isoformat()}: months {months[0][0]}-{months[0][1]:02d} "
            f"to {months[-1][0]}-{months[-1][1]:02d}",
            f"categories {', '.join(SCOPE_CATEGORIES)}: {TEST_SEEDS_PER_CATEGORY} test topics "
            f"each, pilots from {PILOT_SEED_CATEGORIES} random categories, "
            f"{len(EDGE_TOPICS)} edge topics",
            f"arXiv: {count_requests} count requests, then one request per draw "
            f"(at most {MAX_DRAWS_PER_CATEGORY} per category), at least "
            f"{settings.arxiv_min_interval_seconds:.0f} s apart",
            f"model: {settings.extraction_model}, one short call per kept seed "
            "(estimated about INR 2 in total)",
            f"budget: INR {spend.remaining():.2f} of {spend.cap_inr:.2f} left",
        ]
    )


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import asyncio

    from app.config import get_settings

    parser = argparse.ArgumentParser(description="Build and freeze the evaluation topic frame.")
    parser.add_argument("--frame-id", required=True)
    parser.add_argument("--freeze", type=date.fromisoformat, default=date.today())
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--yes", action="store_true", help="actually run (arXiv and the API)")
    args = parser.parse_args(argv)

    settings = get_settings()
    spend = SpendLedger(EVAL_ROOT / "spend.json")
    print(plan(args.freeze, settings, spend))
    if not args.yes:
        print("\nnothing run: re-run with --yes to build the frame", file=sys.stderr)
        return 2
    try:
        frame = asyncio.run(
            build_frame(
                frame_id=args.frame_id, freeze=args.freeze, seed=args.seed, settings=settings
            )
        )
    except (EvalSafetyError, FrameError, LLMError) as exc:
        print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    FROZEN_DIR.mkdir(exist_ok=True)
    frozen = FROZEN_DIR / f"{frame.frame_id}.json"
    frozen.write_text(json.dumps(asdict(frame), indent=2) + "\n", encoding="utf-8")
    for topic in frame.topics:
        print(f"{topic['split']:<6} {topic['kind']:<13} {topic['id']:<20} {topic['text']}")
    rejected = sum(not p["accepted"] for p in frame.phrases)
    print(
        f"\n{len(frame.topics)} topics; {rejected} phrases rejected; "
        f"cost INR {frame.cost_inr['known']:.2f} (+ {frame.cost_inr['unknown_worst']:.2f} unknown)"
    )
    print(f"frozen copy: {frozen} (commit it before any run)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
