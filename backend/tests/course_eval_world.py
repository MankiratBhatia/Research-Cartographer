"""The course evaluator's own synthetic world (protocol section 19, row 3: "tested on synthetic
data and a stub of the contract"). Written by the evaluator from `contract_v1` section 3 and the
published `LessonDocument` / `CourseDocument` shapes; it shares nothing with the application's
course tests or test data.

`good_world()` returns stored facts and a course whose every structural rule holds, so a test
can break one thing and expect one check to fail.
"""

from __future__ import annotations

import copy
from typing import Any

from eval import course_rules as R
from eval.course_checks import CourseBundle
from eval.course_snapshot import (
    ExternalFact,
    Facts,
    LessonRow,
    PaperFact,
    PassageFact,
    SourceFact,
)

SLUG = "retrieval-qa"
PAPER_A, PAPER_B, PAPER_REF = "2001.00001", "2002.00002", "2003.00003"
TITLE_A = "Dense Retrieval for Open Questions"
TITLE_B = "Hybrid Ranking at Scale"
PASSAGE = (
    "Dense retrievers map questions to vectors. "
    "The retriever reached 41.5 exact match on the open benchmark. "
    "Results improve when more passages are read."
)
NEXT_PASSAGE = "A second paragraph follows here. It has two sentences."
ABSTRACT_B = "We study ranking. Hybrid ranking beats keyword search on most queries."
REF_PASSAGE = "A retriever returns the passages most similar to a question."
OTHER_PASSAGE = "Keyword search counts shared words. It is fast and simple."
QUOTE = "The retriever reached 41.5 exact match on the open benchmark."
ABSTRACT_QUOTE = "Hybrid ranking beats keyword search on most queries."


def facts() -> Facts:
    f = Facts(SLUG, 1, "retrieval qa")
    f.map_paper_ids = [PAPER_A, PAPER_B]
    f.foundation_paper_ids = []
    f.papers = {
        PAPER_A: PaperFact(PAPER_A, TITLE_A, "We map questions to vectors.", 2020, "2026-11-14"),
        PAPER_B: PaperFact(PAPER_B, TITLE_B, ABSTRACT_B, 2021, "2026-11-14"),
        PAPER_REF: PaperFact(PAPER_REF, "A Survey of Retrieval", "A survey.", 2023, "2026-11-14"),
    }
    f.authors = {PAPER_A: ["Ada Lovelace", "Alan Turing"], PAPER_B: ["Grace Hopper"]}
    f.methods = {PAPER_A: {"DenseNet-R"}}
    f.datasets = {PAPER_A: {"OpenQA-Set"}}
    f.sources = {
        1: SourceFact(1, PAPER_A, "arxiv_html", "a" * 64, "CC BY 4.0", "v1"),
        2: SourceFact(2, PAPER_REF, "arxiv_html", "b" * 64, "CC BY 4.0", "v2"),
        3: SourceFact(3, PAPER_B, "arxiv_html", "c" * 64, "CC BY 4.0", "v1"),
    }
    f.passages = {
        10: PassageFact(10, 1, 0, PASSAGE),
        11: PassageFact(11, 1, 1, NEXT_PASSAGE),
        20: PassageFact(20, 2, 0, REF_PASSAGE),
        30: PassageFact(30, 3, 0, OTHER_PASSAGE),
    }
    f.external = {
        PAPER_A: ExternalFact(
            12, "2026-11-20", "http://creativecommons.org/licenses/by/4.0/", "2026-11-20"
        )
    }
    f.allow_listed_papers = {PAPER_REF}
    f.exempt_names = {SLUG, "retrieval qa"}
    f.library_requires = {"retrieval": set(), "ranking": {"retrieval"}}
    return f


def _teaching(sentences: list[str], **extra: Any) -> dict[str, Any]:
    return {
        "sentences": sentences,
        "sentence_support": [
            {"support": "standard", "support_checked": False, "support_records": []}
            for _ in sentences
        ],
        **extra,
    }


