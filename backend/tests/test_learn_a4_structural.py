"""Protocol structural checks CS1 to CS18 that the pure core can establish, on the synthetic
course of `tests/data/learn_a4/` (two library lessons, three topic lessons), plus the quote caps,
`needs_review`, the support state and the canonical form. CS13 to CS16 need the stage and
storage (A4.4); CS19 is `tests/test_llm_call_sites.py`."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from app.learn import spans
from app.learn.assemble import (
    VOLATILE,
    assemble_course,
    assemble_lesson,
    canonical_bytes,
    lesson_hash,
    unwritten_lesson,
)
from app.learn.blocks import (
    LABELS,
    UNWRITTEN,
    LessonDocument,
    code_line_problem,
    passage_text_problem,
    sentence_problem,
)
from app.learn.outline import Outline, cover_spine
from app.learn.retrieve import Candidate, HybridRetrieval
from app.learn.spine import PART_IDS
from app.learn.verify import (
    CheckOutcome,
    SentenceCheck,
    apply_checks,
    apply_course_cap,
    apply_lesson_cap,
    verify_lesson,
)
from tests.learn_a4_world import (
    ALLOW_LISTED_SOURCES,
    LIBRARY_KEYS,
    P1,
    P2,
    P4,
    PAPERS,
    PASSAGES,
    TOPIC_KEYS,
    FakeEncoder,
    build_course,
    course_candidates,
    draft,
    lesson_path,
    library_scope,
    prose,
    reference_candidates,
    research,
    retrieval,
    retriever,
    span_of,
    topic_scope,
)

KIND_LABELS = {
    "prose": {"teaching", "about"},
    "steps": {"teaching"},
    "comparison": {"teaching"},
    "diagram": {"teaching"},
    "check": {"teaching"},
    "misconception": {"teaching"},
    "code": {"teaching"},
    "widget": {"example"},
    "example": {"example"},
    "computed": {"computed"},
    "research": {"research"},
    "metadata": {"metadata"},
    "gap": {"gap"},
}


@pytest.fixture(scope="module")
def built() -> tuple[Any, dict[str, LessonDocument], list[Any]]:
    return build_course()


def _blocks(docs: dict[str, LessonDocument]) -> list[tuple[str, Any]]:
    return [(key, b) for key, doc in docs.items() for b in doc.blocks]


def test_cs1_every_part_has_a_lesson_or_the_part_gap(built: Any) -> None:
    course, _, _ = built
    assert [p.part for p in course.outline] == list(PART_IDS)
    for part in course.outline:
        assert bool(part.lessons) != (part.gap == "This part of the course has no lesson yet.")
    assert course.coverage.part_gaps == 11


def test_cs2_cs3_prerequisites_come_earlier_and_are_acyclic(built: Any) -> None:
    """Hand-written order and prerequisites. Every prerequisite resolving to an earlier lesson
    means the lesson graph has no cycle (CS3); cycle detection itself is tested in
    `test_learn_a4_curriculum.py` (CP16, `find_cycle`)."""
    course, docs, _ = built
    order = [k for p in course.outline for k in p.lessons]
    assert order == ["library/vectors", "rag/intro", "library/bm25", "rag/chunking", "rag/metrics"]
    assert {k: d.prerequisites for k, d in docs.items()} == {
        "library/vectors": [],
        "rag/intro": [],
        "library/bm25": ["vectors"],
        "rag/chunking": ["vectors", "rag/intro"],
        "rag/metrics": ["rag/chunking", "bm25"],
    }
    resolved = {"vectors": "library/vectors", "bm25": "library/bm25"}
    for i, key in enumerate(order):
        for prereq in docs[key].prerequisites:
            assert order.index(resolved.get(prereq, prereq)) < i, (key, prereq)


# Hand-written: (lesson, block) -> (paper, passage, source, start, end, quote, claims)
EXPECTED_RESEARCH = {
    ("library/vectors", "quote"): (
        P4,
        401,
        40,
        0,
        71,
        "The cosine of two vectors is their dot product divided by both lengths.",
        ["The cosine of two vectors is their dot product divided by both lengths."],
    ),
    ("rag/intro", "finding"): (
        P1,
        101,
        10,
        56,
        136,
        "Our retriever outperforms a strong sparse system by 9 points in top-20 accuracy.",
        ["Passage Ranker outperforms a strong sparse system by 9 points."],
    ),
    ("rag/chunking", "small"): (
        P2,
        None,
        None,
        46,
        72,
        "Small chunks lose context.",
        ["Small chunks lose context."],
    ),
}
ABSTRACT_2_SHA256 = "a2c0b429b0c3fe4fab6b3c50cf4b375a32d4510fd1dc04fbf929f4871130d85e"


def test_cs4_every_research_quote_is_a_verbatim_span(built: Any) -> None:
    _, docs, _ = built
    found = {
        (key, b.id): (
            b.paper_id,
            b.passage_id,
            b.source_id,
            b.char_start,
            b.char_end,
            b.quote,
            b.sentences,
        )
        for key, b in _blocks(docs)
        if b.kind == "research"
    }
    assert found == EXPECTED_RESEARCH
    # the stored text really holds each quote at those offsets, after a sentence end
    assert PASSAGES[401].text[0:71] == EXPECTED_RESEARCH[("library/vectors", "quote")][5]
    assert PASSAGES[101].text[56:136] == EXPECTED_RESEARCH[("rag/intro", "finding")][5]
    assert PASSAGES[101].text[54:56] == ". "
    assert (PAPERS[P2].abstract or "")[46:72] == "Small chunks lose context."
    assert (PAPERS[P2].abstract or "")[44:46] == ". "
    small = next(b for k, b in _blocks(docs) if b.kind == "research" and b.abstract)
    assert small.abstract_sha256 == ABSTRACT_2_SHA256


def test_cs5_research_claims_add_no_number_name_or_comparative(built: Any) -> None:
    """By hand: "9" is in the quote; "Passage Ranker" is the declared short name (in P1's
    title); "outperforms" is in the quote; the other claims equal their quotes."""
    _, docs, _ = built
    finding = next(b for _, b in _blocks(docs) if b.kind == "research" and b.id == "finding")
    assert finding.short_name == "Passage Ranker"
    assert "Passage Ranker" in PAPERS[P1].title
    assert "9" in finding.quote and "outperforms" in finding.quote


# Hand-written: every Teaching sentence the synthetic course shows, in reading order.
EXPECTED_TEACHING = {
    "library/vectors": [
        "A vector is a list of numbers that places a text in a space of meaning.",
        "Two texts about the same thing get vectors that point the same way.",
    ],
    "rag/intro": [
        "A language model answers from what it learned during training.",
        "Retrieval finds passages and puts them in the prompt, so the answer can rely on them.",
        "Which part of the system finds the passages?",
        "The retriever finds them before the model writes.",
    ],
    "library/bm25": [
        "BM25 scores a document by the query words it contains.",
        "A word that few documents contain counts for more than a common one.",
        "Split the query and every document into words.",
        "Weigh each query word by how rare it is.",
        "Add the weights of the words a document contains, damped by its length.",
    ],
    "rag/chunking": [
        "A retriever searches pieces of documents called chunks.",
        "Chunks that are too small lose the context around a fact.",
        "Parse the document to plain text.",
        "Split the text into chunks.",
        "Embed each chunk and add it to the index.",
        "Strategy",
        "Keeps context",
        "Fixed size",
        "Only inside a chunk",
        "Overlap",
        "Across neighbouring chunks",
        "Document",
        "Chunks",
        "split",
    ],
    "rag/metrics": [
        "Recall at k asks how many of the relevant pages appear in the first k results.",
        "Reciprocal rank looks only at the first relevant page.",
        "A higher recall always means better answers.",
        "Recall counts relevant pages found, not whether the answer uses them well.",
    ],
}
# Hand-written research markers of the synthetic papers (contract 5.4 items 1, 2, 6 to 9).
FORBIDDEN_IN_TEACHING = (
    "arxiv",
    "2020",
    "Vera Karpova",
    "Omar Ndiaye",
    "Karpova et al",
    "Ana Silva",
    "Lena Fischer",
    "Passage Ranker",
    "OpenQA Bench",
    "late chunking",
    "ChunkSet",
    "AngleNet",
    "Chunking Strategies for Retrieval",
    "Passage Ranker for Open Question Answering",
    "Angles Between Vectors",
)


def test_cs6_no_shown_teaching_sentence_carries_research(built: Any) -> None:
    _, docs, _ = built
    shown_teaching = {
        key: [s for b in doc.blocks if b.label == "teaching" for s in b.sentences]
        for key, doc in docs.items()
    }
    assert shown_teaching == EXPECTED_TEACHING  # "Retrieval became popular in 2020." is gone
    for sentences in shown_teaching.values():
        for sentence in sentences:
            for marker in FORBIDDEN_IN_TEACHING:
                assert marker.lower() not in sentence.lower(), (sentence, marker)
            assert "%" not in sentence


def test_cs7_every_example_number_recomputes(built: Any) -> None:
    """Hand-computed outputs: cosine (0.9, 0.1, 0.3) with (0.8, 0.2, 0.4) = 0.86 / (0.9539 *
    0.9165) = 0.984; BM25 of "rare" = ln 2 * 2.5 / 2.5 = 0.6931 and 0; 1,000 words, size 200,
    overlap 50 = 7 chunks; recall at 1, 3, 5 = 0, 1/3, 2/3; reciprocal rank 1/2."""
    _, docs, _ = built
    examples = {(k, b.id): b for k, b in _blocks(docs) if b.kind == "example"}
    assert {key: [r.outputs for r in b.records] for key, b in examples.items()} == {
        ("library/vectors", "cos"): [0.984],
        ("library/bm25", "score"): [[0.6931, 0.0]],
        ("rag/chunking", "count"): [
            {
                "spans": [
                    [0, 200],
                    [150, 350],
                    [300, 500],
                    [450, 650],
                    [600, 800],
                    [750, 950],
                    [900, 1000],
                ],
                "count": 7,
            }
        ],
        ("rag/metrics", "worked"): [0.0, 0.33, 0.67, 0.5],
    }
    assert {key: b.sentences for key, b in examples.items()} == {
        ("library/vectors", "cos"): [
            "The question vector is 0.9, 0.1 and 0.3, and page A is 0.8, 0.2 and 0.4.",
            "Their cosine similarity is 0.984.",
        ],
        ("library/bm25", "score"): ["The first document scores 0.6931 and the second scores 0."],
        ("rag/chunking", "count"): [
            "A 1,000 word document with chunks of 200 words and an overlap of 50 gives 7 chunks."
        ],
        ("rag/metrics", "worked"): [
            "The ranking is d7, d2, d9, d4 and d1, and the relevant pages are d2, d4 and d8.",
            "Recall at 1 is 0.00, recall at 3 is 0.33 and recall at 5 is 0.67.",
            "The reciprocal rank is 0.5.",
        ],
    }
    (computed,) = [b for _, b in _blocks(docs) if b.kind == "computed"]
    assert (computed.rule, computed.paper_ids) == ("rrf", [P2, P1])
    assert computed.sentences == [
        "NOVARA ranked the course papers for the question by both searches."
    ]


def test_cs8_every_shown_string_is_plain_text(built: Any) -> None:
    _, docs, _ = built
    for _, b in _blocks(docs):
        for s in b.sentences:
            assert sentence_problem(s) is None, s
        for line in getattr(b, "lines", []):
            assert code_line_problem(line) is None
        if b.kind == "research":
            assert passage_text_problem(spans.normalise_ws(b.quote)) is None
        # contract 12, C4: a computed block's query and every key and string value of shown
        # inputs, at any depth, are shown strings too
        if b.kind == "computed":
            assert sentence_problem(b.query) is None, b.query
            assert spans.number_tokens(b.query) == []
        inputs = [b.inputs] if b.kind == "widget" else []
        inputs += [r.inputs for r in getattr(b, "records", []) if b.kind == "example"]
        for text in (t for value in inputs for t in _shown_strings(value)):
            assert sentence_problem(text) is None, text
    for doc in docs.values():
        assert sentence_problem(doc.title) is None
    kinds = {b.kind for _, b in _blocks(docs)}
    assert {"computed", "widget", "example"} <= kinds  # the check above is not vacuous


def _shown_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (*_shown_strings(k), *_shown_strings(v))]
    if isinstance(value, list):
        return [s for v in value for s in _shown_strings(v)]
    return []


def test_cs9_labels_support_records_and_footers(built: Any) -> None:
    _, docs, _ = built
    for doc in docs.values():
        for b in doc.blocks:
            assert b.label in LABELS and b.label in KIND_LABELS[b.kind]
            if b.label == "teaching":
                assert len(b.sentence_support) == len(b.sentences)
                for item in b.sentence_support:
                    assert (item.support == "standard") == (item.support_records == [])
        research = [b for b in doc.blocks if b.kind == "research"]
        teaching = [i for b in doc.blocks if b.label == "teaching" for i in b.sentence_support]
        assert doc.footer.papers == len({b.paper_id for b in research})
        assert doc.footer.quotes == len(research)
        assert doc.footer.computed_examples == sum(
            b.kind in ("example", "computed") for b in doc.blocks
        )
        assert doc.footer.teaching_referenced + doc.footer.teaching_standard == len(teaching)
        assert doc.footer.about_unverified == sum(
            len(b.sentences) for b in doc.blocks if b.label == "about"
        )
        metadata = [b for b in doc.blocks if b.kind == "metadata"]
        for b in metadata:
            assert len(b.records) == len(b.sentences)
    meta = next(b for _, b in _blocks(docs) if b.kind == "metadata")
    assert meta.sentences == [
        "Published in 2024 (arXiv).",
        "Cited by 42 works (OpenAlex, 2026-12-06).",
        "Licence: CC BY 4.0.",
    ]
    assert [(r.source, r.field, r.value) for r in meta.records] == [
        ("arxiv", "published_at", "2024"),
        ("openalex", "cited_by_count", "42"),
        ("arxiv", "arxiv_licence", "http://creativecommons.org/licenses/by/4.0/"),
    ]
    # Every record is keyed by the paper id, the OpenAlex one too (owner, 2026-12-12).
    assert len({r.record_key for r in meta.records}) == 1
    assert all(r.record_key != "" and not r.record_key.startswith("W") for r in meta.records)


def test_cs10_zero_spend_lessons_are_not_checked_and_not_flagged_for_the_cap(built: Any) -> None:
    _, docs, _ = built
    for doc in docs.values():
        assert doc.support_state == "not_checked"
        assert doc.footer.referenced_share is None
        assert "standard_share" not in doc.needs_review_reasons


def test_cs10_share_and_cap_with_a_checker() -> None:
    hybrid = retrieval()
    sentences = [
        "Rare query words count for more than common ones.",
        "A retriever finds passages for a question.",
        "Common words weigh more than rare words when a document is scored.",
        "Short documents are favoured a little by the length factor.",
    ]
    lesson = verify_lesson(draft(prose(sentences)), topic_scope(), hybrid)
    outcome = CheckOutcome(
        teaching={
            ("t1", 0): SentenceCheck(verdict="supports", passage_id=301),
            ("t1", 1): SentenceCheck(verdict="no_relevant_passage"),
            ("t1", 2): SentenceCheck(verdict="no_relevant_passage"),
            # ("t1", 3) was not checked: a transport failure part-way
        }
    )
    apply_checks(lesson, outcome, allow_listed_sources=ALLOW_LISTED_SOURCES, passages=PASSAGES)
    doc = assemble_lesson(lesson, version=1, shared=False)
    assert doc.support_state == "partly_checked"
    assert doc.footer.referenced_share == round(1 / 3, 4) == 0.3333
    assert doc.needs_review_reasons == ["standard_share"]  # 2/3 standard > 0.30
    assert (doc.footer.teaching_referenced, doc.footer.teaching_standard) == (1, 3)
    all_supported = CheckOutcome(
        teaching={("t1", i): SentenceCheck(verdict="supports", passage_id=301) for i in range(4)}
    )
    lesson = verify_lesson(draft(prose(sentences)), topic_scope(), hybrid)
    apply_checks(
        lesson, all_supported, allow_listed_sources=ALLOW_LISTED_SOURCES, passages=PASSAGES
    )
    doc = assemble_lesson(lesson, version=1, shared=False)
    assert (doc.support_state, doc.footer.referenced_share, doc.needs_review) == (
        "checked",
        1.0,
        False,
    )


def _question_and_belief() -> tuple[dict[str, Any], dict[str, Any]]:
    check = {
        "id": "q",
        "layer": "core",
        "label": "teaching",
        "kind": "check",
        "check_kind": "recall",
        "question": "What does a retriever return?",
        "answer": "A retriever finds passages for a question.",
    }
    misconception = {
        "id": "m",
        "layer": "core",
        "label": "teaching",
        "kind": "misconception",
        "belief": "Retrievers write answers.",
        "correction": "Rare query words count for more than common ones.",
    }
    return check, misconception


def test_c1_questions_and_beliefs_do_not_count_for_the_support_state() -> None:
    """Contract 12, C1: a lesson whose Teaching sentences sent to the check were all checked is
    `checked`, though its question and wrong belief stay "standard, not checked"; they still
    count as Teaching sentences for the footer."""
    check, misconception = _question_and_belief()
    lesson = verify_lesson(draft(check, misconception), topic_scope(), retrieval())
    assert [i[0] for i in lesson.teaching_items()] == [("q", 1), ("m", 1)]
    outcome = CheckOutcome(
        teaching={
            ("q", 1): SentenceCheck(verdict="no_relevant_passage"),
            ("m", 1): SentenceCheck(verdict="supports", passage_id=301),
        }
    )
    apply_checks(lesson, outcome, allow_listed_sources=ALLOW_LISTED_SOURCES, passages=PASSAGES)
    doc = assemble_lesson(lesson, version=1, shared=False)
    question, answer = doc.blocks[0].sentence_support
    assert (question.support, question.support_checked) == ("standard", False)
    assert answer.support_checked is True
    assert doc.support_state == "checked"
    assert doc.footer.referenced_share == 0.5  # one of the two checked, not of the four
    assert (doc.footer.teaching_referenced, doc.footer.teaching_standard) == (1, 3)
    # with no checker nothing was checked
    lesson = verify_lesson(draft(check, misconception), topic_scope(), retrieval())
    apply_checks(lesson, None, allow_listed_sources=ALLOW_LISTED_SOURCES, passages=PASSAGES)
    doc = assemble_lesson(lesson, version=1, shared=False)
    assert (doc.support_state, doc.footer.referenced_share) == ("not_checked", None)
    # a lesson whose only Teaching sentences are a question and a belief has none sent
    only_asks = {**check, "answer": "Retrieval became popular in 2020."}
    only_believes = {**misconception, "correction": "See https://x.org for more."}
    lesson = verify_lesson(draft(only_asks, only_believes), topic_scope(), retrieval())
    doc = assemble_lesson(lesson, version=1, shared=False)
    assert [b.sentences for b in doc.blocks] == [
        ["What does a retriever return?"],
        ["Retrievers write answers."],
    ]
    assert doc.support_state == "none"
    assert "no_core_teaching" not in doc.needs_review_reasons  # they are still core Teaching


def test_c2_each_standard_sentence_logs_the_reference_passages_consulted() -> None:
    """Contract 12, C2: one `support_consulted` / `kept` entry per Teaching sentence kept as
    standard after reference retrieval, with its candidates in rank order; none for a
    referenced, dropped, unretrieved or non-Teaching sentence; never counted as dropped."""
    from app.learn.assemble import dropped_units

    check, _ = _question_and_belief()
    sentences = [
        "Rare query words count for more than common ones.",  # referenced below
        "A retriever finds passages for a question.",
        "Retrieval became popular in 2020.",  # dropped before retrieval
        "Short documents are favoured a little by the length factor.",
    ]
    blocks = (prose(sentences), check, {**prose(["About this lesson."], block_id="a")})
    blocks[2]["label"] = "about"
    hybrid = retrieval()
    lesson = verify_lesson(draft(*blocks), topic_scope(), hybrid)
    apply_checks(
        lesson,
        CheckOutcome(teaching={("t1", 0): SentenceCheck(verdict="supports", passage_id=301)}),
        allow_listed_sources=ALLOW_LISTED_SOURCES,
        passages=PASSAGES,
    )
    kept = [e for e in lesson.log if e.outcome == "kept"]
    assert [(e.block_id, e.original, e.rule) for e in kept] == [
        ("t1", sentences[1], "support_consulted"),
        ("t1", sentences[3], "support_consulted"),
        ("q", check["question"], "support_consulted"),
        ("q", check["answer"], "support_consulted"),
    ]
    for e in kept:
        expected = [c.ref for c in hybrid.reference(e.original)[:5]]
        assert e.reference_candidates == expected
    assert any(e.reference_candidates for e in kept)
    assert dropped_units(lesson) == 1  # only the 2020 sentence
    doc = assemble_lesson(lesson, version=1, shared=False)
    assert "many_dropped" not in doc.needs_review_reasons  # 1 of 7 units
    # the code checks alone log nothing kept: the entries come with the support step
    alone = verify_lesson(draft(*blocks), topic_scope(), hybrid)
    assert all(e.outcome != "kept" for e in alone.log)


def test_needs_review_no_core_teaching_and_many_dropped() -> None:
    lesson = verify_lesson(
        draft(prose(["A retriever finds passages."], layer="deeper")), topic_scope(), retrieval()
    )
    doc = assemble_lesson(lesson, version=1, shared=False)
    assert doc.needs_review_reasons == ["no_core_teaching"]
    sentences = [
        "A retriever finds passages.",
        "It ranks them.",
        "Then it returns them.",
        "Retrieval became popular in 2020.",
    ]
    # 1 dropped of 4 units = 0.25 > 0.20
    lesson = verify_lesson(draft(prose(sentences)), topic_scope(), retrieval())
    assert assemble_lesson(lesson, version=1, shared=False).needs_review_reasons == ["many_dropped"]
    # 1 dropped of 5 units = 0.20, not above
    lesson = verify_lesson(draft(prose([*sentences, "It is simple."])), topic_scope(), retrieval())
    assert assemble_lesson(lesson, version=1, shared=False).needs_review is False


def test_cs11_provenance_and_writer_checker_same(built: Any) -> None:
    course, docs, _ = built
    assert {d.writer for d in docs.values()} == {"development session"}
    assert course.coverage.writers == ["development session"]
    assert course.coverage.checker is None and course.coverage.writer_checker_same is False
    model_written = draft(prose(["A retriever finds passages."]), key="rag/model")
    model_written = model_written.model_copy(update={"writer": "claude-haiku-5-5"})
    lesson = verify_lesson(model_written, topic_scope(), retrieval())
    doc = assemble_lesson(lesson, version=1, shared=False)
    outline = cover_spine(Outline(topic="rag", parts={"p01": ["rag/model"]}))
    same = assemble_course("rag", outline, {"rag/model": doc}, checker="claude-haiku-5-5")
    assert same.coverage.writer_checker_same is True
    assert same.lessons["rag/model"].writer == "claude-haiku-5-5"


def test_review_records_are_volatile(built: Any) -> None:
    """CP30's pure half: recording a review does not change the course hash (contract 5.9);
    the badge for exactly one version is the stage's (A4.4)."""
    course, docs, _ = built
    reviewed = {k: d.model_copy(update={"review": 7}) for k, d in docs.items()}
    outline = course.outline
    again = assemble_course("rag", outline, reviewed, checker=None)
    assert again.version_hash == course.version_hash
    raw = canonical_bytes(again, reviewed).decode("utf-8")
    assert '"review"' not in raw and '"review_state"' not in raw and '"version_hash"' not in raw


