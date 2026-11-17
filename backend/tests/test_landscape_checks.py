"""Structural checks S1 to S19 (`eval/landscape_checks.py`) on a synthetic world built with the
real migration. Every check passes on the consistent document and fails on a broken one: a check
that cannot fail is not a check."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from eval import landscape_checks as checks
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.landscape.dto import (
    ConceptRefDTO,
    LandscapeDTO,
    OpenProblemDTO,
    ProblemMemberDTO,
    TimelineBucketDTO,
    to_json,
)
from app.storage.models import EvidenceSpan, GraphEdge, Landscape, NodeType, Relation, Theme
from tests.landscape_world import (
    ALLOWED,
    PIDS,
    S1_TEXT,
    S2_TEXT,
    SHEET,
    FakeEncoder,
    World,
    seed,
)


@pytest.fixture
def world(db_session: Session, tmp_path: Path) -> World:
    return seed(db_session, tmp_path)


def cov(dto: LandscapeDTO, path: tuple[str, ...], value: Any) -> LandscapeDTO:
    """A copy of `dto` with one coverage value replaced."""
    coverage = __import__("copy").deepcopy(dto.coverage)
    node = coverage
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return dto.model_copy(update={"coverage": coverage})


def all_checks(w: World, dto: LandscapeDTO | None = None) -> dict[str, checks.CheckResult]:
    d = dto or w.dto
    s = w.session
    return {
        r.id: r
        for r in (
            checks.check_s1(d),
            checks.check_s2(d, s),
            checks.check_s3(d, s),
            checks.check_s4(d),
            checks.check_s5(d),
            checks.check_s6(d),
            checks.check_s7(d, s),
            checks.check_s8(d, s, w.inputs, FakeEncoder()),
            checks.check_s9(d, s, w.inputs),
            checks.check_s10(
                d, s, w.inputs, landscape_model="claude-haiku-5-5", topic_text="toy topic"
            ),
            checks.check_s13(s, d, w.inputs, []),
            checks.check_s16(d, w.out_file),
            checks.check_s18(d),
            checks.check_s19(d, w.inputs),
        )
    }


def test_the_consistent_world_passes_every_check(world: World) -> None:
    results = all_checks(world)
    failing = {k: r.failures for k, r in results.items() if r.passed is not True}
    assert failing == {}
    assert results["S8"].details["groups_size_2_plus"] == 1
    assert world.inputs.provenance_edges == 7 and len(world.inputs.usable) == 7


# ------------------------------------------------------------------------- S1 to S3


def test_s1_fails_outside_four_to_eight_and_on_a_k_mismatch(world: World) -> None:
    three = world.dto.model_copy(update={"themes": world.dto.themes[:3]})
    assert checks.check_s1(three).passed is False
    clustering = world.dto.clustering.model_copy(update={"k": 5})
    assert checks.check_s1(world.dto.model_copy(update={"clustering": clustering})).passed is False


def test_s2_fails_on_a_stored_singleton_theme(world: World) -> None:
    row = world.session.scalars(select(Theme).where(Theme.rank == 4)).one()
    row.paper_ids = [PIDS[6]]
    world.session.commit()
    result = checks.check_s2(world.dto, world.session)
    assert result.passed is False and "fewer than two papers" in result.failures[0]


def test_s2_fails_when_a_paper_sits_in_two_themes(world: World) -> None:
    theme = world.dto.themes[0].model_copy(update={"paper_ids": [PIDS[0], PIDS[1], PIDS[2]]})
    dto = world.dto.model_copy(update={"themes": [theme, *world.dto.themes[1:]]})
    assert checks.check_s2(dto, world.session).passed is False


def test_s3_fails_on_a_silhouette_that_does_not_match(world: World) -> None:
    clustering = world.dto.clustering.model_copy(update={"silhouette": 0.5})
    result = checks.check_s3(world.dto.model_copy(update={"clustering": clustering}), world.session)
    assert result.passed is False and "recomputed" in result.failures[0]


def _clustered(w: World, **fields: Any) -> LandscapeDTO:
    return w.dto.model_copy(update={"clustering": w.dto.clustering.model_copy(update=fields)})


def test_s3_fails_on_a_wrong_chosen_k_or_coherence(world: World) -> None:
    c = world.dto.clustering
    better = _clustered(
        world,
        candidate_silhouettes={3: c.silhouette + 0.1, 4: c.silhouette},
        candidate_themes={3: 3, 4: 4},
    )
    assert checks.check_s3(better, world.session).passed is False  # k = 3 should have won
    theme = world.dto.themes[0].model_copy(update={"coherence": 0.0})
    dto = world.dto.model_copy(update={"themes": [theme, *world.dto.themes[1:]]})
    assert checks.check_s3(dto, world.session).passed is False


def test_s3_ignores_cuts_that_leave_fewer_than_three_themes(world: World) -> None:
    c = world.dto.clustering
    # k = 3 has the best silhouette but leaves 1 theme after the merge: k = 4 is right.
    ok = _clustered(
        world,
        candidate_silhouettes={3: 0.9, 4: c.silhouette},
        candidate_themes={3: 1, 4: 4},
    )
    assert checks.check_s3(ok, world.session).passed is True
    # When no cut leaves 3 themes, all candidates count, so k = 3 would have been chosen.
    none_eligible = _clustered(
        world,
        candidate_silhouettes={3: 0.9, 4: c.silhouette},
        candidate_themes={3: 1, 4: 2},
    )
    assert checks.check_s3(none_eligible, world.session).passed is False


def test_s3_fails_when_k_or_silhouette_is_not_the_chosen_candidates(world: World) -> None:
    c = world.dto.clustering
    themes_off = _clustered(world, candidate_themes={3: 3, 4: 5, 5: 4})
    result = checks.check_s3(themes_off, world.session)
    assert result.passed is False and any("candidate_themes[4] = 5" in f for f in result.failures)
    sil_off = _clustered(
        world,
        candidate_silhouettes={
            3: c.silhouette - 0.1,
            4: c.silhouette - 0.01,
            5: c.silhouette - 0.01,
        },
    )
    result = checks.check_s3(sil_off, world.session)
    assert any("candidate_silhouettes[4]" in f for f in result.failures)
    keys_off = _clustered(world, candidate_themes={3: 3, 4: 4})
    assert checks.check_s3(keys_off, world.session).passed is False


# ------------------------------------------------------------------------- S4 to S7


def test_s4_fails_on_a_marker_outside_the_allowed_set(world: World) -> None:
    dto = world.dto.model_copy(update={"overview_md": f"{S1_TEXT} Also [arXiv:{PIDS[3]}]."})
    result = checks.check_s4(dto)
    assert result.passed is False and result.details["marker_validity"] == pytest.approx(0.5)


def test_s4_fails_on_a_sentence_without_a_marker(world: World) -> None:
    dto = world.dto.model_copy(update={"overview_md": f"{S1_TEXT} An uncited sentence."})
    result = checks.check_s4(dto)
    assert result.passed is False and result.details["sentence_validity"] == pytest.approx(0.5)


def test_s4_fails_on_a_malformed_marker_and_an_allowed_id_outside_the_landscape(
    world: World,
) -> None:
    md = f"{S1_TEXT} Versioned [arXiv:{PIDS[0]}] [arXiv:{PIDS[0]}v2]."
    assert checks.check_s4(world.dto.model_copy(update={"overview_md": md})).passed is False
    outside = cov(world.dto, ("overview", "allowed_ids"), [*ALLOWED, "2501.99999"])
    assert checks.check_s4(outside).passed is False


def test_s5_fails_when_a_stripped_sentence_is_shown_or_text_is_added(world: World) -> None:
    shown = world.dto.model_copy(
        update={"overview_md": f"{S1_TEXT} A sentence with no citation. {S2_TEXT}"}
    )
    assert checks.check_s5(shown).passed is False
    added = world.dto.model_copy(
        update={"overview_md": f"{S1_TEXT}\n\nInvented text.\n\n{S2_TEXT}"}
    )
    assert checks.check_s5(added).passed is False
    reordered = world.dto.model_copy(update={"overview_md": f"{S2_TEXT} {S1_TEXT}"})
    assert checks.check_s5(reordered).passed is False
    paragraphs = world.dto.model_copy(update={"overview_md": f"{S1_TEXT}\n\n{S2_TEXT}"})
    assert checks.check_s5(paragraphs).passed is True
    heading = world.dto.model_copy(update={"overview_md": f"# Overview\n\n{S1_TEXT}\n\n{S2_TEXT}"})
    assert checks.check_s5(heading).passed is False  # paragraphs only (contract)
    bullet = world.dto.model_copy(update={"overview_md": f"{S1_TEXT}\n\n- {S2_TEXT}"})
    assert checks.check_s5(bullet).passed is False


def test_s5_is_not_applicable_to_a_template_but_checks_the_flag(world: World) -> None:
    template = cov(world.dto, ("overview", "template"), True).model_copy(
        update={"overview_source": "template"}
    )
    assert checks.check_s5(template).passed is None
    mismatch = world.dto.model_copy(update={"overview_source": "template"})
    assert checks.check_s5(mismatch).passed is False


def test_s6_fails_on_a_fallback_title_outside_its_basis(world: World) -> None:
    theme = world.dto.themes[3].model_copy(update={"title": "Diffusion Sampling"})
    dto = world.dto.model_copy(update={"themes": [*world.dto.themes[:3], theme]})
    result = checks.check_s6(dto)
    assert result.passed is False and "not the one its basis gives" in result.failures[0]


def test_s6_fails_on_a_title_without_a_content_word(world: World) -> None:
    theme = world.dto.themes[0].model_copy(update={"title": "Of the 2024"})
    dto = world.dto.model_copy(update={"themes": [theme, *world.dto.themes[1:]]})
    assert checks.check_s6(dto).passed is False


def test_s6_reports_final_vocabulary_violations_beside_the_verdict(world: World) -> None:
    theme = world.dto.themes[0].model_copy(update={"title": "Dense Zebras"})
    dto = world.dto.model_copy(update={"themes": [theme, *world.dto.themes[1:]]})
    result = checks.check_s6(dto)
    assert result.details["final_vocabulary_violations"] == [{"rank": 1, "words": ["zebras"]}]


def test_s7_fails_on_a_supplied_concept_or_title_that_is_not_a_members(world: World) -> None:
    themes = world.dto.coverage["labels"]["themes"]
    bad = [dict(t) for t in themes]
    bad[0] = {
        **bad[0],
        "vocabulary": {"concepts": ["image fusion"], "titles": ["Dense retrieval at scale"]},
    }
    assert checks.check_s7(cov(world.dto, ("labels", "themes"), bad), world.session).passed is False
    bad[0] = {
        **bad[0],
        "vocabulary": {"concepts": ["dense retrieval"], "titles": ["Made up title"]},
    }
    assert checks.check_s7(cov(world.dto, ("labels", "themes"), bad), world.session).passed is False


def test_s7_compares_the_vocabulary_as_rendered_by_the_contracts_sanitisation(
    world: World,
) -> None:
    from app.storage.models import Concept, Paper

    long_label = 'Data set simulated using a real "hyperspectral" image [HSI] of a city'
    world.session.get(Concept, world.concept_ids[0]).canonical_label = long_label  # type: ignore[union-attr]
    world.session.get(Paper, PIDS[1]).title = 'Dense  "retrieval"\n[at] scale <<x>>'  # type: ignore[union-attr]
    world.session.commit()
    # Rendered by hand from the documented rules: `"` -> `'`, `[`/`]` -> `(`/`)`, whitespace to
    # spaces, runs collapsed, angle runs to one, cut at 48 / 150 code points and stripped.
    concept = "Data set simulated using a real 'hyperspectral'"
    assert len(concept) == 47  # the 48th code point is a space, stripped after the cut
    title = "Dense 'retrieval' (at) scale <x>"
    themes = [dict(t) for t in world.dto.coverage["labels"]["themes"]]
    titles = ["Dense retrieval for question answering", title]
    themes[0] = {**themes[0], "vocabulary": {"concepts": [concept], "titles": titles}}
    ok = cov(world.dto, ("labels", "themes"), themes)
    assert checks.check_s7(ok, world.session).failures == []
    # The stored text itself was never supplied: it fails, as does a wrong cut.
    for concepts, shown in (
        ([long_label], titles),
        ([concept[:-1]], titles),
        ([concept], [titles[0], 'Dense  "retrieval" [at] scale <<x>>']),
    ):
        themes[0] = {**themes[0], "vocabulary": {"concepts": concepts, "titles": shown}}
        bad = cov(world.dto, ("labels", "themes"), themes)
        assert checks.check_s7(bad, world.session).passed is False, (concepts, shown)


# ------------------------------------------------------------------------------- S8


def _with_problem(w: World, problem: OpenProblemDTO, at: int = 0) -> LandscapeDTO:
    problems = list(w.dto.open_problems)
    problems[at] = problem
    return w.dto.model_copy(update={"open_problems": problems})


def test_s8_fails_on_a_member_whose_quote_is_not_a_stored_span(world: World) -> None:
    rep = world.dto.open_problems[1].representative
    forged = rep.model_copy(update={"quote": "A quote nobody verified"})
    problem = OpenProblemDTO(
        rank=2, text=forged.text, representative=forged, frequency=1, members=[forged]
    )
    result = checks.check_s8(
        _with_problem(world, problem, 1), world.session, world.inputs, FakeEncoder()
    )
    assert result.passed is False and any("quote differs" in f for f in result.failures)


def test_s8_fails_on_a_span_of_another_field_or_insight(world: World) -> None:
    span = world.session.get(EvidenceSpan, world.span_ids[(1, 0)])
    assert span is not None
    span.field = "contributions[0]"
    world.session.commit()
    result = checks.check_s8(world.dto, world.session, world.inputs, FakeEncoder())
    assert result.passed is False and any("not a limitation" in f for f in result.failures)


def test_s8_fails_on_a_generated_limitation_text(world: World) -> None:
    rep = world.dto.open_problems[2].representative
    made_up = rep.model_copy(update={"text": "An invented open problem"})
    problem = OpenProblemDTO(
        rank=3, text=made_up.text, representative=made_up, frequency=1, members=[made_up]
    )
    result = checks.check_s8(
        _with_problem(world, problem, 2), world.session, world.inputs, FakeEncoder()
    )
    assert result.passed is False and any("not a stored limitation" in f for f in result.failures)


def test_s8_fails_on_a_group_with_a_pair_below_the_threshold(world: World) -> None:
    a = world.dto.open_problems[0].members[0]
    b = world.dto.open_problems[1].members[0]  # "memory": orthogonal to "slow"
    chained = OpenProblemDTO(rank=1, text=a.text, representative=a, frequency=2, members=[a, b])
    result = checks.check_s8(
        _with_problem(world, chained), world.session, world.inputs, FakeEncoder()
    )
    assert result.passed is False
    assert result.details["shown_groups_with_pair_below_threshold"] == 1


def test_s8_fails_on_wrong_frequency_order_or_representative(world: World) -> None:
    g = world.dto.open_problems[0]
    wrong_freq = g.model_copy(update={"frequency": 3})
    assert (
        checks.check_s8(
            _with_problem(world, wrong_freq), world.session, world.inputs, FakeEncoder()
        ).passed
        is False
    )
    swapped = world.dto.model_copy(
        update={"open_problems": [world.dto.open_problems[1], g, world.dto.open_problems[2]]}
    )
    assert checks.check_s8(swapped, world.session, world.inputs, FakeEncoder()).passed is False
    other_rep = OpenProblemDTO(
        rank=1,
        text=g.members[1].text,
        representative=g.members[1],
        frequency=2,
        members=list(g.members),
    )
    assert (
        checks.check_s8(
            _with_problem(world, other_rep), world.session, world.inputs, FakeEncoder()
        ).passed
        is False
    )


def test_s8_fails_on_an_unusable_papers_member(world: World) -> None:
    from app.storage.models import Insight

    bad = ProblemMemberDTO(
        paper_id=PIDS[7],
        insight_id=world.insight_ids[7],
        text="x",
        quote="x",
        evidence_span_id=world.span_ids[(0, 0)],
    )
    assert world.session.get(Insight, world.insight_ids[7]) is not None
    problem = OpenProblemDTO(rank=3, text="x", representative=bad, frequency=1, members=[bad])
    result = checks.check_s8(
        _with_problem(world, problem, 2), world.session, world.inputs, FakeEncoder()
    )
    assert any("status unusable" in f for f in result.failures)
    assert any("not usable" in f for f in result.failures)


# ------------------------------------------------------------------------------- S9


def test_s9_fails_on_a_missing_timeline_year(world: World) -> None:
    timeline = [b for b in world.dto.timeline if b.year != 2024]
    result = checks.check_s9(
        world.dto.model_copy(update={"timeline": timeline}), world.session, world.inputs
    )
    assert result.passed is False and any("missing [2024]" in f for f in result.failures)


def test_s9_fails_on_wrong_counts_undated_and_new_concepts(world: World) -> None:
    t = list(world.dto.timeline)
    t[0] = t[0].model_copy(update={"count": 2})
    assert (
        checks.check_s9(
            world.dto.model_copy(update={"timeline": t}), world.session, world.inputs
        ).passed
        is False
    )
    assert (
        checks.check_s9(
            world.dto.model_copy(update={"undated_papers": 0}), world.session, world.inputs
        ).passed
        is False
    )
    t = list(world.dto.timeline)
    t[2] = TimelineBucketDTO(
        year=2025,
        count=4,
        top_paper_ids=PIDS[3:6],
        new_concepts=[ConceptRefDTO(id=world.concept_ids[2], label="image fusion")],
    )
    assert (
        checks.check_s9(
            world.dto.model_copy(update={"timeline": t}), world.session, world.inputs
        ).passed
        is False
    )
    t = list(world.dto.timeline)
    t[0] = t[0].model_copy(update={"top_paper_ids": [PIDS[3]]})
    assert (
        checks.check_s9(
            world.dto.model_copy(update={"timeline": t}), world.session, world.inputs
        ).passed
        is False
    )


# ------------------------------------------------------------------------------ S10


def test_s10_fails_on_a_wrong_coverage_number(world: World) -> None:
    result = checks.check_s10(
        cov(world.dto, ("numbers", "papers_usable"), 8),
        world.session,
        world.inputs,
        landscape_model="claude-haiku-5-5",
        topic_text="toy topic",
    )
    assert result.passed is False and "papers_usable" in result.failures[0]


def test_s10_fails_on_a_wrong_number_in_the_statement(world: World) -> None:
    text = world.dto.coverage["statement"].replace("8 selected", "9 selected")
    result = checks.check_s10(
        cov(world.dto, ("statement",), text),
        world.session,
        world.inputs,
        landscape_model="claude-haiku-5-5",
        topic_text="toy topic",
    )
    assert result.failures == ["statement number 9 matches no recomputed figure"]


def test_s10_fails_on_llm_totals_and_copied_fields(world: World) -> None:
    kw: dict[str, Any] = {"landscape_model": "claude-haiku-5-5", "topic_text": "toy topic"}
    for path, value in (
        (("llm", "requests"), 3),
        (("llm", "cost_inr"), 0.5),
        (("overview_source",), "template"),
        (("labels", "retried"), True),
        (("statement",), world.dto.coverage["statement"].replace("2026-11-15", "2026-11-14")),
    ):
        assert (
            checks.check_s10(cov(world.dto, path, value), world.session, world.inputs, **kw).passed
            is False
        ), path


# ----------------------------------------------------------------------- S11 to S16


def test_s11_masks_volatile_fields_and_finds_real_differences(world: World) -> None:
    other = world.dto.model_copy(
        update={
            "landscape_id": 99,
            "version": 7,
            "job_id": "other",
            "themes": [t.model_copy(update={"id": t.id + 100}) for t in world.dto.themes],
        }
    )
    assert checks.check_s11(world.dto, other).passed is True
    changed = world.dto.model_copy(update={"overview_md": "Different."})
    result = checks.check_s11(world.dto, changed)
    assert result.passed is False and result.failures == [
        f".overview_md: {world.dto.overview_md!r} vs 'Different.'"
    ]
    assert checks.check_s11(world.dto, changed, sections="deterministic").passed is True


def _state(**kw: Any) -> checks.DbState:
    base: dict[str, Any] = {
        "landscapes": ((1, 1, True),),
        "themes": 4,
        "landscape_papers": 8,
        "scoped_edges": 7,
        "llm_calls": 2,
        "jobs": (("j1", "complete"),),
    }
    base.update(kw)
    return checks.DbState(**base)


def test_s12_fails_on_requests_versions_or_a_rebuild() -> None:
    assert checks.check_s12(_state(), _state(), reused=True).passed is True
    assert checks.check_s12(_state(), _state(llm_calls=3), reused=True).passed is False
    assert (
        checks.check_s12(
            _state(), _state(landscapes=((1, 1, False), (2, 2, True))), reused=True
        ).passed
        is False
    )
    assert checks.check_s12(_state(), _state(), reused=False).passed is False


def test_s13_fails_on_two_current_rows_or_an_edge_count_mismatch(world: World) -> None:
    row = world.session.get(Landscape, world.landscape_id)
    assert row is not None
    world.session.add(
        GraphEdge(
            landscape_id=world.landscape_id,
            src_type=NodeType.PAPER,
            src_id=PIDS[7],
            dst_type=NodeType.CONCEPT,
            dst_id=str(world.concept_ids[3]),
            relation=Relation.USES,
            insight_id=None,
        )
    )
    world.session.commit()
    result = checks.check_s13(world.session, world.dto, world.inputs, [])
    assert any("without insight_id" in f for f in result.failures)
    assert any("8 landscape-scoped edges, 7" in f for f in result.failures)
    assert checks.check_s13(world.session, world.dto, world.inputs, [12345]).passed is False


def _foreign_edges(world: World) -> dict[str, GraphEdge]:
    """The world's two global edges from insights outside the extract checkpoint, by paper."""
    rows = world.session.scalars(
        select(GraphEdge).where(
            GraphEdge.landscape_id.is_(None),
            GraphEdge.insight_id.not_in(world.insight_ids),
        )
    ).all()
    return {e.src_id: e for e in rows}


