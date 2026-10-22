from __future__ import annotations

import pytest
from eval.checker import (
    NOT_RELEVANT,
    RELEVANT,
    RuleChecker,
    coarse,
    default_min_mentions,
)

# One checker per kind of topic: nothing below is specific to any one topic.
RAG = ["RAG", "retrieval augmented generation", "retrieval-augmented generation"]
FIELD = ["mechanistic interpretability"]
FAMILY = ["PEFT", "parameter-efficient fine-tuning"]


def check(phrases, title="A paper", abstract="Some text.", min_mentions=4):
    return RuleChecker(phrases, min_mentions=min_mentions).check(title, abstract)


# ============================================================ roles to coarse labels
def test_core_and_applied_are_relevant_and_the_rest_are_not():
    assert [coarse(r) for r in ("core", "applied", "related", "mention", "off_topic")] == [
        RELEVANT,
        RELEVANT,
        NOT_RELEVANT,
        NOT_RELEVANT,
        NOT_RELEVANT,
    ]


def test_the_default_threshold_depends_on_the_kind_of_topic():
    assert [default_min_mentions(k) for k in ("method", "family", "field")] == [4, 3, 2]
    with pytest.raises(ValueError):
        default_min_mentions("topic")


# ============================================================ a named method (RAG)
def test_a_method_named_in_the_title_is_relevant():
    result = check(RAG, title="Self-RAG: learning to retrieve")
    assert result.label == RELEVANT and "title" in result.note


def test_an_abstract_that_introduces_the_method_is_relevant():
    result = check(RAG, abstract="We propose retrieval-augmented generation for open QA.")
    assert result.label == RELEVANT and "introduces" in result.note
    assert result.signals["claims_introduction"] is True


def test_enough_mentions_make_a_method_relevant_and_too_few_do_not():
    text = "We use RAG for answers. RAG helps. Our RAG pipeline is fast. RAG is robust."
    assert check(RAG, abstract=text).label == RELEVANT
    few = check(RAG, abstract="Our model beats RAG on one benchmark.")
    assert few.label == NOT_RELEVANT and "1 mention" in few.note


def test_a_different_meaning_of_the_acronym_is_not_relevant():
    abstract = (
        "We segment images with a region adjacency graph (RAG). RAG nodes are merged. RAG edges."
    )
    result = check(RAG, abstract=abstract)
    assert result.label == NOT_RELEVANT and "something else" in result.note
    assert result.signals["acronym_collision"] == "region adjacency graph"


def test_the_topics_own_expansion_is_not_a_collision():
    abstract = "Retrieval-augmented generation (RAG) grounds answers. RAG is popular. RAG scales."
    result = check(RAG, abstract=abstract)
    assert result.label == RELEVANT and result.signals["acronym_collision"] is None


def test_a_spelling_variant_of_the_topics_own_name_is_not_a_collision():
    abstract = "Retrieval Augment Generation (RAG) combines a retriever and a generator."
    result = check(RAG, title="Fine-tune the entire RAG architecture", abstract=abstract)
    assert result.signals["acronym_collision"] is None and result.label == RELEVANT


def test_a_genuinely_different_expansion_is_still_a_collision():
    abstract = "Rapid Antigen Group (RAG) typing is evaluated. RAG typing helps. RAG again. RAG."
    assert check(RAG, abstract=abstract).signals["acronym_collision"] == "Rapid Antigen Group"


def test_a_collision_veto_is_lifted_when_the_topics_real_name_is_also_present():
    # The veto no longer applies, so the ordinary mention-count rule decides.
    abstract = (
        "We compare retrieval augmented generation with region adjacency graph (RAG) methods."
    )
    lifted = check(RAG, abstract=abstract, min_mentions=2)
    assert (
        lifted.label == RELEVANT and lifted.signals["acronym_collision"] == "region adjacency graph"
    )
    assert (
        check(RAG, abstract=abstract).label == NOT_RELEVANT
    )  # but 2 mentions are below the default 4


def test_partial_words_are_not_mentions():
    assert (
        check(RAG, abstract="RAGS, FRAGMENT, and BRAG are unrelated. RAGTAG too. RAGE.").label
        == NOT_RELEVANT
    )


# ================================================================== a research field
def test_a_field_with_no_acronym_is_judged_by_its_name_alone():
    assert check(FIELD, title="Progress in mechanistic interpretability").label == RELEVANT
    two = "Mechanistic interpretability studies circuits. Mechanistic interpretability is young."
    assert check(FIELD, abstract=two, min_mentions=2).label == RELEVANT
    one = "This relates to mechanistic interpretability only briefly."
    assert check(FIELD, abstract=one, min_mentions=2).label == NOT_RELEVANT


def test_a_field_has_no_acronym_so_collisions_cannot_occur():
    result = check(FIELD, abstract="Plain text (MI) about something.")
    assert result.signals["acronym_collision"] is None


# ================================================================== a method family
def test_a_family_uses_its_own_threshold():
    text = "PEFT saves memory. PEFT is cheap. We evaluate PEFT widely."
    assert check(FAMILY, abstract=text, min_mentions=3).label == RELEVANT
    assert check(FAMILY, abstract=text, min_mentions=4).label == NOT_RELEVANT


# ====================================================================== behaviour
def test_unrelated_text_is_not_relevant_and_the_note_says_why():
    result = check(RAG, title="Image segmentation", abstract="We segment cells in microscopy.")
    assert result.label == NOT_RELEVANT and "0 mention" in result.note


def test_the_checker_is_deterministic_and_reports_its_signals():
    first = check(RAG, title="x", abstract="RAG RAG RAG RAG here")
    assert first == check(RAG, title="x", abstract="RAG RAG RAG RAG here")
    assert first.signals["mentions"] == 4 and first.signals["in_title"] is False


@pytest.mark.parametrize(("phrases", "min_mentions"), [([], 4), (["", "  "], 4), (["RAG"], 0)])
def test_invalid_setups_are_rejected(phrases, min_mentions):
    with pytest.raises(ValueError):
        RuleChecker(phrases, min_mentions=min_mentions)
