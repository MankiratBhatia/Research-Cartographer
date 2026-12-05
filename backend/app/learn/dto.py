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

Lesson page fields (L1): `idea` and each level's `explain` paragraphs are primer background
too (never citations); `diagram` is a flow of boxes for the client to draw; `models` names
interactive examples the client draws with made-up data; `try_it` holds the top papers for a
few fixed questions by keyword search (BM25), by meaning (the embedder) and by both (reciprocal
rank fusion), computed by NOVARA over the course's papers: a demonstration, not an evaluation.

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
Tone = Literal["plain", "first", "second", "result"]
ModelName = Literal["hybrid-walkthrough", "rank-fusion"]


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
    explain: list[str] = Field(description="Primer paragraphs explaining the lesson at this level.")
    background: list[BlockDTO]
    evidence: list[SentenceEvidenceDTO]
    gap: bool = Field(description="Searched, but too few sentences were found.")


class CheckDTO(_Model):
    question: str
    options: list[str]
    answer: int = Field(ge=0, description="Index of the right option.")
    why: str


class DiagramNodeDTO(_Model):
    title: str
    sub: str | None
    tone: Tone


class DiagramDTO(_Model):
    description: str = Field(description="The diagram in words, for readers who cannot see it.")
    columns: list[list[DiagramNodeDTO]] = Field(
        description="Left to right; every box in a column leads to every box in the next."
    )


class TryHitDTO(_Model):
    paper_id: str
    title: str
    year: int | None


class TryQueryDTO(_Model):
    query: str
    keyword: list[TryHitDTO] = Field(description="Top papers by BM25 over title and abstract.")
    meaning: list[TryHitDTO] = Field(description="Top papers by embedding similarity.")
    both: list[TryHitDTO] = Field(description="Top papers by reciprocal rank fusion of the two.")
    shared: int = Field(ge=0, description="Papers in both the keyword and the meaning lists.")


class TryItDTO(_Model):
    papers: int = Field(ge=0, description="Papers searched: the course's papers with an abstract.")
    top: int = Field(ge=1)
    bm25_k1: float
    bm25_b: float
    embedding_model: str
    rrf_k: int = Field(ge=1)
    queries: list[TryQueryDTO]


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
    idea: str | None = Field(description="The lesson in one sentence (primer background).")
    diagram: DiagramDTO | None
    models: list[ModelName]
    try_it: TryItDTO | None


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