def intro_lesson() -> dict[str, Any]:
    start = PASSAGE.index(QUOTE)
    abstract_start = ABSTRACT_B.index(ABSTRACT_QUOTE)
    blocks: list[dict[str, Any]] = [
        {
            "id": "b1",
            "layer": "core",
            "label": "teaching",
            "kind": "prose",
            **_teaching(
                [
                    "A retriever finds passages that match a question.",
                    "The generator writes an answer from those passages.",
                ]
            ),
        },
        {
            "id": "b2",
            "layer": "core",
            "label": "teaching",
            "kind": "check",
            "check_kind": "recall",
            "question": "What does a retriever return?",
            "answer": "A short list of passages.",
            **_teaching(["What does a retriever return?", "A short list of passages."]),
        },
        {
            "id": "b3",
            "layer": "core",
            "label": "research",
            "kind": "research",
            "sentences": ["The retriever reached 41.5 exact match."],
            "paper_id": PAPER_A,
            "quote": QUOTE,
            "short_name": None,
            "abstract": False,
            "passage_id": 10,
            "source_id": 1,
            "abstract_sha256": None,
            "char_start": start,
            "char_end": start + len(QUOTE),
        },
        {
            "id": "b4",
            "layer": "deeper",
            "label": "research",
            "kind": "research",
            "sentences": ["Hybrid ranking beats keyword search."],
            "paper_id": PAPER_B,
            "quote": ABSTRACT_QUOTE,
            "short_name": None,
            "abstract": True,
            "passage_id": None,
            "source_id": None,
            "abstract_sha256": R.text_sha256(ABSTRACT_B),
            "char_start": abstract_start,
            "char_end": abstract_start + len(ABSTRACT_QUOTE),
        },
        {
            "id": "b5",
            "layer": "deeper",
            "label": "teaching",
            "kind": "misconception",
            "belief": "Longer passages are always better.",
            "correction": "Passages that are too long dilute the match.",
            **_teaching(
                [
                    "Longer passages are always better.",
                    "Passages that are too long dilute the match.",
                ]
            ),
        },
        {
            "id": "b6",
            "layer": "under_the_hood",
            "label": "teaching",
            "kind": "code",
            "lines": ["for q in questions:", "    hits = search(q)"],
            "sentences": [],
            "sentence_support": [],
        },
        {
            "id": "b7",
            "layer": "under_the_hood",
            "label": "example",
            "kind": "example",
            "records": [
                {
                    "function": "cosine",
                    "inputs": {"a": [1, 0], "b": [1, 1]},
                    "outputs": 0.707,
                    "precision": 3,
                }
            ],
            "sentences": ["The cosine of the two vectors is 0.707."],
        },
        {
            "id": "b8",
            "layer": "under_the_hood",
            "label": "example",
            "kind": "widget",
            "widget": "chunk-splitter",
            "inputs": {"label": "d7 sample", "size": 30},
            "sentences": ["Try a size of 30 words with d7."],
        },
        {
            "id": "b9",
            "layer": "deeper",
            "label": "computed",
            "kind": "computed",
            "rule": "bm25",
            "query": "dense retrieval",
            "paper_ids": [PAPER_A, PAPER_B],
            "sentences": ["These papers rank highest for the query."],
        },
        {
            "id": "b10",
            "layer": "core",
            "label": "metadata",
            "kind": "metadata",
            "records": [
                {
                    "source": "arxiv",
                    "record_key": PAPER_A,
                    "field": "published",
                    "value": "2020",
                    "fetched_on": "2026-11-14",
                },
                {
                    "source": "openalex",
                    "record_key": PAPER_A,
                    "field": "cited_by_count",
                    "value": "12",
                    "fetched_on": "2026-11-20",
                },
                {
                    "source": "arxiv",
                    "record_key": PAPER_A,
                    "field": "licence",
                    "value": "CC BY 4.0",
                    "fetched_on": "2026-11-20",
                },
            ],
            "sentences": [
                "Published in 2020 (arXiv).",
                "Cited by 12 works (OpenAlex, 2026-11-20).",
                "Licence: CC BY 4.0.",
            ],
        },
        {
            "id": "b11",
            "layer": "core",
            "label": "about",
            "kind": "prose",
            "sentences": ["NOVARA embeds passages with a small model of 384 dimensions."],
            "sentence_support": [],
        },
        {"id": "b12", "layer": "deeper", "label": "gap", "kind": "gap", "sentences": [R.POINT_GAP]},
    ]
    return {
        "key": f"{SLUG}/intro",
        "version": 1,
        "title": "How retrieval feeds an answer",
        "concept_ids": ["retrieval"],
        "prerequisites": ["retrieval"],
        "shared": False,
        "writer": "development session",
        "written": True,
        "needs_review": False,
        "needs_review_reasons": [],
        "support_state": "not_checked",
        "review": None,
        "blocks": blocks,
        "footer": {
            "papers": 2,
            "quotes": 2,
            "computed_examples": 2,
            "teaching_referenced": 0,
            "teaching_standard": 6,
            "about_unverified": 1,
            "referenced_share": None,
            "review_state": "not_reviewed",
        },
    }


