"""The timeline (plan section 12.4): selected papers by publication year, with the concepts
each year brings into this landscape. Pure code, no LLM.

The rules (the application's declared rules of `docs/EVALUATION_PROTOCOL_PHASE_6.md`,
section 3):

- Buckets: one per year from the first to the last dated selected paper, empty years
  included, ascending. `count` = selected papers published that year. A paper with no year
  is in no bucket and is counted in `undated`; with no dated paper the timeline is empty.
- `top_paper_ids`: the bucket's papers by rank (ascending), at most 3.
- `new_concepts`: a concept is a candidate when it is a concept node of the SERIALISED graph
  (`graph.nodes`, the display-pruned set: no second pruning pass is made here) and a stored
  (non-derived) edge in `graph.edges` goes from a landscape paper's node to it, whatever the
  relation. It is placed in the year of the earliest-published landscape paper that mentions
  it, i.e. the smallest year among the dated mentioning papers (landscape-local: the global
  `first_seen_paper_id` is not used). A concept mentioned only by undated papers is placed
  nowhere. Edges from paper nodes that are not landscape papers are ignored, and so are
  derived edges (`RELATED_TO`) and paper -> paper edges.
- Order within `new_concepts` (fixed here; the protocol leaves it open): distinct landscape
  papers mentioning the concept (dated or not) descending, then concept id ascending.

Node ids follow `app.graph.serialise` (`paper:<arXiv id>`, `concept:<integer id>`); a test
pins the prefixes equal. Determinism: no set or dict order reaches the output.

Dependency rule: pure; the standard library, `app.landscape.*` and `app.graph.dto` only. No
session, settings, clock or network.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.graph.dto import GraphDTO
from app.landscape.dto import ConceptRefDTO, TimelineBucketDTO

TOP_PAPERS = 3
PAPER_PREFIX = "paper:"
CONCEPT_PREFIX = "concept:"


@dataclass(frozen=True)
class TimelinePaper:
    paper_id: str  # unversioned arXiv id
    rank: int  # 1-based selection rank
    year: int | None  # publication year; None = undated


@dataclass(frozen=True)
class Timeline:
    buckets: tuple[TimelineBucketDTO, ...]  # every year from the first to the last, ascending
    undated: int  # selected papers with no publication year


def build_timeline(papers: Sequence[TimelinePaper], graph: GraphDTO) -> Timeline:
    """The landscape's year buckets and undated count (rules in the module docstring)."""
    _check(papers)
    by_node = {PAPER_PREFIX + p.paper_id: p for p in papers}
    dated = [p for p in papers if p.year is not None]
    undated = len(papers) - len(dated)
    if not dated:
        return Timeline(buckets=(), undated=undated)

    concepts: dict[str, ConceptRefDTO] = {}
    for node in graph.nodes:
        if node.type == "concept":
            concepts[node.id] = ConceptRefDTO(id=_concept_id(node.id), label=node.label)

    mentioned_by: dict[str, set[str]] = {}
    for edge in graph.edges:
        if edge.derived or edge.target not in concepts or edge.source not in by_node:
            continue
        mentioned_by.setdefault(edge.target, set()).add(edge.source)

    placed: dict[int, list[tuple[int, ConceptRefDTO]]] = {}  # year -> (mentions, concept)
    for node_id, sources in mentioned_by.items():
        years = [y for y in (by_node[s].year for s in sources) if y is not None]
        if years:
            placed.setdefault(min(years), []).append((len(sources), concepts[node_id]))

    first = min(p.year for p in dated if p.year is not None)
    last = max(p.year for p in dated if p.year is not None)
    buckets = []
    for year in range(first, last + 1):
        members = sorted((p for p in dated if p.year == year), key=lambda p: p.rank)
        new = sorted(placed.get(year, []), key=lambda item: (-item[0], item[1].id))
        buckets.append(
            TimelineBucketDTO(
                year=year,
                count=len(members),
                top_paper_ids=[p.paper_id for p in members[:TOP_PAPERS]],
                new_concepts=[concept for _, concept in new],
            )
        )
    return Timeline(buckets=tuple(buckets), undated=undated)


def _check(papers: Sequence[TimelinePaper]) -> None:
    if len({p.paper_id for p in papers}) != len(papers):
        raise ValueError("duplicate paper ids")
    if len({p.rank for p in papers}) != len(papers):
        raise ValueError("paper ranks must be distinct")
    for paper in papers:
        if paper.year is not None and paper.year < 1:
            raise ValueError(f"paper {paper.paper_id} has an impossible year {paper.year}")


def _concept_id(node_id: str) -> int:
    if not node_id.startswith(CONCEPT_PREFIX):
        raise ValueError(f"concept node id without the {CONCEPT_PREFIX!r} prefix: {node_id!r}")
    tail = node_id[len(CONCEPT_PREFIX) :]
    if not (tail.isascii() and tail.isdigit()):
        raise ValueError(f"concept node id is not an integer id: {node_id!r}")
    return int(tail)