def _scope(world: World, edge: GraphEdge) -> None:
    world.session.add(
        GraphEdge(
            landscape_id=world.landscape_id,
            src_type=edge.src_type,
            src_id=edge.src_id,
            dst_type=edge.dst_type,
            dst_id=edge.dst_id,
            relation=edge.relation,
            insight_id=edge.insight_id,
        )
    )
    world.session.commit()


def test_s13_counts_only_usable_papers_checkpoint_insight_edges(world: World) -> None:
    """2026-11-16: a non-usable selected paper's global edge with an `insight_id` (another
    topic's build), and a usable paper's extra edge from a different insight, are neither
    counted nor allowed among the scoped edges."""
    foreign = _foreign_edges(world)
    assert set(foreign) == {PIDS[7], PIDS[0]}
    assert all(e.insight_id is not None for e in foreign.values())
    assert world.inputs.provenance_edges == 7
    assert checks.check_s13(world.session, world.dto, world.inputs, []).passed is True
    _scope(world, foreign[PIDS[7]])
    result = checks.check_s13(world.session, world.dto, world.inputs, [])
    assert any("8 landscape-scoped edges, 7" in f for f in result.failures)
    assert any(
        "not from a usable paper's checkpoint insight" in f and PIDS[7] in f
        for f in result.failures
    )


