from __future__ import annotations

import pytest
from eval import rubric
from eval.rubric import PassLabel

TITLE = "Group Relative Policy Optimization for Reasoning"
ABSTRACT = (
    "We introduce a method that replaces the learned critic. "
    "It scores each sample against its group, which cuts memory use."
)


# ====================================================================== roles & grades
def test_grades_are_a_fixed_function_of_the_role():
    assert [rubric.grade_of(r) for r in rubric.ROLES] == [3, 2, 1, 0, 0]
    with pytest.raises(ValueError):
        rubric.grade_of("seminal")


def test_every_kind_defines_every_role_with_kind_specific_wording():
    for kind in rubric.KINDS:
        assert set(rubric.role_definitions(kind)) == set(rubric.ROLES)
    method, family, field = (rubric.role_definitions(k) for k in rubric.KINDS)
    assert "a member method" in family["applied"] and "the method" in method["applied"]
    assert "field" in field["core"] and method["core"] != field["core"]
    with pytest.raises(ValueError):
        rubric.role_definitions("topic")


# ================================================================== quote verification
def test_a_real_quote_verifies_regardless_of_case_punctuation_and_spacing():
    assert rubric.verify_quote("it scores each sample against its group", TITLE, ABSTRACT).ok
    assert rubric.verify_quote("IT  scores, each sample   against ITS group!", TITLE, ABSTRACT).ok
    assert rubric.verify_quote("policy optimization for reasoning we introduce", TITLE, ABSTRACT).ok


def test_a_quote_may_come_from_the_title():
    assert rubric.verify_quote("Group Relative Policy Optimization for Reasoning", TITLE, "").ok


def test_invented_or_altered_quotes_are_rejected():
    result = rubric.verify_quote("it scores each sample against a baseline", TITLE, ABSTRACT)
    assert not result.ok and "not found" in result.reason
    assert not rubric.verify_quote("cuts memory use by half", TITLE, ABSTRACT).ok


def test_very_short_quotes_are_rejected_as_no_evidence():
    result = rubric.verify_quote("group", TITLE, ABSTRACT)
    assert not result.ok and "at least 4 words" in result.reason


def test_a_valid_quote_proves_existence_not_correctness():
    # The sentence is genuinely in the abstract, so it verifies, whatever role it is cited for.
    assert rubric.verify_quote("which cuts memory use", TITLE, ABSTRACT).ok
    # The role is not the checker's business: nothing in verify_quote takes a role.
    assert "role" not in rubric.verify_quote.__code__.co_varnames


# ======================================================================== kappa
def test_kappa_is_one_for_identical_labels_and_zero_for_chance_level():
    same = ["core", "applied", "core", "mention"]
    assert rubric.cohens_kappa(same, same) == pytest.approx(1.0)
    a = ["x", "x", "y", "y"]
    b = ["x", "y", "x", "y"]  # observed 0.5 = expected 0.5
    assert rubric.cohens_kappa(a, b) == pytest.approx(0.0)


def test_kappa_hand_computed_example():
    a = ["core"] * 6 + ["applied"] * 4
    b = ["core"] * 5 + ["applied"] * 1 + ["applied"] * 3 + ["core"] * 1
    # observed 8/10; expected (6*6 + 4*4)/100 = 0.52 -> (0.8-0.52)/0.48
    assert rubric.cohens_kappa(a, b) == pytest.approx((0.8 - 0.52) / 0.48)


def test_kappa_is_undefined_when_there_is_no_variation_or_no_data():
    assert rubric.cohens_kappa(["core"] * 3, ["core"] * 3) is None
    assert rubric.cohens_kappa([], []) is None
    with pytest.raises(ValueError):
        rubric.cohens_kappa(["a"], ["a", "b"])


# ================================================================= structural checks
VOCAB = ["algo", "theory"]


def label(**kw) -> PassLabel:
    base = {"role": "core", "confidence": "high", "subtopic": "algo", "quote": "x y z w"}
    return PassLabel(**{**base, **kw})


def test_valid_labels_have_no_structural_problems():
    assert rubric.check_pass(label(), VOCAB) == []
    assert rubric.check_pass(label(role="mention", subtopic=None), VOCAB) == []
    assert rubric.check_pass(label(confidence="low", alt_role="applied"), VOCAB) == []


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"role": "seminal"}, "role 'seminal'"),
        ({"confidence": "medium"}, "confidence"),
        ({"subtopic": "nope"}, "not in the topic's subtopic list"),
        ({"subtopic": None}, "needs a subtopic"),
        ({"role": "mention", "subtopic": "algo"}, "must not carry a subtopic"),
        ({"confidence": "low"}, "must name the alternative role"),
        ({"alt_role": "core"}, "must differ"),
        ({"alt_role": "bogus"}, "alt_role 'bogus'"),
    ],
)
def test_structural_problems_are_reported(kwargs, fragment):
    problems = rubric.check_pass(label(**kwargs), VOCAB)
    assert any(fragment in p for p in problems), problems


# ======================================================================== triage
def test_agreeing_passes_are_agreed_without_forcing_anything():
    result = rubric.triage(label(), label())
    assert (result.state, result.reasons, result.plausible_roles) == ("agreed", (), ("core",))


def test_role_disagreement_is_uncertain_and_keeps_both_roles_plausible():
    result = rubric.triage(label(role="core"), label(role="applied"))
    assert result.state == "uncertain" and "roles differ" in result.reasons
    assert result.plausible_roles == ("core", "applied")


def test_low_confidence_in_either_pass_is_uncertain_even_when_roles_agree():
    result = rubric.triage(label(), label(confidence="low", alt_role="related"))
    assert result.state == "uncertain" and result.reasons == ("pass 2 has low confidence",)
    assert result.plausible_roles == ("core", "related")


def test_subtopic_disagreement_alone_is_its_own_state():
    result = rubric.triage(label(subtopic="algo"), label(subtopic="theory"))
    assert result.state == "subtopic-differs"


def test_subtopics_are_ignored_for_roles_that_carry_none():
    assert (
        rubric.triage(
            label(role="mention", subtopic=None), label(role="mention", subtopic=None)
        ).state
        == "agreed"
    )


def test_grade_range_spans_the_plausible_roles():
    assert rubric.grade_range(["core", "applied"]) == (2, 3)
    assert rubric.grade_range(["mention", "off_topic"]) == (0, 0)
    assert rubric.grade_range(["core", "mention"]) == (0, 3)
