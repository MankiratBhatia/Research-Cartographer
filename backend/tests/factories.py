"""Builders for test data. Papers are real `PaperDTO`s, so tests also prove that the
ingestion DTO satisfies the storage layer's `PaperLike` protocol."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.ingestion.models import AuthorDTO, PaperDTO

BASE_TIME = datetime(2024, 1, 1, tzinfo=UTC)


def make_dto(
    n: int = 1,
    *,
    title: str | None = None,
    authors: list[str] | None = None,
    version: int = 1,
    updated_days: int = 0,
    **overrides: object,
) -> PaperDTO:
    """Paper number `n` with an id like `2401.00001`; everything is deterministic."""
    fields: dict[str, object] = {
        "id": f"2401.{n:05d}",
        "version": version,
        "title": title or f"Paper number {n}",
        "abstract": f"Abstract of paper {n}.",
        "authors": [
            AuthorDTO(name=a) for a in (authors if authors is not None else [f"Author {n}"])
        ],
        "primary_category": "cs.CL",
        "categories": ["cs.CL", "cs.LG"],
        "published_at": BASE_TIME + timedelta(days=n),
        "updated_at": BASE_TIME + timedelta(days=n + updated_days),
        "pdf_url": f"https://arxiv.org/pdf/2401.{n:05d}v{version}",
        "abs_url": f"https://arxiv.org/abs/2401.{n:05d}v{version}",
    }
    fields.update(overrides)
    return PaperDTO(**fields)  # type: ignore[arg-type]


def make_dtos(count: int, **kwargs: object) -> list[PaperDTO]:
    return [make_dto(i, **kwargs) for i in range(1, count + 1)]  # type: ignore[arg-type]