def library_lesson() -> dict[str, Any]:
    return {
        "key": "library/retrieval",
        "version": 1,
        "title": "Retrieval",
        "concept_ids": ["retrieval"],
        "prerequisites": [],
        "shared": True,
        "writer": "development session",
        "written": True,
        "needs_review": False,
        "needs_review_reasons": [],
        "support_state": "not_checked",
        "review": None,
        "blocks": [
            {
                "id": "l1",
                "layer": "core",
                "label": "teaching",
                "kind": "prose",
                **_teaching(["Retrieval picks the passages a reader needs."]),
            }
        ],
        "footer": {
            "papers": 0,
            "quotes": 0,
            "computed_examples": 0,
            "teaching_referenced": 0,
            "teaching_standard": 1,
            "about_unverified": 0,
            "referenced_share": None,
            "review_state": "not_reviewed",
        },
    }


def unwritten_lesson() -> dict[str, Any]:
    return {
        "key": f"{SLUG}/later",
        "version": 1,
        "title": "Later topics",
        "concept_ids": [],
        "prerequisites": [f"{SLUG}/intro"],
        "shared": False,
        "writer": "development session",
        "written": False,
        "needs_review": False,
        "needs_review_reasons": [],
        "support_state": "none",
        "review": None,
        "blocks": [
            {"id": "g1", "layer": "core", "label": "gap", "kind": "gap", "sentences": [R.UNWRITTEN]}
        ],
        "footer": {
            "papers": 0,
            "quotes": 0,
            "computed_examples": 0,
            "teaching_referenced": 0,
            "teaching_standard": 0,
            "about_unverified": 0,
            "referenced_share": None,
            "review_state": "not_reviewed",
        },
    }


SUMMARY_FIELDS = (
    "key",
    "version",
    "title",
    "concept_ids",
    "prerequisites",
    "shared",
    "writer",
    "written",
    "needs_review",
    "needs_review_reasons",
    "support_state",
    "review",
)


def course_document(lessons: dict[str, dict[str, Any]]) -> dict[str, Any]:
    placement = {"p02": ["library/retrieval"], "p04": [f"{SLUG}/intro"], "p05": [f"{SLUG}/later"]}
    outline = [
        {
            "part": part,
            "title": title,
            "lessons": placement.get(part, []),
            "gap": None if part in placement else R.PART_GAP,
        }
        for part, title in R.SPINE
    ]
    return {
        "format": 2,
        "topic": SLUG,
        "contract_version": "contract_v1",
        "outline": outline,
        "lessons": {k: {f: v[f] for f in SUMMARY_FIELDS} for k, v in lessons.items()},
        "coverage": {
            "lessons": 3,
            "written": 2,
            "unwritten": 1,
            "shared": 1,
            "needs_review": 0,
            "part_gaps": 11,
            "writers": ["development session"],
            "checker": None,
            "writer_checker_same": False,
        },
        "version_hash": None,
    }


def claim_rows(lesson: dict[str, Any]) -> list[tuple[str, int, str, str]]:
    rows: list[tuple[str, int, str, str]] = []
    for block in lesson["blocks"]:
        units = block.get("sentences") or block.get("lines", [])
        rows.extend((block["id"], i, block["label"], text) for i, text in enumerate(units))
    return rows


def store(f: Facts, lessons: dict[str, dict[str, Any]], course: dict[str, Any]) -> None:
    f.lessons = {}
    for i, (key, lesson) in enumerate(lessons.items(), start=1):
        f.lessons[(key, lesson["version"])] = LessonRow(
            i,
            key,
            lesson["version"],
            "library" if key.startswith("library/") else "topic",
            lesson["writer"],
            lesson,
            R.json_sha256(lesson),
            [],
            claim_rows(lesson),
            [],
        )
    f.courses = [{"id": 1, "version": 1, "is_current": True, "document": course, "inputs": {}}]


def good_world() -> tuple[CourseBundle, Facts]:
    lessons = {
        "library/retrieval": library_lesson(),
        f"{SLUG}/intro": intro_lesson(),
        f"{SLUG}/later": unwritten_lesson(),
    }
    course = course_document(lessons)
    f = facts()
    store(f, lessons, course)
    log = [
        {
            "lesson_key": f"{SLUG}/intro",
            "block_id": "b1",
            "original": "See https://example.org.",
            "rule": "plain_text",
            "outcome": "dropped",
        }
    ]
    bundle = CourseBundle(
        copy.deepcopy(course), copy.deepcopy(lessons), log, f, library_files={"retrieval"}
    )
    return bundle, f