def test_s13_fails_on_a_usable_papers_edge_from_another_insight(world: World) -> None:
    """Same count, wrong edge: the usable p1's foreign-insight edge replaces its checkpoint
    edge, so the count still matches and only the source condition catches it."""
    foreign = _foreign_edges(world)[PIDS[0]]
    own = world.session.scalars(
        select(GraphEdge).where(
            GraphEdge.landscape_id == world.landscape_id, GraphEdge.src_id == PIDS[0]
        )
    ).one()
    world.session.delete(own)
    world.session.commit()
    _scope(world, foreign)
    result = checks.check_s13(world.session, world.dto, world.inputs, [])
    assert result.passed is False
    assert not any("landscape-scoped edges, 7" in f for f in result.failures)
    assert any(f"{PIDS[0]} (insight {foreign.insight_id})" in f for f in result.failures)


def test_s14_fails_when_rows_are_left_or_the_job_is_not_failed() -> None:
    before = _state()
    good = _state(jobs=(("j1", "complete"), ("j2", "failed")))
    assert checks.check_s14(before, good, raised=RuntimeError("x"), case="c").passed is True
    assert checks.check_s14(before, good, raised=None, case="c").passed is False
    assert (
        checks.check_s14(
            before,
            _state(jobs=(("j1", "complete"), ("j2", "running"))),
            raised=RuntimeError(),
            case="c",
        ).passed
        is False
    )
    assert (
        checks.check_s14(
            before, _state(jobs=good.jobs, themes=5), raised=RuntimeError(), case="c"
        ).passed
        is False
    )
    assert (
        checks.check_s14(
            before,
            _state(jobs=good.jobs, landscapes=((1, 1, False),)),
            raised=RuntimeError(),
            case="c",
        ).passed
        is False
    )


