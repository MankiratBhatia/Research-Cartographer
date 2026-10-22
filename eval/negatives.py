"""Known negatives for the ranking evaluation: `python -m eval.negatives --seed 0`.

Our topic pools are almost entirely relevant, so a ranking has little room to be wrong. A
*known negative* is a paper retrieved for a different topic. Slipped into this topic's pool it
should rank below the real papers, and nobody has to judge it: where it came from is known.

Being from another topic does not make a paper irrelevant (RL for diffusion models belongs to
both GRPO and diffusion). So a candidate is **quarantined**, not used, when any of these hold:

    in-target-pool     the target's own search also returned it
    in-multiple-pools  two or more topics' searches returned it
    watch-term         it mentions one of the target's broad key terms
    checker-relevant   the rule checker (eval/checker.py) reads it as relevant to the target

Quarantined papers are written to a review file and are neither negatives nor positives.

Selection never looks at a ranker score (no embeddings, no BM25), only at ids and text, so the
negatives cannot be chosen to flatter a ranking method. Hard and easy tiers come from words
(see `terms.yaml`), not from similarity. Sampling is seeded, so a set is reproducible.

Dependency rule: no application imports beyond the pool types.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.checker import RELEVANT, RuleChecker, default_min_mentions  # noqa: E402
from eval.pools import EVAL_DIR, POOLS_DIR, EvalDataError, Pool, load_pool  # noqa: E402

SETS_DIR = EVAL_DIR / "negative_sets"
TERMS_PATH = SETS_DIR / "terms.yaml"
DEFAULT_N = 30
HARD_MIN_CONTEXT_TERMS = 2
TIERS = ("hard", "easy")


@dataclass(frozen=True)
class TopicTerms:
    kind: str
    names: list[str]
    watch: list[str]
    context: list[str]


@dataclass(frozen=True)
class Negative:
    id: str
    source: str  # the topic whose search returned it
    tier: str  # hard | easy


@dataclass(frozen=True)
class Quarantined:
    id: str
    source: str
    reasons: list[str]


@dataclass(frozen=True)
class NegativeSet:
    target: str
    seed: int
    requested: int
    selected: list[Negative]
    quarantined: list[Quarantined]
    shortfall: dict[str, int] = field(default_factory=dict)  # "source/tier" -> papers missing

    def ids(self, tier: str | None = None) -> list[str]:
        return [n.id for n in self.selected if tier is None or n.tier == tier]

    def to_json(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "seed": self.seed,
            "requested": self.requested,
            "selected": [{"id": n.id, "source": n.source, "tier": n.tier} for n in self.selected],
            "quarantined": [
                {"id": q.id, "source": q.source, "reasons": q.reasons} for q in self.quarantined
            ],
            "shortfall": self.shortfall,
        }

    @classmethod
    def from_json(cls, raw: Mapping[str, Any]) -> NegativeSet:
        return cls(
            target=raw["target"],
            seed=int(raw["seed"]),
            requested=int(raw["requested"]),
            selected=[Negative(n["id"], n["source"], n["tier"]) for n in raw["selected"]],
            quarantined=[
                Quarantined(q["id"], q["source"], list(q["reasons"])) for q in raw["quarantined"]
            ],
            shortfall=dict(raw.get("shortfall", {})),
        )


# ------------------------------------------------------------------------------- terms
def load_terms(path: Path = TERMS_PATH) -> dict[str, TopicTerms]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return {
            slug: TopicTerms(
                kind=str(spec["kind"]),
                names=[str(x) for x in spec["names"]],
                watch=[str(x) for x in spec["watch"]],
                context=[str(x) for x in spec["context"]],
            )
            for slug, spec in raw["topics"].items()
        }
    except (OSError, KeyError, TypeError, yaml.YAMLError) as exc:
        raise EvalDataError(f"cannot read negative-selection terms {path}: {exc}") from exc


def _normalise(text: str) -> str:
    return " ".join(re.sub(r"[-_/]+", " ", text.casefold()).split())


def mentions(text: str, term: str) -> bool:
    """Whole-word match on hyphen-normalised text; a plural 's' on the term is allowed."""
    needle = re.escape(_normalise(term))
    return re.search(rf"(?<!\w){needle}s?(?!\w)", _normalise(text)) is not None


def matching_terms(text: str, terms: Sequence[str]) -> list[str]:
    return [t for t in terms if mentions(text, t)]


# ------------------------------------------------------------------------ selection
def _paper_text(title: str, abstract: str) -> str:
    return f"{title}. {abstract}"


def quarantine_reasons(
    paper_id: str,
    title: str,
    abstract: str,
    *,
    target: str,
    in_pools: Sequence[str],
    terms: TopicTerms,
    checker: RuleChecker,
) -> list[str]:
    """Why a candidate negative cannot be trusted as one (empty means it is clean)."""
    reasons = []
    if target in in_pools:
        reasons.append("in-target-pool")
    if len(in_pools) > 1:
        reasons.append("in-multiple-pools")
    reasons += [f"watch-term:{t}" for t in matching_terms(_paper_text(title, abstract), terms.watch)]
    if checker.check(title, abstract).label == RELEVANT:
        reasons.append("checker-relevant")
    return reasons


def _tier(title: str, abstract: str, terms: TopicTerms) -> str:
    hits = matching_terms(_paper_text(title, abstract), terms.context)
    return "hard" if len(hits) >= HARD_MIN_CONTEXT_TERMS else "easy"


def _quotas(total: int, sources: Sequence[str], rng: random.Random) -> dict[str, int]:
    """Split `total` as evenly as possible; the remainder goes to randomly chosen sources."""
    base, extra = divmod(total, len(sources))
    lucky = set(rng.sample(list(sources), extra))
    return {s: base + (s in lucky) for s in sources}


@dataclass(frozen=True)
class Candidates:
    """Every other-topic paper sorted into clean (by source and tier) or quarantined.

    Built once per target; `draw_negatives` then samples from it cheaply for any seed.
    """

    target: str
    sources: list[str]
    clean: dict[tuple[str, str], list[str]]
    quarantined: list[Quarantined]


def build_candidates(
    target: str, pools: Mapping[str, Pool], terms: Mapping[str, TopicTerms]
) -> Candidates:
    if target not in pools or target not in terms:
        raise EvalDataError(f"unknown target topic '{target}'")
    sources = sorted(s for s in pools if s != target)
    if not sources:
        raise EvalDataError("known negatives need at least two topic pools")
    membership: dict[str, list[str]] = {}
    for slug, pool in pools.items():
        for paper in pool.papers:
            membership.setdefault(paper.id, []).append(slug)

    target_terms = terms[target]
    checker = RuleChecker(target_terms.names, min_mentions=default_min_mentions(target_terms.kind))
    clean: dict[tuple[str, str], list[str]] = {}
    quarantined: list[Quarantined] = []
    seen: set[str] = set()
    for source in sources:
        for paper in sorted(pools[source].papers, key=lambda p: p.id):
            if paper.id in seen:
                continue
            seen.add(paper.id)
            reasons = quarantine_reasons(
                paper.id,
                paper.title,
                paper.abstract,
                target=target,
                in_pools=membership[paper.id],
                terms=target_terms,
                checker=checker,
            )
            if reasons:
                quarantined.append(Quarantined(paper.id, source, reasons))
                continue
            tier = _tier(paper.title, paper.abstract, target_terms)
            clean.setdefault((source, tier), []).append(paper.id)
    return Candidates(target, sources, clean, quarantined)


def draw_negatives(cands: Candidates, *, n: int = DEFAULT_N, seed: int = 0) -> NegativeSet:
    """Draw `n` known negatives from the clean candidates.

    Half are hard, half easy, each tier split evenly over the source topics. A source with too
    few clean papers contributes what it has; the gap is recorded in `shortfall` and is not
    refilled from another source (that would quietly skew the mix).
    """
    target = cands.target
    rng = random.Random(f"{seed}:{target}")
    n_hard = n // 2
    selected: list[Negative] = []
    shortfall: dict[str, int] = {}
    for tier, total in (("hard", n_hard), ("easy", n - n_hard)):
        for source, quota in _quotas(total, cands.sources, rng).items():
            pool_ids = cands.clean.get((source, tier), [])
            take = min(quota, len(pool_ids))
            if take < quota:
                shortfall[f"{source}/{tier}"] = quota - take
            picked = random.Random(f"{seed}:{target}:{source}:{tier}").sample(pool_ids, take)
            selected += [Negative(pid, source, tier) for pid in sorted(picked)]
    return NegativeSet(target, seed, n, selected, cands.quarantined, shortfall)


def select_negatives(
    target: str,
    pools: Mapping[str, Pool],
    terms: Mapping[str, TopicTerms],
    *,
    n: int = DEFAULT_N,
    seed: int = 0,
) -> NegativeSet:
    return draw_negatives(build_candidates(target, pools, terms), n=n, seed=seed)


# ------------------------------------------------------------------------------ files
def save_set(neg: NegativeSet, pools: Mapping[str, Pool], directory: Path = SETS_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{neg.target}.json"
    path.write_text(json.dumps(neg.to_json(), indent=1) + "\n", encoding="utf-8")
    titles = {p.id: p.title for pool in pools.values() for p in pool.papers}
    with (directory / f"{neg.target}.ambiguous.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_ALL)
        writer.writerow(["id", "source", "reasons", "title"])
        for q in neg.quarantined:
            writer.writerow([f"arXiv:{q.id}", q.source, "; ".join(q.reasons), titles.get(q.id, "")])
    return path


def load_set(path: Path) -> NegativeSet:
    try:
        return NegativeSet.from_json(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError) as exc:
        raise EvalDataError(f"cannot load negative set {path}: {exc}") from exc


def load_pools(directory: Path = POOLS_DIR) -> dict[str, Pool]:
    return {p.slug: p for p in (load_pool(path) for path in sorted(directory.glob("*.json")))}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Select known negatives for every pooled topic.")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--n", type=int, default=DEFAULT_N)
    parser.add_argument("--pools-dir", type=Path, default=POOLS_DIR)
    parser.add_argument("--out-dir", type=Path, default=SETS_DIR)
    args = parser.parse_args(argv)
    try:
        pools = load_pools(args.pools_dir)
        terms = load_terms()
        missing = sorted(set(pools) - set(terms))
        if missing:
            raise EvalDataError(f"no terms for topics {missing}; add them to {TERMS_PATH}")
        for slug in sorted(pools):
            neg = select_negatives(slug, pools, terms, n=args.n, seed=args.seed)
            save_set(neg, pools, args.out_dir)
            hard, easy = len(neg.ids("hard")), len(neg.ids("easy"))
            by_source = {s: sum(n.source == s for n in neg.selected) for s in sorted(pools)}
            print(
                f"{slug:<22} selected {len(neg.selected)} (hard {hard}, easy {easy}); "
                f"quarantined {len(neg.quarantined)}; shortfall {neg.shortfall or 'none'}; "
                f"by source { {k: v for k, v in by_source.items() if v} }"
            )
    except EvalDataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
