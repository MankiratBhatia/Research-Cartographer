from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from eval.pools import EvalDataError, Gold, load_gold


def write(tmp_path: Path, **sections: object) -> Path:
    path = tmp_path / "g.yaml"
    path.write_text(yaml.safe_dump({"topic": "t", **sections}), encoding="utf-8")
    return path


PAPERS = {
    "1": {"role": "core", "subtopic": "algo", "source": "evidence-verified"},
    "2": {"role": "applied", "subtopic": "theory", "source": "human"},
    "3": {"role": "mention"},
    "4": {"status": "uncertain", "plausible_roles": ["core", "applied"], "source": "unreviewed"},
    "5": {
        "status": "uncertain",
        "plausible_roles": ["related", "mention"],
        "source": "human-cant-tell",
    },
}


def gold(tmp_path: Path, **extra: object) -> Gold:
    return load_gold(
        write(tmp_path, kind="method", subtopic_vocab=["algo", "theory"], papers=PAPERS, **extra)
    )


def test_roles_determine_grades_and_uncertain_papers_have_none(tmp_path: Path):
    g = gold(tmp_path)
    assert g.grades() == {"1": 3, "2": 2, "3": 0}
    assert g.roles == {"1": "core", "2": "applied", "3": "mention"}
    assert g.plausible == {"4": ["core", "applied"], "5": ["related", "mention"]}
    assert g.kind == "method" and g.is_uncertain("4") and not g.is_uncertain("1")


def test_uncertain_papers_count_as_labelled_but_are_not_graded(tmp_path: Path):
    g = gold(tmp_path)
    assert g.unlabelled(["1", "2", "3", "4", "5", "6"]) == ["6"]
    assert g.uncertain_share(["1", "2", "3", "4", "5"]) == pytest.approx(0.4)
    assert g.uncertain_share([]) == 0.0


def test_provenance_counts_graded_papers_by_source_and_leaves_uncertain_out(tmp_path: Path):
    assert gold(tmp_path).provenance() == {"human": 2, "ai-audited": 0, "evidence-verified": 1}


def test_resolving_scores_uncertain_papers_at_both_ends_of_their_range(tmp_path: Path):
    g = gold(tmp_path)
    low, high = g.resolved("low"), g.resolved("high")
    assert (low.grades()["4"], high.grades()["4"]) == (2, 3)
    assert (low.grades()["5"], high.grades()["5"]) == (0, 1)
    assert low.plausible == {} and high.plausible == {}
    assert g.plausible  # the original is untouched
    assert low.grades()["1"] == high.grades()["1"] == 3  # resolved papers never move
    with pytest.raises(ValueError):
        g.resolved("middle")


def test_a_grade_that_contradicts_its_role_is_rejected(tmp_path: Path):
    path = write(tmp_path, papers={"1": {"role": "core", "grade": 1, "subtopic": "a"}})
    with pytest.raises(EvalDataError, match="contradicts role"):
        load_gold(path)
    ok = write(tmp_path, papers={"1": {"role": "core", "grade": 3, "subtopic": "a"}})
    assert load_gold(ok).grades() == {"1": 3}


@pytest.mark.parametrize(
    ("entry", "fragment"),
    [
        ({"role": "seminal"}, "role for 1"),
        ({"status": "uncertain"}, "plausible_roles"),
        ({"status": "uncertain", "plausible_roles": ["core", "bogus"]}, "plausible_roles for 1"),
        ({"status": "uncertain", "plausible_roles": ["core"], "role": "core"}, "must not carry"),
        (
            {"status": "uncertain", "plausible_roles": ["core"], "source": "human"},
            "source for uncertain",
        ),
        ({"role": "core", "source": "robot"}, "source for 1"),
    ],
)
def test_invalid_v2_entries_are_rejected(tmp_path: Path, entry, fragment):
    with pytest.raises(EvalDataError, match=fragment):
        load_gold(write(tmp_path, papers={"1": entry}))


def test_foundational_entries_record_who_confirmed_them(tmp_path: Path):
    g = gold(
        tmp_path,
        foundational=[{"id": "1", "confirmed_by": "human"}, "2"],
        labelling={"kappa": 0.7},
    )
    assert g.foundational == ["1", "2"]
    assert g.foundational_confirmed_by == {"1": "human", "2": ""}
    assert g.labelling == {"kappa": 0.7}


def test_unquoted_foundational_ids_are_rejected(tmp_path: Path):
    path = tmp_path / "g.yaml"
    path.write_text("papers: {}\nfoundational: [2410.10000]\n", encoding="utf-8")
    with pytest.raises(EvalDataError, match="must be quoted"):
        load_gold(path)


def test_unknown_kind_is_rejected(tmp_path: Path):
    with pytest.raises(EvalDataError, match="kind"):
        load_gold(write(tmp_path, kind="topic", papers={}))