def _case(**kw: Any) -> checks.AbstentionCase:
    base: dict[str, Any] = {
        "topic_id": "t",
        "group": "too_few",
        "usable": 2,
        "error_type": "InsufficientCoverage",
        "error_usable": 2,
        "error_minimum": 6,
        "requests_added": 0,
        "landscapes_added": 0,
        "typed": True,
    }
    base.update(kw)
    return checks.AbstentionCase(**base)


def test_s15_judges_abstention_both_ways() -> None:
    ok = [
        _case(),
        _case(group="in_scope", usable=37, error_type=None, error_usable=None, error_minimum=None),
        _case(group="no_papers", usable=None, error_type="LandscapeNotReady"),
    ]
    assert checks.check_s15(ok).passed is True
    assert checks.check_s15([_case(error_type=None)]).passed is False  # did not abstain
    assert checks.check_s15([_case(requests_added=1)]).passed is False  # spent on abstention
    assert checks.check_s15([_case(error_usable=3)]).passed is False  # wrong count carried
    assert checks.check_s15([_case(group="in_scope", usable=6)]).passed is False  # abstained at 6
    assert (
        checks.check_s15(
            [_case(group="no_papers", usable=None, typed=False, error_type="KeyError")]
        ).passed
        is False
    )


def test_s16_fails_when_the_file_differs_or_is_missing(world: World, tmp_path: Path) -> None:
    world.out_file.write_text(
        to_json(world.dto.model_copy(update={"overview_md": "x"})), encoding="utf-8"
    )
    assert checks.check_s16(world.dto, world.out_file).passed is False
    assert checks.check_s16(world.dto, tmp_path / "missing.json").passed is False
    world.out_file.write_text(to_json(world.dto).replace("\n", "", 1), encoding="utf-8")
    assert checks.check_s16(world.dto, world.out_file).passed is False


