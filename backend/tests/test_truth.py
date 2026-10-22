from __future__ import annotations

import json

import pytest
from eval.pools import EvalDataError
from eval.truth import load_truth, refilter


def _write(tmp_path, **overrides):
    raw = {
        "topic": "demo",
        "source": "openalex",
        "pool_size": 4,
        "surveys": [
            {"title": "Diffusion Models: A Survey", "in_pool": ["a", "b"]},
            {"title": "Turbulent diffusion-typing schemes: a review", "in_pool": ["b", "c"]},
        ],
        "survey_cited": ["a", "b", "c"],
        "survey_cited_by": {"a": 1, "b": 2, "c": 1},
        "citation_counts": {"a": 10, "b": None, "c": 0, "d": None},
    }
    raw.update(overrides)
    path = tmp_path / "demo.json"
    path.write_text(json.dumps(raw))
    return path


def test_a_missing_count_stays_none_and_is_not_zero(tmp_path):
    _write(tmp_path)
    truth = load_truth("demo", tmp_path)
    assert truth.counts["b"] is None
    assert truth.counts["c"] == 0  # a real zero is kept as zero
    assert truth.known_counts() == {"a": 10, "c": 0}


def test_coverage_is_the_share_of_the_pool_with_a_known_count(tmp_path):
    _write(tmp_path)
    assert load_truth("demo", tmp_path).coverage() == 0.5


def test_a_topic_without_evidence_loads_as_none(tmp_path):
    assert load_truth("nothing", tmp_path) is None


def test_a_malformed_file_is_reported(tmp_path):
    (tmp_path / "bad.json").write_text("{not json")
    with pytest.raises(EvalDataError):
        load_truth("bad", tmp_path)


def test_refilter_drops_off_topic_surveys_and_recomputes_the_cited_set(tmp_path):
    path = _write(tmp_path)
    kept, dropped = refilter(path, ["diffusion model"])
    assert (kept, dropped) == (1, 1)
    saved = json.loads(path.read_text())
    assert saved["survey_cited"] == ["a", "b"]
    assert saved["survey_cited_by"] == {"a": 1, "b": 1}
    assert saved["citation_counts"]["b"] is None  # counts are untouched
