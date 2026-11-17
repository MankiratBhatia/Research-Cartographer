"""Open problems (plan section 12.5, A52): greedy complete linkage over quoted limitations."""

from __future__ import annotations

import ast
import itertools
import math
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from app.landscape.problems import (
    TOP_PROBLEMS,
    LimitationSpan,
    OpenProblems,
    ProblemPaper,
    cosine_matrix,
    find_open_problems,
    group_greedy,
)

THRESHOLD = 0.82
DIM = 8


def pid(n: int) -> str:
    return f"2401.{n:05d}"


def at(degrees: float, plane: int = 0) -> np.ndarray:
    """A unit vector at `degrees` in the plane of axes (2*plane, 2*plane + 1)."""
    v = np.zeros(DIM)
    v[2 * plane] = math.cos(math.radians(degrees))
    v[2 * plane + 1] = math.sin(math.radians(degrees))
    return v


def axis(i: int) -> np.ndarray:
    v = np.zeros(DIM)
    v[i] = 1.0
    return v


class FakeEmbedder:
    """Hand-set vectors by exact text; records every call."""

    def __init__(self, vectors: dict[str, np.ndarray]) -> None:
        self.vectors = vectors
        self.calls: list[tuple[list[str], bool]] = []

    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray:
        self.calls.append((list(texts), is_query))
        return np.stack([self.vectors[t] for t in texts]).astype(np.float32)


def paper(
    rank: int,
    limitations: Sequence[str],
    *,
    usable: bool = True,
    insight: int | None = None,
    spans: Sequence[LimitationSpan] | None = None,
) -> ProblemPaper:
    """A paper whose every limitation has one span, id = rank * 100 + index."""
    if spans is None:
        spans = [
            LimitationSpan(rank * 100 + i, f"limitations[{i}]", f"quote {rank}.{i}")
            for i in range(len(limitations))
        ]
    return ProblemPaper(
        paper_id=pid(rank),
        rank=rank,
        usable=usable,
        insight_id=insight if insight is not None else rank * 10,
        limitations=tuple(limitations),
        spans=tuple(spans),
    )


def run(papers: Sequence[ProblemPaper], vectors: dict[str, np.ndarray], **kw: int) -> OpenProblems:
    return find_open_problems(papers, FakeEmbedder(vectors), threshold=THRESHOLD, **kw)


def member_keys(result: OpenProblems) -> list[list[tuple[str, str]]]:
    return [[(m.paper_id, m.text) for m in p.members] for p in result.problems]


def test_five_papers_with_two_semantic_duplicates_give_four_groups() -> None:
    texts = {
        "needs labelled data": axis(0),
        "costly at inference time": axis(1),
        "evaluated on English only": axis(2),
        "requires large amounts of annotated data": unit_mix(axis(0), axis(7), 0.3),
        "no theoretical guarantee": axis(3),
    }
    papers = [paper(r, [t]) for r, t in enumerate(texts, start=1)]
    result = run(papers, texts)
    assert result.groups == 4 and len(result.problems) == 4
    first = result.problems[0]
    assert first.frequency == 2
    assert [m.paper_id for m in first.members] == [pid(1), pid(4)]
    assert [sorted({m.paper_id for m in p.members}) for p in result.problems[1:]] == [
        [pid(2)],
        [pid(3)],
        [pid(5)],
    ]
    for problem in result.problems:
        for m in problem.members:
            rank = int(m.paper_id.split(".")[1])
            assert m.insight_id == rank * 10
            assert m.quote == f"quote {rank}.0" and m.evidence_span_id == rank * 100


def unit_mix(a: np.ndarray, b: np.ndarray, weight: float) -> np.ndarray:
    v = a + weight * b
    return v / np.linalg.norm(v)


def test_a_chain_does_not_merge_all_three() -> None:
    # A~B and B~C (cos 0.90) but A!~C (cos 0.62): complete linkage keeps C apart.
    angle = math.degrees(math.acos(0.90))
    texts = {"A": at(0), "B": at(angle), "C": at(2 * angle)}
    result = run([paper(1, ["A"]), paper(2, ["B"]), paper(3, ["C"])], texts)
    assert member_keys(result) == [[(pid(1), "A"), (pid(2), "B")], [(pid(3), "C")]]


def test_an_item_joins_the_group_with_the_highest_minimum_not_the_first() -> None:
    # X (-30) and Y (+10) are apart (cos 0.77); Z (0) is near both, nearer Y (0.98 > 0.87).
    texts = {"X": at(-30), "Y": at(10), "Z": at(0)}
    result = run([paper(1, ["X"]), paper(2, ["Y"]), paper(3, ["Z"])], texts)
    assert member_keys(result) == [[(pid(2), "Y"), (pid(3), "Z")], [(pid(1), "X")]]


