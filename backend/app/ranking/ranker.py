"""Hybrid ranker: fuse four signals, pick a diverse top-K with MMR, label roles (plan §9).

`Ranker.rank` is a pure function of its inputs (query text and vectors, candidates,
config, clock): same input, same order. It never touches the database or the model; the
pipeline supplies embeddings.

Dependency rule: may import only `app.ml.bm25`, `app.ranking.*` and `app.storage.models`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime

import numpy as np

from app.ml.bm25 import BM25
from app.ranking.config import RankingConfig
from app.ranking.foundations import find_foundations
from app.ranking.models import (
    Candidate,
    PoolStats,
    RankResult,
    ScoreBreakdown,
    ScoredPaper,
)
from app.ranking.scoring import (
    ages_years,
    citation_coverage,
    fill_missing_with_median,
    fuse,
    influence_raw,
    minmax,
    recency,
    uninformative,
)
from app.storage.models import PaperRole

_SURVEY_TITLE = re.compile(r"\b(survey|review|overview|systematic)\b", re.IGNORECASE)


def mmr_select(
    final: np.ndarray,
    vectors: np.ndarray,
    k: int,
    mmr_lambda: float,
    preselected: Sequence[int] = (),
) -> list[tuple[int, float]]:
    """Greedy Maximal Marginal Relevance. Returns `(index, mmr_penalty)` in selection order.

    The best paper goes first (penalty 0). Each later pick maximises
    `lambda * final - (1 - lambda) * redundancy`, where redundancy is its highest cosine
    to anything already chosen. Ties go to the lowest index, so the result is deterministic.

    `preselected` papers (the foundation slots) are placed first, in order, with penalty 0;
    every later pick is compared against them as well.
    """
    n = len(final)
    k = min(k, n)
    if k <= 0:
        return []
    chosen: list[tuple[int, float]] = []
    taken = np.zeros(n, dtype=bool)
    max_sim = np.full(n, -np.inf)

    def take(index: int, penalty: float) -> None:
        nonlocal max_sim
        chosen.append((index, penalty))
        taken[index] = True
        max_sim = np.maximum(max_sim, vectors @ vectors[index])

    for index in list(dict.fromkeys(preselected))[:k]:
        take(index, 0.0)
    if not chosen:
        take(int(np.argmax(final)), 0.0)
    while len(chosen) < k:
        redundancy = np.maximum(max_sim, 0.0)
        score = mmr_lambda * final - (1.0 - mmr_lambda) * redundancy
        score[taken] = -np.inf
        pick = int(np.argmax(score))
        take(pick, float((1.0 - mmr_lambda) * redundancy[pick]))
    return chosen


def centre_vectors(vectors: np.ndarray) -> np.ndarray:
    """Subtract the pool's mean embedding and re-normalise.

    Papers on one topic all share a "this is about X" direction, which pushes every cosine
    towards 1 and makes MMR's redundancy penalty nearly constant. Centring removes that
    shared part, so what is left measures how the papers differ from each other.
    """
    centred = vectors - vectors.mean(axis=0, keepdims=True)
    norms = np.linalg.norm(centred, axis=1, keepdims=True)
    return np.asarray(centred / np.where(norms == 0.0, 1.0, norms), dtype=np.float64)


def seminal_threshold(
    influence: np.ndarray, coverage: float, config: RankingConfig
) -> float | None:
    """Influence value a paper must reach to count as seminal, or None if it can't be judged.

    `influence` holds the raw score only for papers that really have a citation count
    (NaN otherwise). With too little citation coverage no paper is called seminal: that
    label cannot be earned without citation data.
    """
    known = influence[~np.isnan(influence)]
    if known.size == 0 or coverage < config.min_citation_coverage or coverage == 0:
        return None
    return float(np.quantile(known, 1.0 - config.seminal_top_fraction))


def assign_role(
    *,
    title: str,
    rank: int,
    age_years: float,
    influence: float,
    threshold: float | None,
    config: RankingConfig,
) -> PaperRole:
    """Deterministic role label (plan §9.4); order of precedence is the order of the checks.

    `influence` and `age_years` are NaN when unknown. Kept separate from `Ranker` so it can
    be re-run once Phase 4 knows each paper's real type.
    """
    if _SURVEY_TITLE.search(title):
        return PaperRole.SURVEY
    if (
        threshold is not None
        and not np.isnan(influence)
        and not np.isnan(age_years)
        and influence >= threshold
        and age_years >= config.seminal_min_age_years
    ):
        return PaperRole.SEMINAL
    if not np.isnan(age_years) and age_years <= config.recent_max_age_years:
        return PaperRole.RECENT
    return PaperRole.CORE if rank <= config.core_size else PaperRole.PERIPHERAL


class Ranker:
    def __init__(self, config: RankingConfig) -> None:
        self._config = config

    def rank(
        self,
        query_variants: Sequence[str],
        query_vectors: np.ndarray,
        candidates: Sequence[Candidate],
        *,
        now: datetime | None = None,
        k: int | None = None,
        diversify: bool = True,
    ) -> RankResult:
        """Rank `candidates` for a topic.

        `query_variants` are natural-language phrasings of the topic (never arXiv query
        syntax) and `query_vectors` their query-mode embeddings, one row per variant. The
        semantic score is the best cosine over the variants. `k` defaults to the config's
        `top_k`; pass `k=len(candidates)` for a full ordering. `diversify=False` skips MMR
        (a plain sort by fused score), which the evaluation uses as a baseline.
        """
        cfg = self._config
        n = len(candidates)
        if n == 0:
            return RankResult([], PoolStats(0, 0, 0.0, {}, dict.fromkeys(cfg.weights, 0.0)))
        now = now or datetime.now(UTC)
        vectors = np.stack([c.vector for c in candidates]).astype(np.float64)
        queries = np.atleast_2d(np.asarray(query_vectors, dtype=np.float64))
        if queries.size and queries.shape[1] != vectors.shape[1]:
            raise ValueError("query and paper embeddings must have the same dimension")

        ages = ages_years([c.published_at for c in candidates], now)
        citations = [c.citation_count for c in candidates]
        coverage = citation_coverage(citations)

        raw: dict[str, np.ndarray] = {
            "semantic": (vectors @ queries.T).max(axis=1) if queries.size else np.full(n, np.nan),
            "lexical": BM25([f"{c.title}. {c.abstract}" for c in candidates]).scores(
                query_variants
            ),
            "recency": fill_missing_with_median(recency(ages, cfg.half_life_years)),
            "influence": influence_raw(citations, ages),
        }
        dropped: dict[str, str] = {}
        normalised: dict[str, np.ndarray] = {}
        for name, values in raw.items():
            reason = uninformative(values)
            if reason is not None:
                dropped[name] = reason
            else:
                # Recency is already an absolute 0-1 quantity; stretching it to the pool's
                # range would exaggerate small date differences.
                normalised[name] = values if name == "recency" else minmax(values)

        fusion = fuse(normalised, cfg.weights, n)
        want = min(k if k is not None else cfg.top_k, n)

        known_influence = np.array(
            [np.nan if c is None else v for c, v in zip(citations, raw["influence"], strict=True)]
        )
        threshold = (
            None if "influence" in dropped else seminal_threshold(known_influence, coverage, cfg)
        )
        foundations = find_foundations(
            candidates,
            query_variants,
            known_influence=known_influence,
            ages=ages,
            threshold=threshold,
            config=cfg,
        )[:want]
        reserved = [f.index for f in foundations]
        reasons = {f.index: f.reason for f in foundations}

        if diversify:
            mmr_vectors = centre_vectors(vectors) if cfg.mmr_center else vectors
            picks = mmr_select(fusion.scores, mmr_vectors, want, cfg.mmr_lambda, reserved)
        else:
            order = [int(i) for i in np.argsort(-fusion.scores, kind="stable")]
            rest = [i for i in order if i not in reasons]
            picks = [(int(i), 0.0) for i in [*reserved, *rest][:want]]

        papers: list[ScoredPaper] = []
        for position, (idx, penalty) in enumerate(picks, start=1):
            breakdown = ScoreBreakdown(
                semantic=_component(normalised, "semantic", idx),
                lexical=_component(normalised, "lexical", idx),
                recency=_component(normalised, "recency", idx),
                influence=_component(normalised, "influence", idx),
                weights=dict(fusion.weights),
                dropped=dict(dropped),
                mmr_penalty=penalty,
                foundation=reasons.get(idx),
            )
            role = (
                PaperRole.SEMINAL
                if idx in reasons
                else assign_role(
                    title=candidates[idx].title,
                    rank=position,
                    age_years=float(ages[idx]),
                    influence=float(known_influence[idx]),
                    threshold=threshold,
                    config=cfg,
                )
            )
            papers.append(
                ScoredPaper(
                    paper_id=candidates[idx].id,
                    rank=position,
                    final_score=float(fusion.scores[idx]),
                    breakdown=breakdown,
                    role=role,
                )
            )
        stats = PoolStats(n, len(papers), coverage, dict(dropped), dict(fusion.weights))
        return RankResult(papers, stats)


def _component(normalised: dict[str, np.ndarray], name: str, idx: int) -> float | None:
    return float(normalised[name][idx]) if name in normalised else None
