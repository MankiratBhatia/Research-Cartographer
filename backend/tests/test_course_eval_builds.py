"""Real builds through CC1 (`build_course`, reached only by `eval.course_builds`) from the
evaluator's own fixtures: a seeded database world and library, outline and lesson files at
the places contract C17 (a) declares (protocol D-10). No model request leaves the process:
builds use no client, the refusing stand-in, a fault provider or scripted replies. The
embedder is the application's `Embedder` over the evaluator's hashing backend.

Checked here on real builds: CS1-CS11, CS18 and RC1-RC5 (document checks), CS12 (two copies
of one snapshot), CS13 (re-run), CS14 (reload), CS15 (fatal error while writing and while
checking) and CS17 (a shared library lesson in two courses)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from eval import course_builds as B
from eval import course_checks as C
from eval.course_encoder import (
    ConceptEntry,
    FileEncoder,
    PaperSpec,
    hash_embedder,
    output_path,
    seed_world,
)
from eval.course_providers import (
    CourseRequestLog,
    FaultProvider,
    fault_factory,
    logging_factory,
    refusing_factory,
)
from eval.course_snapshot import Facts, db_state, load_facts, tree_state
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.storage.db import make_engine
from tests.course_eval_build_world import (
    NOW,
    P_A,
    P_B,
    P_REF,
    PAPERS,
    SLUG,
    build_world,
    library_lesson,
)

EMBEDDER = hash_embedder()


def _settings(url: str, data_dir: Path) -> Settings:
    # A build with a client prices its worst case in INR (the per-job cap); nothing is spent
    # here (refusing, fault and scripted providers only), so any rate will do.
    return Settings(database_url=url, data_dir=data_dir, usd_to_inr=85.0)


def _build(
    session: Session, url: str, data_dir: Path, factory: Any = None, topic: str = SLUG
) -> B.BuildOutcome:
    return B.run_build(
        B.bind_stage(),
        topic,
        session,
        settings=_settings(url, data_dir),
        client_factory=factory,
        embedder=EMBEDDER,
        now=NOW,
    )


def _bundle(facts: Facts, outcome: B.BuildOutcome, data_dir: Path) -> C.CourseBundle:
    current = facts.current_course()
    assert current is not None
    return C.bundle_from_facts(
        current["document"],
        facts,
        extra_log=outcome.log,
        library_files=C.library_lesson_files(data_dir),
    )


def _verdicts(results: list[C.CheckResult]) -> dict[str, str]:
    return {r.id: r.verdict for r in results}


def test_development_build_passes_every_document_check(db_engine: Engine, tmp_path: Path) -> None:
    url = str(db_engine.url)
    with Session(db_engine) as session:
        world = build_world(session, tmp_path)
        outcome = _build(session, url, world.data_dir)
        assert outcome.error is None, outcome.error
        facts = load_facts(session, SLUG, data_dir=world.data_dir)
        results = C.run_document_checks(_bundle(facts, outcome, world.data_dir), embedder=EMBEDDER)
        failures = {r.id: r.failures for r in results if r.verdict == "fail"}
        assert failures == {}
        verdicts = _verdicts(results)
        assert verdicts.pop("RC4") == "not measured"
        assert set(verdicts.values()) == {"pass"}
        cs7 = next(r for r in results if r.id == "CS7")
        assert cs7.counts["rankings_recomputed"] == 1  # the bm25 block, recomputed (C17 (g))
        reload = B.cs14_reload(output_path(world.data_dir, SLUG), facts)
        assert reload.passed, reload.failures
        before = db_state(session)
        second = _build(session, url, world.data_dir)
        rerun = B.cs13_rerun(before, db_state(session), outcome, second)
        assert rerun.passed, rerun.failures


def test_cs12_two_copies_of_one_snapshot(db_engine: Engine, tmp_path: Path) -> None:
    url = str(db_engine.url)
    with Session(db_engine) as session:
        world = build_world(session, tmp_path / "a")
    copy_db = tmp_path / "b.db"
    shutil.copyfile(db_engine.url.database or "", copy_db)
    copy_data = tmp_path / "b" / "data"
    shutil.copytree(world.data_dir, copy_data)
    facts: list[Facts] = []
    for engine, data in (
        (db_engine, world.data_dir),
        (make_engine(f"sqlite:///{copy_db}"), copy_data),
    ):
        with Session(engine) as session:
            outcome = _build(session, str(engine.url), data)
            assert outcome.error is None, outcome.error
            facts.append(load_facts(session, SLUG, data_dir=data))
    result = B.cs12_determinism(facts[0], facts[1])
    assert result.passed, result.failures
    assert not result.notes  # the stored version_hash equals the evaluator's (5.9)
    del url


def test_cs15_fatal_error_while_writing_and_while_checking(
    db_engine: Engine, tmp_path: Path
) -> None:
    url = str(db_engine.url)
    with Session(db_engine) as session:
        world = build_world(session, tmp_path)
        # A lesson with no file: a build with a client asks the writer for it (the previous
        # version is built with the refusing stand-in, so that lesson is unwritten).
        world.encoder.outline(
            SLUG,
            {"p02": ["library/retrieval"], "p04": [f"{SLUG}/intro"], "p05": [f"{SLUG}/later"]},
        )
        first = _build(session, url, world.data_dir, refusing_factory())
        assert first.error is None, first.error
        for where, purpose in (("lesson writing", "lesson"), ("checking", "check")):
            provider = FaultProvider(fatal=[purpose])
            before = db_state(session)
            outcome = _build(session, url, world.data_dir, fault_factory(provider))
            result = B.cs15_transaction(before, db_state(session), outcome, where=where)
            assert purpose in provider.seen, (where, provider.seen)
            assert result.passed, (where, result.failures, outcome.error)


def test_cs17_shared_library_lesson_in_two_courses(db_engine: Engine, tmp_path: Path) -> None:
    url = str(db_engine.url)
    second_slug = "dense-search"
    log = CourseRequestLog()
    factory = logging_factory(refusing_factory(), log)
    with Session(db_engine) as session:
        world = build_world(session, tmp_path)
        first = _build(session, url, world.data_dir, factory)
        assert first.error is None, first.error
        seed_world(session, second_slug, [p for p in PAPERS if p.id != P_REF])
        world.encoder.outline(second_slug, {"p02": ["library/retrieval"]})
        mark = log.mark()
        second = _build(session, url, world.data_dir, factory, topic=second_slug)
        assert second.error is None, second.error
        facts = load_facts(session, second_slug, data_dir=world.data_dir)
        first_doc = load_facts(session, SLUG, data_dir=world.data_dir).current_course()
        second_doc = facts.current_course()
        assert first_doc is not None and second_doc is not None
        result = B.cs17_library_reuse(
            first_doc["document"],
            second_doc["document"],
            facts,
            [e.subject_key for e in log.since(mark)],
        )
        assert result.passed, result.failures
        assert result.counts == {"shared_library_lessons": 1}
        assert any(e.subject_key == "check:library/retrieval" for e in log.since(0)[:mark])


def test_seeded_world_is_the_declared_shape(db_engine: Engine, tmp_path: Path) -> None:
    with Session(db_engine) as session:
        world = build_world(session, tmp_path)
        facts = load_facts(session, SLUG, data_dir=world.data_dir)
    assert facts.map_paper_ids == [P_A, P_B]
    assert facts.allow_listed_papers == {P_REF}
    assert [facts.passages[i].text for i in world.seeded.passage_ids[P_A]] == list(
        next(p for p in PAPERS if p.id == P_A).passages
    )
    assert isinstance(PAPERS[0], PaperSpec)


# ------------------------------------------------------------- the encoder (C17 (a)-(e))


def test_encoder_paths_and_lesson_file_problems(tmp_path: Path) -> None:
    from eval import course_encoder as E

    data = tmp_path / "data"
    assert E.lesson_path(data, "library/retrieval") == data / "curriculum/lessons/retrieval.yaml"
    assert E.lesson_path(data, f"{SLUG}/intro") == data / f"courses/{SLUG}/lessons/intro.yaml"
    assert E.outline_path(data, SLUG) == data / f"courses/{SLUG}/outline.yaml"
    assert E.output_path(data, SLUG) == data / f"out/{SLUG}.course2.json"
    good = {
        "key": f"{SLUG}/intro",
        "title": "A lesson",
        "writer": "development session",
        "blocks": [
            {
                "id": "b1",
                "layer": "core",
                "label": "teaching",
                "kind": "prose",
                "sentences": ["One sentence."],
            }
        ],
    }
    assert E.lesson_file_problems(good, f"{SLUG}/intro") == []
    cases: list[tuple[dict[str, Any], str]] = [
        ({**good, "extra": 1}, "unknown keys"),
        ({**good, "writer": "someone"}, "writer"),
        ({**good, "title": "Use **bold**"}, "title"),
        ({**good, "blocks": []}, "no blocks"),
        ({**good, "blocks": [{**good["blocks"][0], "label": "about", "kind": "steps"}]}, "label"),
        ({**good, "blocks": [{**good["blocks"][0], "kind": "banner"}]}, "unknown kind"),
        ({**good, "blocks": [{**good["blocks"][0], "sentences": []}]}, "missing sentences"),
        ({**good, "blocks": [good["blocks"][0], good["blocks"][0]]}, "repeat"),
        (
            {
                **good,
                "blocks": [
                    {
                        "id": "r1",
                        "layer": "core",
                        "label": "research",
                        "kind": "research",
                        "paper_id": P_A,
                        "char_start": 0,
                        "char_end": 4,
                        "quote": "Dense",
                        "sentences": ["x"],
                    }
                ],
            },
            "either passage_id or abstract",
        ),
    ]
    for document, expected in cases:
        problems = E.lesson_file_problems(document, f"{SLUG}/intro")
        assert any(expected in p for p in problems), (expected, problems)
    assert any("is not" in p for p in E.lesson_file_problems(good, f"{SLUG}/other"))


def test_writer_block_carries_every_declared_field() -> None:
    from eval import course_encoder as E

    block = E.writer_block(
        kind="research",
        layer="core",
        label="research",
        source=E.research_source(12),
        quote="Q.",
        sentences=["Q."],
    )
    assert list(block) == list(E.WRITER_FIELDS)
    assert block["header"] == [] and block["question"] is None and block["source"] == "p12"
    assert E.research_source(abstract_of=P_B) == f"a:{P_B}"
    try:
        E.writer_block(widget="cosine-playground")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("widget is not a lesson_v1 field")


def test_scripted_replies_land_where_the_fixture_provider_reads(tmp_path: Path) -> None:
    import asyncio
    import json as _json

    from eval import course_encoder as E
    from eval.course_providers import ScriptedOrRefusing

    from app.llm.types import LLMRequest

    encoder = E.FileEncoder(tmp_path / "data", tmp_path / "fixtures")
    encoder.checker_reply(f"{SLUG}/intro", E.check_reply([(1, "no_relevant_passage", None, None)]))
    provider = ScriptedOrRefusing(tmp_path / "fixtures")

    def request(key: str) -> LLMRequest:
        return LLMRequest(
            purpose="check",
            prompt_version="check_v1",
            model="m",
            system="",
            user="",
            schema={},
            max_tokens=1,
            effort="low",
            fixture_key=key,
        )

    reply = asyncio.run(provider.send(request(f"check:{SLUG}/intro")))
    assert _json.loads(reply.text)["sentences"][0]["sentence"] == 1
    refused = asyncio.run(provider.send(request(f"check:{SLUG}/other")))
    assert refused.stop_reason == "refusal"
    assert provider.refused == [f"check:check:{SLUG}/other"]


# ----------------------------------------------------------------------------- C18

P_QUOTED = "2005.00005"
GREEK = ("alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa")
GREEK_MORE = ("lambda", "mu", "nu")
QUOTED_SENTENCES = tuple(f"Finding {w} holds for the whole corpus." for w in GREEK + GREEK_MORE)
QUOTED_PAPER = PaperSpec(
    P_QUOTED,
    "Thirteen Findings on One Corpus",
    "Thirteen findings.",
    ("Barbara Liskov",),
    passages=QUOTED_SENTENCES,
    in_map=False,
)
CAP_CONCEPTS = ("retrieval", "ranking", "reranking", "fusion", "chunking")


def _quoting_block(index: int, passage_id: int) -> dict[str, Any]:
    quote = QUOTED_SENTENCES[index]
    return {
        "id": f"q{index}",
        "layer": "core",
        "label": "research",
        "kind": "research",
        "paper_id": P_QUOTED,
        "passage_id": passage_id,
        "char_start": 0,
        "char_end": len(quote),
        "quote": quote,
        "sentences": [quote],
    }


def _library_quote_world(session: Session, root: Path, quotes: int) -> Path:
    """Five library lessons quoting one paper `quotes` times in all (3, 3, 3, 3 and the rest;
    each within the 3-per-lesson cap), a topic lesson that quotes nothing, and an outline
    placing them all. The paper is outside the map (a library lesson's course papers are the
    papers it cites: contract 5.4)."""
    data_dir = root / "data"
    data_dir.mkdir(parents=True)
    seeded = seed_world(session, SLUG, PAPERS + (QUOTED_PAPER,))
    encoder = FileEncoder(data_dir, root / "fixtures")
    encoder.library([ConceptEntry(slug, slug.title(), "foundation", 1) for slug in CAP_CONCEPTS])
    encoder.references([P_REF])
    passages = seeded.passage_ids[P_QUOTED]
    for n, slug in enumerate(CAP_CONCEPTS):
        indexes = [i for i in range(3 * n, 3 * n + 3) if i < quotes]
        encoder.lesson_file(
            f"library/{slug}",
            slug.title(),
            [*library_lesson(), *(_quoting_block(i, passages[i]) for i in indexes)],
            concept_ids=[slug],
        )
    encoder.lesson_file(
        f"{SLUG}/intro",
        "How retrieval feeds an answer",
        library_lesson(),
        concept_ids=["retrieval"],
    )
    encoder.outline(
        SLUG,
        {"p02": [f"library/{slug}" for slug in CAP_CONCEPTS], "p04": [f"{SLUG}/intro"]},
    )
    return data_dir


@pytest.mark.parametrize("with_client", [False, True])
def test_c18_library_lessons_over_the_course_cap_are_refused(
    db_engine: Engine, tmp_path: Path, with_client: bool
) -> None:
    """C18 (D-13): 13 full-text quotes of one paper across the library lessons a course uses
    (none over the per-lesson cap) refuse the course with `LibraryQuoteCap`: nothing of the
    course stored, no file; no job without a client, one failed job with one."""
    url = str(db_engine.url)
    log = CourseRequestLog()
    with Session(db_engine) as session:
        data_dir = _library_quote_world(session, tmp_path, 13)
        before, files_before = db_state(session), tree_state(data_dir)
        factory = logging_factory(refusing_factory(), log) if with_client else None
        outcome = _build(session, url, data_dir, factory)
        result = B.c18_library_quote_cap(
            outcome,
            before,
            db_state(session),
            files_before,
            tree_state(data_dir),
            with_client=with_client,
            new_purposes=[e.purpose for e in log.entries],
        )
    assert result.passed, (result.failures, outcome.error)


def test_c18_twelve_library_quotes_of_one_paper_build(db_engine: Engine, tmp_path: Path) -> None:
    """The boundary: 12 quotes of one paper across the library lessons is within the cap, so
    the same world with one quote fewer builds, and the evaluator's per-paper count (CS4's
    contract 5.2 diagnostic, which counts library lessons too) records no excess."""
    url = str(db_engine.url)
    with Session(db_engine) as session:
        data_dir = _library_quote_world(session, tmp_path, 12)
        outcome = _build(session, url, data_dir)
        assert outcome.error is None, outcome.error
        facts = load_facts(session, SLUG, data_dir=data_dir)
        cs4 = next(
            r
            for r in C.run_document_checks(_bundle(facts, outcome, data_dir), embedder=EMBEDDER)
            if r.id == "CS4"
        )
    shown = [
        b
        for k, lesson in _bundle(facts, outcome, data_dir).lessons.items()
        if k.startswith("library/")
        for b in lesson.get("blocks", [])
        if b.get("kind") == "research" and b.get("paper_id") == P_QUOTED
    ]
    assert len(shown) == 12, len(shown)  # every library quote kept: none dropped by the cap
    assert cs4.counts.get("contract_5_2_diagnostics") == 0, cs4.notes