def test_capture_inputs_reads_the_rank_and_extract_checkpoints(world: World) -> None:
    inputs = world.inputs
    assert [p.paper_id for p in inputs.selected] == PIDS
    assert inputs.rich_rank_checkpoint
    assert [p.status for p in inputs.selected][-1] == "unusable"
    assert checks.capture_inputs(world.session, "no-such-topic") is None
    assert world.session.scalars(select(Theme)).first() is not None


# ------------------------------------------------------------- contract change of 2026-11-16


def _fallback_theme(w: World, rank: int, title: str, description: str, basis: str) -> LandscapeDTO:
    themes = [
        t.model_copy(
            update={
                "title": title,
                "description": description,
                "label_source": "fallback",
                "fallback_basis": basis,
            }
        )
        if t.rank == rank
        else t
        for t in w.dto.themes
    ]
    coverage = __import__("copy").deepcopy(w.dto.coverage)
    for entry in coverage["labels"]["themes"]:
        if entry["rank"] == rank:
            entry.update(label_source="fallback", fallback_basis=basis, raw=None)
    return w.dto.model_copy(update={"themes": themes, "coverage": coverage})


def _vocab(dto: LandscapeDTO, rank: int, concepts: list[str], titles: list[str]) -> LandscapeDTO:
    coverage = __import__("copy").deepcopy(dto.coverage)
    for entry in coverage["labels"]["themes"]:
        if entry["rank"] == rank:
            entry["vocabulary"] = {"concepts": concepts, "titles": titles}
    return dto.model_copy(update={"coverage": coverage})


