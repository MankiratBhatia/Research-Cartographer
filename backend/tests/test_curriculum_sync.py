"""Learning step A4.4: `app.pipeline.curriculum_sync`, the YAML library into the database.

Insert or update by slug, authored edges made equal to the file's, a cycle refused with nothing
written, an invalid file refused with nothing written, Phase 5 links through `link_terms`."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.pipeline.curriculum_sync import CurriculumSyncError, library_path, sync_curriculum
from app.storage.models import (
    Concept,
    ConceptKind,
    ConceptPrerequisite,
    CurriculumConcept,
    CurriculumKind,
    CurriculumOrigin,
)
from app.storage.repositories import CurriculumRecord, CurriculumRepository
from tests.learn_a4_world import DATA


def settings_for(engine: Engine, data: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=engine.url.render_as_string(hide_password=False),
        data_dir=data,
    )


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data"
    (folder / "curriculum").mkdir(parents=True)
    shutil.copy(DATA / "concepts.yaml", folder / "curriculum" / "concepts.yaml")
    return folder


def edges(session: Session) -> set[tuple[str, str, str]]:
    repo = CurriculumRepository(session)
    slug = {c.id: c.slug for c in repo.all()}
    rows = session.scalars(select(ConceptPrerequisite)).all()
    return {(slug[r.concept_id], slug[r.requires_id], r.origin.value) for r in rows}


def rewrite(data: Path, change: dict[str, dict[str, object]]) -> None:
    path = data / "curriculum" / "concepts.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    for entry in raw["concepts"]:
        entry.update(change.get(entry["slug"], {}))
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def test_the_library_is_inserted_with_its_edges(
    db_session: Session, db_engine: Engine, data: Path
) -> None:
    db_session.add(
        Concept(
            canonical_label="Reciprocal rank fusion",
            label_norm="reciprocal rank fusion",
            kind=ConceptKind.TECHNIQUE,
        )
    )
    db_session.commit()

    report = sync_curriculum(db_session, settings=settings_for(db_engine, data))

    assert report.path == library_path(settings_for(db_engine, data))
    assert sorted(report.inserted) == [
        "bm25",
        "chunking",
        "cosine-similarity",
        "rank-fusion",
        "vectors",
    ]
    rows = {c.slug: c for c in CurriculumRepository(db_session).all()}
    assert rows["cosine-similarity"].aliases == ["cosine"]
    assert rows["rank-fusion"].level == 2 and rows["rank-fusion"].kind is CurriculumKind.TECHNIQUE
    assert all(r.origin is CurriculumOrigin.AUTHORED for r in rows.values())
    assert rows["rank-fusion"].concept_id is not None and report.linked == {
        "rank-fusion": rows["rank-fusion"].concept_id
    }
    assert edges(db_session) == {
        ("cosine-similarity", "vectors", "authored"),
        ("bm25", "vectors", "authored"),
        ("rank-fusion", "bm25", "authored"),
        ("rank-fusion", "cosine-similarity", "authored"),
    }


def test_a_second_sync_updates_in_place_and_matches_the_file(
    db_session: Session, db_engine: Engine, data: Path
) -> None:
    settings = settings_for(db_engine, data)
    sync_curriculum(db_session, settings=settings)
    ids = {c.slug: c.id for c in CurriculumRepository(db_session).all()}
    again = sync_curriculum(db_session, settings=settings)
    assert again.inserted == [] and again.updated == [] and len(again.unchanged) == 5
    assert again.edges_added == 0 and again.edges_removed == 0

    rewrite(
        data,
        {
            "chunking": {"label": "Splitting documents", "prerequisites": ["vectors"]},
            "rank-fusion": {"prerequisites": ["bm25"]},
        },
    )
    third = sync_curriculum(db_session, settings=settings)

    assert third.updated == ["chunking"]
    assert third.edges_added == 1 and third.edges_removed == 1
    rows = {c.slug: c for c in CurriculumRepository(db_session).all()}
    assert {s: r.id for s, r in rows.items()} == ids  # updated in place
    assert rows["chunking"].label == "Splitting documents"
    assert ("rank-fusion", "cosine-similarity", "authored") not in edges(db_session)
    assert ("chunking", "vectors", "authored") in edges(db_session)


def test_an_edge_closing_a_cycle_with_stored_edges_writes_nothing(
    db_session: Session, db_engine: Engine, data: Path
) -> None:
    """The file is acyclic, but a stored edge from another origin (a model or a review)
    would close a cycle with one of its edges: the whole sync is refused."""
    repo = CurriculumRepository(db_session)
    vectors = repo.upsert(
        CurriculumRecord(
            slug="vectors",
            label="Old label",
            aliases=(),
            kind=CurriculumKind.FOUNDATION,
            level=1,
            origin=CurriculumOrigin.REVIEWED,
        )
    )
    bm25 = repo.upsert(
        CurriculumRecord(
            slug="bm25",
            label="BM25",
            aliases=(),
            kind=CurriculumKind.TECHNIQUE,
            level=1,
            origin=CurriculumOrigin.MODEL,
        )
    )
    repo.add_prerequisite(vectors.id, bm25.id, origin=CurriculumOrigin.MODEL)  # vectors needs bm25
    db_session.commit()
    before = (
        [(c.slug, c.label, c.origin) for c in repo.all()],
        edges(db_session),
    )

    with pytest.raises(CurriculumSyncError, match="bm25 -> vectors would close a cycle"):
        sync_curriculum(db_session, settings=settings_for(db_engine, data))

    assert ([(c.slug, c.label, c.origin) for c in repo.all()], edges(db_session)) == before


def test_an_invalid_library_file_writes_nothing(
    db_session: Session, db_engine: Engine, data: Path
) -> None:
    rewrite(data, {"vectors": {"prerequisites": ["rank-fusion"]}})  # a cycle in the file

    with pytest.raises(CurriculumSyncError, match="cycle"):
        sync_curriculum(db_session, settings=settings_for(db_engine, data))

    assert db_session.scalar(select(func.count()).select_from(CurriculumConcept)) == 0


def test_a_stored_entry_missing_from_the_file_is_kept_and_reported(
    db_session: Session, db_engine: Engine, data: Path
) -> None:
    CurriculumRepository(db_session).upsert(
        CurriculumRecord(
            slug="hnsw",
            label="HNSW",
            aliases=(),
            kind=CurriculumKind.TECHNIQUE,
            level=3,
            origin=CurriculumOrigin.AUTHORED,
        )
    )
    db_session.commit()

    report = sync_curriculum(db_session, settings=settings_for(db_engine, data))

    assert report.not_in_file == ["hnsw"]
    assert CurriculumRepository(db_session).by_slug("hnsw") is not None


def test_the_cli_report(db_session: Session, db_engine: Engine, data: Path) -> None:
    from scripts.curriculum_sync import render

    text = render(sync_curriculum(db_session, settings=settings_for(db_engine, data)))

    assert "5 concepts" in text and "4 added, 0 removed" in text


def test_model_and_reviewed_rows_and_edges_are_never_made_authored(
    db_session: Session, db_engine: Engine, data: Path
) -> None:
    """Provenance: a stored `model` or `reviewed` entry keeps its origin and every field;
    a stored edge the file repeats keeps its origin. Both are listed as kept."""
    from scripts.curriculum_sync import render

    repo = CurriculumRepository(db_session)
    vectors = repo.upsert(
        CurriculumRecord(
            slug="vectors",
            label="Vectors, as a model wrote it",
            aliases=("embeddings",),
            kind=CurriculumKind.FOUNDATION,
            level=2,
            origin=CurriculumOrigin.MODEL,
        )
    )
    bm25 = repo.upsert(
        CurriculumRecord(
            slug="bm25",
            label="BM25, reviewed",
            aliases=(),
            kind=CurriculumKind.TECHNIQUE,
            level=1,
            origin=CurriculumOrigin.REVIEWED,
        )
    )
    repo.add_prerequisite(bm25.id, vectors.id, origin=CurriculumOrigin.REVIEWED)
    db_session.commit()

    report = sync_curriculum(db_session, settings=settings_for(db_engine, data))

    assert report.kept == {"bm25": "reviewed", "vectors": "model"}
    assert "vectors" not in report.updated + report.unchanged + report.inserted
    rows = {c.slug: c for c in repo.all()}
    assert (rows["vectors"].origin, rows["vectors"].label, rows["vectors"].aliases) == (
        CurriculumOrigin.MODEL,
        "Vectors, as a model wrote it",
        ["embeddings"],
    )
    assert rows["vectors"].level == 2
    assert (rows["bm25"].origin, rows["bm25"].label) == (
        CurriculumOrigin.REVIEWED,
        "BM25, reviewed",
    )
    assert rows["chunking"].origin is CurriculumOrigin.AUTHORED
    assert report.edges_kept == {"bm25 -> vectors": "reviewed"}
    assert ("bm25", "vectors", "reviewed") in edges(db_session)
    assert ("cosine-similarity", "vectors", "authored") in edges(db_session)  # file edges attach
    text = render(report)
    assert "kept (origin model): vectors" in text
    assert "kept (origin reviewed): bm25" in text
    assert "kept (origin reviewed): edge bm25 -> vectors" in text


def test_the_sync_script_never_loads_the_embedder() -> None:
    """`python -m scripts.curriculum_sync` has no embedder to download: neither it nor the
    module it runs imports `app.ml.embedder` (or sentence-transformers)."""
    import subprocess
    import sys

    code = (
        "import sys; import scripts.curriculum_sync; "
        "bad = [m for m in ('app.ml.embedder', 'sentence_transformers') if m in sys.modules]; "
        "print(bad)"
    )
    root = Path(__file__).resolve().parents[2]
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=root, capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"