def test_cs12_the_same_inputs_give_the_same_hash() -> None:
    first, docs_a, log_a = build_course(encoder=FakeEncoder())
    second, docs_b, log_b = build_course(encoder=FakeEncoder())
    assert first.version_hash == second.version_hash
    assert first.version_hash is not None and len(first.version_hash) == 64
    assert [lesson_hash(d) for d in docs_a.values()] == [lesson_hash(d) for d in docs_b.values()]
    assert log_a == log_b


def test_canonical_form_is_sorted_compact_and_drops_volatile_keys(built: Any) -> None:
    course, docs, _ = built
    raw = canonical_bytes(course, docs)
    obj = json.loads(raw)
    assert (
        raw == json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    )
    assert set(obj) == {"course", "lessons"} and set(obj["lessons"]) == set(docs)
    assert hashlib.sha256(raw).hexdigest() == course.version_hash

    def keys(value: Any) -> set[str]:
        if isinstance(value, dict):
            return set(value) | {k for v in value.values() for k in keys(v)}
        if isinstance(value, list):
            return {k for v in value for k in keys(v)}
        return set()

    assert keys(obj) & VOLATILE == set()
    edges = obj["lessons"]["rag/chunking"]["blocks"][3]["edges"]
    assert edges == [{"from": "doc", "to": "chunks", "text": "split"}]


