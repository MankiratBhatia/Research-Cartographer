"""Learning step A4's storage (migration 0008, `docs/PHASE_8_LEARNING_A4_PLAN.md` section 4.2):
the migration over existing rows, its refusals, the new constraints and the repositories."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.llm.types import AttemptInfo
from app.pipeline.llm_ledger import DatabaseLedger
from app.storage.db import make_engine
from app.storage.models import (
    COURSE_FORMAT_A4,
    COURSE_FORMAT_B0,
    ClaimLabel,
    ClaimSupport,
    ConceptPrerequisite,
    Course,
    CurriculumConcept,
    CurriculumKind,
    CurriculumOrigin,
    DeepInsight,
    InsightStatus,
    Job,
    JobStage,
    JobStatus,
    Lesson,
    LessonScope,
    LLMCall,
    Paper,
    Passage,
    PassageKind,
    ReviewVerdict,
    Source,
    SourceKind,
    SupportMethod,
    SupportVerdict,
    Topic,
)
from app.storage.repositories import (
    ClaimRecord,
    CourseRepository,
    CurriculumRecord,
    CurriculumRepository,
    CyclicPrerequisite,
    DeepInsightRepository,
    JobRepository,
    LessonRecord,
    LessonRepository,
    LLMCallRepository,
    SupportRecord,
    TopicRepository,
)
from tests.test_llm_ledger_db import policy

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
BUILT = datetime(2026, 12, 7, tzinfo=UTC)
_TOPIC_SQL = (
    "INSERT INTO topics (id, slug, raw_query, expanded_queries, first_seen_at, build_count)"
    " VALUES (1, 'rag', 'rag', '[]', '2026-12-01 00:00:00', 0)"
)


def _cfg(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    return f"sqlite:///{tmp_path / 'a4.db'}"


@pytest.fixture
def session(db_engine: Engine) -> Iterator[Session]:
    with Session(db_engine) as s:
        yield s


def _topic(session: Session, slug: str = "rag") -> Topic:
    topic, _ = TopicRepository(session).get_or_create(slug, slug)
    session.flush()
    return topic


def _paper(session: Session, pid: str = "2005.11401") -> Paper:
    paper = Paper(id=pid, title="A title", abstract="An abstract.", title_norm="a title")
    session.add(paper)
    session.flush()
    return paper


def _passage(session: Session, pid: str = "2005.11401") -> Passage:
    _paper(session, pid)
    source = Source(
        kind=SourceKind.ARXIV_HTML,
        paper_id=pid,
        url=f"https://arxiv.org/html/{pid}v1",
        version_label="v1",
        licence="http://arxiv.org/licenses/nonexclusive-distrib/1.0/",
        title="A title",
        text="First paragraph.",
        sha256="0" * 64,
        parser_version="latexml_v1",
        fetched_at=BUILT,
    )
    session.add(source)
    session.flush()
    passage = Passage(
        source_id=source.id,
        idx=0,
        section_path="1",
        kind=PassageKind.PARAGRAPH,
        text="First paragraph.",
        char_start=0,
        char_end=16,
    )
    session.add(passage)
    session.flush()
    return passage


def _lesson_record(key: str = "library/embeddings", **overrides: object) -> LessonRecord:
    fields: dict[str, object] = {
        "key": key,
        "scope": LessonScope.LIBRARY,
        "topic_id": None,
        "writer": "development session",
        "inputs": {"file_sha256": "a"},
        "document": {"key": key, "blocks": []},
        "sha256": "f" * 64,
        "verification_log": [],
        "built_at": BUILT,
    }
    fields.update(overrides)
    return LessonRecord(**fields)  # type: ignore[arg-type]


# ------------------------------------------------------------------------ migration
def _b0_course_at_0007(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(_TOPIC_SQL))
        conn.execute(
            text(
                "INSERT INTO courses (topic_id, landscape_id, version, is_current, primer_sha256,"
                " primer_reviewed, inputs, document, built_at) VALUES (1, NULL, 1, 1, 'abc', 0,"
                " '{\"k\": 1}', '{\"d\": 2}', '2026-12-03 00:00:00')"
            )
        )


def _courses(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [
            tuple(r)
            for r in conn.execute(
                text(
                    "SELECT id, topic_id, version, is_current, primer_sha256, primer_reviewed,"
                    " inputs, document, built_at FROM courses ORDER BY id"
                )
            )
        ]


def test_existing_b0_courses_become_format_1_with_every_value_kept(db_url: str):
    cfg = _cfg(db_url)
    command.upgrade(cfg, "0007")
    engine = make_engine(db_url)
    _b0_course_at_0007(engine)
    before = _courses(engine)

    command.upgrade(cfg, "0008")

    assert _courses(engine) == before
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT format FROM courses")) == COURSE_FORMAT_B0
    columns = {c["name"]: c for c in inspect(engine).get_columns("courses")}
    assert columns["format"]["default"] is None  # the temporary server default is gone
    indexes = {ix["name"]: ix for ix in inspect(engine).get_indexes("courses")}
    assert indexes["uq_courses_current_topic"]["column_names"] == ["topic_id", "format"]
    engine.dispose()


def test_upgrade_downgrade_upgrade_keeps_b0_courses_and_jobs(db_url: str):
    cfg = _cfg(db_url)
    command.upgrade(cfg, "0007")
    engine = make_engine(db_url)
    _b0_course_at_0007(engine)
    before = _courses(engine)

    command.upgrade(cfg, "0008")
    command.downgrade(cfg, "0007")
    assert _courses(engine) == before
    assert "format" not in {c["name"] for c in inspect(engine).get_columns("courses")}
    assert "subject_key" not in {c["name"] for c in inspect(engine).get_columns("llm_calls")}
    assert "lessons" not in inspect(engine).get_table_names()
    insert_job = (
        "INSERT INTO jobs (id, topic_id, status, stage, progress, stage_detail, checkpoint,"
        " created_at, attempts, cost_inr) VALUES (:id, 1, 'complete', :stage, 0, '{}', '{}',"
        " '2026-12-07 00:00:00', 0, 0)"
    )
    with engine.begin() as conn:  # the same row at an old stage is valid ...
        conn.execute(text(insert_job), {"id": "0" * 31 + "1", "stage": "graph"})
    with engine.begin() as conn, pytest.raises(IntegrityError, match="ck_jobs_job_stage"):
        conn.execute(text(insert_job), {"id": "0" * 31 + "2", "stage": "course"})  # ... not new
    command.upgrade(cfg, "0008")
    assert _courses(engine) == before
    engine.dispose()


def test_job_stage_check_admits_the_new_stages_only(session: Session):
    topic = _topic(session)
    jobs = JobRepository(session)
    job = jobs.create(topic.id)
    jobs.start(job)
    jobs.advance_stage(job, JobStage.DEEP_EXTRACT)
    jobs.advance_stage(job, JobStage.COURSE)
    session.commit()
    assert session.get(Job, job.id).stage is JobStage.COURSE  # type: ignore[union-attr]
    with pytest.raises(IntegrityError):
        session.execute(text("UPDATE jobs SET stage = 'lesson'"))
    session.rollback()


def test_stage_order_keeps_done_last_and_map_before_the_new_stages():
    order = list(JobStage)
    assert order[-1] is JobStage.DONE
    assert order.index(JobStage.MAP) < order.index(JobStage.DEEP_EXTRACT)
    assert order.index(JobStage.DEEP_EXTRACT) < order.index(JobStage.COURSE)


@pytest.mark.parametrize(
    ("seed", "message"),
    [
        (
            "INSERT INTO lessons (key, version, scope, topic_id, writer, inputs, document, sha256,"
            " verification_log, built_at) VALUES ('library/x', 1, 'library', NULL, 'w', '{}',"
            " '{}', 'h', '[]', '2026-12-07 00:00:00')",
            "1 `lessons` row",
        ),
        (
            "INSERT INTO deep_insights (paper_id, prompt_version, model, source_sha256, status,"
            " document, created_at) VALUES ('2005.11401', 'deep_extract_v1', 'm', 'h', 'failed',"
            " NULL, '2026-12-07 00:00:00')",
            "1 `deep_insights` row",
        ),
        (
            "INSERT INTO courses (topic_id, format, version, is_current, inputs, document,"
            " built_at) VALUES (1, 2, 1, 1, '{}', '{}', '2026-12-07 00:00:00')",
            "1 A4 course",
        ),
        (
            "INSERT INTO jobs (id, topic_id, status, stage, progress, stage_detail, checkpoint,"
            " created_at, attempts, cost_inr) VALUES ('00000000000000000000000000000001', 1,"
            " 'running', 'course', 0, '{}', '{}', '2026-12-07 00:00:00', 0, 0)",
            "1 job",
        ),
        (
            "INSERT INTO llm_calls (purpose, model, prompt_version, attempt, cached, status,"
            " subject_key, created_at) VALUES ('lesson', 'm', 'lesson_v1', 1, 0, 'in_flight',"
            " 'lesson:rag/1.1', '2026-12-07 00:00:00')",
            "1 request",
        ),
        (
            "INSERT INTO curriculum_concepts (slug, label, aliases, kind, level, origin,"
            " updated_at) VALUES ('x', 'X', '[]', 'foundation', 1, 'reviewed',"
            " '2026-12-07 00:00:00')",
            "1 model-written or reviewed curriculum row",
        ),
    ],
)
def test_downgrade_refuses_while_the_previous_schema_cannot_hold_a_row(
    db_url: str, seed: str, message: str
):
    cfg = _cfg(db_url)
    command.upgrade(cfg, "head")
    engine = make_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text(_TOPIC_SQL))
    with Session(engine) as session:  # the models describe this (head) schema
        _paper(session)
        session.commit()
    with engine.begin() as conn:
        conn.execute(text(seed))

    with pytest.raises(RuntimeError, match=f"refusing to downgrade 0008: .*{message}"):
        command.downgrade(cfg, "0007")

    with engine.connect() as conn:  # nothing was changed
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0008"
    assert "lessons" in inspect(engine).get_table_names()
    engine.dispose()


# ---------------------------------------------------------------------- constraints
def test_course_primer_columns_match_the_format(session: Session):
    topic = _topic(session)
    session.add(
        Course(
            topic_id=topic.id,
            format=COURSE_FORMAT_A4,
            version=1,
            primer_sha256="x",
            primer_reviewed=False,
            inputs={},
            document={},
            built_at=BUILT,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    topic = _topic(session)
    session.add(
        Course(
            topic_id=topic.id,
            format=COURSE_FORMAT_B0,
            version=1,
            inputs={},
            document={},
            built_at=BUILT,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    topic = _topic(session)
    session.add(
        Course(topic_id=topic.id, format=3, version=1, inputs={}, document={}, built_at=BUILT)
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_lesson_scope_matches_its_topic(session: Session):
    topic = _topic(session)
    session.add(
        Lesson(
            key="rag/1.1",
            version=1,
            scope=LessonScope.LIBRARY,
            topic_id=topic.id,
            writer="w",
            inputs={},
            document={},
            sha256="h",
            verification_log=[],
            built_at=BUILT,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    session.add(
        Lesson(
            key="rag/1.1",
            version=1,
            scope=LessonScope.TOPIC,
            topic_id=None,
            writer="w",
            inputs={},
            document={},
            sha256="h",
            verification_log=[],
            built_at=BUILT,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_support_verdict_matches_its_method(session: Session):
    passage = _passage(session)
    lesson = LessonRepository(session).create(
        _lesson_record(), [ClaimRecord("b1", 0, ClaimLabel.TEACHING, "A sentence.")]
    )
    claim_id = lesson.claims[0].id
    for bad in (
        ClaimSupport(claim_id=claim_id, method=SupportMethod.MODEL_CHECK, passage_id=passage.id),
        ClaimSupport(
            claim_id=claim_id, method=SupportMethod.MODEL_CHECK, verdict=SupportVerdict.SUPPORTS
        ),
        ClaimSupport(
            claim_id=claim_id,
            method=SupportMethod.SPAN,
            passage_id=passage.id,
            verdict=SupportVerdict.SUPPORTS,
        ),
    ):
        with session.begin_nested():
            session.add(bad)
            with pytest.raises(IntegrityError):
                session.flush()
            session.rollback()


def test_a_passage_that_supports_a_claim_cannot_be_deleted(session: Session):
    passage = _passage(session)
    LessonRepository(session).create(
        _lesson_record(),
        [
            ClaimRecord(
                "b1",
                0,
                ClaimLabel.TEACHING,
                "A sentence.",
                (SupportRecord(SupportMethod.MODEL_CHECK, passage.id, SupportVerdict.SUPPORTS),),
            )
        ],
    )
    session.commit()
    with pytest.raises(IntegrityError):  # purging the source would cascade to the passage
        session.execute(text("DELETE FROM sources"))
    session.rollback()
    assert session.scalar(select(Passage.id)) == passage.id


def test_deleting_a_lesson_cascades_to_claims_support_and_reviews(session: Session):
    passage = _passage(session)
    lessons = LessonRepository(session)
    lesson = lessons.create(
        _lesson_record(),
        [
            ClaimRecord(
                "b1",
                0,
                ClaimLabel.RESEARCH,
                "Quoted.",
                (SupportRecord(SupportMethod.SPAN, passage.id),),
            )
        ],
    )
    lessons.add_review(lesson, reviewer="owner", reviewed_at=BUILT, verdict=ReviewVerdict.APPROVED)
    session.commit()
    session.execute(text("DELETE FROM lessons"))
    session.commit()
    for table in ("lesson_claims", "claim_support", "lesson_reviews"):
        assert session.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_deep_insight_document_matches_status_and_key_is_unique(session: Session):
    _paper(session)
    session.add(
        DeepInsight(
            paper_id="2005.11401",
            prompt_version="v",
            model="m",
            source_sha256="h",
            status=InsightStatus.FAILED,
            document={"x": 1},
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    _paper(session)
    session.add(
        DeepInsight(
            paper_id="2005.11401",
            prompt_version="v",
            model="m",
            source_sha256="h",
            status=InsightStatus.OK,
            document=None,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_curriculum_level_and_self_prerequisite_are_checked(session: Session):
    session.add(
        CurriculumConcept(
            slug="x",
            label="X",
            aliases=[],
            kind=CurriculumKind.FOUNDATION,
            level=4,
            origin=CurriculumOrigin.AUTHORED,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    row = CurriculumRepository(session).upsert(
        CurriculumRecord("x", "X", (), CurriculumKind.FOUNDATION, 1, CurriculumOrigin.AUTHORED)
    )
    session.add(
        ConceptPrerequisite(concept_id=row.id, requires_id=row.id, origin=CurriculumOrigin.AUTHORED)
    )
    with pytest.raises(IntegrityError):
        session.flush()


# ---------------------------------------------------------------------- repositories
def test_b0_and_a4_courses_have_separate_versions_and_current_rows(session: Session):
    topic = _topic(session)
    courses = CourseRepository(session)
    b0 = courses.create(
        topic_id=topic.id,
        landscape_id=None,
        version=1,
        inputs={},
        document={},
        built_at=BUILT,
        primer_sha256="p",
        primer_reviewed=True,
    )
    a4 = courses.create(
        topic_id=topic.id,
        landscape_id=None,
        version=courses.next_version(topic.id, format=COURSE_FORMAT_A4),
        inputs={},
        document={},
        built_at=BUILT,
        format=COURSE_FORMAT_A4,
    )
    assert a4.version == 1
    assert courses.current_for_topic(topic.id) is b0  # the B0 default is unchanged
    assert courses.current_for_topic(topic.id, format=COURSE_FORMAT_A4) is a4
    a4_v2 = courses.create(
        topic_id=topic.id,
        landscape_id=None,
        version=2,
        inputs={},
        document={},
        built_at=BUILT,
        format=COURSE_FORMAT_A4,
    )
    session.refresh(a4)
    assert (b0.is_current, a4.is_current, a4_v2.is_current) == (True, False, True)
    assert courses.next_version(topic.id) == 2


def test_course_create_refuses_primer_values_that_do_not_fit_the_format(session: Session):
    topic = _topic(session)
    courses = CourseRepository(session)
    with pytest.raises(ValueError, match="B0 course needs"):
        courses.create(
            topic_id=topic.id, landscape_id=None, version=1, inputs={}, document={}, built_at=BUILT
        )
    with pytest.raises(ValueError, match="A4 course has no primer"):
        courses.create(
            topic_id=topic.id,
            landscape_id=None,
            version=1,
            inputs={},
            document={},
            built_at=BUILT,
            format=COURSE_FORMAT_A4,
            primer_sha256="p",
        )
    with pytest.raises(ValueError, match="unknown course format"):
        courses.create(
            topic_id=topic.id,
            landscape_id=None,
            version=1,
            inputs={},
            document={},
            built_at=BUILT,
            format=3,
        )


def test_curriculum_upsert_keeps_the_id_and_edges(session: Session):
    repo = CurriculumRepository(session)
    a = repo.upsert(
        CurriculumRecord(
            "vectors",
            "Vectors",
            ("vector",),
            CurriculumKind.FOUNDATION,
            1,
            CurriculumOrigin.AUTHORED,
        )
    )
    b = repo.upsert(
        CurriculumRecord(
            "embeddings", "Embeddings", (), CurriculumKind.TECHNIQUE, 1, CurriculumOrigin.AUTHORED
        )
    )
    repo.add_prerequisite(b.id, a.id, origin=CurriculumOrigin.AUTHORED)
    again = repo.upsert(
        CurriculumRecord(
            "embeddings",
            "Text embeddings",
            ("embedding",),
            CurriculumKind.TECHNIQUE,
            2,
            CurriculumOrigin.REVIEWED,
        )
    )
    assert again.id == b.id and again.label == "Text embeddings" and again.level == 2
    assert [c.slug for c in repo.prerequisites(b.id)] == ["vectors"]
    assert repo.add_prerequisite(b.id, a.id, origin=CurriculumOrigin.MODEL).origin is (
        CurriculumOrigin.AUTHORED
    )  # an existing edge is returned unchanged
    with pytest.raises(ValueError, match="level"):
        repo.upsert(
            CurriculumRecord("x", "X", (), CurriculumKind.FOUNDATION, 0, CurriculumOrigin.AUTHORED)
        )


def test_prerequisites_stay_acyclic(session: Session):
    repo = CurriculumRepository(session)
    ids = [
        repo.upsert(
            CurriculumRecord(
                slug, slug, (), CurriculumKind.FOUNDATION, 1, CurriculumOrigin.AUTHORED
            )
        ).id
        for slug in ("a", "b", "c")
    ]
    a, b, c = ids
    repo.add_prerequisite(c, b, origin=CurriculumOrigin.AUTHORED)  # c requires b
    repo.add_prerequisite(b, a, origin=CurriculumOrigin.AUTHORED)  # b requires a
    with pytest.raises(CyclicPrerequisite):
        repo.add_prerequisite(a, c, origin=CurriculumOrigin.AUTHORED)  # a -> c -> b -> a
    with pytest.raises(CyclicPrerequisite):
        repo.add_prerequisite(a, a, origin=CurriculumOrigin.AUTHORED)
    assert repo.edges() == sorted([(c, b), (b, a)])
    assert repo.remove_prerequisite(b, a) is True
    repo.add_prerequisite(a, c, origin=CurriculumOrigin.AUTHORED)  # no cycle any more
    assert repo.remove_prerequisite(b, a) is False


def test_lessons_are_versioned_never_edited(session: Session):
    passage = _passage(session)
    topic = _topic(session)
    lessons = LessonRepository(session)
    claims = [
        ClaimRecord("b1", 0, ClaimLabel.TEACHING, "First."),
        ClaimRecord(
            "b1",
            1,
            ClaimLabel.TEACHING,
            "Second.",
            (SupportRecord(SupportMethod.MODEL_CHECK, passage.id, SupportVerdict.SUPPORTS, 0.9),),
        ),
        ClaimRecord(
            "b2",
            0,
            ClaimLabel.METADATA,
            "Published in 2020 (arXiv).",
            (SupportRecord(SupportMethod.METADATA),),
        ),
    ]
    v1 = lessons.create(
        _lesson_record(
            "rag/1.1",
            scope=LessonScope.TOPIC,
            topic_id=topic.id,
            verification_log=[{"rule": "span", "outcome": "dropped"}],
        ),
        claims,
    )
    v2 = lessons.create(
        _lesson_record(
            "rag/1.1", scope=LessonScope.TOPIC, topic_id=topic.id, inputs={"file_sha256": "b"}
        ),
        claims[:1],
    )
    session.commit()
    session.expire_all()

    assert [(r.version, len(r.claims)) for r in lessons.versions("rag/1.1")] == [(1, 3), (2, 1)]
    assert lessons.latest("rag/1.1").id == v2.id  # type: ignore[union-attr]
    stored = lessons.get("rag/1.1", 1)
    assert stored is not None and stored.id == v1.id
    assert [(c.block_id, c.idx, c.label, c.text) for c in stored.claims] == [
        (c.block_id, c.idx, c.label, c.text) for c in claims
    ]
    support = stored.claims[1].supports[0]
    assert (support.method, support.passage_id, support.verdict, support.score) == (
        SupportMethod.MODEL_CHECK,
        passage.id,
        SupportVerdict.SUPPORTS,
        0.9,
    )
    assert stored.verification_log == [{"rule": "span", "outcome": "dropped"}]
    assert lessons.find_by_inputs("rag/1.1", {"file_sha256": "a"}).id == v1.id  # type: ignore[union-attr]
    assert lessons.find_by_inputs("rag/1.1", {"file_sha256": "zz"}) is None


def test_lesson_create_refuses_inconsistent_records(session: Session):
    topic = _topic(session)
    lessons = LessonRepository(session)
    with pytest.raises(ValueError, match="library lesson has no topic"):
        lessons.create(_lesson_record(topic_id=topic.id), [])
    with pytest.raises(ValueError, match="duplicate claim"):
        lessons.create(
            _lesson_record(),
            [ClaimRecord("b", 0, ClaimLabel.GAP, "x"), ClaimRecord("b", 0, ClaimLabel.GAP, "y")],
        )
    with pytest.raises(ValueError, match="model_check"):
        lessons.create(
            _lesson_record(),
            [
                ClaimRecord(
                    "b",
                    0,
                    ClaimLabel.TEACHING,
                    "x",
                    (SupportRecord(SupportMethod.MODEL_CHECK, None, SupportVerdict.SUPPORTS),),
                )
            ],
        )
    with pytest.raises(ValueError, match="model_check"):
        lessons.create(
            _lesson_record(),
            [
                ClaimRecord(
                    "b",
                    0,
                    ClaimLabel.TEACHING,
                    "x",
                    (SupportRecord(SupportMethod.SPAN, None, SupportVerdict.SUPPORTS),),
                )
            ],
        )
    assert session.scalar(select(Lesson.id)) is None


def test_a_review_names_exactly_one_lesson_version(session: Session):
    lessons = LessonRepository(session)
    v1 = lessons.create(_lesson_record(), [])
    v2 = lessons.create(_lesson_record(inputs={"file_sha256": "b"}), [])
    review = lessons.add_review(
        v1, reviewer="owner", reviewed_at=BUILT, verdict=ReviewVerdict.APPROVED, notes="ok"
    )
    assert (review.lesson_id, review.lesson_version) == (v1.id, 1)
    assert lessons.reviews(v1.id) == [review]
    assert lessons.reviews(v2.id) == []


def test_deep_insights_are_reused_until_the_full_text_changes(session: Session):
    _paper(session)
    repo = DeepInsightRepository(session)
    repo.save(
        "2005.11401",
        "deep_extract_v1",
        "m",
        "h1",
        status=InsightStatus.OK,
        document={"findings": []},
    )
    session.commit()
    assert repo.get_reusable("2005.11401", "deep_extract_v1", "m", "h1") is not None
    assert repo.get_reusable("2005.11401", "deep_extract_v1", "m", "h2") is None  # stale
    assert repo.get_reusable("2005.11401", "deep_extract_v1", "other", "h1") is None

    repo.save(
        "2005.11401", "deep_extract_v1", "m", "h2", status=InsightStatus.FAILED, document=None
    )
    session.commit()
    rows = session.scalars(select(DeepInsight)).all()
    assert [(r.source_sha256, r.status, r.document) for r in rows] == [
        ("h2", InsightStatus.FAILED, None)
    ]
    with pytest.raises(ValueError, match="failed deep insight"):
        repo.save(
            "2005.11401", "deep_extract_v1", "m", "h2", status=InsightStatus.OK, document=None
        )


def test_request_ledger_stores_the_subject_key(db_engine: Engine):
    with Session(db_engine) as session:
        topic = _topic(session)
        jobs = JobRepository(session)
        job = jobs.create(topic.id)
        jobs.start(job)
        session.commit()
        info = AttemptInfo(
            "lesson", "claude-haiku-5-5", "lesson_v1", None, 1, subject_key="lesson:rag/1.1"
        )
        DatabaseLedger(session, job, policy()).reserve(info, 0.01)
        call = LLMCallRepository(session).open_request(
            purpose="extract", model="m", prompt_version="v1"
        )
        session.commit()
        stored = session.scalars(select(LLMCall).order_by(LLMCall.id)).all()
        assert [c.subject_key for c in stored] == ["lesson:rag/1.1", None]
        assert call.subject_key is None
        assert job.status is JobStatus.RUNNING