def test_s6_verifies_the_fallback_chain_and_skips_strings_that_are_not_plain(world: World) -> None:
    # Theme 1 has members "Dense retrieval for question answering", "Dense retrieval at scale".
    titles = ["Dense retrieval for question answering", "Dense retrieval at scale"]
    by_title = _fallback_theme(
        world, 1, "Dense retrieval for question answering", titles[0], "top_paper_title"
    )
    assert checks.check_s6(_vocab(by_title, 1, ["dense **retrieval**"], titles)).passed is True
    skipped = _fallback_theme(world, 1, "Dense retrieval at scale", titles[1], "top_paper_title")
    assert (
        checks.check_s6(_vocab(skipped, 1, [], ["(untitled)", titles[1]])).passed is True
    )  # the placeholder is skipped
    number = _fallback_theme(world, 1, "Theme 1", "A group of 2 papers.", "theme_number")
    assert checks.check_s6(_vocab(number, 1, ["<b>x</b>"], ["http://x", "(untitled)"])).passed
    # The same label where a plain title exists is the wrong basis.
    wrong = checks.check_s6(_vocab(number, 1, [], titles))
    assert wrong.passed is False and any(
        "vocabulary gives top_paper_title" in f for f in wrong.failures
    )
    # A concept fallback with a non-plain first concept uses the next plain ones.
    concepts = _fallback_theme(world, 1, "b & c", "b, c", "concepts")
    assert checks.check_s6(_vocab(concepts, 1, ["**a**", "b", "c"], titles)).passed is True
    assert checks.check_s6(_vocab(concepts, 1, ["a", "b", "c"], titles)).passed is False