def test_cs17_a_library_lesson_is_the_same_in_every_course() -> None:
    from app.learn.lessonfile import load_lesson

    vectors = load_lesson(lesson_path("library/vectors"), expected_key="library/vectors").lesson
    other_topic = Candidate(
        paper_id="2501.00009",
        text="Cosine similarity of two vectors is their dot product over both lengths.",
        passage_id=901,
        source_id=90,
    )
    hybrids = (
        retrieval(),
        HybridRetrieval(
            retriever([*course_candidates(), other_topic]), retriever(reference_candidates())
        ),
    )
    hashes = set()
    for hybrid in hybrids:
        lesson = verify_lesson(vectors, library_scope(), hybrid)
        apply_lesson_cap(lesson)
        hashes.add(lesson_hash(assemble_lesson(lesson, version=1, shared=True)))
    assert len(hashes) == 1


def test_cs18_an_unwritten_lesson_shows_only_the_fixed_sentence() -> None:
    doc = unwritten_lesson(
        key="rag/later", title="Later", version=1, writer="claude-haiku-5-5", shared=False
    )
    assert [(b.kind, b.label, b.layer, b.sentences) for b in doc.blocks] == [
        ("gap", "gap", "core", [UNWRITTEN])
    ]
    assert (doc.written, doc.needs_review, doc.needs_review_reasons) == (False, False, [])
    assert doc.support_state == "none"
    outline = cover_spine(Outline(topic="rag", parts={"p01": ["rag/later"]}))
    course = assemble_course("rag", outline, {"rag/later": doc}, checker=None)
    assert (course.coverage.unwritten, course.coverage.writers) == (1, [])


