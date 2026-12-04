"""The course document (R3.2 step B0): what `GET /api/landscapes/{slug}/course` returns.

A course has two kinds of content, and a client must keep them apart:

- `background`: text from the topic's curated primer (`data/primers/<slug>.yaml`), written
  outside the app (`primer.ai_drafted` says whether an AI assistant drafted it). Each block
  says whether it is `general` background, an `example` made up to illustrate, or a fact
  `app` about NOVARA itself. It is not research evidence. While
  `primer.reviewed` is false, the owner has not yet reviewed it.
- `evidence`: sentences copied verbatim from stored abstracts, chosen by fixed rules, each
  with its paper, its offsets in the abstract and the rule-given role. No model wrote,
  shortened or paraphrased any of it.

`gap` is true when a level's evidence search found too few sentences: the client says the
stored papers do not cover it, instead of filling the space. Every text field is plain
text and must be rendered as inert text.

Dependency rule: Pydantic only, so a router can import it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Level = Literal["beginner", "intermediate", "technical"]
BlockKind = Literal["general", "example", "app"]
Role = Literal["definition", "motivation", "mechanism", "result", "limitation", "other"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BlockDTO(_Model):
    kind: BlockKind
    text: str


class SentenceEvidenceDTO(_Model):
    paper_id: str = Field(description="arXiv id of the paper the sentence comes from.")
    title: str
    year: int | None
    on_map: bool = Field(
        description="The paper is on the landscape the course was built from (`landscape_version`)."
    )
    text: str = Field(description="The sentence, verbatim from the stored abstract.")
    char_start: int = Field(ge=0, description="Offset of the sentence in the abstract.")
    char_end: int = Field(ge=0)
    role: Role
    terms: list[str] = Field(description="The lesson's search terms the sentence contains.")


class LevelDTO(_Model):
    level: Level
    background: list[BlockDTO]
    evidence: list[SentenceEvidenceDTO]
    gap: bool = Field(description="Searched, but too few sentences were found.")


class CheckDTO(_Model):
    question: str
    options: list[str]
    answer: int = Field(ge=0, description="Index of the right option.")
    why: str


class LessonDTO(_Model):
    id: str
    title: str
    short: str
    needs: list[str] = Field(description="Ids of the lessons this one builds on.")
    stages: list[str] = Field(description="The pipeline stages the lesson is about.")
    searched: bool = Field(description="False when the primer gives no search terms.")
    levels: list[LevelDTO] = Field(description="Beginner, intermediate, technical, in order.")
    gap_note: str | None = Field(description="Primer note on what stored papers do not cover.")
    check: CheckDTO | None


class ConceptEvidenceDTO(_Model):
    concept_id: int
    label: str
    kind: str
    papers: int = Field(ge=0, description="Distinct papers with a matching sentence.")
    evidence: list[SentenceEvidenceDTO]


class GapDTO(_Model):
    lesson: str
    level: Level


class CourseCoverageDTO(_Model):
    scope_topics: list[str] = Field(description="Topics whose stored papers were searched.")
    missing_topics: list[str] = Field(description="Related topics named but not stored.")
    papers_in_scope: int = Field(ge=0)
    papers_with_abstract: int = Field(ge=0)
    sentences: int = Field(ge=0)
    gaps: list[GapDTO]
    concepts_considered: int = Field(ge=0)
    concepts_shown: int = Field(ge=0)
    concepts_without_evidence: list[str] = Field(
        description="Map concepts considered but left out: fewer than 3 sentences from 2 papers."
    )


class PrimerInfoDTO(_Model):
    version: int = Field(ge=1)
    sha256: str
    reviewed: bool = Field(description="The owner has reviewed the primer's text.")
    ai_drafted: bool = Field(description="An AI assistant drafted the primer's text.")


class CourseDTO(_Model):
    slug: str
    topic: str
    title: str
    version: int = Field(ge=1)
    built_at: datetime
    landscape_version: int | None
    primer: PrimerInfoDTO
    index_version: str
    notice: str = Field(description="Fixed statement of how the course was made.")
    lessons: list[LessonDTO]
    concepts: list[ConceptEvidenceDTO] = Field(
        description="Map concepts with enough evidence, outside the lessons."
    )
    coverage: CourseCoverageDTO