def test_s4_lists_shown_unsafe_sentences_with_numbers_from_the_sheet(world: World) -> None:
    md = (
        f"{S1_TEXT} Shown with **markup** [arXiv:{PIDS[2]}]. "
        f"It has 4 themes, 17 citations and 1234 more [arXiv:{PIDS[0]}]."
    )
    result = checks.check_s4(world.dto.model_copy(update={"overview_md": md}))
    assert result.passed is True  # a diagnostic, not a verdict
    # 4 is a theme rank, 17 is in the sheet text, 1234 is in neither; markup is S18's.
    assert [u["reasons"] for u in result.details["shown_unsafe_sentences"]] == [
        ["number not in the fact sheet: 1234"]
    ]
    assert result.details["sheet_ids"] == ALLOWED and result.details["sheet_delimited"]


def test_s4_fails_when_the_allowed_ids_differ_from_the_sheets_markers(world: World) -> None:
    reordered = cov(world.dto, ("overview", "allowed_ids"), [ALLOWED[1], ALLOWED[0], *ALLOWED[2:]])
    result = checks.check_s4(reordered)
    assert result.passed is False and "differ from the ids of the markers" in result.failures[0]
    short = cov(world.dto, ("overview", "allowed_ids"), ALLOWED[:3])
    assert checks.check_s4(short).passed is False
    unlisted = cov(world.dto, ("overview", "sheet"), SHEET.replace(f"[arXiv:{PIDS[4]}]", ""))
    assert checks.check_s4(unlisted).passed is False


def test_a_document_without_the_sheet_is_a_contract_failure(world: World) -> None:
    coverage = __import__("copy").deepcopy(world.dto.coverage)
    del coverage["overview"]["sheet"]
    dto = world.dto.model_copy(update={"coverage": coverage})
    result = checks.check_s4(dto)
    assert result.passed is False and result.failures == [checks.MISSING_SHEET]
    numbers = checks.known_numbers(dto)
    assert numbers.contract_failure == checks.MISSING_SHEET
    assert numbers.numbers == {"8", "1", "2", "3", "4"}  # the subset only, flagged
    assert checks.known_numbers(world.dto).contract_failure is None
    assert "17" in checks.known_numbers(world.dto).numbers


# ----------------------------------------------------------------------- S18 and S19


def _theme(dto: LandscapeDTO, rank: int, **update: Any) -> LandscapeDTO:
    themes = [t.model_copy(update=update) if t.rank == rank else t for t in dto.themes]
    return dto.model_copy(update={"themes": themes})


def test_s18_fails_on_markup_in_a_shown_label(world: World) -> None:
    title = checks.check_s18(_theme(world.dto, 1, title="Dense **Retrieval**"))
    assert title.passed is False
    assert title.details["not_plain"] == [
        {"rank": 1, "field": "title", "text": "Dense **Retrieval**", "faults": ["'*'"]}
    ]
    assert checks.check_s6(_theme(world.dto, 1, description="Dense <b>x</b>.")).passed is True
    assert checks.check_s18(_theme(world.dto, 1, description="Dense <b>x</b>.")).passed is False
    clause = _theme(world.dto, 2, distinguishes_from="see https://x.org")
    assert checks.check_s18(clause).details["not_plain"][0]["faults"] == ["://"]
    # A fallback label is held to the rule as well.
    assert checks.check_s18(_theme(world.dto, 4, title="diffusion `model`")).passed is False


def test_s18_fails_on_a_line_break_or_tab_inside_a_shown_sentence(world: World) -> None:
    broken = S2_TEXT.replace("builds on", "builds\non")
    result = checks.check_s18(world.dto.model_copy(update={"overview_md": f"{S1_TEXT} {broken}"}))
    assert result.passed is False and result.details["not_plain"][0]["faults"] == ["'\\n'"]
    tab = S2_TEXT.replace(" on", "\ton")
    assert checks.check_s18(world.dto.model_copy(update={"overview_md": tab})).passed is False
    # Paragraph breaks between sentences are not inside a sentence; markers are removed first.
    ok = world.dto.model_copy(update={"overview_md": f"{S1_TEXT}\n\n{S2_TEXT}"})
    assert checks.check_s18(ok).passed is True
    assert checks.check_s18(ok).details["strings"] == 4 + 4 + 2  # titles, descriptions, sentences