# ------------------------------------------------------------------------- quote caps
def _four_quotes_of_p1() -> list[dict[str, Any]]:
    q1 = "Dense retrieval maps questions and passages to vectors."
    q2 = "Our retriever outperforms a strong sparse system by 9 points in top-20 accuracy."
    q3 = "It is trained with in-batch negatives."
    q4 = "The batch size was 128."
    return [
        research(q1, ["Dense retrieval maps questions and passages to vectors."], block_id="a"),
        research(q2, ["Our retriever outperforms a strong sparse system."], block_id="b"),
        research(q3, ["It is trained with in-batch negatives."], block_id="c"),
        research(q4, ["The batch size was 128."], passage_id=102, block_id="d"),
    ]


def test_at_most_three_full_text_quotes_per_paper_per_lesson() -> None:
    abstract = {
        "id": "e",
        "layer": "core",
        "label": "research",
        "kind": "research",
        "paper_id": P1,
        "abstract": True,
        "char_start": 0,
        "char_end": 64,
        "quote": "We present Passage Ranker, a dense retriever for open questions.",
        "sentences": ["We present Passage Ranker, a dense retriever for open questions."],
    }
    lesson = verify_lesson(draft(*_four_quotes_of_p1(), abstract), topic_scope(), retrieval())
    apply_lesson_cap(lesson)
    kept = [b.id for b in lesson.blocks()]
    assert kept == ["a", "b", "c", "e"]  # abstract quotes are exempt
    assert [(e.block_id, e.rule) for e in lesson.log] == [("d", "quote_cap")]