def test_equal_minimum_goes_to_the_earliest_group() -> None:
    # X (-25.84) and Y (+25.84) are apart (cos 0.62); Z (0) is equally near both (0.90).
    angle = math.degrees(math.acos(0.90))
    texts = {"X": at(-angle), "Y": at(angle), "Z": at(0)}
    cos = cosine_matrix(np.stack([texts["X"], texts["Y"], texts["Z"]]))
    assert cos[2][0] == cos[2][1]  # an exact tie, by symmetry of the construction
    result = run([paper(1, ["X"]), paper(2, ["Y"]), paper(3, ["Z"])], texts)
    assert member_keys(result) == [[(pid(1), "X"), (pid(3), "Z")], [(pid(2), "Y")]]


def test_the_threshold_itself_joins() -> None:
    assert group_greedy([[1.0, 0.82], [0.82, 1.0]], 0.82) == [[0, 1]]
    assert group_greedy([[1.0, 0.8199999], [0.8199999, 1.0]], 0.82) == [[0], [1]]


def test_no_group_ever_holds_a_pair_below_the_threshold() -> None:
    rng = np.random.default_rng(3)
    centres = [rng.normal(size=DIM) for _ in range(3)]
    vectors = [c + 0.6 * rng.normal(size=DIM) for c in centres for _ in range(12)]
    cos = cosine_matrix(np.stack(vectors))
    groups = group_greedy(cos, THRESHOLD)
    assert sorted(i for g in groups for i in g) == list(range(len(vectors)))
    assert any(len(g) > 1 for g in groups)
    for g in groups:
        assert all(cos[i][j] >= THRESHOLD for i, j in itertools.combinations(g, 2))


def test_order_is_frequency_then_best_rank_then_earliest_member() -> None:
    texts = {
        "p1 first": axis(0),
        "p1 second": axis(1),
        "p1 dup": unit_mix(axis(2), axis(7), 0.1),  # same paper twice: frequency 1
        "p1 dup again": axis(2),
        "shared a": axis(3),  # papers 5 and 6: frequency 2
        "shared b": unit_mix(axis(3), axis(7), 0.1),
    }
    papers = [
        paper(1, ["p1 first", "p1 second", "p1 dup", "p1 dup again"]),
        paper(5, ["shared a"]),
        paper(6, ["shared b"]),
    ]
    result = run(papers, texts)
    assert [(p.frequency, len(p.members)) for p in result.problems] == [
        (2, 2),  # the only frequency-2 group, though its best rank is 5
        (1, 1),  # p1 first: rank 1, earliest member
        (1, 1),  # p1 second
        (1, 2),  # p1 dup group: rank 1, its earliest member is list index 2
    ]
    assert [p.text for p in result.problems[1:3]] == ["p1 first", "p1 second"]
    assert [p.rank for p in result.problems] == [1, 2, 3, 4]


def test_representative_has_the_highest_mean_cosine() -> None:
    texts = {"edge one": at(0), "middle": at(10), "edge two": at(20)}
    papers = [paper(1, ["edge one"]), paper(2, ["edge two"]), paper(3, ["middle"])]
    (problem,) = run(papers, texts).problems
    assert problem.representative.text == "middle" == problem.text
    assert problem.representative.paper_id == pid(3)
    assert [m.paper_id for m in problem.members] == [pid(1), pid(2), pid(3)]


def test_representative_ties_go_to_paper_rank_then_list_order() -> None:
    texts = {"late": at(0), "early": at(5), "same a": at(0, 1), "same b": at(0, 1)}
    # Papers given out of rank order: items are still taken by rank.
    papers = [paper(7, ["late"]), paper(2, ["early"]), paper(4, ["same a", "same b"])]
    result = run(papers, texts)
    reps = {p.representative.text for p in result.problems}
    assert reps == {"early", "same a"}  # two-member groups: equal means, earliest item wins
    early = next(p for p in result.problems if p.text == "early")
    assert [m.paper_id for m in early.members] == [pid(2), pid(7)]
    same = next(p for p in result.problems if p.text == "same a")
    assert same.frequency == 1 and [m.text for m in same.members] == ["same a", "same b"]


def test_a_one_member_groups_representative_is_its_member() -> None:
    (problem,) = run([paper(1, ["alone"])], {"alone": axis(0)}).problems
    assert problem.members == [problem.representative]
    assert problem.frequency == 1


def test_at_most_five_problems_are_shown() -> None:
    texts = {f"limit {i}": axis(i) for i in range(7)}
    papers = [paper(i + 1, [f"limit {i}"]) for i in range(7)]
    result = run(papers, texts)
    assert TOP_PROBLEMS == 5
    assert result.groups == 7 and result.limitations == 7
    assert [p.rank for p in result.problems] == [1, 2, 3, 4, 5]
    assert [p.text for p in result.problems] == [f"limit {i}" for i in range(5)]
    assert len(run(papers, texts, limit=2).problems) == 2


