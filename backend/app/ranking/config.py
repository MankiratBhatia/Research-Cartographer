"""Ranking configuration, loaded from `config/ranking.yaml` (plan §9.5).

The YAML is the source of truth for weights, half-life, MMR lambda and top-K, so they
can be tuned without a code change. Values are validated on load: a typo in the file
should fail loudly, not quietly skew a ranking.

Dependency rule: may import only `app.config` and `app.ranking.*`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from app.config import REPO_ROOT

DEFAULT_RANKING_PATH: Path = REPO_ROOT / "config" / "ranking.yaml"

SIGNALS: tuple[str, ...] = ("semantic", "lexical", "recency", "influence")


class RankingConfigError(ValueError):
    """The ranking configuration is missing, malformed or out of range."""


@dataclass(frozen=True)
class RankingConfig:
    weights: dict[str, float]
    half_life_years: float = 3.0
    mmr_lambda: float = 0.7
    top_k: int = 40
    min_citation_coverage: float = 0.3
    seminal_top_fraction: float = 0.15
    seminal_min_age_years: float = 2.0
    recent_max_age_years: float = 1.0
    core_size: int = 20
    # Evaluated fixes, both OFF by default so ranking is unchanged until the evaluation
    # justifies turning them on.
    foundation_slots: int = 0
    origin_min_lead_months: float = 6.0
    attribution_min_papers: int = 3
    mmr_center: bool = False

    def __post_init__(self) -> None:
        if set(self.weights) != set(SIGNALS):
            raise RankingConfigError(f"weights must have exactly the keys {list(SIGNALS)}")
        if any(not math.isfinite(w) or w < 0 for w in self.weights.values()):
            raise RankingConfigError("weights must be finite and non-negative")
        if not math.isclose(sum(self.weights.values()), 1.0, abs_tol=1e-6):
            raise RankingConfigError(f"weights must sum to 1.0, got {sum(self.weights.values())}")
        if self.half_life_years <= 0:
            raise RankingConfigError("half_life_years must be > 0")
        if not 0.0 <= self.mmr_lambda <= 1.0:
            raise RankingConfigError("mmr_lambda must be in [0, 1]")
        if self.top_k < 1 or self.core_size < 1:
            raise RankingConfigError("top_k and core_size must be >= 1")
        for name in ("min_citation_coverage", "seminal_top_fraction"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise RankingConfigError(f"{name} must be in [0, 1]")
        if self.seminal_min_age_years < 0 or self.recent_max_age_years < 0:
            raise RankingConfigError("role age thresholds must be >= 0")
        if not 0 <= self.foundation_slots <= self.top_k:
            raise RankingConfigError("foundation_slots must be between 0 and top_k")
        if self.origin_min_lead_months < 0:
            raise RankingConfigError("origin_min_lead_months must be >= 0")
        if self.attribution_min_papers < 1:
            raise RankingConfigError("attribution_min_papers must be >= 1")
        if not isinstance(self.mmr_center, bool):
            raise RankingConfigError("mmr_center must be true or false")

    def with_weights(self, weights: dict[str, float]) -> RankingConfig:
        """A copy with different fusion weights (used by tuning and ablation baselines)."""
        return replace(self, weights=dict(weights))


def load_ranking_config(path: Path | None = None) -> RankingConfig:
    target = path or DEFAULT_RANKING_PATH
    try:
        raw: Any = yaml.safe_load(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RankingConfigError(f"cannot read ranking config {target}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise RankingConfigError(f"invalid YAML in {target}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("weights"), dict):
        raise RankingConfigError(f"{target} must be a mapping with a `weights` mapping")

    known = set(RankingConfig.__dataclass_fields__)
    unknown = set(raw) - known
    if unknown:
        raise RankingConfigError(f"unknown ranking config keys: {sorted(unknown)}")
    try:
        return RankingConfig(**{**raw, "weights": {k: float(v) for k, v in raw["weights"].items()}})
    except (TypeError, ValueError) as exc:
        if isinstance(exc, RankingConfigError):
            raise
        raise RankingConfigError(f"invalid value in {target}: {exc}") from exc