def test_at_most_twelve_per_paper_per_course_counting_library_lessons_first() -> None:
    lessons = []
    for key in ("rag/one", "rag/two"):
        lesson = verify_lesson(
            draft(*_four_quotes_of_p1()[:2], key=key), topic_scope(), retrieval()
        )
        apply_lesson_cap(lesson)
        lessons.append(lesson)
    apply_course_cap(lessons, {P1: 11, P4: 1})
    assert [b.id for b in lessons[0].blocks()] == ["a"]
    assert lessons[1].blocks() == []
    assert [(e.lesson_key, e.block_id, e.rule) for lesson in lessons for e in lesson.log] == [
        ("rag/one", "b", "quote_cap"),
        ("rag/two", "a", "quote_cap"),
        ("rag/two", "b", "quote_cap"),
    ]
    library = verify_lesson(
        draft(*_four_quotes_of_p1()[:1], key="library/x"), library_scope(), retrieval()
    )
    with pytest.raises(ValueError, match="topic lessons only"):
        apply_course_cap([library], {})


def test_reference_quotes_count_toward_the_cap_and_are_removed_not_dropped() -> None:
    sentences = [
        f"Rare query words count for more than common ones, case {w}."
        for w in ("one", "two", "three", "four")
    ]
    lesson = verify_lesson(draft(prose(sentences)), topic_scope(), retrieval())
    quote = "Cosine similarity measures the angle between two vectors."
    check = SentenceCheck(
        verdict="supports", passage_id=301, reference_quote=quote, char_start=0, char_end=len(quote)
    )
    apply_checks(
        lesson,
        CheckOutcome(teaching={("t1", i): check for i in range(4)}),
        allow_listed_sources=ALLOW_LISTED_SOURCES,
        passages=PASSAGES,
    )
    apply_lesson_cap(lesson)
    (block,) = lesson.blocks()
    quotes = [r.reference_quote for i in block.sentence_support for r in i.support_records]
    assert quotes == [quote, quote, quote, None]
    assert {i.support for i in block.sentence_support} == {"referenced"}
    assert lesson.log == []
    assert lesson.quote_counts() == {PASSAGES[301].paper_id: 3}


