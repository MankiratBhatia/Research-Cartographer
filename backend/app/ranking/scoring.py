"""Ranking signals and score fusion (plan §9.1–9.2).

Pure numpy functions, no I/O. Two rules matter more than the formulas:

- **A signal that carries no information is dropped, not averaged in.** If no paper has a
  citation count, influence is the same for everyone; leaving it in with its 20% weight
  would only compress the other signals. `uninformative()` detects this and `fuse()`
  rescales the remaining weights to sum to 1.
- **Recency is absolute.** `0.5 ** (age / half_life)` is already a 0–1 quantity; stretching
  it to the pool's min and max would make a 20-month spread look like "brand new vs
  ancient" and bury the paper that introduced a young topic.

Dependency rule: no application imports.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

DAYS_PER_YEAR = 365.25
MIN_AGE_FOR_RATE = 0.5  # years; stops a brand-new paper's citations/year exploding
_EPS = 1e-12


def minmax(values: np.ndarray) -> np.ndarray:
    """Rescale to [0, 1] within the pool. All-equal input returns 0.5 everywhere (never NaN)."""
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return arr
    if not np.isfinite(arr).all():
        raise ValueError("minmax needs finite values; fill or drop missing data first")
    lo, hi = float(arr.min()), float(arr.max())
    if hi - lo <= _EPS:
        return np.full_like(arr, 0.5)
    return (arr - lo) / (hi - lo)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def ages_years(published: Sequence[datetime | None], now: datetime) -> np.ndarray:
    """Age in years at `now` (clamped at 0); NaN where the date is unknown."""
    now_utc = _as_utc(now)
    out = np.full(len(published), np.nan, dtype=np.float64)
    for i, dt in enumerate(published):
        if dt is not None:
            seconds = (now_utc - _as_utc(dt)).total_seconds()
            out[i] = max(seconds / 86400.0 / DAYS_PER_YEAR, 0.0)
    return out


def recency(ages: np.ndarray, half_life_years: float) -> np.ndarray:
    """Exponential decay: a paper exactly `half_life_years` old scores 0.5. NaN stays NaN."""
    if half_life_years <= 0:
        raise ValueError("half_life_years must be > 0")
    return np.power(0.5, np.asarray(ages, dtype=np.float64) / half_life_years)


def fill_missing_with_median(values: np.ndarray) -> np.ndarray:
    """Replace NaN with the median of the known values (neutral, unlike 0). All-NaN stays NaN."""
    arr = np.asarray(values, dtype=np.float64)
    known = arr[~np.isnan(arr)]
    if known.size == 0 or known.size == arr.size:
        return arr
    return np.where(np.isnan(arr), np.median(known), arr)


def influence_raw(citations: Sequence[int | None], ages: np.ndarray) -> np.ndarray:
    """`log1p(citations per year)`; papers without a count get the pool median, not 0.

    Returns all-NaN when no paper has a count, which `uninformative()` reports as "no data".
    """
    counts = np.array([np.nan if c is None else float(c) for c in citations], dtype=np.float64)
    per_year = counts / np.fmax(np.asarray(ages, dtype=np.float64), MIN_AGE_FOR_RATE)
    return fill_missing_with_median(np.log1p(per_year))


def citation_coverage(citations: Sequence[int | None]) -> float:
    """Share of papers that have a citation count."""
    return sum(c is not None for c in citations) / len(citations) if citations else 0.0


def uninformative(values: np.ndarray) -> str | None:
    """Why a signal cannot discriminate between papers in this pool, or None if it can."""
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0 or np.isnan(arr).all():
        return "no data"
    if np.isnan(arr).any():
        return "partly missing"  # callers fill gaps first, so this flags a bug upstream
    if float(arr.max()) - float(arr.min()) <= _EPS:
        return "constant across the pool"
    return None


@dataclass(frozen=True)
class Fusion:
    scores: np.ndarray  # final score per paper, in [0, 1]
    weights: dict[str, float]  # effective weight per signal (0 for dropped ones)


def fuse(signals: Mapping[str, np.ndarray], weights: Mapping[str, float], size: int) -> Fusion:
    """Weighted sum of the signals that are present, with weights rescaled to sum to 1.

    `signals` holds only the usable signals (each already in [0, 1]); a configured weight
    for an absent signal is redistributed. With no usable signal every score is 0.
    """
    present = {name: float(weights.get(name, 0.0)) for name in signals}
    total = math.fsum(present.values())
    effective = dict.fromkeys(weights, 0.0)
    scores = np.zeros(size, dtype=np.float64)
    if total <= 0:
        return Fusion(scores, effective)
    for name, w in present.items():
        effective[name] = w / total
        scores += effective[name] * np.asarray(signals[name], dtype=np.float64)
    return Fusion(scores, effective)