def test_s19_fails_on_a_wrong_usable_flag_or_count(world: World) -> None:
    papers = list(world.dto.papers)
    papers[7] = papers[7].model_copy(update={"usable": True})  # p8's insight is `unusable`
    result = checks.check_s19(world.dto.model_copy(update={"papers": papers}), world.inputs)
    assert result.passed is False
    assert f"{PIDS[7]}: usable True, C3 gives False" in result.failures
    assert any("papers_usable 7, 8 true usable flags" in f for f in result.failures)
    count = cov(world.dto, ("numbers", "papers_usable"), 6)
    assert checks.check_s19(count, world.inputs).passed is False


def test_s19_fails_on_a_missing_extra_or_reordered_paper(world: World) -> None:
    papers = list(world.dto.papers)
    missing = checks.check_s19(world.dto.model_copy(update={"papers": papers[:-1]}), world.inputs)
    assert missing.passed is False and f"[{PIDS[7]!r}]" in missing.failures[0]
    swapped = [papers[1], papers[0], *papers[2:]]
    reordered = checks.check_s19(world.dto.model_copy(update={"papers": swapped}), world.inputs)
    assert reordered.passed is False and "rank order" in reordered.failures[0]
    extra = papers[0].model_copy(update={"paper_id": "2401.99999"})
    added = world.dto.model_copy(update={"papers": [*papers, extra]})
    assert any("not selected" in f for f in checks.check_s19(added, world.inputs).failures)


def test_s8_excludes_a_limitation_without_a_span_and_shows_the_smallest_span(world: World) -> None:
    span = world.session.get(EvidenceSpan, world.span_ids[(3, 0)])
    assert span is not None
    world.session.add(
        EvidenceSpan(
            insight_id=span.insight_id,
            field=span.field,
            quote=span.quote,
            source=span.source,
            char_start=span.char_start,
            char_end=span.char_end,
            match_score=1.0,
        )
    )
    world.session.commit()
    assert checks.check_s8(world.dto, world.session, world.inputs, FakeEncoder()).passed is True
    later = max(s.id for s in world.session.scalars(select(EvidenceSpan)))
    member = world.dto.open_problems[2].members[0].model_copy(update={"evidence_span_id": later})
    problem = OpenProblemDTO(
        rank=3, text=member.text, representative=member, frequency=1, members=[member]
    )
    result = checks.check_s8(
        _with_problem(world, problem, 2), world.session, world.inputs, FakeEncoder()
    )
    assert result.passed is False and any("replay" in f for f in result.failures)
    blank = world.session.get(EvidenceSpan, world.span_ids[(1, 0)])
    assert blank is not None
    blank.quote = "   "
    world.session.commit()
    result = checks.check_s8(world.dto, world.session, world.inputs, FakeEncoder())
    assert result.details["limitations_without_span"] == 1
    assert any("is shown" in f for f in result.failures)


def test_s9_checks_the_declared_order_of_new_concepts(world: World) -> None:
    t = list(world.dto.timeline)
    t[2] = t[2].model_copy(update={"new_concepts": list(reversed(t[2].new_concepts))})
    result = checks.check_s9(
        world.dto.model_copy(update={"timeline": t}), world.session, world.inputs
    )
    assert result.passed is False and any("declared order" in f for f in result.failures)


def test_s10_reads_the_unsafe_count_statuses_and_retried_from_the_ledger(world: World) -> None:
    from app.storage.models import LLMCall, LLMCallStatus

    kw: dict[str, Any] = {"landscape_model": "claude-haiku-5-5", "topic_text": "toy topic"}
    replies = world.dto.coverage["overview"]["replies"]
    missing = __import__("copy").deepcopy(replies)
    del missing[0]["stripped_unsafe"]
    result = checks.check_s10(
        cov(world.dto, ("overview", "replies"), missing), world.session, world.inputs, **kw
    )
    assert any("stripped_unsafe None, 0" in f for f in result.failures)
    odd = __import__("copy").deepcopy(replies)
    odd[0]["sentences"][1]["status"] = "stripped_odd"
    result = checks.check_s10(
        cov(world.dto, ("overview", "replies"), odd), world.session, world.inputs, **kw
    )
    assert any("unknown sentence statuses" in f for f in result.failures)
    # An unusable retry leaves no record, but its request is in the ledger: retried is True.
    world.session.add(
        LLMCall(
            job_id=__import__("uuid").UUID(world.job_id),
            purpose="label_retry",
            model="claude-haiku-5-5",
            prompt_version="label_v1",
            attempt=1,
            status=LLMCallStatus.REFUSED,
            cost_usd=0.0,
            cost_inr=0.0,
        )
    )
    world.session.commit()
    stated = cov(world.dto, ("llm", "requests"), 3)
    assert checks.check_s10(stated, world.session, world.inputs, **kw).passed is False
    retried = cov(stated, ("labels", "retried"), True)
    result = checks.check_s10(retried, world.session, world.inputs, **kw)
    assert result.passed is True, result.failures
