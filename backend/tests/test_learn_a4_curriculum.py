"""The concept library, lesson files and outlines (A4.3): loading, validation, acyclicity,
topological order with a slug tie-break, spine coverage and the deterministic reorder."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.learn.blocks import PART_GAP, DraftLesson
from app.learn.curriculum import (
    LibraryError,
    find_cycle,
    load_library,
    parse_library,
    topological_order,
)
from app.learn.lessonfile import LessonFileError, check_prerequisites, load_lesson, parse_lesson
from app.learn.outline import (
    Outline,
    OutlineError,
    break_cycles,
    cover_spine,
    drop_unknown_prerequisites,
    lesson_cycle,
    load_outline,
    order_problems,
    parse_outline,
    reorder,
)
from app.learn.spine import PART_IDS, SPINE
from tests.learn_a4_world import DATA, LIBRARY_KEYS, TOPIC_KEYS, lesson_path


def _library(*concepts: dict[str, object]) -> object:
    return parse_library({"concepts": list(concepts)}, sha256="x")


def _c(slug: str, *prereqs: str, **extra: object) -> dict[str, object]:
    return {
        "slug": slug,
        "label": slug.title(),
        "kind": "foundation",
        "level": 1,
        "prerequisites": list(prereqs),
        **extra,
    }


# ------------------------------------------------------------------------------ spine
def test_the_spine_has_fourteen_parts_in_protocol_order() -> None:
    assert tuple(f"p{i:02d}" for i in range(1, 15)) == PART_IDS
    assert SPINE[0].title == "Introduction and prerequisites"
    assert SPINE[6].title == "Worked demonstrations"
    assert SPINE[13].title == "Further reading and advanced path"


# ---------------------------------------------------------------------------- library
def test_the_test_library_loads_sorted_with_its_hash() -> None:
    library = load_library(DATA / "concepts.yaml")
    assert [c.slug for c in library.concepts] == sorted(c.slug for c in library.concepts)
    assert len(library.sha256) == 64
    # prerequisites first; among the ready ones the smallest slug
    assert library.order() == ["chunking", "vectors", "bm25", "cosine-similarity", "rank-fusion"]


def test_topological_order_breaks_ties_by_slug() -> None:
    assert topological_order(["c", "a", "b"], []) == ["a", "b", "c"]
    assert topological_order(["a", "b", "z"], [("a", "z")]) == ["b", "z", "a"]
    with pytest.raises(LibraryError, match="cycle"):
        topological_order(["a", "b"], [("a", "b"), ("b", "a")])


@pytest.mark.parametrize(
    ("concepts", "message"),
    [
        ([_c("a"), _c("a")], "duplicate slug"),
        ([_c("a", "missing")], "unknown concept"),
        ([_c("a", "a")], "requires itself"),
        ([_c("a", "b"), _c("b", "a")], "cycle"),
        ([_c("a", "b"), _c("b", "c"), _c("c", "a")], "cycle"),
        ([_c("Bad Slug")], "slug"),
        ([_c("a", kind="widget")], "kind"),
        ([_c("a", level=4)], "level"),
        ([_c("a", colour="red")], "colour"),
        ([_c("a", label="see https://x.org")], "label"),
    ],
)
def test_library_validation_refuses(concepts: list[dict[str, object]], message: str) -> None:
    with pytest.raises(LibraryError, match=message):
        _library(*concepts)


def test_find_cycle_reports_a_closed_path_and_self_loops() -> None:
    assert find_cycle(["a", "b", "c"], [("a", "b"), ("b", "c"), ("c", "a")]) == ["a", "b", "c", "a"]
    assert find_cycle(["a"], [("a", "a")]) == ["a", "a"]
    assert find_cycle(["a", "b"], [("a", "b")]) is None


def test_load_library_refuses_bad_yaml(tmp_path: Path) -> None:
    path = tmp_path / "concepts.yaml"
    path.write_text("concepts: [", encoding="utf-8")
    with pytest.raises(LibraryError, match="YAML"):
        load_library(path)
    path.write_text("- a\n", encoding="utf-8")
    with pytest.raises(LibraryError, match="mapping"):
        load_library(path)


# ------------------------------------------------------------------------ lesson files
def test_the_test_lesson_files_load() -> None:
    for key in (*LIBRARY_KEYS, *TOPIC_KEYS):
        loaded = load_lesson(lesson_path(key), expected_key=key)
        assert loaded.lesson.key == key
        assert len(loaded.sha256) == 64


def _lesson_yaml(**overrides: object) -> str:
    body: dict[str, object] = {
        "key": "rag/x",
        "title": "X",
        "writer": "development session",
        "blocks": [
            {"id": "a", "layer": "core", "label": "teaching", "kind": "prose", "sentences": ["S."]}
        ],
    }
    body.update(overrides)
    return yaml.safe_dump(body)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"colour": "red"}, "colour"),
        ({"writer": "claude-haiku-5-5"}, "development session"),
        ({"key": "rag/y"}, "is not"),
        (
            {
                "blocks": [
                    {
                        "id": "a",
                        "layer": "core",
                        "label": "trusted",
                        "kind": "prose",
                        "sentences": ["S."],
                    }
                ]
            },
            "label",
        ),
        (
            {
                "blocks": [
                    {
                        "id": "a",
                        "layer": "core",
                        "label": "teaching",
                        "kind": "html",
                        "sentences": ["S."],
                    }
                ]
            },
            "kind",
        ),
        (
            {
                "blocks": [
                    {
                        "id": "a",
                        "layer": "top",
                        "label": "teaching",
                        "kind": "prose",
                        "sentences": ["S."],
                    }
                ]
            },
            "layer",
        ),
        (
            {
                "blocks": [
                    {
                        "id": "a",
                        "layer": "core",
                        "label": "research",
                        "kind": "prose",
                        "sentences": ["S."],
                    }
                ]
            },
            "cannot have the label",
        ),
        (
            {
                "blocks": [
                    {
                        "id": "a",
                        "layer": "core",
                        "label": "research",
                        "kind": "research",
                        "paper_id": "1",
                        "char_start": 0,
                        "char_end": 1,
                        "quote": "q",
                        "sentences": ["S."],
                    }
                ]
            },
            "either a passage or the abstract",
        ),
        (
            {"blocks": [{"id": "a", "layer": "core", "label": "teaching", "kind": "prose"}]},
            "sentences",
        ),
        (
            {
                "blocks": [
                    {
                        "id": "a",
                        "layer": "core",
                        "label": "teaching",
                        "kind": "prose",
                        "sentences": ["S."],
                        "extra": 1,
                    }
                ]
            },
            "extra",
        ),
    ],
)
def test_lesson_file_refusals(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(LessonFileError, match=message):
        parse_lesson(_lesson_yaml(**overrides), expected_key="rag/x")


def test_unknown_prerequisite_in_a_lesson_file_is_refused() -> None:
    """CP18 (written files): `InvalidLessonFile` in the stage."""
    lesson = parse_lesson(_lesson_yaml(prerequisites=["nowhere"]), expected_key="rag/x")
    with pytest.raises(LessonFileError, match="unknown prerequisite 'nowhere'"):
        check_prerequisites(lesson, lesson_keys=["rag/x"], library_slugs=["vectors"])
    ok = parse_lesson(_lesson_yaml(prerequisites=["vectors", "rag/x"]), expected_key="rag/x")
    check_prerequisites(ok, lesson_keys=["rag/x"], library_slugs=["vectors"])


# ---------------------------------------------------------------------------- outlines
def test_cp21_empty_parts_get_the_part_gap() -> None:
    outline, sha = load_outline(DATA / "outline.yaml", topic="rag")
    parts = cover_spine(outline)
    assert [p.part for p in parts] == list(PART_IDS)
    assert parts[0].lessons == ["library/vectors", "rag/intro"] and parts[0].gap is None
    assert parts[1].lessons == [] and parts[1].gap == PART_GAP
    assert sum(p.gap is not None for p in parts) == 11
    assert len(sha) == 64


def test_outline_refusals() -> None:
    with pytest.raises(OutlineError, match="spine"):
        parse_outline({"topic": "rag", "parts": {"p15": ["a/b"]}}, topic="rag")
    with pytest.raises(OutlineError, match="twice"):
        parse_outline({"topic": "rag", "parts": {"p01": ["a/b"], "p02": ["a/b"]}}, topic="rag")
    with pytest.raises(OutlineError, match="topic"):
        parse_outline({"topic": "other", "parts": {}}, topic="rag")
    with pytest.raises(OutlineError):
        parse_outline({"topic": "rag", "parts": {}, "extra": 1}, topic="rag")


def _prereqs() -> dict[str, list[str]]:
    keys = (*LIBRARY_KEYS, *TOPIC_KEYS)
    return {k: list(load_lesson(lesson_path(k), expected_key=k).lesson.prerequisites) for k in keys}


def test_cs2_cs3_the_test_outline_is_in_order_and_acyclic() -> None:
    outline, _ = load_outline(DATA / "outline.yaml", topic="rag")
    library = load_library(DATA / "concepts.yaml")
    assert (
        order_problems(
            outline, _prereqs(), library_slugs=library.slugs(), available_library=LIBRARY_KEYS
        )
        == []
    )
    assert lesson_cycle(outline, _prereqs()) is None


def test_order_problems_name_later_unknown_and_unavailable() -> None:
    outline = Outline(topic="rag", parts={"p01": ["rag/a", "rag/b"]})
    problems = order_problems(
        outline,
        {"rag/a": ["rag/b", "nothing", "chunking"]},
        library_slugs={"chunking"},
        available_library=set(),
    )
    assert [(p.prerequisite, p.kind) for p in problems] == [
        ("rag/b", "later"),
        ("nothing", "unknown"),
        ("chunking", "unavailable"),
    ]


def test_cp17_a_prerequisite_after_its_dependant_is_reordered() -> None:
    outline = Outline(
        topic="rag", parts={"p04": ["rag/how", "rag/why"], "p05": ["rag/part", "rag/other"]}
    )
    prereqs = {"rag/how": ["rag/part"], "rag/why": ["rag/how"]}
    assert order_problems(outline, prereqs, library_slugs=(), available_library=())
    fixed = reorder(outline, prereqs)
    assert fixed.parts == {"p04": ["rag/part", "rag/how", "rag/why"], "p05": ["rag/other"]}
    assert order_problems(fixed, prereqs, library_slugs=(), available_library=()) == []
    assert reorder(fixed, prereqs) == fixed  # stable


def test_cp16_cycles_in_a_planner_reply_are_broken_then_reordered() -> None:
    """Two-node cycle, three-node cycle and a self-loop: every cycle-closing edge is removed in
    the fixed order, the result is acyclic (CS3) and the reorder puts it in order (CS2). The
    planner's retry is A4.5; the refused library write is `parse_library` (above) and
    `CurriculumRepository.add_prerequisite` (A4.2)."""
    outline = Outline(topic="rag", parts={"p01": ["r/a", "r/b", "r/c", "r/d", "r/e", "r/f"]})
    prereqs = {
        "r/a": ["r/b"],
        "r/b": ["r/a"],  # two-node cycle
        "r/c": ["r/e"],
        "r/d": ["r/c"],
        "r/e": ["r/d"],  # three-node cycle
        "r/f": ["r/f"],  # self-loop
    }
    assert lesson_cycle(outline, prereqs) is not None
    cleaned, log = break_cycles(outline, prereqs)
    # contract 12, C3: each removed edge is logged, with an empty block id
    assert [(e.lesson_key, e.block_id, e.original, e.rule, e.outcome) for e in log] == [
        ("r/b", "", "r/b -> r/a", "prerequisite_cycle", "dropped"),
        ("r/e", "", "r/e -> r/d", "prerequisite_cycle", "dropped"),
        ("r/f", "", "r/f -> r/f", "prerequisite_cycle", "dropped"),
    ]
    assert cleaned["r/b"] == [] and cleaned["r/e"] == [] and cleaned["r/f"] == []
    assert lesson_cycle(outline, cleaned) is None
    fixed = reorder(outline, cleaned)
    assert order_problems(fixed, cleaned, library_slugs=(), available_library=()) == []
    # kept: a needs b; c needs e; d needs c
    assert fixed.keys() == ["r/b", "r/a", "r/e", "r/c", "r/d", "r/f"]


def test_fixed_edges_are_never_removed_and_a_fixed_only_cycle_raises() -> None:
    """C11: lesson-file edges (`fixed`) are kept first; only a model edge closing a cycle is
    removed. Fixed edges that form a cycle on their own break the precondition: `ValueError`,
    never a cyclic graph returned."""
    outline = Outline(topic="rag", parts={"p01": ["rag/missing", "rag/intro"]})
    prereqs = {"rag/missing": ["rag/intro"], "rag/intro": ["rag/missing"]}
    cleaned, log = break_cycles(outline, prereqs, fixed={"rag/intro"})
    assert cleaned == {"rag/missing": [], "rag/intro": ["rag/missing"]}
    assert [(e.lesson_key, e.original) for e in log] == [
        ("rag/missing", "rag/missing -> rag/intro")
    ]

    with pytest.raises(ValueError):
        break_cycles(outline, prereqs, fixed={"rag/intro", "rag/missing"})
    with pytest.raises(ValueError):
        break_cycles(outline, {"rag/intro": ["rag/intro"]}, fixed={"rag/intro"})


def test_c3_a_cyclic_library_edge_is_logged_by_concept_slug_and_is_not_a_written_unit() -> None:
    """Contract 12, C3: a library lesson is written as its concept slug; the entry names no
    written unit, so `many_dropped` never counts it."""
    from app.learn.assemble import dropped_units
    from app.learn.verify import VerifiedLesson

    outline = Outline(topic="rag", parts={"p01": ["library/vectors", "rag/x"]})
    prereqs = {"library/vectors": ["rag/x"], "rag/x": ["vectors"]}
    cleaned, log = break_cycles(outline, prereqs)
    assert [(e.lesson_key, e.block_id, e.original, e.rule) for e in log] == [
        ("rag/x", "", "rag/x -> vectors", "prerequisite_cycle")
    ]
    assert cleaned == {"library/vectors": ["rag/x"], "rag/x": []}
    lesson = DraftLesson.model_validate(
        {
            "key": "rag/x",
            "title": "X",
            "writer": "development session",
            "blocks": [
                {
                    "id": "t1",
                    "layer": "core",
                    "label": "teaching",
                    "kind": "prose",
                    "sentences": ["rag/x -> vectors"],
                }
            ],
        }
    )
    verified = VerifiedLesson(
        draft=lesson, scope="topic", work=[], log=list(log), course_paper_ids=frozenset()
    )
    assert dropped_units(verified) == 0


def test_cp18_unknown_prerequisites_in_a_model_reply_are_removed_and_logged() -> None:
    kept, log = drop_unknown_prerequisites(
        "rag/x", ["vectors", "ghost", "rag/y"], lesson_keys={"rag/y"}, library_slugs={"vectors"}
    )
    assert kept == ["vectors", "rag/y"]
    assert [(e.original, e.rule, e.outcome) for e in log] == [
        ("ghost", "unknown_prerequisite", "dropped")
    ]


def test_draft_lesson_refuses_duplicate_blocks() -> None:
    with pytest.raises(ValueError, match="distinct"):
        DraftLesson.model_validate(
            {
                "key": "rag/x",
                "title": "X",
                "writer": "development session",
                "blocks": [
                    {"id": "a", "layer": "core", "label": "gap", "kind": "gap"},
                    {"id": "a", "layer": "core", "label": "gap", "kind": "gap"},
                ],
            }
        )
