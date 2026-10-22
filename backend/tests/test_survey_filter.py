from __future__ import annotations

import pytest
from eval.truth import title_matches

DIFFUSION = ["diffusion model"]
RAG = ["retrieval augmented generation", "retrieval augmented", "rag"]


def test_the_unrelated_diffusion_typing_paper_is_rejected():
    assert not title_matches("Turbulent diffusion-typing schemes: a review", DIFFUSION)


@pytest.mark.parametrize(
    "title",
    [
        "Diffusion Models in Vision: A Survey",
        "Diffusion Models: A Comprehensive Survey of Methods and Applications",
        "Diffusion models in medical imaging: A comprehensive survey",
        "A Survey on Generative Diffusion Models",
    ],
)
def test_real_diffusion_surveys_pass(title):
    assert title_matches(title, DIFFUSION)


@pytest.mark.parametrize(
    "title",
    [
        "Retrieval-Augmented Generation for AI-Generated Content: A Survey",
        "A Survey on RAG Meeting LLMs: Towards Retrieval-Augmented Large Language Models",
        "Evaluation of Retrieval-Augmented Generation: A Survey",
        "Graph Retrieval-Augmented Generation for Large Language Models: A Survey",
    ],
)
def test_real_rag_surveys_still_pass(title):
    assert title_matches(title, RAG)


def test_a_paper_without_a_survey_word_is_rejected():
    assert not title_matches("Diffusion Models Beat GANs on Image Synthesis", DIFFUSION)


def test_one_shared_word_is_not_enough():
    assert not title_matches("Heat diffusion on graphs: a review", DIFFUSION)
    assert not title_matches("A survey of model compression", DIFFUSION)


def test_case_hyphens_and_plurals_are_ignored():
    assert title_matches("DIFFUSION-MODELS: a SURVEY", DIFFUSION)
    assert title_matches(
        "Retrieval Augmented Generation: A Review", ["retrieval-augmented generation"]
    )


def test_a_phrase_must_match_whole_words():
    assert not title_matches("Storage and retrieval of garbage: a survey", ["rag"])
    assert title_matches("RAG: a survey", ["rag"])


def test_an_empty_phrase_list_matches_nothing():
    assert not title_matches("Diffusion Models: A Survey", [])
    assert not title_matches("Diffusion Models: A Survey", [""])
