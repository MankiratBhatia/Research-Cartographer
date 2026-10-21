from __future__ import annotations

from pathlib import Path

import pytest

from app.ranking.config import (
    DEFAULT_RANKING_PATH,
    RankingConfig,
    RankingConfigError,
    load_ranking_config,
)

GOOD = {"semantic": 0.45, "lexical": 0.20, "recency": 0.15, "influence": 0.20}


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "ranking.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_shipped_config_loads_and_matches_the_plan_defaults():
    cfg = load_ranking_config()
    assert DEFAULT_RANKING_PATH.exists()
    assert cfg.weights == GOOD
    assert (cfg.half_life_years, cfg.mmr_lambda, cfg.top_k) == (3.0, 0.7, 40)


def test_weights_must_sum_to_one():
    with pytest.raises(RankingConfigError, match="sum to 1.0"):
        RankingConfig(weights={**GOOD, "semantic": 0.5})


def test_weights_must_have_exactly_the_four_signals():
    with pytest.raises(RankingConfigError, match="exactly the keys"):
        RankingConfig(weights={"semantic": 1.0})


def test_negative_weight_and_out_of_range_values_are_rejected():
    with pytest.raises(RankingConfigError):
        RankingConfig(weights={**GOOD, "semantic": -0.45, "lexical": 1.10})
    with pytest.raises(RankingConfigError):
        RankingConfig(weights=GOOD, mmr_lambda=1.5)
    with pytest.raises(RankingConfigError):
        RankingConfig(weights=GOOD, half_life_years=0)
    with pytest.raises(RankingConfigError):
        RankingConfig(weights=GOOD, top_k=0)


def test_unknown_keys_and_bad_files_fail_loudly(tmp_path: Path):
    with pytest.raises(RankingConfigError, match="unknown"):
        load_ranking_config(
            write(
                tmp_path,
                "weights: {semantic: 1, lexical: 0, recency: 0, influence: 0}\nmmr_lamda: 0.5\n",
            )
        )
    with pytest.raises(RankingConfigError, match="mapping"):
        load_ranking_config(write(tmp_path, "- just\n- a list\n"))
    with pytest.raises(RankingConfigError, match="invalid YAML"):
        load_ranking_config(write(tmp_path, "weights: [unclosed"))
    with pytest.raises(RankingConfigError, match="cannot read"):
        load_ranking_config(tmp_path / "missing.yaml")


def test_non_numeric_weight_is_reported_as_a_config_error(tmp_path: Path):
    text = "weights: {semantic: lots, lexical: 0, recency: 0, influence: 0}\n"
    with pytest.raises(RankingConfigError):
        load_ranking_config(write(tmp_path, text))


def test_with_weights_returns_a_validated_copy():
    cfg = RankingConfig(weights=GOOD)
    swapped = cfg.with_weights({"semantic": 1.0, "lexical": 0.0, "recency": 0.0, "influence": 0.0})
    assert swapped.weights["semantic"] == 1.0 and cfg.weights["semantic"] == 0.45
    with pytest.raises(RankingConfigError):
        cfg.with_weights({"semantic": 0.9, "lexical": 0.0, "recency": 0.0, "influence": 0.0})


def test_evaluated_fixes_are_off_by_default_in_code_and_in_the_shipped_yaml():
    for cfg in (RankingConfig(weights=GOOD), load_ranking_config()):
        assert (cfg.foundation_slots, cfg.mmr_center) == (0, False)
        assert cfg.origin_min_lead_months == 6.0


def test_fix_switches_load_from_yaml_and_are_validated(tmp_path: Path):
    base = "weights: {semantic: 0.45, lexical: 0.20, recency: 0.15, influence: 0.20}\n"
    cfg = load_ranking_config(
        write(tmp_path, base + "foundation_slots: 3\nmmr_center: true\norigin_min_lead_months: 9\n")
    )
    assert (cfg.foundation_slots, cfg.mmr_center, cfg.origin_min_lead_months) == (3, True, 9.0)
    with pytest.raises(RankingConfigError, match="foundation_slots"):
        RankingConfig(weights=GOOD, foundation_slots=41)
    with pytest.raises(RankingConfigError, match="foundation_slots"):
        RankingConfig(weights=GOOD, foundation_slots=-1)
    with pytest.raises(RankingConfigError, match="origin_min_lead_months"):
        RankingConfig(weights=GOOD, origin_min_lead_months=-1)
    with pytest.raises(RankingConfigError, match="mmr_center"):
        RankingConfig(weights=GOOD, mmr_center="yes")  # type: ignore[arg-type]
