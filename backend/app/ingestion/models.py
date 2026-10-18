"""Data contracts produced by the ingestion layer."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field


class AuthorDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str


class PaperDTO(BaseModel):
    """One arXiv paper. `id` is version-stripped (e.g. `2005.11401`)."""

    id: str
    version: int | None = None
    title: str
    abstract: str
    authors: list[AuthorDTO] = Field(default_factory=list)
    primary_category: str | None = None
    categories: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    updated_at: datetime | None = None
    pdf_url: str | None = None
    abs_url: str | None = None
    doi: str | None = None
    comment: str | None = None
    journal_ref: str | None = None


class SearchResult(BaseModel):
    """Outcome of a topic search. An empty result is valid and carries a warning."""

    topic: str
    slug: str
    queries: list[str] = Field(default_factory=list)
    papers: list[PaperDTO] = Field(default_factory=list)
    # Long forms of an unknown acronym learned from the fetched abstracts: (phrase, #papers).
    learned_expansions: list[tuple[str, int]] = Field(default_factory=list)
    raw_count: int = 0
    requests_made: int = 0
    cache_hits: int = 0
    warnings: list[str] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def unique_count(self) -> int:
        return len(self.papers)
