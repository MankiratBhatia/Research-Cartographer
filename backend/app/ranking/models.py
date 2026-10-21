"""Data types shared by the ranking modules.

`Candidate` is what the ranker needs from a paper; the pipeline builds it from the ORM
row plus the paper's embedding, so the ranker stays a pure function of its inputs.
`ScoreBreakdown.as_dict()` is the JSON stored in `landscape_papers.score_breakdown`.

Dependency rule: may import only `app.storage.models` (for `PaperRole`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np

from app.storage.models import PaperRole


@dataclass(frozen=True)
class Candidate:
    id: str
    title: str
    abstract: str
    published_at: datetime | None
    citation_count: int | None
    vector: np.ndarray  # L2-normalised embedding of title + abstract


@dataclass(frozen=True)
class ScoreBreakdown:
    """Why a paper ranked where it did.

    Each component is the pool-normalised value in [0, 1], or None when that signal was
    dropped for this pool (see `dropped`). `weights` are the *effective* weights, already
    rescaled over the signals that were kept.
    """

    semantic: float | None
    lexical: float | None
    recency: float | None
    influence: float | None
    weights: dict[str, float]
    dropped: dict[str, str] = field(default_factory=dict)  # signal -> reason
    mmr_penalty: float = 0.0
    foundation: str | None = None  # why the paper holds a reserved foundation slot

    def as_dict(self) -> dict[str, Any]:
        return {
            "semantic": self.semantic,
            "lexical": self.lexical,
            "recency": self.recency,
            "influence": self.influence,
            "mmr_penalty": self.mmr_penalty,
            "foundation": self.foundation,
            "weights": dict(self.weights),
            "dropped": dict(self.dropped),
        }


@dataclass(frozen=True)
class ScoredPaper:
    paper_id: str
    rank: int  # 1-based position in the selected list
    final_score: float
    breakdown: ScoreBreakdown
    role: PaperRole


@dataclass(frozen=True)
class PoolStats:
    """What the ranker knew about the pool: shown to the user as part of coverage."""

    pool_size: int
    selected: int
    citation_coverage: float  # share of papers with a citation count
    dropped_signals: dict[str, str]
    effective_weights: dict[str, float]


@dataclass(frozen=True)
class RankResult:
    papers: list[ScoredPaper]
    stats: PoolStats
