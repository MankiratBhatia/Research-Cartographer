"""Graph DTOs for the frontend (plan sections 6.3 and 11.4).

Placed in `app/graph` so the serialiser (here) and a future `app/api` router (above it)
can both import them without any upward import. Pydantic only; no application imports.

Fields beyond plan 6.3 are additive: paper nodes carry the plan 11.4 `year`, `role` and
`theme_id` (role and theme are None until Phase 6 fills them), concept nodes carry the
topic-local `mention_count`; derived edges (RELATED_TO) carry `derived`, `rule`,
`co_papers`, `n_papers`, `pmi` and `support`, which are None on stored edges.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class GraphNodeDTO(_Frozen):
    id: str  # "paper:<arxiv id>" or "concept:<id>"
    type: Literal["paper", "concept"]
    label: str
    kind: str | None = None  # concepts: the stored kind
    size: float
    year: int | None = None  # papers
    role: str | None = None  # papers; Phase 6
    theme_id: int | None = None  # papers; Phase 6
    mention_count: int | None = None  # concepts: topic-local
    meta: dict[str, Any] = Field(default_factory=dict)


class SupportDTO(_Frozen):
    paper_id: str
    source_insight_ids: list[int]
    target_insight_ids: list[int]


class GraphEdgeDTO(_Frozen):
    source: str
    target: str
    relation: str
    weight: float
    evidence_insight_id: int | None = None  # None only on derived edges
    derived: bool = False
    rule: str | None = None
    co_papers: int | None = None
    n_papers: int | None = None
    pmi: float | None = None
    support: list[SupportDTO] | None = None

    @model_validator(mode="after")
    def _provenance(self) -> GraphEdgeDTO:
        """A stored edge cites its insight; a derived edge cites its rule and support."""
        if not self.derived:
            if self.evidence_insight_id is None:
                raise ValueError(f"stored edge {self.source} -> {self.target} has no insight")
            return self
        if self.evidence_insight_id is not None:
            raise ValueError("a derived edge has no evidence_insight_id")
        if not self.rule:
            raise ValueError("a derived edge needs its rule")
        if not self.support:
            raise ValueError("a derived edge needs non-empty support")
        return self


class GraphDTO(_Frozen):
    nodes: list[GraphNodeDTO]
    edges: list[GraphEdgeDTO]
    meta: dict[str, Any] = Field(default_factory=dict)


def to_json(graph: GraphDTO) -> str:
    """Stable JSON text: sorted keys, two-space indent, trailing newline."""
    return json.dumps(graph.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"
