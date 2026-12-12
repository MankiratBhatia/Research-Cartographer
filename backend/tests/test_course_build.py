"""Learning step A4.4: the course stage (`app.pipeline.course_build`) on a migrated database.

The world is the A4.3 synthetic course (`tests/data/learn_a4/`, `tests/learn_a4_world.py`)
stored for real: topic `rag` with a current complete landscape over P1 and P2, the papers'
authors, insights and full-text passages (with the world's passage and source ids), P1's
OpenAlex and licence record, and the survey P3 on the reference allow-list. The files are
copied into a temporary `data_dir` laid out as the stage reads them. The embedder is the real
`Embedder` over a backend that hashes BM25 tokens (the world's `FakeEncoder`). No model, no
network, no job.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.learn.assemble import canonical_bytes, lesson_bytes
from app.learn.blocks import LessonDocument
from app.ml.bm25 import tokenize
from app.ml.embedder import Embedder
from app.pipeline import course_build
from app.pipeline.course_build import (
    CourseBuildError,
    CourseNotReady,
    CourseReloadMismatch,
    InvalidLessonFile,
    InvalidLibrary,
    InvalidOutline,
    InvalidReferenceList,
    LessonDrift,
    LibraryQuoteCap,
    NoCoursePapers,
    NoLandscape,
    NoOutline,
    ReservedTopicSlug,
    build_course,
    course_file_object,
    load_course_v2,
)
from app.storage.models import (
    Author,
    ClaimSupport,
    Course,
    Insight,
    InsightStatus,
    Job,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    Lesson,
    LessonClaim,
    LLMCall,
    Paper,
    PaperAuthor,
    PaperExternal,
    PaperRole,
    Passage,
    PassageKind,
    ReviewVerdict,
    Source,
    SourceKind,
    SupportMethod,
    SupportVerdict,
    Topic,
)
from app.storage.repositories import ClaimRecord, CourseRepository, LessonRepository, SupportRecord
from tests import learn_a4_world as world

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
DIM = world.DIM


class TokenBackend:
    """The world's `FakeEncoder` as an embedder backend: counts of hashed BM25 tokens (the
    `Embedder` normalises them)."""

    def __init__(self) -> None:
        self.calls = 0

    @property
    def dim(self) -> int:
        return DIM

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        self.calls += 1
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in tokenize(text):
                h = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
                out[row, h % DIM] += 1.0
        return out

    def count_truncated(self, texts: list[str]) -> int:
        return sum(1 for t in texts if len(t) > 150)


def embedder() -> Embedder:
    return Embedder("fake-a4", backend=TokenBackend())


# --------------------------------------------------------------------------------- world
def _add_paper(session: Session, facts: Any, published: date) -> None:
    session.add(
        Paper(
            id=facts.paper_id,
            title=facts.title,
            abstract=facts.abstract or "",
            categories=[],
            title_norm=facts.title.lower(),
            published_at=datetime(published.year, published.month, published.day, tzinfo=UTC),
            updated_at=datetime(2026, 12, 6, 9, 0, tzinfo=UTC),  # the world's arXiv fetch date
        )
    )


def _add_authors(session: Session) -> None:
    n = 0
    for facts in world.PAPERS.values():
        for pos, name in enumerate(facts.authors):
            n += 1
            author = Author(name=name, name_norm=name.lower())
            session.add(author)
            session.flush()
            session.add(PaperAuthor(paper_id=facts.paper_id, author_id=author.id, position=pos))


def _add_insight(session: Session, paper_id: str, method: str, datasets: list[str]) -> None:
    session.add(
        Insight(
            paper_id=paper_id,
            prompt_version="extract_v3",
            model="claude-haiku-5-5",
            source_hash="h",
            status=InsightStatus.OK,
            method_name=method,
            datasets=datasets,
        )
    )


def _add_sources(session: Session) -> None:
    by_source: dict[int, list[tuple[int, str, str]]] = {}
    for pid, (paper, source, text) in world.PASSAGE_TEXTS.items():
        by_source.setdefault(source, []).append((pid, paper, text))
    for source_id, rows in sorted(by_source.items()):
        rows.sort()
        text = "\n\n".join(t for _, _, t in rows)
        session.add(
            Source(
                id=source_id,
                kind=SourceKind.ARXIV_HTML,
                paper_id=rows[0][1],
                url=f"https://arxiv.org/html/{rows[0][1]}v1",
                version_label="v1",
                licence="http://creativecommons.org/licenses/by/4.0/",
                title=world.PAPERS[rows[0][1]].title,
                text=text,
                sha256=hashlib.sha256(text.encode()).hexdigest(),
                parser_version="latexml_v1",
                fetched_at=NOW,
            )
        )
        session.flush()
        offset = 0
        for idx, (pid, _, ptext) in enumerate(rows):
            session.add(
                Passage(
                    id=pid,
                    source_id=source_id,
                    idx=idx,
                    section_path="1 Introduction",
                    kind=PassageKind.PARAGRAPH,
                    text=ptext,
                    char_start=offset,
                    char_end=offset + len(ptext),
                )
            )
            offset += len(ptext) + 2
    session.flush()


def _add_landscape(session: Session, topic: Topic, papers: list[str], version: int = 1) -> None:
    session.execute(
        update(Landscape).where(Landscape.topic_id == topic.id).values(is_current=False)
    )
    row = Landscape(
        topic_id=topic.id,
        version=version,
        status=LandscapeStatus.COMPLETE,
        is_current=True,
        generated_at=NOW,
    )
    session.add(row)
    session.flush()
    for rank, pid in enumerate(papers, start=1):
        session.add(
            LandscapePaper(
                landscape_id=row.id,
                paper_id=pid,
                rank=rank,
                final_score=1.0,
                score_breakdown={},
                role=PaperRole.CORE,
            )
        )
    session.flush()


def seed(session: Session) -> None:
    published = {
        world.P1: date(2024, 1, 2),
        world.P2: date(2024, 1, 3),
        world.P3: date(2023, 12, 18),
        world.P4: date(2024, 1, 4),
    }
    for pid, facts in world.PAPERS.items():
        _add_paper(session, facts, published[pid])
    session.flush()
    _add_authors(session)
    _add_insight(session, world.P1, "Passage Ranker", ["OpenQA Bench"])
    _add_insight(session, world.P2, "late chunking", ["ChunkSet"])
    _add_insight(session, world.P4, "AngleNet", [])
    _add_sources(session)
    session.add(
        PaperExternal(
            paper_id=world.P1,
            openalex_id="W123",
            cited_by_count=42,
            arxiv_licence="http://creativecommons.org/licenses/by/4.0/",
            openalex_fetched_at=datetime(2026, 12, 6, tzinfo=UTC),
            licence_fetched_at=datetime(2026, 12, 6, tzinfo=UTC),
        )
    )
    rag = Topic(slug="rag", raw_query="RAG", expanded_queries=["rag"])
    session.add(rag)
    session.flush()
    _add_landscape(session, rag, [world.P1, world.P2])
    session.commit()


def write_files(data: Path, *, allow: bool = True) -> None:
    src = world.DATA
    (data / "curriculum" / "lessons").mkdir(parents=True, exist_ok=True)
    (data / "courses" / "rag" / "lessons").mkdir(parents=True, exist_ok=True)
    shutil.copy(src / "concepts.yaml", data / "curriculum" / "concepts.yaml")
    for f in (src / "lessons" / "library").iterdir():
        shutil.copy(f, data / "curriculum" / "lessons" / f.name)
    for f in (src / "lessons" / "rag").iterdir():
        shutil.copy(f, data / "courses" / "rag" / "lessons" / f.name)
    shutil.copy(src / "outline.yaml", data / "courses" / "rag" / "outline.yaml")
    if allow:
        (data / "reference_sources.yaml").write_text(
            yaml.safe_dump({"arxiv": [{"arxiv_id": world.P3, "reviewed": True}]}),
            encoding="utf-8",
        )


def settings_for(engine: Engine, data: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=engine.url.render_as_string(hide_password=False),
        data_dir=data,
    )


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data"
    write_files(folder)
    return folder


@pytest.fixture
def stored(db_session: Session, data: Path) -> Session:
    seed(db_session)
    return db_session


def run(
    session: Session, engine: Engine, data: Path, topic: str = "rag", **kwargs: Any
) -> course_build.CourseBuildReport:
    params: dict[str, Any] = {"client_factory": None, "embedder": embedder(), "now": NOW}
    params.update(kwargs)
    return build_course(topic, session, settings=settings_for(engine, data), **params)


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def footprint(session: Session) -> tuple[int, ...]:
    return tuple(
        count(session, m) for m in (Course, Lesson, LessonClaim, ClaimSupport, Job, LLMCall)
    )


def out_path(data: Path, slug: str = "rag") -> Path:
    return data / "out" / f"{slug}.course2.json"


# ------------------------------------------------------------------------- the stage
def test_the_synthetic_course_is_built_stored_and_written(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    report = run(stored, db_engine, data)

    assert not report.reused and report.version == 1 and report.requests == {}
    keys = ["library/vectors", "rag/intro", "library/bm25", "rag/chunking", "rag/metrics"]
    assert list(report.lessons) == keys
    assert report.lessons_stored == keys and report.lessons_reused == []
    assert report.reference_papers == [world.P3] and report.reference_missing == []
    assert report.long_passages == 2  # passages 101 and 201 are over the fake limit
    doc = report.document
    assert doc.format == 2 and doc.topic == "rag" and doc.version_hash
    assert [p.part for p in doc.outline][:1] == ["p01"] and len(doc.outline) == 14
    assert doc.coverage.part_gaps == 11 and doc.coverage.checker is None
    assert doc.coverage.writers == ["development session"]
    # Every lesson is development-session written, nothing checked (A4-4).
    for lesson in report.lessons.values():
        assert lesson.written and lesson.writer == "development session"
        assert lesson.support_state in ("not_checked", "none")
        assert lesson.footer.referenced_share is None
    # No job, no request.
    assert count(stored, Job) == 0 and count(stored, LLMCall) == 0
    row = stored.scalar(select(Course))
    assert row is not None and row.format == 2 and row.is_current and row.version == 1
    assert row.primer_sha256 is None and row.primer_reviewed is None
    assert row.document["version_hash"] == doc.version_hash


def test_the_stage_reproduces_the_a4_3_sequence_documents(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """The stored world gives the same lesson documents as the A4.3 stand-in for this stage
    (`learn_a4_world.build_course`), whose retrieval scope differs only in its candidates."""
    report = run(stored, db_engine, data)
    _, docs, _ = world.build_course()
    for key, doc in docs.items():
        assert lesson_bytes(report.lessons[key]) == lesson_bytes(doc), key


def test_reload_and_file_equal_the_course_built(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """CC6 / CS14: the rows reload to the document built; the file equals that reload."""
    report = run(stored, db_engine, data)
    stored.expire_all()

    loaded = load_course_v2(stored, "rag")
    assert loaded is not None
    assert canonical_bytes(loaded.document, loaded.lessons) == canonical_bytes(
        report.document, report.lessons
    )
    assert report.out_path == out_path(data)
    on_disk = json.loads(out_path(data).read_text(encoding="utf-8"))
    assert on_disk == course_file_object(loaded)
    assert not out_path(data).with_name("rag.course2.json.partial").exists()


def test_claim_and_support_rows_follow_the_document(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    report = run(stored, db_engine, data)
    shown = sum(len(b.sentences) for d in report.lessons.values() for b in d.blocks)
    assert count(stored, LessonClaim) == shown

    intro = stored.scalar(select(Lesson).where(Lesson.key == "rag/intro"))
    assert intro is not None
    by_label: dict[str, list[LessonClaim]] = {}
    for claim in intro.claims:
        by_label.setdefault(claim.label.value, []).append(claim)
    research = by_label["research"]
    assert [(s.method, s.passage_id, s.verdict) for c in research for s in c.supports] == [
        (SupportMethod.SPAN, 101, None)
    ]
    assert all(
        [(s.method, s.passage_id) for s in c.supports] == [(SupportMethod.METADATA, None)]
        for c in by_label["metadata"]
    )
    # Teaching·standard and About sentences store no support record (D-4).
    assert all(c.supports == [] for c in by_label["teaching"] + by_label["about"])
    chunking = stored.scalar(select(Lesson).where(Lesson.key == "rag/chunking"))
    assert chunking is not None
    abstract_quote = [c for c in chunking.claims if c.label.value == "research"]
    assert [(s.method, s.passage_id) for c in abstract_quote for s in c.supports] == [
        (SupportMethod.SPAN, None)
    ]
    examples = [c for c in chunking.claims if c.label.value == "example"]
    assert examples and all(
        [s.method for s in c.supports] == [SupportMethod.COMPUTED] for c in examples
    )
    gaps = [c for c in chunking.claims if c.label.value == "gap"]
    assert len(gaps) == 1 and gaps[0].supports == []
    assert (
        stored.scalar(
            select(func.count())
            .select_from(ClaimSupport)
            .where(ClaimSupport.method == SupportMethod.MODEL_CHECK)
        )
        == 0
    )
    # Lessons: library lessons have no topic; topic lessons have rag's; the log is kept.
    vectors = stored.scalar(select(Lesson).where(Lesson.key == "library/vectors"))
    assert vectors is not None and vectors.topic_id is None and vectors.scope.value == "library"
    assert intro.topic_id is not None and intro.writer == "development session"
    assert any(e["rule"] == "research_in_teaching" for e in intro.verification_log)


def test_apply_checks_logs_each_standard_sentence_once(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """`apply_checks` runs exactly once per lesson (A4.3 handover): one `support_consulted`
    entry per kept Teaching sentence whose reference passages were retrieved (contract 12,
    C2). Retrieval runs for check questions and misconception beliefs too (copied wording,
    5.5), so they are logged although they are never sent to the support check (C1)."""
    report = run(stored, db_engine, data)
    for key, lesson in report.lessons.items():
        entries = [
            e
            for e in report.verification_log
            if e.lesson_key == key and e.rule == "support_consulted"
        ]
        sent = 0
        for block in lesson.blocks:
            if block.label != "teaching" or block.kind == "code":
                continue
            sent += len(block.sentences)
        assert len(entries) == sent, key
        texts = [(e.block_id, e.original) for e in entries]
        assert len(texts) == len(set(texts)), key


def test_an_unchanged_rerun_reuses_the_course_with_no_row(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """CS13: equal inputs add no course version, no lesson, no request and no job."""
    first = run(stored, db_engine, data)
    before = footprint(stored)
    out_path(data).unlink()

    again = run(stored, db_engine, data)

    assert again.reused and again.version == 1 and again.course_id == first.course_id
    assert footprint(stored) == before
    assert canonical_bytes(again.document, again.lessons) == canonical_bytes(
        first.document, first.lessons
    )
    assert out_path(data).exists()  # written again from the reload
    assert [e.model_dump() for e in again.verification_log] == [
        e.model_dump() for e in first.verification_log
    ]


def test_a_changed_lesson_file_stores_only_that_lesson(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    run(stored, db_engine, data)
    path = data / "courses" / "rag" / "lessons" / "intro.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["title"] = "What retrieval adds"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    second = run(stored, db_engine, data)

    assert not second.reused and second.version == 2
    assert second.lessons_stored == ["rag/intro"]
    assert set(second.lessons_reused) == {
        "library/vectors",
        "library/bm25",
        "rag/chunking",
        "rag/metrics",
    }
    assert second.lessons["rag/intro"].version == 2
    assert second.lessons["library/vectors"].version == 1
    current = stored.scalar(select(Course).where(Course.is_current.is_(True)))
    assert current is not None and current.version == 2 and current.id == second.course_id
    assert count(stored, Course) == 2
    assert (
        stored.scalar(select(func.count()).select_from(Course).where(Course.is_current.is_(True)))
        == 1
    )


def test_a_new_landscape_gives_a_new_course_version_reusing_every_lesson(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    run(stored, db_engine, data)
    lessons = count(stored, Lesson)
    topic = stored.scalar(select(Topic).where(Topic.slug == "rag"))
    assert topic is not None
    _add_landscape(stored, topic, [world.P1, world.P2], version=2)
    stored.commit()

    second = run(stored, db_engine, data)

    assert not second.reused and second.version == 2 and second.lessons_stored == []
    assert count(stored, Lesson) == lessons


def test_a_stored_lesson_that_drifted_fails_the_build(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    run(stored, db_engine, data)
    stored.execute(update(Lesson).where(Lesson.key == "library/bm25").values(verification_log=[]))
    topic = stored.scalar(select(Topic).where(Topic.slug == "rag"))
    assert topic is not None
    _add_landscape(stored, topic, [world.P1, world.P2], version=2)
    stored.commit()
    before = footprint(stored)

    with pytest.raises(LessonDrift):
        run(stored, db_engine, data)

    assert footprint(stored) == before


def test_reviews_are_volatile_and_filled_on_reload(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    first = run(stored, db_engine, data)
    repo = LessonRepository(stored)
    row = repo.get("library/vectors", 1)
    assert row is not None
    review = repo.add_review(row, reviewer="owner", reviewed_at=NOW, verdict=ReviewVerdict.APPROVED)
    stored.commit()

    again = run(stored, db_engine, data)

    assert again.reused  # a review changes no input and no hash
    assert again.lessons["library/vectors"].review == review.id
    assert again.lessons["library/vectors"].footer.review_state == "reviewed"
    assert again.document.lessons["library/vectors"].review == review.id
    assert again.document.version_hash == first.document.version_hash


def test_an_edited_reviewed_lesson_is_a_new_version_with_no_review(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """CP30: an approval belongs to the version reviewed. Editing the reviewed lesson's file
    gives a new version whose `review` is null; the old version's badge is not carried."""
    run(stored, db_engine, data)
    repo = LessonRepository(stored)
    v1 = repo.get("library/vectors", 1)
    assert v1 is not None
    review = repo.add_review(v1, reviewer="owner", reviewed_at=NOW, verdict=ReviewVerdict.APPROVED)
    stored.commit()
    path = data / "curriculum" / "lessons" / "vectors.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["title"] = "Vectors and how to compare them"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    again = run(stored, db_engine, data)

    assert not again.reused and again.version == 2
    assert again.lessons_stored == ["library/vectors"]
    lesson = again.lessons["library/vectors"]
    assert lesson.version == 2 and lesson.title == "Vectors and how to compare them"
    assert lesson.review is None and lesson.footer.review_state == "not_reviewed"
    assert again.document.lessons["library/vectors"].review is None
    stored.expire_all()
    loaded = load_course_v2(stored, "rag")
    assert loaded is not None
    assert loaded.lessons["library/vectors"].review is None
    assert loaded.lessons["library/vectors"].footer.review_state == "not_reviewed"
    on_disk = json.loads(out_path(data).read_text(encoding="utf-8"))
    assert on_disk["lessons"]["library/vectors"]["review"] is None
    assert on_disk["course"]["lessons"]["library/vectors"]["review"] is None
    # The approval stays with version 1 only.
    v1_reviews = [r for r in repo.reviews(v1.id) if r.verdict is ReviewVerdict.APPROVED]
    assert [(r.id, r.lesson_version) for r in v1_reviews] == [(review.id, 1)]
    v2 = repo.get("library/vectors", 2)
    assert v2 is not None and repo.reviews(v2.id) == []


