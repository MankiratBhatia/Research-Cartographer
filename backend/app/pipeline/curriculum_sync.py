"""Write the YAML concept library into the database (learning step A4.4, plan section 3.3).

`make curriculum-sync` (`scripts/curriculum_sync.py`). The library file is
`<data_dir>/curriculum/concepts.yaml` (`library_path(settings)`), validated by
`app.learn.curriculum.load_library`: unknown keys, duplicate slugs, unknown kinds, levels outside
1 to 3, text that is not plain, unknown or repeated prerequisites, self-loops and cycles are all
refused there, and nothing is written.

In ONE transaction:

- every entry is inserted, or updated in place by slug (`CurriculumRepository.upsert`, origin
  `authored`; its id and edges are kept). **Provenance is never rewritten:** a stored entry
  whose origin is `model` or `reviewed` is left exactly as it is (origin, label, aliases, kind,
  level, link) and listed in the report as kept with its origin; the file's edges still attach
  to it;
- `concept_id` links the entry to a Phase 5 concept: the first of its `link_terms` whose
  normalised form (`app.graph.normalise.normalise_label`) is a stored concept's `label_norm`,
  else an alias's `alias_norm`; no link term, or none stored, gives NULL;
- the `authored` prerequisite edges become exactly the file's: an authored edge the file no
  longer has is removed (a `model` or `reviewed` edge is never removed or relabelled: when the
  file has the same edge, the stored one is kept with its origin and listed), then every file
  edge is added through
  `CurriculumRepository.add_prerequisite`, which refuses an edge that would close a cycle with
  the edges already stored (a `model` or `reviewed` edge a future step wrote, say). A refused
  edge rolls the whole sync back: nothing is written (`CurriculumSyncError`).

A stored entry that is no longer in the file is left as it is (lessons and courses never point
to curriculum rows by key, but deleting rows is not this tool's call); the report lists it.

The course stage (`app.pipeline.course_build`) reads the YAML file itself (its sha256 is in the
re-run key), so a course can be built without a sync; the rows serve the API (A4.6).

No model request, no network, no job.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.graph.normalise import normalise_label
from app.learn.curriculum import Library, LibraryError, load_library
from app.storage.models import (
    Concept,
    ConceptAlias,
    ConceptPrerequisite,
    CurriculumKind,
    CurriculumOrigin,
)
from app.storage.repositories import CurriculumRecord, CurriculumRepository, CyclicPrerequisite

log = structlog.get_logger(__name__)


class CurriculumSyncError(Exception):
    """The library file is invalid, or an edge would close a cycle; nothing was written."""


@dataclass
class SyncReport:
    path: Path
    sha256: str
    concepts: int = 0
    inserted: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    linked: dict[str, int] = field(default_factory=dict)  # slug -> Phase 5 concept id
    edges_added: int = 0
    edges_removed: int = 0
    not_in_file: list[str] = field(default_factory=list)
    kept: dict[str, str] = field(default_factory=dict)  # slug -> origin of a non-authored row
    edges_kept: dict[str, str] = field(default_factory=dict)  # "a -> b" -> origin


def library_path(settings: Settings) -> Path:
    return settings.data_dir / "curriculum" / "concepts.yaml"


def _link(session: Session, terms: tuple[str, ...]) -> int | None:
    for term in terms:
        norm = normalise_label(term)
        if not norm:
            continue
        concept_id = session.scalar(select(Concept.id).where(Concept.label_norm == norm))
        if concept_id is None:
            concept_id = session.scalar(
                select(ConceptAlias.concept_id)
                .where(ConceptAlias.alias_norm == norm)
                .order_by(ConceptAlias.concept_id)
                .limit(1)
            )
        if concept_id is not None:
            return int(concept_id)
    return None


def sync_curriculum(
    session: Session, *, settings: Settings | None = None, path: Path | None = None
) -> SyncReport:
    """Write the library file into `curriculum_concepts` and `concept_prerequisites` (module
    docstring). Raises `CurriculumSyncError` with nothing written."""
    settings = settings or get_settings()
    file = path or library_path(settings)
    try:
        library: Library = load_library(file)
    except LibraryError as exc:
        raise CurriculumSyncError(str(exc)) from exc
    report = SyncReport(path=file, sha256=library.sha256, concepts=len(library.concepts))
    repo = CurriculumRepository(session)
    try:
        before = {row.slug: row for row in repo.all()}
        snapshot = {
            slug: (row.label, list(row.aliases), row.kind, row.level, row.origin, row.concept_id)
            for slug, row in before.items()
        }
        ids: dict[str, int] = {}
        for concept in library.concepts:
            stored = before.get(concept.slug)
            if stored is not None and stored.origin is not CurriculumOrigin.AUTHORED:
                ids[concept.slug] = stored.id  # never turned into `authored`
                report.kept[concept.slug] = stored.origin.value
                continue
            linked = _link(session, concept.link_terms)
            row = repo.upsert(
                CurriculumRecord(
                    slug=concept.slug,
                    label=concept.label,
                    aliases=concept.aliases,
                    kind=CurriculumKind(concept.kind),
                    level=concept.level,
                    origin=CurriculumOrigin.AUTHORED,
                    concept_id=linked,
                )
            )
            ids[concept.slug] = row.id
            if linked is not None:
                report.linked[concept.slug] = linked
            after = (row.label, list(row.aliases), row.kind, row.level, row.origin, row.concept_id)
            if concept.slug not in snapshot:
                report.inserted.append(concept.slug)
            elif snapshot[concept.slug] != after:
                report.updated.append(concept.slug)
            else:
                report.unchanged.append(concept.slug)
        report.not_in_file = sorted(set(before) - set(ids))

        wanted = {(ids[a], ids[b]) for a, b in library.edges()}
        authored = session.scalars(
            select(ConceptPrerequisite).where(
                ConceptPrerequisite.origin == CurriculumOrigin.AUTHORED
            )
        ).all()
        for edge in authored:
            if (edge.concept_id, edge.requires_id) not in wanted:
                repo.remove_prerequisite(edge.concept_id, edge.requires_id)
                report.edges_removed += 1
        session.flush()
        origins = {
            (e.concept_id, e.requires_id): e.origin
            for e in session.scalars(select(ConceptPrerequisite))
        }
        for concept_slug, requires_slug in library.edges():
            pair = (ids[concept_slug], ids[requires_slug])
            if pair in origins:
                if origins[pair] is not CurriculumOrigin.AUTHORED:
                    report.edges_kept[f"{concept_slug} -> {requires_slug}"] = origins[pair].value
                continue
            try:
                repo.add_prerequisite(*pair, origin=CurriculumOrigin.AUTHORED)
            except CyclicPrerequisite as exc:
                raise CurriculumSyncError(
                    f"{concept_slug} -> {requires_slug} would close a cycle with the stored "
                    "prerequisites; nothing was written"
                ) from exc
            report.edges_added += 1
        session.commit()
    except BaseException:
        session.rollback()
        raise
    log.info(
        "curriculum_synced",
        concepts=report.concepts,
        inserted=len(report.inserted),
        updated=len(report.updated),
        edges_added=report.edges_added,
        edges_removed=report.edges_removed,
    )
    return report
