"""`make landscape` (A54): the script builds through the stage and prints what it stored."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from scripts.landscape import PROBLEM_WIDTH, TITLE_WIDTH, _cut, render, run
from sqlalchemy.orm import Session

from app.landscape.dto import LandscapeDTO, to_json
from app.pipeline.landscape import (
    InsufficientCoverage,
    LandscapeNotReady,
    build_landscape,
)
from tests.test_pipeline_landscape import (
    Provider,
    embedder,
    factory,
    good,
    refuse,
    seed,
    settings,
    world,
)


async def cli(session: Session, tmp_path: Path, answer=good, *, force: bool = False):  # type: ignore[no-untyped-def]
    provider = Provider(answer)
    text, path = await run(
        "rag",
        session,
        force=force,
        settings=settings(tmp_path),
        make_client=factory(provider),
        embedder=embedder(),
    )
    return text, path, provider


async def test_the_script_writes_the_document_and_reports_it(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    text, path, provider = await cli(db_session, tmp_path)

    assert path == tmp_path / "data" / "out" / "rag.json"
    document = LandscapeDTO.model_validate_json(path.read_text(encoding="utf-8"))
    assert to_json(document) == path.read_text(encoding="utf-8")
    assert provider.requests  # the two sections were asked

    assert "topic 'rag'" in text and "version 1" in text and "built" in text
    assert f"themes: {document.clustering.k} " in text
    for theme in document.themes:
        assert theme.title in text
    assert document.coverage["statement"] in text
    assert f"requests sent: {len(provider.requests)}" in text
    assert f"wrote {path}" in text
    assert f"open problems: {len(document.open_problems)}" in text
    assert "warning:" not in text  # model labels and a model overview: nothing to warn of


async def test_a_second_run_reuses_and_force_rebuilds(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    await cli(db_session, tmp_path)

    text, _, provider = await cli(db_session, tmp_path)
    assert provider.requests == []
    assert "reused (no requests sent)" in text and "version 1" in text
    assert "requests sent: 0" in text

    text, _, provider = await cli(db_session, tmp_path, force=True)
    assert provider.requests and "version 2" in text and "reused" not in text


async def test_fallbacks_are_reported_as_warnings(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    text, path, _ = await cli(db_session, tmp_path, refuse)
    document = LandscapeDTO.model_validate_json(path.read_text(encoding="utf-8"))
    assert document.overview_source == "template"
    assert "theme labels are deterministic fallbacks" in text
    assert "warning: the overview is the deterministic template" in text
    assert "fb:" in text  # the fallback basis is shown in the theme table


async def test_typed_errors_reach_the_caller_and_write_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    seed(db_session)  # extracted, but no graph build
    with pytest.raises(LandscapeNotReady):
        await cli(db_session, tmp_path)
    assert not (tmp_path / "data" / "out").exists()


async def test_too_few_usable_papers_is_a_typed_error(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path, usable=3)
    with pytest.raises(InsufficientCoverage) as caught:
        await cli(db_session, tmp_path)
    assert (caught.value.usable, caught.value.minimum) == (3, 6)


async def test_long_titles_and_problems_are_cut_for_the_terminal_only(
    db_session: Session, tmp_path: Path
) -> None:
    world(db_session, tmp_path)
    report = await build_landscape(
        "rag",
        db_session,
        settings=settings(tmp_path),
        make_client=factory(Provider(good)),
        embedder=embedder(),
    )
    long_title = "Dense " + "retrieval " * 12 + "end"
    long_problem = "Slow\x1b[31m on\tlong inputs " + "and more " * 20 + "end"
    theme = report.dto.themes[0].model_copy(update={"title": long_title})
    member = report.dto.open_problems[0].representative.model_copy(update={"text": long_problem})
    problem = report.dto.open_problems[0].model_copy(
        update={"text": long_problem, "representative": member, "members": [member]}
    )
    dto = report.dto.model_copy(
        update={
            "themes": [theme, *report.dto.themes[1:]],
            "open_problems": [problem, *report.dto.open_problems[1:]],
        }
    )
    text = render(replace(report, dto=dto))

    assert long_title not in text and long_title[: TITLE_WIDTH - 1].rstrip() + "…" in text
    assert long_problem not in text and "\x1b" not in text and "\t" not in text
    (line,) = [x for x in text.splitlines() if x.startswith("  1. (")]
    assert line.endswith("…") and len(line) <= PROBLEM_WIDTH + 20
    # Display only: the document handed to `render` still holds the full text.
    assert dto.themes[0].title == long_title and dto.open_problems[0].text == long_problem


def test_cut_keeps_short_text_and_blanks_control_characters() -> None:
    assert _cut("short title", 60) == "short title"
    assert _cut("a\x07b\nc", 60) == "a b c"
    assert _cut("x" * 61, 60) == "x" * 59 + "…"


async def test_a_reused_fallback_landscape_still_warns(db_session: Session, tmp_path: Path) -> None:
    world(db_session, tmp_path)
    first, _, _ = await cli(db_session, tmp_path, refuse)
    again, _, provider = await cli(db_session, tmp_path, refuse)
    assert provider.requests == [] and "reused" in again
    warnings = [x for x in first.splitlines() if x.startswith("warning:")]
    assert warnings and warnings == [x for x in again.splitlines() if x.startswith("warning:")]
    assert "fb:concepts" in again or "fb:top_paper_title" in again or "fb:theme_number" in again