FINDING = "Our retriever outperforms a strong sparse system by 9 points in top-20 accuracy."


def _add_moved_lesson(data: Path) -> None:
    """A topic lesson whose one Teaching sentence states a course paper's finding (contract
    5.4): it has a verifiable quote in passage 101, so the verifier moves it to Research."""
    (data / "courses" / "rag" / "lessons" / "finding.yaml").write_text(
        yaml.safe_dump(
            {
                "key": "rag/finding",
                "title": "What a dense retriever gains",
                "writer": "development session",
                "blocks": [
                    {
                        "id": "claim",
                        "layer": "core",
                        "label": "teaching",
                        "kind": "prose",
                        "sentences": [FINDING],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    path = data / "courses" / "rag" / "outline.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["parts"]["p07"].append("rag/finding")
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def test_a_moved_teaching_sentence_is_stored_reloaded_written_and_reused(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """Contract 5.4 through the stage: the Teaching sentence is moved under its quote; the
    moved Research block is stored (claim and span rows), logged with `moved_to`, reloads to
    the document built, is what the file holds, and an unchanged re-run reuses it (CS13)."""
    _add_moved_lesson(data)

    report = run(stored, db_engine, data)

    (entry,) = [e for e in report.verification_log if e.lesson_key == "rag/finding"]
    assert (entry.rule, entry.outcome, entry.original) == ("research_in_teaching", "moved", FINDING)
    lesson = report.lessons["rag/finding"]
    (block,) = [b for b in lesson.blocks if b.id == entry.moved_to]
    assert block.kind == "research" and block.label == "research"
    assert block.sentences == [FINDING] and block.passage_id == 101 and block.paper_id == world.P1
    assert block.quote == FINDING
    assert not any(b.label == "teaching" and FINDING in b.sentences for b in lesson.blocks)
    row = stored.scalar(select(Lesson).where(Lesson.key == "rag/finding"))
    assert row is not None
    assert any(
        e["rule"] == "research_in_teaching" and e["moved_to"] == block.id
        for e in row.verification_log
    )
    research = [c for c in row.claims if c.block_id == block.id]
    assert [(c.label.value, c.text) for c in research] == [("research", FINDING)]
    assert [(s.method, s.passage_id) for s in research[0].supports] == [(SupportMethod.SPAN, 101)]
    stored.expire_all()
    loaded = load_course_v2(stored, "rag")
    assert loaded is not None
    assert canonical_bytes(loaded.document, loaded.lessons) == canonical_bytes(
        report.document, report.lessons
    )
    on_disk = json.loads(out_path(data).read_text(encoding="utf-8"))
    assert on_disk == course_file_object(loaded)
    assert on_disk["lessons"]["rag/finding"] == loaded.lessons["rag/finding"].model_dump(
        mode="json"
    )
    before = footprint(stored)

    again = run(stored, db_engine, data)

    assert again.reused and again.course_id == report.course_id
    assert footprint(stored) == before
    assert lesson_bytes(again.lessons["rag/finding"]) == lesson_bytes(lesson)


# ------------------------------------------------------------- library lessons (CS17)
def _second_topic(session: Session, data: Path) -> None:
    topic = Topic(slug="dense-retrieval", raw_query="dense retrieval", expanded_queries=["dr"])
    session.add(topic)
    session.flush()
    _add_landscape(session, topic, [world.P1])
    session.commit()
    folder = data / "courses" / "dense-retrieval"
    (folder / "lessons").mkdir(parents=True)
    (folder / "outline.yaml").write_text(
        yaml.safe_dump(
            {
                "topic": "dense-retrieval",
                "parts": {"p01": ["library/vectors", "dense-retrieval/basics"]},
            }
        ),
        encoding="utf-8",
    )
    (folder / "lessons" / "basics.yaml").write_text(
        yaml.safe_dump(
            {
                "key": "dense-retrieval/basics",
                "title": "Dense retrieval",
                "writer": "development session",
                "prerequisites": ["vectors"],
                "blocks": [
                    {
                        "id": "idea",
                        "layer": "core",
                        "label": "teaching",
                        "kind": "prose",
                        "sentences": ["A dense retriever compares the vectors of texts."],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_a_library_lesson_is_stored_once_and_shared_by_two_courses(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    rag = run(stored, db_engine, data)
    _second_topic(stored, data)

    dense = run(stored, db_engine, data, topic="dense retrieval")

    assert dense.lessons_reused == ["library/vectors"]
    assert dense.lessons_stored == ["dense-retrieval/basics"]
    assert dense.requests == {}
    rows = stored.scalars(select(Lesson).where(Lesson.key == "library/vectors")).all()
    assert len(rows) == 1 and rows[0].version == 1
    assert lesson_bytes(rag.lessons["library/vectors"]) == lesson_bytes(
        dense.lessons["library/vectors"]
    )
    assert dense.document.lessons["library/vectors"].version == 1
    assert count(stored, Course) == 2  # one current course per topic


# ------------------------------------------------------------------- the plan check
def test_a_prerequisite_listed_later_is_reordered(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    (data / "courses" / "rag" / "outline.yaml").write_text(
        yaml.safe_dump(
            {
                "topic": "rag",
                "parts": {
                    "p01": ["rag/chunking", "library/vectors", "rag/intro"],
                    "p05": ["library/bm25"],
                    "p07": ["rag/metrics"],
                },
            }
        ),
        encoding="utf-8",
    )

    report = run(stored, db_engine, data)

    assert report.reordered
    p01 = report.document.outline[0]
    assert p01.lessons.index("rag/chunking") > p01.lessons.index("library/vectors")
    assert p01.lessons.index("rag/chunking") > p01.lessons.index("rag/intro")
    position = {k: i for i, k in enumerate(report.lessons)}
    for key, lesson in report.lessons.items():
        for prereq in lesson.prerequisites:
            node = prereq if "/" in prereq else f"library/{prereq}"
            assert position[node] < position[key]


def test_an_unavailable_library_prerequisite_is_reported(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    path = data / "courses" / "rag" / "lessons" / "intro.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["prerequisites"] = ["rank-fusion"]
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    report = run(stored, db_engine, data)

    assert report.plan_problems == ["rag/intro needs rank-fusion (unavailable)"]


# --------------------------------------------------------------- not ready (CC2, CS16)
def _remove(path: Path) -> Callable[[Path], None]:
    def go(data: Path) -> None:
        (data / path).unlink()

    return go


def _write(path: str, text: str) -> Callable[[Path], None]:
    def go(data: Path) -> None:
        (data / path).write_text(text, encoding="utf-8")

    return go


def _edit_lesson(name: str, **changes: Any) -> Callable[[Path], None]:
    def go(data: Path) -> None:
        path = data / "courses" / "rag" / "lessons" / name
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw.update(changes)
        path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    return go


CYCLIC_LIBRARY = """
concepts:
  - {slug: vectors, label: Vectors, kind: foundation, level: 1, prerequisites: [bm25]}
  - {slug: bm25, label: BM25, kind: technique, level: 1, prerequisites: [vectors]}
"""

NOT_READY: list[tuple[str, Callable[[Path], None], type[CourseNotReady]]] = [
    ("no outline file", _remove(Path("courses/rag/outline.yaml")), NoOutline),
    ("cyclic library", _write("curriculum/concepts.yaml", CYCLIC_LIBRARY), InvalidLibrary),
    ("no library file", _remove(Path("curriculum/concepts.yaml")), InvalidLibrary),
    (
        "outline of another topic",
        _write("courses/rag/outline.yaml", "topic: other\nparts: {}\n"),
        InvalidOutline,
    ),
    (
        "outline key outside the topic",
        _write("courses/rag/outline.yaml", "topic: rag\nparts: {p01: [other/x]}\n"),
        InvalidOutline,
    ),
    (
        "outline key with a path",
        _write("courses/rag/outline.yaml", "topic: rag\nparts: {p01: [rag/../x]}\n"),
        InvalidOutline,
    ),
    (
        "library lesson of an unknown concept",
        _write("courses/rag/outline.yaml", "topic: rag\nparts: {p01: [library/hnsw]}\n"),
        InvalidLessonFile,
    ),
    (
        "library key of the wrong shape",
        _write("courses/rag/outline.yaml", "topic: rag\nparts: {p01: ['library/Bad Key']}\n"),
        InvalidOutline,
    ),
    (
        "library key with a path",
        _write("courses/rag/outline.yaml", "topic: rag\nparts: {p01: [library/../vectors]}\n"),
        InvalidOutline,
    ),
    ("missing lesson file", _remove(Path("courses/rag/lessons/metrics.yaml")), InvalidLessonFile),
    ("unknown field", _edit_lesson("intro.yaml", colour="blue"), InvalidLessonFile),
    ("unknown prerequisite", _edit_lesson("intro.yaml", prerequisites=["hnsw"]), InvalidLessonFile),
    (
        "prerequisite cycle",
        _edit_lesson("intro.yaml", prerequisites=["rag/metrics"]),
        InvalidLessonFile,
    ),
    (
        "malformed allow-list",
        _write("reference_sources.yaml", "arxiv: [{arxiv_id: 2312.10997}]\n"),
        InvalidReferenceList,
    ),
]


@pytest.mark.parametrize(("case", "change", "error"), NOT_READY, ids=[c[0] for c in NOT_READY])
def test_each_not_ready_case_raises_before_any_row_or_file(
    stored: Session,
    db_engine: Engine,
    data: Path,
    case: str,
    change: Callable[[Path], None],
    error: type[CourseNotReady],
) -> None:
    change(data)
    backend = TokenBackend()
    before = footprint(stored)

    with pytest.raises(error) as caught:
        run(stored, db_engine, data, embedder=Embedder("fake-a4", backend=backend))

    assert str(caught.value) == error.message  # the fixed message
    assert footprint(stored) == before == (0, 0, 0, 0, 0, 0)
    assert not (data / "out").exists()
    assert backend.calls == 0  # nothing embedded either


def test_no_landscape_and_unknown_topic_are_not_ready(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    with pytest.raises(NoLandscape):
        run(stored, db_engine, data, topic="never stored")
    stored.execute(update(Landscape).values(status=LandscapeStatus.BUILDING))
    stored.commit()
    with pytest.raises(NoLandscape):
        run(stored, db_engine, data)
    stored.execute(update(Landscape).values(status=LandscapeStatus.COMPLETE, is_current=False))
    stored.commit()
    with pytest.raises(NoLandscape):
        run(stored, db_engine, data)
    assert footprint(stored) == (0, 0, 0, 0, 0, 0) and not (data / "out").exists()


def test_a_topic_slugged_library_is_refused_before_anything_is_read(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """Contract C16: `library/<id>` keys would be ambiguous, so the slug is reserved."""
    for text in ("library", "Library", "  LIBRARY "):
        with pytest.raises(ReservedTopicSlug) as raised:
            run(stored, db_engine, data, topic=text)
        assert str(raised.value) == ReservedTopicSlug.message
    assert footprint(stored) == (0, 0, 0, 0, 0, 0) and not (data / "out").exists()


def test_map_papers_without_text_are_not_ready(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    stored.add(
        Paper(id="2401.00009", title="Empty", abstract="", categories=[], title_norm="empty")
    )
    topic = stored.scalar(select(Topic).where(Topic.slug == "rag"))
    assert topic is not None
    _add_landscape(stored, topic, ["2401.00009"], version=2)
    stored.commit()

    with pytest.raises(NoCoursePapers):
        run(stored, db_engine, data)

    assert footprint(stored) == (0, 0, 0, 0, 0, 0) and not (data / "out").exists()


# ------------------------------------------------------------ one transaction (CC6)
def test_a_failure_before_commit_stores_nothing_and_keeps_the_current_course(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = run(stored, db_engine, data)
    _edit_lesson("intro.yaml", title="Changed")(data)
    before = footprint(stored)
    file_before = out_path(data).read_bytes()

    def boom(self: CourseRepository, **kwargs: Any) -> Course:
        raise RuntimeError("disk full")

    monkeypatch.setattr(CourseRepository, "create", boom)
    with pytest.raises(RuntimeError, match="disk full"):
        run(stored, db_engine, data)

    assert footprint(stored) == before
    current = stored.scalar(select(Course).where(Course.is_current.is_(True)))
    assert current is not None and current.id == first.course_id
    assert out_path(data).read_bytes() == file_before


def test_a_tampered_claim_row_fails_the_reload_and_rolls_back(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = LessonRepository.create

    def tamper(self: LessonRepository, record: Any, claims: Any) -> Lesson:
        claims = list(claims)
        if record.key == "rag/chunking":
            c = claims[0]
            claims[0] = ClaimRecord(
                block_id=c.block_id,
                idx=c.idx,
                label=c.label,
                text=c.text + " Extra.",
                supports=c.supports,
            )
        return original(self, record, claims)

    monkeypatch.setattr(LessonRepository, "create", tamper)
    with pytest.raises(CourseReloadMismatch, match="claim rows differ"):
        run(stored, db_engine, data)

    assert footprint(stored) == (0, 0, 0, 0, 0, 0)
    assert not out_path(data).exists()


def test_a_tampered_course_document_fails_the_reload(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = CourseRepository.create

    def tamper(self: CourseRepository, **kwargs: Any) -> Course:
        doc = json.loads(json.dumps(kwargs["document"]))
        doc["coverage"]["needs_review"] += 1
        kwargs["document"] = doc
        return original(self, **kwargs)

    monkeypatch.setattr(CourseRepository, "create", tamper)
    with pytest.raises(CourseReloadMismatch):
        run(stored, db_engine, data)

    assert footprint(stored) == (0, 0, 0, 0, 0, 0)
    assert not out_path(data).exists()


def test_only_supports_on_an_allow_listed_passage_may_be_stored() -> None:
    """A4.2 handover: the stage never writes a `model_check` record other than `supports` on
    an allow-listed passage."""
    passages = {p.passage_id: p for p in world.PASSAGES.values()}

    def claim(verdict: SupportVerdict, passage: int) -> ClaimRecord:
        from app.storage.models import ClaimLabel

        return ClaimRecord(
            block_id="t",
            idx=0,
            label=ClaimLabel.TEACHING,
            text="x",
            supports=(
                SupportRecord(
                    method=SupportMethod.MODEL_CHECK, passage_id=passage, verdict=verdict
                ),
            ),
        )

    allowed = frozenset({30})
    course_build._check_support_rows([claim(SupportVerdict.SUPPORTS, 301)], allowed, passages)
    with pytest.raises(CourseBuildError):
        course_build._check_support_rows([claim(SupportVerdict.SUPPORTS, 101)], allowed, passages)
    for verdict in (
        SupportVerdict.DOES_NOT_SUPPORT,
        SupportVerdict.CONTRADICTS,
        SupportVerdict.NO_RELEVANT_PASSAGE,
    ):
        with pytest.raises(CourseBuildError):
            course_build._check_support_rows([claim(verdict, 301)], allowed, passages)


# ------------------------------------------------------------------- allow-list
def test_without_an_allow_list_no_reference_is_consulted(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    (data / "reference_sources.yaml").unlink()

    report = run(stored, db_engine, data)

    assert report.reference_papers == []
    consulted = [e for e in report.verification_log if e.rule == "support_consulted"]
    assert consulted and all(e.reference_candidates == [] for e in consulted)


def test_an_unreviewed_or_unstored_entry_is_not_a_reference(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    (data / "reference_sources.yaml").write_text(
        yaml.safe_dump(
            {
                "articles": [{"concept": "bm25", "title": "Okapi BM25", "lang": "en"}],
                "arxiv": [
                    {"arxiv_id": world.P3, "reviewed": False},
                    {"arxiv_id": "2501.00001", "reviewed": True, "title": "Not stored"},
                ],
            }
        ),
        encoding="utf-8",
    )

    report = run(stored, db_engine, data)

    assert report.reference_papers == [] and report.reference_missing == ["2501.00001"]


def test_the_out_file_uses_the_data_dir_of_the_settings(
    stored: Session, db_engine: Engine, tmp_path: Path
) -> None:
    """CC1: every file root comes from `settings.data_dir`, so a harness can build under
    `data/eval/courses/`."""
    elsewhere = tmp_path / "eval" / "courses"
    write_files(elsewhere)

    report = run(stored, db_engine, elsewhere)

    assert report.out_path == elsewhere / "out" / "rag.course2.json"
    assert report.out_path.exists()


def test_lesson_documents_validate_from_their_rows(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    run(stored, db_engine, data)
    for row in stored.scalars(select(Lesson)):
        doc = LessonDocument.model_validate(row.document)
        assert doc.review is None  # reviews are never written into a stored document


def test_the_cli_report_names_what_was_stored_and_reused(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    from scripts.course_build import render

    first = render(run(stored, db_engine, data))
    again = render(run(stored, db_engine, data))

    assert "course v1 built" in first and "stored now: library/vectors" in first
    assert "reference sources: 2312.10997" in first
    assert "rag.course2.json" in first
    assert "reused (inputs unchanged; nothing stored)" in again


# --------------------------------------------- re-run keys: each part matters (CS13)
def _change_abstract(session: Session, data: Path) -> None:
    session.execute(
        update(Paper)
        .where(Paper.id == world.P1)
        .values(abstract=world.ABSTRACT_1 + " It needs no labels.")
    )
    session.commit()


def _change_insight(session: Session, data: Path) -> None:
    session.execute(
        update(Insight)
        .where(Insight.paper_id == world.P2)
        .values(datasets=["ChunkSet", "LongDocs"])
    )
    session.commit()


def _change_allow_list(session: Session, data: Path) -> None:
    (data / "reference_sources.yaml").write_text(
        yaml.safe_dump({"arxiv": [{"arxiv_id": world.P3, "reviewed": False}]}), encoding="utf-8"
    )


def _change_library(session: Session, data: Path) -> None:
    path = data / "curriculum" / "concepts.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    for entry in raw["concepts"]:
        if entry["slug"] == "chunking":
            entry["label"] = "Splitting documents"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def _change_aliases(session: Session, data: Path) -> None:
    aliases = data.parent / "topic_aliases.yaml"
    aliases.write_text(aliases.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")


# (name, change, key in course_inputs and in _lesson_inputs, a lesson whose inputs change)
RERUN_PARTS: list[tuple[str, Callable[[Session, Path], None], str, str]] = [
    ("abstract", _change_abstract, "papers", "rag/intro"),
    ("insight row", _change_insight, "papers", "rag/chunking"),
    ("reference allow-list", _change_allow_list, "references", "library/vectors"),
    ("library file", _change_library, "library_sha256", "library/vectors"),
    ("topic aliases", _change_aliases, "topic_aliases_sha256", "rag/intro"),
]


def _strip(monkeypatch: pytest.MonkeyPatch, name: str, key: str) -> None:
    """Remove `key` from what `course_build.<name>` returns: the mutation the test must catch."""
    original = getattr(course_build, name)

    def stripped(*args: Any, **kwargs: Any) -> dict[str, Any]:
        out = dict(original(*args, **kwargs))
        out.pop(key, None)  # a library lesson has no topic keys
        return out

    monkeypatch.setattr(course_build, name, stripped)


@pytest.fixture
def aliases_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stage hashes a copy of the alias table, so a test may edit it."""
    copy = tmp_path / "topic_aliases.yaml"
    shutil.copy(course_build.DEFAULT_ALIASES_PATH, copy)
    monkeypatch.setattr(course_build, "DEFAULT_ALIASES_PATH", copy)
    return copy


@pytest.mark.parametrize(
    ("part", "change", "key", "lesson"), RERUN_PARTS, ids=[p[0] for p in RERUN_PARTS]
)
def test_each_part_of_the_rerun_key_gives_a_new_version(
    stored: Session,
    db_engine: Engine,
    data: Path,
    aliases_copy: Path,
    part: str,
    change: Callable[[Session, Path], None],
    key: str,
    lesson: str,
) -> None:
    run(stored, db_engine, data)
    change(stored, data)

    second = run(stored, db_engine, data)

    assert not second.reused and second.version == 2, part
    assert lesson in second.lessons_stored, part  # its own key changed too


@pytest.mark.parametrize("where", ["course_inputs", "_lesson_inputs"])
@pytest.mark.parametrize(
    ("part", "change", "key", "lesson"), RERUN_PARTS, ids=[p[0] for p in RERUN_PARTS]
)
def test_without_that_part_the_change_would_be_missed(
    stored: Session,
    db_engine: Engine,
    data: Path,
    aliases_copy: Path,
    monkeypatch: pytest.MonkeyPatch,
    where: str,
    part: str,
    change: Callable[[Session, Path], None],
    key: str,
    lesson: str,
) -> None:
    """The mutation check for the test above, both builds run with `key` removed: from the
    course's inputs the changed world is reused; from the lesson's inputs the lesson is not
    stored again (it is reused, or the build stops on the drift)."""
    _strip(monkeypatch, where, key)
    run(stored, db_engine, data)
    change(stored, data)

    if where == "course_inputs":
        assert run(stored, db_engine, data).reused, part
        return
    try:
        again = run(stored, db_engine, data)
    except LessonDrift:
        return
    assert not again.reused and lesson not in again.lessons_stored, part


def test_the_quote_rules_version_is_part_of_the_rerun_key(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract 16, C17 (h): a course verified under older quote rules is not reused."""
    first = run(stored, db_engine, data)
    assert first.lessons and course_build._versions()["spans"] == course_build.SPAN_RULES_VERSION
    monkeypatch.setattr(course_build, "SPAN_RULES_VERSION", "spans_v0")

    second = run(stored, db_engine, data)

    assert not second.reused and second.version == 2
    assert set(second.lessons_stored) == set(first.lessons)  # every lesson's key changed too


# ----------------------------------------------------------- the file write (security)
def _partials(data: Path) -> list[Path]:
    return sorted((data / "out").glob("*.partial")) if (data / "out").exists() else []


def test_a_failed_file_write_leaves_no_partial_file_and_keeps_the_course(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(src: Any, dst: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(course_build.os, "replace", refuse)
    with pytest.raises(course_build.CourseFileNotWritten):
        run(stored, db_engine, data)

    assert _partials(data) == [] and not out_path(data).exists()
    assert count(stored, Course) == 1  # committed before the write
    monkeypatch.undo()
    again = run(stored, db_engine, data)
    assert again.reused and out_path(data).exists() and _partials(data) == []


def test_the_temporary_file_is_unique_to_the_write(
    stored: Session, db_engine: Engine, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    original = course_build.os.replace

    def spy(src: Any, dst: Any) -> None:
        seen.append(Path(src).name)
        original(src, dst)

    monkeypatch.setattr(course_build.os, "replace", spy)
    run(stored, db_engine, data)
    run(stored, db_engine, data)

    assert len(seen) == 2 and seen[0] != seen[1]
    assert all(n.startswith(".rag.course2.json.") and n.endswith(".partial") for n in seen)


# --------------------------------------------------------------------- the CLI (security)
def _cli(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine, data: Path, error: BaseException | None
) -> Any:
    import scripts.course_build as cli

    monkeypatch.setattr(cli, "make_engine", lambda: db_engine)
    monkeypatch.setattr(cli, "get_embedder", embedder)
    monkeypatch.setattr(cli, "get_settings", lambda: settings_for(db_engine, data))
    if error is not None:

        def fail(*args: Any, **kwargs: Any) -> None:
            raise error

        monkeypatch.setattr(cli, "build_course", fail)
    return cli


def test_the_cli_refuses_to_start_without_hf_hub_offline(
    stored: Session,
    db_engine: Engine,
    data: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli = _cli(monkeypatch, db_engine, data, AssertionError("must not run"))
    for value in (None, "0", "true"):
        if value is None:
            monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
        else:
            monkeypatch.setenv("HF_HUB_OFFLINE", value)
        assert cli.main("rag") == 2
        assert capsys.readouterr().err.strip() == cli.OFFLINE_REQUIRED


def test_the_cli_builds_when_offline(
    stored: Session,
    db_engine: Engine,
    data: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    cli = _cli(monkeypatch, db_engine, data, None)

    assert cli.main("rag") == 0
    assert "course v1 built" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (course_build.CourseFileNotWritten("/x: no space"), "FILE_NOT_WRITTEN"),
        (IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed")), "RACE"),
        (OSError(13, "Permission denied"), "IO_FAILED"),
    ],
    ids=["file not written", "racing build", "other os error"],
)
def test_the_cli_reports_late_failures_in_one_fixed_line(
    stored: Session,
    db_engine: Engine,
    data: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: BaseException,
    message: str,
) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    cli = _cli(monkeypatch, db_engine, data, error)

    assert cli.main("rag") == 1
    captured = capsys.readouterr()
    assert captured.err == getattr(cli, message) + "\n" and captured.out == ""
    assert "Traceback" not in captured.err


# ------------------------------------------------ library quotes and the course cap (C18)
ANGLE = world.PASSAGE_TEXTS[401][2]  # P4's one full-text sentence


def _quote_block(n: int, passage_id: int = 401) -> dict[str, Any]:
    """A Research block quoting the first sentence of `passage_id`, claiming it verbatim."""
    paper, _, text = world.PASSAGE_TEXTS[passage_id]
    quote = text.split(". ")[0].rstrip(".") + "."
    return {
        "id": f"q{n}",
        "layer": "deeper",
        "label": "research",
        "kind": "research",
        "paper_id": paper,
        "passage_id": passage_id,
        "char_start": 0,
        "char_end": len(quote),
        "quote": quote,
        "sentences": [quote],
    }


def _lesson_quoting(path: Path, key: str, quotes: int, passage_id: int = 401) -> None:
    path.write_text(
        yaml.safe_dump(
            {
                "key": key,
                "title": "Angles between vectors",
                "writer": "development session",
                "blocks": [
                    {
                        "id": "idea",
                        "layer": "core",
                        "label": "teaching",
                        "kind": "prose",
                        "sentences": ["Two arrows can point in nearly the same way."],
                    },
                    *(_quote_block(n, passage_id) for n in range(quotes)),
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


LIBRARY_QUOTERS = ("cosine-similarity", "chunking", "rank-fusion")


def library_quotes(data: Path, *, bm25: int) -> None:
    """Five library lessons quoting P4: library/vectors once (its file), cosine-similarity,
    chunking and rank-fusion three times each and library/bm25 `bm25` times (`9 + 1 + bm25`
    in all, each lesson within its cap of 3), plus a topic lesson rag/angles quoting P4 twice."""
    lessons = data / "curriculum" / "lessons"
    for slug in LIBRARY_QUOTERS:
        _lesson_quoting(lessons / f"{slug}.yaml", f"library/{slug}", 3)
    raw = yaml.safe_load((lessons / "bm25.yaml").read_text(encoding="utf-8"))
    raw["blocks"] = [b for b in raw["blocks"] if b["kind"] != "research"] + [
        _quote_block(n) for n in range(bm25)
    ]
    (lessons / "bm25.yaml").write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    _lesson_quoting(data / "courses" / "rag" / "lessons" / "angles.yaml", "rag/angles", 2)
    outline = data / "courses" / "rag" / "outline.yaml"
    raw = yaml.safe_load(outline.read_text(encoding="utf-8"))
    raw["parts"]["p02"] = [f"library/{s}" for s in LIBRARY_QUOTERS]
    raw["parts"]["p07"].append("rag/angles")
    outline.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def test_library_lessons_over_the_course_cap_refuse_the_course(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C18: the library lessons together quote P4 13 times (none over its own cap of 3): no
    topic lesson can absorb that, so `LibraryQuoteCap` before anything is stored or written."""
    library_quotes(data, bm25=3)

    with pytest.raises(LibraryQuoteCap) as raised:
        run(stored, db_engine, data)

    assert str(raised.value) == (
        f"paper {world.P4}: 13 full-text quotes (at most 12) in library/vectors, "
        "library/cosine-similarity, library/chunking, library/rank-fusion, library/bm25"
    )
    assert footprint(stored) == (0, 0, 0, 0, 0, 0) and not (data / "out").exists()


def test_library_lessons_at_the_course_cap_leave_no_room_for_topic_quotes(
    stored: Session, db_engine: Engine, data: Path
) -> None:
    """C18 and 5.2: exactly 12 library quotes of P4 build; every topic quote of P4 is dropped
    by `quote_cap` and every library lesson keeps all of its quotes."""
    library_quotes(data, bm25=2)

    report = run(stored, db_engine, data)

    def quotes(key: str) -> int:
        return sum(
            1
            for b in report.lessons[key].blocks
            if b.kind == "research" and b.paper_id == world.P4 and b.passage_id == 401
        )

    library = ["library/vectors", "library/bm25", *(f"library/{s}" for s in LIBRARY_QUOTERS)]
    assert [quotes(k) for k in library] == [1, 2, 3, 3, 3]
    assert quotes("rag/angles") == 0
    capped = [
        e for e in report.verification_log if e.lesson_key == "rag/angles" and e.rule == "quote_cap"
    ]
    assert len(capped) == 2
    assert not any(
        e.rule == "quote_cap"
        for e in report.verification_log
        if e.lesson_key.startswith("library/")
    )


def test_verify_lesson_version_names_c18() -> None:
    from app.learn.verify import VERIFY_VERSION, library_cap_excess

    assert VERIFY_VERSION == "verify_v3"
    assert course_build._versions()["verify"] == "verify_v3"
    assert library_cap_excess({"a": 12, "b": 13, "c": 20}) == ["b", "c"]
