from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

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

NOW = datetime(2026, 10, 1, tzinfo=UTC)
YEAR = timedelta(days=365.25)


# ===================================================================== minmax
def test_minmax_rescales_to_unit_range():
    out = minmax(np.array([2.0, 4.0, 6.0]))
    assert out.tolist() == [0.0, 0.5, 1.0]


def test_minmax_with_all_equal_input_returns_half_everywhere_without_nan():
    out = minmax(np.array([3.0, 3.0, 3.0]))
    assert out.tolist() == [0.5, 0.5, 0.5] and not np.isnan(out).any()
    assert minmax(np.array([0.0])).tolist() == [0.5]


def test_minmax_empty_and_non_finite():
    assert minmax(np.array([])).size == 0
    with pytest.raises(ValueError):
        minmax(np.array([1.0, np.nan]))


# ==================================================================== recency
def test_paper_exactly_one_half_life_old_scores_half():
    ages = ages_years([NOW - 3 * YEAR], NOW)
    assert recency(ages, half_life_years=3.0)[0] == pytest.approx(0.5)


def test_brand_new_scores_one_and_decay_continues():
    ages = ages_years([NOW, NOW - 6 * YEAR], NOW)
    assert recency(ages, 3.0).tolist() == pytest.approx([1.0, 0.25])


def test_recency_is_absolute_so_a_young_pool_is_not_stretched_to_0_and_1():
    # 20 months apart inside a 3-year half-life: a modest gap, not "new vs ancient".
    ages = ages_years([NOW - 2.5 * YEAR, NOW - 0.83 * YEAR], NOW)
    older, newer = recency(ages, 3.0)
    assert 0.5 < older < newer < 1.0


def test_future_dates_clamp_to_age_zero_and_naive_datetimes_are_utc():
    ages = ages_years([NOW + timedelta(days=30), datetime(2025, 10, 1)], NOW)
    assert ages[0] == 0.0
    assert ages[1] == pytest.approx(365 / 365.25, abs=1e-3)


def test_unknown_date_is_nan_and_can_be_median_filled():
    ages = ages_years([None, NOW - 3 * YEAR, NOW], NOW)
    assert np.isnan(ages[0])
    filled = fill_missing_with_median(recency(ages, 3.0))
    assert filled[0] == pytest.approx(0.75)  # median of 0.5 and 1.0


def test_recency_rejects_a_non_positive_half_life():
    with pytest.raises(ValueError):
        recency(np.array([1.0]), 0.0)


# =================================================================== influence
def test_missing_citation_count_gets_the_pool_median_not_zero():
    ages = np.array([2.0, 2.0, 2.0])
    out = influence_raw([10, None, 100], ages)
    expected_known = np.log1p(np.array([5.0, 50.0]))
    assert out[1] == pytest.approx(np.median(expected_known))
    assert out[1] > 0.0
    assert out[0] == pytest.approx(np.log1p(5.0))


def test_influence_uses_citations_per_year_with_an_age_floor():
    out = influence_raw([10, 10], np.array([0.1, 5.0]))
    assert out[0] == pytest.approx(np.log1p(10 / 0.5))  # age floored at 0.5 years
    assert out[1] == pytest.approx(np.log1p(2.0))


def test_influence_with_no_counts_at_all_is_all_nan():
    out = influence_raw([None, None], np.array([1.0, 2.0]))
    assert np.isnan(out).all()


def test_unknown_age_does_not_break_influence():
    out = influence_raw([10], np.array([np.nan]))
    assert out[0] == pytest.approx(np.log1p(10 / 0.5))


def test_citation_coverage():
    assert citation_coverage([1, None, 3, None]) == 0.5
    assert citation_coverage([]) == 0.0


# ================================================================ uninformative
def test_uninformative_reasons():
    assert uninformative(np.array([np.nan, np.nan])) == "no data"
    assert uninformative(np.array([])) == "no data"
    assert uninformative(np.array([2.0, 2.0, 2.0])) == "constant across the pool"
    assert uninformative(np.array([1.0, np.nan])) == "partly missing"
    assert uninformative(np.array([1.0, 2.0])) is None


# ======================================================================== fuse
WEIGHTS = {"semantic": 0.45, "lexical": 0.20, "recency": 0.15, "influence": 0.20}


def test_fuse_with_every_signal_uses_the_configured_weights():
    signals = {name: np.array([1.0, 0.0]) for name in WEIGHTS}
    out = fuse(signals, WEIGHTS, 2)
    assert out.scores.tolist() == pytest.approx([1.0, 0.0])
    assert out.weights == pytest.approx(WEIGHTS)


def test_fuse_redistributes_the_weight_of_a_dropped_signal():
    signals = {n: np.array([1.0, 0.0]) for n in ("semantic", "lexical", "recency")}
    out = fuse(signals, WEIGHTS, 2)
    assert out.weights["influence"] == 0.0
    assert sum(out.weights.values()) == pytest.approx(1.0)
    assert out.weights["semantic"] == pytest.approx(0.45 / 0.80)
    assert out.scores.tolist() == pytest.approx([1.0, 0.0])  # not squashed to 0.8


def test_fuse_with_nothing_usable_scores_zero():
    out = fuse({}, WEIGHTS, 3)
    assert out.scores.tolist() == [0.0, 0.0, 0.0]
    assert set(out.weights.values()) == {0.0}


def test_fuse_ignores_a_zero_weighted_signal():
    out = fuse(
        {"semantic": np.array([1.0]), "lexical": np.array([1.0])},
        {**WEIGHTS, "semantic": 0.0, "lexical": 1.0, "recency": 0.0, "influence": 0.0},
        1,
    )
    assert out.weights["semantic"] == 0.0 and out.weights["lexical"] == 1.0
