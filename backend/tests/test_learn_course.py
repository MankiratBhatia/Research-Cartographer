"""R3.2 step B0: selecting a course's evidence by fixed rules (pure, no database)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.learn import course as rules
from app.learn.course import (
    MapConcept,
    PaperInfo,
    Scope,
    SentenceRecord,
    build_course,
)
from app.learn.dto import CourseDTO
from app.learn.primer import Primer, parse_primer
from app.storage.models import SentenceRole as R

BUILT = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def make_primer(
    lessons: list[dict[str, Any]], *, reviewed: bool = False, ai_drafted: bool = True
) -> Primer:
    raw = {
        "slug": "toy",
        "title": "Toy",
        "version": 1,
        "reviewed": reviewed,
        "ai_drafted": ai_drafted,
        "lessons": lessons,
    }
    return parse_primer(raw, sha256="f" * 64, path=Path("toy.yaml"))


def sentence(paper: str, idx: int, text: str, role: R) -> SentenceRecord:
    return SentenceRecord(
        paper_id=paper,
        idx=idx,
        text=text,
        char_start=idx * 1000,
        char_end=idx * 1000 + len(text),
        role=role,
    )


def papers(*ids: str) -> dict[str, PaperInfo]:
    return {p: PaperInfo(title=f"Paper {p}", year=2024) for p in ids}


def build(
    primer: Primer,
    sentences: list[SentenceRecord],
    *,
    on_map: frozenset[str] = frozenset(),
    concepts: list[MapConcept] | None = None,
) -> CourseDTO:
    ids = sorted({s.paper_id for s in sentences})
    return build_course(
        primer,
        topic="toy topic",
        version=1,
        built_at=BUILT,
        landscape_version=2,
        index_version="split_v1/roles_v1",
        sentences=sentences,
        papers=papers(*ids),
        on_map=on_map,
        map_concepts=concepts or [],
        scope=Scope(topics=("toy",), missing_topics=(), papers_in_scope=9, papers_with_abstract=7),
    )


LESSON = {"id": "dense", "title": "Dense retrieval", "short": "Vectors", "terms": ["retriever"]}


def pool() -> list[SentenceRecord]:
    return [
        sentence(
            "p1", 0, "A dense retriever is a model that maps text to one vector.", R.DEFINITION
        ),
        sentence(
            "p1", 1, "The retriever encodes queries and passages separately here.", R.MECHANISM
        ),
        sentence(
            "p2", 0, "A retriever is a method that finds relevant passages first.", R.DEFINITION
        ),
        sentence(
            "p2", 1, "The retriever improves recall by 9.1 points over the baseline.", R.RESULT
        ),
        sentence(
            "p3", 0, "Our retriever scores passages with an inner product of vectors.", R.MECHANISM
        ),
        sentence(
            "p3", 1, "However, the retriever struggles on rare entities in practice.", R.LIMITATION
        ),
        sentence(
            "p4",
            0,
            "Retrievers emerged as a promising way to ground language models.",
            R.MOTIVATION,
        ),
        sentence(
            "p5", 0, "We thank the anonymous reviewers for their retriever comments.", R.OTHER
        ),
        sentence("p6", 0, "Too short retriever.", R.DEFINITION),
        sentence(
            "p7",
            0,
            "A reranker is a model that reorders a list of candidate passages.",
            R.DEFINITION,
        ),
    ]


def test_levels_take_their_default_roles_one_sentence_per_paper() -> None:
    doc = build(make_primer([LESSON]), pool(), on_map=frozenset({"p2"}))
    levels = {lv.level: lv for lv in doc.lessons[0].levels}

    beginner = [(e.paper_id, e.role) for e in levels["beginner"].evidence]
    assert sorted(beginner) == [("p1", "definition"), ("p2", "definition"), ("p4", "motivation")]
    intermediate = [(e.paper_id, e.role) for e in levels["intermediate"].evidence]
    assert sorted(intermediate) == [("p1", "mechanism"), ("p3", "mechanism")]
    technical = [(e.paper_id, e.role) for e in levels["technical"].evidence]
    assert sorted(technical) == [("p2", "result"), ("p3", "limitation")]
    for level in levels.values():
        ids = [e.paper_id for e in level.evidence]
        assert len(ids) == len(set(ids))  # one sentence per paper per level
        assert not level.gap
    shown = [(e.paper_id, e.text) for lv in levels.values() for e in lv.evidence]
    assert len(shown) == len(set(shown))  # no sentence twice in a lesson
    assert all(e.on_map == (e.paper_id == "p2") for _, lv in levels.items() for e in lv.evidence)


def test_evidence_is_verbatim_with_its_terms_and_offsets() -> None:
    records = {(s.paper_id, s.idx): s for s in pool()}
    doc = build(make_primer([LESSON]), pool())

    for level in doc.lessons[0].levels:
        for e in level.evidence:
            source = next(
                s for s in records.values() if s.paper_id == e.paper_id and s.text == e.text
            )
            assert (e.char_start, e.char_end) == (source.char_start, source.char_end)
            assert e.terms == ["retriever"]
            assert e.title == f"Paper {e.paper_id}" and e.year == 2024


def test_other_roles_short_sentences_and_non_matching_terms_are_never_shown() -> None:
    doc = build(make_primer([LESSON]), pool())
    shown = {e.paper_id for lv in doc.lessons[0].levels for e in lv.evidence}

    assert "p5" not in shown  # role `other`
    assert "p6" not in shown  # shorter than MIN_CHARS
    assert "p7" not in shown  # no lesson term


def test_terms_match_whole_words_and_simple_plurals_only() -> None:
    lesson = {**LESSON, "terms": ["rag"]}
    records = [
        sentence(
            "a", 0, "RAG is a framework that adds retrieved text to the prompt.", R.DEFINITION
        ),
        sentence(
            "b", 0, "Many RAGs is a family of systems with retrieved context here.", R.DEFINITION
        ),
        sentence(
            "c", 0, "Paragraph splitting is a technique for long documents as input.", R.DEFINITION
        ),
        sentence(
            "d", 0, "Storage is a process that keeps the rag-tag set of passages.", R.DEFINITION
        ),
    ]
    doc = build(make_primer([lesson]), records)

    beginner = doc.lessons[0].levels[0]
    assert sorted(e.paper_id for e in beginner.evidence) == ["a", "b"]


def test_a_level_with_too_few_sentences_is_a_gap_and_listed_in_coverage() -> None:
    lesson = {**LESSON, "roles": {"technical": ["limitation"]}}
    doc = build(make_primer([lesson]), pool())
    technical = doc.lessons[0].levels[2]

    assert [e.paper_id for e in technical.evidence] == ["p3"]  # one < MIN_LEVEL
    assert technical.gap
    assert [(g.lesson, g.level) for g in doc.coverage.gaps] == [("dense", "technical")]


def test_a_lesson_without_terms_is_not_searched_and_never_a_gap() -> None:
    lesson = {
        "id": "intro",
        "title": "Intro",
        "short": "Background only",
        "background": {"beginner": [{"kind": "example", "text": "An example."}]},
    }
    doc = build(make_primer([lesson]), pool())

    assert doc.lessons[0].searched is False
    assert all(not lv.evidence and not lv.gap for lv in doc.lessons[0].levels)
    assert doc.lessons[0].levels[0].background[0].text == "An example."
    assert doc.coverage.gaps == []


def test_a_level_is_capped_at_per_level_sentences() -> None:
    many = [
        sentence(
            f"q{n}", 0, f"Retriever number {n} is a model that maps text to vectors.", R.DEFINITION
        )
        for n in range(rules.PER_LEVEL + 3)
    ]
    doc = build(make_primer([LESSON]), many)

    assert len(doc.lessons[0].levels[0].evidence) == rules.PER_LEVEL


def test_concepts_need_enough_sentences_and_papers_and_skip_lesson_terms() -> None:
    records = [
        *pool(),
        sentence(
            "p8",
            0,
            "A reranker is a model that reorders retrieved passages by score.",
            R.DEFINITION,
        ),
        sentence(
            "p8", 1, "The reranker improves precision by 3 points on two benchmarks.", R.RESULT
        ),
        sentence(
            "p9",
            0,
            "Only one paper mentions a late interaction approach in this pool.",
            R.MECHANISM,
        ),
    ]
    concepts = [
        MapConcept(concept_id=3, label="Reranker", kind="technique", terms=("reranker",)),
        MapConcept(concept_id=1, label="Retriever", kind="technique", terms=("retriever",)),
        MapConcept(
            concept_id=2, label="Late interaction", kind="technique", terms=("late interaction",)
        ),
    ]
    doc = build(make_primer([LESSON]), records, concepts=concepts)

    assert doc.coverage.concepts_considered == 2  # "retriever" is already a lesson term
    assert [c.label for c in doc.concepts] == ["Reranker"]  # late interaction: 1 paper
    reranker = doc.concepts[0]
    assert reranker.papers == 2 and reranker.concept_id == 3
    assert sorted(e.paper_id for e in reranker.evidence) == ["p7", "p8"]
    assert doc.coverage.concepts_shown == 1
    assert doc.coverage.concepts_without_evidence == ["Late interaction"]  # named, not dropped


def test_equal_scores_break_ties_by_paper_id_then_index() -> None:
    text = "A retriever is a model that maps each passage to a single vector."
    records = [
        sentence(paper, idx, text, R.DEFINITION)
        for paper in ("p9", "p3", "p7", "p1", "p5", "p2")
        for idx in (1, 0)
    ]
    doc = build(make_primer([LESSON]), records)

    beginner = doc.lessons[0].levels[0].evidence
    assert [(e.paper_id, e.char_start) for e in beginner] == [
        ("p1", 0),
        ("p2", 0),
        ("p3", 0),
        ("p5", 0),
    ]
    # The intermediate level (definition allowed) takes the next ones, never a repeat.
    intermediate = doc.lessons[0].levels[1].evidence
    assert [(e.paper_id, e.char_start) for e in intermediate] == [
        ("p1", 1000),
        ("p2", 1000),
        ("p3", 1000),
        ("p5", 1000),
    ]


def test_the_document_records_its_inputs_and_an_honest_notice() -> None:
    doc = build(make_primer([LESSON]), pool())

    assert doc.slug == "toy" and doc.topic == "toy topic" and doc.version == 1
    assert doc.primer.sha256 == "f" * 64 and doc.primer.reviewed is False
    assert doc.landscape_version == 2 and doc.index_version == "split_v1/roles_v1"
    assert doc.primer.ai_drafted is True
    assert "7 stored abstracts" in doc.notice and "not reviewed yet" in doc.notice
    assert "no model wrote, shortened or paraphrased them" in doc.notice
    assert "drafted with an AI assistant" in doc.notice
    assert "not research evidence" in doc.notice
    assert doc.coverage.sentences == len(pool())
    reviewed = build(make_primer([LESSON], reviewed=True, ai_drafted=False), pool())
    assert (
        "not reviewed" not in reviewed.notice and "reviewed by the project owner" in reviewed.notice
    )
    assert "written by hand" in reviewed.notice and "AI" not in reviewed.notice


def test_the_same_inputs_give_the_same_course_in_any_order() -> None:
    first = build(make_primer([LESSON]), pool())
    second = build(make_primer([LESSON]), list(reversed(pool())))

    assert first == second
    assert CourseDTO.model_validate(first.model_dump(mode="json")) == first


def test_sentences_of_unknown_papers_are_refused() -> None:
    with pytest.raises(ValueError, match="unknown papers"):
        build_course(
            make_primer([LESSON]),
            topic="t",
            version=1,
            built_at=BUILT,
            landscape_version=None,
            index_version="v",
            sentences=pool(),
            papers=papers("p1"),
            on_map=frozenset(),
            map_concepts=[],
            scope=Scope(
                topics=("toy",), missing_topics=(), papers_in_scope=1, papers_with_abstract=1
            ),
        )


def test_try_it_results_must_match_the_lessons_with_queries() -> None:
    primer = make_primer([{**LESSON, "try_queries": ["dense"]}])
    with pytest.raises(ValueError, match="lessons with queries"):
        build(primer, [])


def test_the_lesson_page_fields_are_carried_into_the_document() -> None:
    primer = make_primer(
        [
            {
                **LESSON,
                "idea": "One sentence.",
                "explain": {"intermediate": ["A paragraph."]},
                "models": ["hybrid-walkthrough"],
                "diagram": {
                    "description": "Two boxes.",
                    "columns": [
                        [{"title": "A", "sub": "first"}],
                        [{"title": "B", "tone": "result"}],
                    ],
                },
            }
        ]
    )
    lesson = build(primer, []).lessons[0]
    assert lesson.idea == "One sentence."
    assert [lv.explain for lv in lesson.levels] == [[], ["A paragraph."], []]
    assert lesson.models == ["hybrid-walkthrough"]
    assert lesson.diagram is not None
    assert (
        lesson.diagram.columns[0][0].sub == "first"
        and lesson.diagram.columns[1][0].tone == "result"
    )
    assert lesson.try_it is None