def test_a_limitation_without_a_verified_span_is_dropped() -> None:
    texts = {"quoted": axis(0), "unquoted": axis(0), "blank quote": axis(0), "other": axis(1)}
    spans = [
        LimitationSpan(11, "limitations[0]", "a real quote"),
        LimitationSpan(12, "contributions[1]", "not a limitation span"),  # wrong field
        LimitationSpan(13, "limitations[2]", "   "),  # blank quote
        LimitationSpan(14, "limitations[3]", "second quote"),
        LimitationSpan(9, "limitations[3]", "first by id"),
    ]
    p = paper(1, ["quoted", "unquoted", "blank quote", "other"], spans=spans)
    embedder = FakeEmbedder(texts)
    result = find_open_problems([p], embedder, threshold=THRESHOLD)
    assert result.unquoted == ((pid(1), 1), (pid(1), 2))
    assert result.limitations == 2
    assert embedder.calls == [(["quoted", "other"], False)]  # dropped before grouping
    members = [m for problem in result.problems for m in problem.members]
    assert [(m.text, m.quote, m.evidence_span_id) for m in members] == [
        ("quoted", "a real quote", 11),
        ("other", "first by id", 9),  # several spans: the smallest id
    ]


def test_non_usable_papers_contribute_nothing() -> None:
    texts = {"kept": axis(0), "ignored": axis(0)}
    papers = [paper(1, ["kept"]), paper(2, ["ignored"], usable=False)]
    embedder = FakeEmbedder(texts)
    result = find_open_problems(papers, embedder, threshold=THRESHOLD)
    assert [m.paper_id for p in result.problems for m in p.members] == [pid(1)]
    assert embedder.calls == [(["kept"], False)]


def test_text_is_embedded_and_shown_exactly_as_stored_as_a_document() -> None:
    raw = "  Only Evaluated on ImageNet.\n"
    embedder = FakeEmbedder({raw: axis(0)})
    result = find_open_problems([paper(1, [raw])], embedder, threshold=THRESHOLD)
    assert embedder.calls == [([raw], False)]
    assert result.problems[0].text == raw


def test_nothing_to_group_sends_nothing_to_the_embedder() -> None:
    embedder = FakeEmbedder({})
    result = find_open_problems(
        [paper(1, []), paper(2, ["x"], usable=False)], embedder, threshold=THRESHOLD
    )
    assert result == OpenProblems(problems=(), groups=0, limitations=0, unquoted=())
    assert embedder.calls == []


def test_same_inputs_give_identical_output() -> None:
    rng = np.random.default_rng(11)
    texts = {f"t{i}": rng.normal(size=DIM) for i in range(15)}
    texts = {k: v / np.linalg.norm(v) for k, v in texts.items()}
    names = list(texts)
    papers = [paper(r, names[3 * (r - 1) : 3 * r]) for r in range(1, 6)]
    first = run(papers, texts)
    again = run(list(reversed(papers)), texts)
    assert first == again
    assert [p.model_dump() for p in first.problems] == [p.model_dump() for p in again.problems]


def test_cosine_matrix_is_symmetric_with_a_unit_diagonal() -> None:
    rng = np.random.default_rng(5)
    cos = cosine_matrix(rng.normal(size=(6, DIM)))
    for i, j in itertools.product(range(6), repeat=2):
        assert cos[i][j] == cos[j][i]
        assert -1.0 <= cos[i][j] <= 1.0
    assert all(cos[i][i] == 1.0 for i in range(6))


@pytest.mark.parametrize("threshold", [0.0, -0.5, 1.5])
def test_a_bad_threshold_is_refused(threshold: float) -> None:
    with pytest.raises(ValueError):
        find_open_problems([], FakeEmbedder({}), threshold=threshold)


def test_bad_inputs_are_refused() -> None:
    with pytest.raises(ValueError):
        find_open_problems([], FakeEmbedder({}), threshold=THRESHOLD, limit=0)
    no_insight = ProblemPaper(pid(1), 1, usable=True, insight_id=None, limitations=("x",))
    with pytest.raises(ValueError):
        find_open_problems([no_insight], FakeEmbedder({"x": axis(0)}), threshold=THRESHOLD)
    with pytest.raises(ValueError):
        run([paper(1, ["x"]), paper(1, ["y"])], {"x": axis(0), "y": axis(1)})
    with pytest.raises(ValueError):
        run([paper(1, ["x"])], {"x": np.zeros(DIM)})


def test_the_module_is_pure() -> None:
    path = Path(__file__).resolve().parents[1] / "app" / "landscape" / "problems.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    modules |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    app_modules = {m for m in modules if m.startswith("app.")}
    assert all(m.startswith("app.landscape.") for m in app_modules), app_modules
    assert modules - app_modules <= {
        "__future__",
        "math",
        "collections.abc",
        "dataclasses",
        "typing",
        "numpy",
    }
