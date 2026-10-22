from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from eval.pools import EvalDataError
from eval.topics import PROFILES_DIR, load_profile

BASE = {
    "topic": "GRPO",
    "kind": "method",
    "subtopic_vocab": ["a", "b"],
    "foundational": [{"id": "2402.03300", "status": "proposed", "source": "why"}],
}


def write(tmp_path: Path, **changes: object) -> Path:
    path = tmp_path / "t.yaml"
    path.write_text(yaml.safe_dump({**BASE, **changes}), encoding="utf-8")
    return path


def test_the_shipped_grpo_profile_loads_and_nothing_is_confirmed_yet():
    profile = load_profile(PROFILES_DIR / "grpo.yaml")
    assert (profile.slug, profile.kind) == ("grpo", "method")
    assert len(profile.subtopic_vocab) == 10
    assert profile.confirmed() == [] and [e.id for e in profile.proposed()] == ["2402.03300"]


def test_a_valid_profile_round_trips(tmp_path: Path):
    profile = load_profile(write(tmp_path))
    assert profile.topic == "GRPO" and profile.subtopic_vocab == ["a", "b"]
    assert not profile.foundational[0].independent


def test_confirmation_needs_a_named_confirmer_and_only_human_counts_as_independent(tmp_path: Path):
    human = {"id": "1.1", "status": "confirmed", "source": "survey", "confirmed_by": "human"}
    abstract = {**human, "id": "2.2", "confirmed_by": "abstract-evidence"}
    profile = load_profile(write(tmp_path, foundational=[human, abstract]))
    assert [e.independent for e in profile.confirmed()] == [True, False]
    bad = {**human, "confirmed_by": "me"}
    with pytest.raises(EvalDataError, match="confirmed_by"):
        load_profile(write(tmp_path, foundational=[bad]))
    with pytest.raises(EvalDataError, match="must not name a confirmer"):
        load_profile(
            write(tmp_path, foundational=[{**BASE["foundational"][0], "confirmed_by": "human"}])
        )


def test_a_foundational_entry_must_record_its_source_and_quote_its_id(tmp_path: Path):
    with pytest.raises(EvalDataError, match="source"):
        load_profile(write(tmp_path, foundational=[{"id": "1.1", "status": "proposed"}]))
    path = tmp_path / "t.yaml"
    path.write_text(
        "topic: x\nkind: method\nsubtopic_vocab: [a]\nfoundational: [{id: 2410.10000}]\n"
    )
    with pytest.raises(EvalDataError, match="quoted"):
        load_profile(path)


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"kind": "topic"}, "kind"),
        ({"subtopic_vocab": []}, "subtopic_vocab"),
        ({"subtopic_vocab": ["a", "a"]}, "unique"),
        ({"subtopic_vocab": ["a", ""]}, "subtopic_vocab"),
    ],
)
def test_invalid_profiles_are_rejected(tmp_path: Path, changes, fragment):
    with pytest.raises(EvalDataError, match=fragment):
        load_profile(write(tmp_path, **changes))
    with pytest.raises(EvalDataError):
        load_profile(tmp_path / "missing.yaml")


# ====================================================== names and checker settings
def test_phrases_list_the_topic_then_its_aliases_without_repeats(tmp_path: Path):
    profile = load_profile(
        write(tmp_path, aliases=["group relative policy optimization", "grpo", "GRPO"])
    )
    assert profile.phrases() == ["GRPO", "group relative policy optimization"]


def test_the_minimum_mentions_default_by_kind_and_can_be_overridden(tmp_path: Path):
    assert load_profile(write(tmp_path)).min_mentions() == 4  # a method
    assert load_profile(write(tmp_path, kind="field")).min_mentions() == 2
    assert load_profile(write(tmp_path, kind="family")).min_mentions() == 3
    assert load_profile(write(tmp_path, checker={"min_mentions": 6})).min_mentions() == 6


@pytest.mark.parametrize("bad", [{"min_mentions": 0}, {"min_mentions": "many"}, ["x"]])
def test_an_invalid_checker_section_is_rejected(tmp_path: Path, bad):
    with pytest.raises(EvalDataError, match="min_mentions"):
        load_profile(write(tmp_path, checker=bad))