def test_the_synthetic_course_logs_what_it_dropped(built: Any) -> None:
    _, docs, log = built
    drops = [e for e in log if e.outcome != "kept"]
    assert [(e.lesson_key, e.rule, e.outcome) for e in drops] == [
        ("rag/intro", "research_in_teaching", "dropped")
    ]
    assert drops[0].original == "Retrieval became popular in 2020."
    # contract 12, C2: every shown Teaching sentence (all standard at zero spend) has one
    # `support_consulted` / `kept` entry with its reference passages, in rank order
    kept = [e for e in log if e.outcome == "kept"]
    assert {e.rule for e in kept} == {"support_consulted"}
    shown_teaching = sorted(
        (key, b.id, s) for key, b in _blocks(docs) if b.label == "teaching" for s in b.sentences
    )
    assert sorted((e.lesson_key, e.block_id, e.original) for e in kept) == shown_teaching
    assert all(e.reference_candidates is not None for e in kept)
    assert all(len(e.reference_candidates or []) <= 5 for e in kept)
    assert any(e.reference_candidates for e in kept)
    assert set(LIBRARY_KEYS) | set(TOPIC_KEYS) == set(built[1])
    assert span_of(101, "Our retriever") == (56, 69)


def test_many_dropped_counts_a_moved_then_dropped_sentence_once() -> None:
    """Three P1 quotes, then a Teaching finding moved to a fourth P1 quote, which the lesson
    cap drops: one unit of four (0.25 > 0.20), not two."""
    from app.learn.assemble import dropped_units

    blocks = [*_four_quotes_of_p1()[:3], prose([FINDING_SENTENCE], block_id="t")]
    lesson = verify_lesson(draft(*blocks), topic_scope(), retrieval())
    apply_lesson_cap(lesson)
    assert [(e.block_id, e.rule, e.outcome) for e in lesson.log] == [
        ("t", "research_in_teaching", "moved"),
        ("t.m1", "quote_cap", "dropped"),
    ]
    assert dropped_units(lesson) == 1
    doc = assemble_lesson(lesson, version=1, shared=False)
    assert doc.needs_review_reasons == ["no_core_teaching", "many_dropped"]


FINDING_SENTENCE = (
    "Our retriever outperforms a strong sparse system by 9 points in top-20 accuracy."
)
