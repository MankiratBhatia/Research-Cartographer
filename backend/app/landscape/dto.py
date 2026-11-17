"""The landscape document (plan sections 6.3 and 12): the contract of Phase 6.

This file is the scoring contract of `docs/EVALUATION_PROTOCOL_PHASE_6.md` (section 3): the
evaluation harness reads these fields, so a change here is a change to that contract and
needs a deviation entry there. Fields beyond plan 6.3 are additive.

Dependency rule: Pydantic and `app.graph.dto` only (itself Pydantic only), so a future
`app/api` router can import it without any upward import.

Identity and stability. Themes are identified by `rank` (1-based, stable across builds of
the same inputs). The volatile fields, which differ between two builds of the same inputs,
are: `landscape_id`, `version`, `job_id`, `ThemeDTO.id`, every `theme_id`,
`provenance.generated_at`, the date derived from it (`coverage["numbers"]["generated_on"]`
and the date inside `coverage["statement"]`), and the latency and cost figures inside
`coverage["llm"]`. Everything else is byte-stable (`to_json`).

Every shown string that comes from a model or from paper text (theme titles, descriptions,
`distinguishes_from`, overview sentences) satisfies the plain-text rule of
`app.landscape.text`: letters, digits, spaces and a short list of punctuation; no markup, no
URLs. `overview_md` is citation-marked plain prose, never Markdown or HTML to be rendered:
a client shows it as text and builds links only from `[arXiv:ID]` markers. Paper titles,
concept labels and open-problem text and quotes are stored text shown verbatim: they are NOT
held to that rule, so a client must render them as text too, never as markup. The same
holds for everything inside `coverage`: its `raw` / `retry` label records and its stripped
overview sentences are the model's rejected text, kept for the record and never to be shown
as anything but inert text.

The model's replies have the shapes of `app.landscape.replies` (`LabelReply`,
`OverviewReply`). `overview_md` is the kept sentences only, in the model's order, as
paragraphs separated by one blank line: no headings, no list bullets, nothing added. The
document is written to `<settings.data_dir>/out/<slug>.json`.

What is persisted where (no schema change in Phase 6). Columns of `landscapes`, `themes` and
`landscape_papers` hold what plan 6.2 lists. Everything this document has that those columns
do not (clustering record, `label_source`, `fallback_basis`, `distinguishes_from`,
`overview_source`, `undated_papers`, the provenance detail) is stored inside the
`landscapes.coverage` JSON, with two exceptions that live in the landscape job's checkpoint
(`jobs.checkpoint["map"]`, written in the same transaction and never changed once the job is
complete): `usable_paper_ids` (the `usable` flags) and `graph` (what the graph was serialised
with: the graph job, its finish time, the display caps and the meta). So the document
reloaded from the database equals the one written to `data/out/<slug>.json`, and a landscape
whose job row is gone cannot be reloaded. The graph itself is not stored as JSON: it is
re-serialised from the landscape-scoped edges and the shared `concepts` and `papers` rows, so
a later change to those rows (a re-ingest, another topic's graph build, a re-extraction)
makes a later reload differ from the file written at build time.

Landscape-scoped edges are copies of the global edges that a USABLE selected paper's
checkpoint insight produced (the edge's `insight_id` is that insight's id). Edges a selected
paper carries from any other insight (another topic's build, another model) are not part of
the landscape, so a non-usable paper contributes no concept to the graph or the timeline.

`coverage` is a JSON object with these keys (raw = the model's reply before any retry or
stripping; final = what is shown):

- `statement`: the coverage statement, shown verbatim (plan 12.6).
- `numbers`: every number in the statement as a field: `queries`, `papers_found`,
  `papers_ranked`, `papers_selected`, `papers_usable`, `extraction` (`{"ok", "unusable",
  "failed", "missing"}` counts over the selected papers), `year_min`, `year_max`,
  `generated_on` (date), `extraction_model`, `extraction_prompt_version`,
  `embedding_model`, `landscape_model`, `label_prompt_version`, `overview_prompt_version`.
- `clustering`, `overview_source`, `undated_papers`: copies of the document's fields.
- `labels`: `stoplist` (the validator's connectives), `retried` (bool), and `themes`: one
  entry per theme with `rank`, `vocabulary` (`{"concepts": [...], "titles": [...]}` exactly
  as rendered in the fact sheet, so after `app.landscape.factsheet.sanitise`; `titles` is
  parallel to the theme's `paper_ids` and `concepts` to its `concept_ids`), `raw` and
  `retry` (each None or `{"title", "description",
  "distinguishes_from", "distinguishes_from_cluster", "title_violations",
  "description_violations", "distinguishes_from_violations"}`, the violations being the
  offending words and `distinguishes_from_cluster` the reply's own value, kept even when
  the clause is dropped),
  `label_source`, `fallback_basis`, `distinguishes_from`, `distinguishes_from_rank` (the
  rank of the theme the shown clause contrasts with, or None).
- `overview`: `allowed_ids` (the arXiv ids supplied to the model), `sheet` (the overview fact
  sheet text exactly as sent, the block delimiters included: its number tokens and listed ids
  are what the sentence rules are checked against), `replies` (one entry per
  usable reply, in order, told apart by `purpose`; an unusable reply has no entry, only an
  event; each `{"purpose", "sentences": [{"text", "markers", "status"}], "total",
  "stripped_invalid", "stripped_uncited", "stripped_unsafe"}`), `template` (bool). A
  sentence's `status` is `kept`; `stripped_invalid` (a well-formed marker outside the
  allowed set); `stripped_uncited` (no valid marker, or a heading line, whatever it
  cites); or `stripped_unsafe` (validly cited,
  but it holds a malformed marker, a marker that does not stand alone, citation-like text
  outside a marker, a character outside the plain-text rule of `app.landscape.text` (a line
  break included), a number that is neither in the fact sheet's text nor one of its
  counts (papers selected, a theme's rank or size), or a list-item or symbol start;
  the exact rule is in `app.landscape.narrator`).
- `llm`: `requests`, `cost_inr` (known spend), `unknown_cost_requests`,
  `unknown_cost_worst_inr`, and `events`: `[{"section": "label" | "overview", "kind":
  "unusable" | "transport" | "budget"}]`.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.graph.dto import GraphDTO

LabelSource = Literal["llm", "llm_retry", "fallback"]
# `theme_number`: no concept label and no member title gave a usable title ("Theme 3").
FallbackBasis = Literal["concepts", "top_paper_title", "theme_number"]
OverviewSource = Literal["llm", "llm_retry", "template"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ConceptRefDTO(_Frozen):
    id: int
    label: str


class ClusteringDTO(_Frozen):
    """How the themes were found. Ward linkage on the unit vectors; silhouettes use cosine
    distance and are computed on the assignment after singleton clusters were merged.

    For every k in [3, 8] (k <= papers - 1) the dendrogram is cut at k and singletons are
    merged. The chosen k has the best silhouette among the candidates that leave at least
    3 themes (among all candidates if none does); ties within 1e-9 go to the smallest k.
    A single remaining theme has silhouette 0.0 by convention.
    """

    k: int  # final number of themes: `candidate_themes[k_before_merge]`
    k_before_merge: int  # the chosen cut
    silhouette: float  # of the final assignment: `candidate_silhouettes[k_before_merge]`
    candidate_silhouettes: dict[int, float]  # every k tried -> silhouette after the merge
    candidate_themes: dict[int, int]  # every k tried -> number of themes after the merge


class ThemeDTO(_Frozen):
    id: int  # database id; volatile
    rank: int  # 1-based; the stable identity
    title: str
    description: str
    distinguishes_from: str | None = None
    paper_ids: list[str]  # members, in rank order
    concept_ids: list[int]  # the theme's top concepts (at most 10), most frequent first
    concept_labels: list[str]  # parallel to `concept_ids`
    coherence: float | None  # the theme's mean silhouette
    label_source: LabelSource
    fallback_basis: FallbackBasis | None = None  # set exactly when the label is a fallback

    @model_validator(mode="after")
    def _consistent(self) -> ThemeDTO:
        if len(self.concept_ids) != len(self.concept_labels):
            raise ValueError("concept_ids and concept_labels must be parallel")
        if (self.label_source == "fallback") != (self.fallback_basis is not None):
            raise ValueError("fallback_basis is set exactly when label_source is 'fallback'")
        if not self.title.strip():
            raise ValueError("a theme title is never empty")
        if len(self.paper_ids) < 2:
            raise ValueError("a theme has at least two papers")
        return self


class LandscapePaperDTO(_Frozen):
    paper_id: str
    title: str
    abs_url: str | None
    published_at: datetime | None
    year: int | None
    rank: int
    final_score: float
    breakdown: dict[str, Any]  # `ScoreBreakdown.as_dict()`
    role: str
    theme_id: int  # volatile; every selected paper is in exactly one theme
    theme_rank: int
    usable: bool  # has an `ok` insight (protocol contract C3)


class TimelineBucketDTO(_Frozen):
    year: int
    count: int
    top_paper_ids: list[str]  # at most 3, by rank
    new_concepts: list[ConceptRefDTO]  # shown concepts first mentioned, in this landscape, here


class ProblemMemberDTO(_Frozen):
    """One extracted limitation, with the quote that grounds it. Never generated."""

    paper_id: str
    insight_id: int
    text: str  # `insights.limitations[i]`, as stored
    quote: str
    evidence_span_id: int


class OpenProblemDTO(_Frozen):
    rank: int
    text: str  # the representative member's text, verbatim
    representative: ProblemMemberDTO
    frequency: int  # distinct papers among the members
    members: list[ProblemMemberDTO]  # paper rank order, then list order

    @model_validator(mode="after")
    def _cited(self) -> OpenProblemDTO:
        if not self.members or self.representative not in self.members:
            raise ValueError("an open problem's representative is one of its members")
        if self.text != self.representative.text:
            raise ValueError("an open problem's text is its representative's, verbatim")
        return self


class ProvenanceDTO(_Frozen):
    extraction_model: str
    extraction_prompt_version: str
    landscape_model: str
    label_prompt_version: str
    overview_prompt_version: str
    embedding_model: str
    generated_at: datetime  # volatile


class LandscapeDTO(_Frozen):
    topic: str
    slug: str
    landscape_id: int  # volatile
    version: int  # volatile
    job_id: str | None  # volatile
    overview_md: str
    overview_source: OverviewSource
    clustering: ClusteringDTO
    themes: list[ThemeDTO]  # by rank
    papers: list[LandscapePaperDTO]  # every selected paper, by rank
    graph: GraphDTO  # paper nodes carry `role` and `theme_id`
    timeline: list[TimelineBucketDTO]  # every year from the first to the last, empty ones too
    undated_papers: int  # selected papers with no publication date (in no bucket)
    open_problems: list[OpenProblemDTO]  # at most 5
    coverage: dict[str, Any] = Field(default_factory=dict)  # keys: see the module docstring
    provenance: ProvenanceDTO


def to_json(landscape: LandscapeDTO) -> str:
    """Stable JSON text: sorted keys, two-space indent, trailing newline."""
    return json.dumps(landscape.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"
