"""Structural checks S1 to S19 of the Phase 6 protocol (docs/EVALUATION_PROTOCOL_PHASE_6.md,
section 6.2), as functions over a `LandscapeDTO` and database rows.

Each check returns a `CheckResult`: `passed` is True, False, or None when the check does not
apply to that landscape (with the reason in `details`). A check reports every failure it finds,
never only the first. The checks recompute what they compare with from the database and the
run's own records, with the evaluator's rules (`eval/landscape_rules.py`); nothing here imports
`app.landscape` except its DTO (protocol section 10).

What a check reads that the protocol leaves open is fixed here, before any landscape output
existed, and logged in the protocol's section 17 (2026-11-15):

- **Inputs** are captured by the evaluator before each build (`capture_inputs`): the topic's
  latest completed job with `rank` and `extract` checkpoints, which is what contract C3 names.
- **Coverage numbers (S10)**: `queries` = entries of the search checkpoint's `queries_used`
  (the topic's stored queries if absent); `papers_found` = its `unique_count` (else the pool
  size); `papers_ranked` = the pool (`search.paper_ids`); `papers_selected` = the rank
  checkpoint's entries; `papers_usable` = C3; `extraction` = statuses of the selected papers'
  checkpoint insights (`missing` = none, or the row is gone); `year_min`/`year_max` over the
  dated selected papers; `generated_on` = the UTC date of `provenance.generated_at`.
- **Provenance-carrying edges (S13)**, as re-read on 2026-11-16 (the landscape-scoped edge
  rule of the contract): global edges (`landscape_id IS NULL`) whose source is a USABLE
  selected paper and whose `insight_id` is that paper's checkpoint insight id (the insight that
  makes it usable, C3), counted just before the build. A selected paper's global edges from any
  other insight (another topic's build, another model) are not counted, and a scoped edge with
  such a source and insight fails S13. S13 is checked on the landscape just built, straight
  after its build: scoped edges are `ON DELETE SET NULL` on `insight_id`, so an older version's
  edges can lose their insight when a member paper is re-extracted later.
- **Mentions (S9)**: a landscape paper mentions a concept when a landscape-scoped edge goes from
  the paper to the concept.
- **Real vocabulary (S7)**: a supplied concept is real when a concept reached from a member
  paper by a landscape-scoped edge has a canonical label that, rendered by the contract's
  fact-sheet sanitisation (`rules.rendered_concept`, cap 48), equals it; a supplied title is
  real when it equals a member's stored title so rendered (`rules.rendered_title`, cap 150, or
  `(untitled)`). Exact equality is the special case of a label the sanitiser leaves unchanged
  (reading corrected 2026-11-17; it was exact equality only).
- **The fact sheet (S4, M6u)**, from 2026-11-17: `coverage.overview.sheet` is the overview fact
  sheet as sent. The allowed ids must equal the ids of its well-formed markers in order of first
  appearance (`rules.sheet_ids`), and the fact sheet's numbers are recomputed from it
  (`rules.sheet_numbers`). A document without the sheet is a contract failure: S4 fails, and the
  number condition falls back to the recomputable subset only so the failure is visible.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.landscape.dto import LandscapeDTO, ProblemMemberDTO, to_json
from app.storage.models import (
    Concept,
    EvidenceSource,
    EvidenceSpan,
    GraphEdge,
    Insight,
    InsightStatus,
    Job,
    JobStatus,
    Landscape,
    LandscapePaper,
    LLMCall,
    NodeType,
    Paper,
    PaperEmbedding,
    Relation,
    Theme,
    Topic,
)
from eval import landscape_rules as rules


class TextEncoder(Protocol):
    def encode(self, texts: Sequence[str], is_query: bool = False) -> np.ndarray: ...


@dataclass
class CheckResult:
    id: str
    passed: bool | None
    failures: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


def _result(check: str, failures: list[str], details: dict[str, Any] | None = None) -> CheckResult:
    return CheckResult(check, not failures, failures, details or {})


def _not_applicable(check: str, reason: str) -> CheckResult:
    return CheckResult(check, None, [], {"not_applicable": reason})


# ------------------------------------------------------------------------ the inputs


@dataclass(frozen=True)
class SelectedPaper:
    paper_id: str
    position: int  # 1-based, in the rank checkpoint's order
    rank: int  # the checkpoint's `rank` when present, else `position`
    insight_id: int | None
    status: str | None  # ok | unusable | failed; None = no insight (missing)
    title: str
    published_at: datetime | None

    @property
    def usable(self) -> bool:
        return self.status == InsightStatus.OK.value

    @property
    def year(self) -> int | None:
        return self.published_at.year if self.published_at else None


@dataclass(frozen=True)
class BuildInputs:
    """What the stage will read, as the evaluator sees it in the database before a build."""

    slug: str
    topic_id: int
    source_job_id: str
    search: dict[str, Any]
    extract: dict[str, Any]
    expanded_queries: tuple[str, ...]
    selected: tuple[SelectedPaper, ...]
    provenance_edges: int

    @property
    def usable(self) -> tuple[SelectedPaper, ...]:
        return tuple(p for p in self.selected if p.usable)

    @property
    def scoped_sources(self) -> frozenset[tuple[str, int]]:
        """(paper id, checkpoint insight id) of every usable selected paper: the only sources a
        landscape-scoped edge may have (contract, 2026-11-16)."""
        return frozenset((p.paper_id, p.insight_id) for p in self.usable if p.insight_id)

    @property
    def rich_rank_checkpoint(self) -> bool:
        return bool(self.selected) and all(p.rank == p.position for p in self.selected)


def topic_row(session: Session, slug: str) -> Topic | None:
    return session.scalar(select(Topic).where(Topic.slug == slug))


def source_job(session: Session, topic_id: int) -> Job | None:
    """The topic's latest completed job carrying `rank` and `extract` checkpoints."""
    jobs = session.scalars(
        select(Job)
        .where(Job.topic_id == topic_id, Job.status == JobStatus.COMPLETE)
        .order_by(Job.finished_at.desc(), Job.started_at.desc())
    ).all()
    for job in jobs:
        if "rank" in job.checkpoint and "extract" in job.checkpoint:
            return job
    return None


def capture_inputs(session: Session, slug: str) -> BuildInputs | None:
    topic = topic_row(session, slug)
    if topic is None:
        return None
    job = source_job(session, topic.id)
    if job is None:
        return None
    search = dict(job.checkpoint.get("search", {}))
    extract = dict(job.checkpoint.get("extract", {}))
    entries = list(job.checkpoint.get("rank", {}).get("selected", []))
    pids = [str(e["paper_id"]) for e in entries]
    papers = {p.id: p for p in session.scalars(select(Paper).where(Paper.id.in_(pids)))}
    ids = [int(i) for i in extract.get("insight_ids", [])]
    by_paper: dict[str, Insight] = {}
    for row in session.scalars(select(Insight).where(Insight.id.in_(ids))):
        by_paper.setdefault(row.paper_id, row)
    selected = []
    for n, entry in enumerate(entries, start=1):
        pid = str(entry["paper_id"])
        insight = by_paper.get(pid)
        paper = papers.get(pid)
        selected.append(
            SelectedPaper(
                paper_id=pid,
                position=n,
                rank=int(entry.get("rank", n)),
                insight_id=insight.id if insight else None,
                status=insight.status.value if insight else None,
                title=paper.title if paper else "",
                published_at=paper.published_at if paper else None,
            )
        )
    pairs = {(p.paper_id, p.insight_id) for p in selected if p.usable}
    edges = sum(
        1
        for src_id, insight_id in session.execute(
            select(GraphEdge.src_id, GraphEdge.insight_id).where(
                GraphEdge.landscape_id.is_(None),
                GraphEdge.src_type == NodeType.PAPER,
                GraphEdge.src_id.in_([pid for pid, _ in pairs]),
                GraphEdge.insight_id.in_([iid for _, iid in pairs]),
            )
        )
        if (src_id, insight_id) in pairs
    )
    return BuildInputs(
        slug=slug,
        topic_id=topic.id,
        source_job_id=str(job.id),
        search=search,
        extract=extract,
        expanded_queries=tuple(topic.expanded_queries or ()),
        selected=tuple(selected),
        provenance_edges=edges,
    )


@dataclass(frozen=True)
class DbState:
    """Counts and rows a build may change, for S12 to S15."""

    landscapes: tuple[tuple[int, int, bool], ...]  # the topic's (id, version, is_current)
    themes: int
    landscape_papers: int
    scoped_edges: int
    llm_calls: int
    jobs: tuple[tuple[str, str], ...]  # the topic's (job id, status)

    @property
    def current(self) -> tuple[int, ...]:
        return tuple(i for i, _, c in self.landscapes if c)


def _count(session: Session, model: type, *where: Any) -> int:
    return int(session.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def db_state(session: Session, topic_id: int | None) -> DbState:
    session.expire_all()
    landscapes: tuple[tuple[int, int, bool], ...] = ()
    jobs: tuple[tuple[str, str], ...] = ()
    if topic_id is not None:
        landscapes = tuple(
            (row.id, row.version, bool(row.is_current))
            for row in session.scalars(
                select(Landscape).where(Landscape.topic_id == topic_id).order_by(Landscape.id)
            )
        )
        jobs = tuple(
            (str(j.id), j.status.value)
            for j in session.scalars(select(Job).where(Job.topic_id == topic_id))
        )
    return DbState(
        landscapes=landscapes,
        themes=_count(session, Theme),
        landscape_papers=_count(session, LandscapePaper),
        scoped_edges=_count(session, GraphEdge, GraphEdge.landscape_id.is_not(None)),
        llm_calls=_count(session, LLMCall),
        jobs=jobs,
    )


def scoped_edges(session: Session, landscape_id: int) -> list[GraphEdge]:
    return list(session.scalars(select(GraphEdge).where(GraphEdge.landscape_id == landscape_id)))


def _coverage(dto: LandscapeDTO, *path: str) -> Any:
    value: Any = dto.coverage
    for key in path:
        if not isinstance(value, Mapping) or key not in value:
            return None
        value = value[key]
    return value


def _label_entries(dto: LandscapeDTO) -> dict[int, dict[str, Any]]:
    entries = _coverage(dto, "labels", "themes") or []
    return {int(e["rank"]): dict(e) for e in entries if isinstance(e, Mapping) and "rank" in e}


def _vocabulary(entry: Mapping[str, Any] | None) -> rules.Vocabulary:
    supplied = (entry or {}).get("vocabulary") or {}
    return rules.Vocabulary.of([*supplied.get("concepts", []), *supplied.get("titles", [])])


# ------------------------------------------------------------------------- S1 to S3


def check_s1(dto: LandscapeDTO) -> CheckResult:
    """S1: number of final themes, 4 to 8 (P6-D5)."""
    n = len(dto.themes)
    sizes = [len(t.paper_ids) for t in dto.themes]
    failures = []
    if not rules.THEMES_MIN <= n <= rules.THEMES_MAX:
        failures.append(f"{n} themes, outside {rules.THEMES_MIN} to {rules.THEMES_MAX}")
    if dto.clustering.k != n:
        failures.append(f"clustering.k = {dto.clustering.k} but {n} themes are shown")
    papers = len(dto.papers)
    return _result(
        "S1",
        failures,
        {
            "themes": n,
            "k_before_merge": dto.clustering.k_before_merge,
            "sizes": sizes,
            "largest_share": max(sizes) / papers if sizes and papers else None,
            "themes_under_3_papers": sum(s < 3 for s in sizes),
            "duplicate_titles": len(dto.themes) - len({t.title.casefold() for t in dto.themes}),
        },
    )


def check_s2(dto: LandscapeDTO, session: Session) -> CheckResult:
    """S2: no singleton theme (shown or stored); every landscape paper in exactly one theme."""
    failures = [f"theme rank {t.rank} has one paper" for t in dto.themes if len(t.paper_ids) < 2]
    for row in session.scalars(select(Theme).where(Theme.landscape_id == dto.landscape_id)):
        if len(row.paper_ids or []) < 2:
            failures.append(f"stored theme {row.id} (rank {row.rank}) has fewer than two papers")
    membership: dict[str, list[int]] = {}
    for theme in dto.themes:
        for pid in theme.paper_ids:
            membership.setdefault(pid, []).append(theme.rank)
    for paper in dto.papers:
        ranks = membership.get(paper.paper_id, [])
        if len(ranks) != 1:
            failures.append(f"{paper.paper_id} is in {len(ranks)} themes")
        elif paper.theme_rank != ranks[0]:
            failures.append(f"{paper.paper_id}: theme_rank {paper.theme_rank}, member of {ranks}")
    extra = set(membership) - {p.paper_id for p in dto.papers}
    failures += [f"theme member {pid} is not a landscape paper" for pid in sorted(extra)]
    return _result("S2", failures, {"singletons": sum(len(t.paper_ids) < 2 for t in dto.themes)})


def paper_vectors(session: Session, paper_ids: Sequence[str], model: str) -> dict[str, np.ndarray]:
    rows = session.scalars(
        select(PaperEmbedding).where(
            PaperEmbedding.paper_id.in_(list(paper_ids)), PaperEmbedding.model == model
        )
    )
    return {r.paper_id: np.frombuffer(r.vector, dtype="<f4").astype(np.float64) for r in rows}


def check_s3(dto: LandscapeDTO, session: Session) -> CheckResult:
    """S3: the evaluator's silhouette of the final memberships equals the reported one, each
    theme's coherence equals its members' mean silhouette, and the reported candidates obey the
    declared k rule (`k` and `silhouette` are the chosen candidate's; `k_before_merge` is the
    smallest k within 1e-9 of the best silhouette among candidates leaving at least 3 themes).
    The dendrogram itself is not re-implemented, so it is not independently checked."""
    failures: list[str] = []
    pids = [p for t in dto.themes for p in t.paper_ids]
    vectors = paper_vectors(session, pids, dto.provenance.embedding_model)
    missing = [p for p in pids if p not in vectors]
    details: dict[str, Any] = {"reported": dto.clustering.silhouette}
    if missing:
        return _result("S3", [f"no stored embedding for {missing}"], details)
    labels = [t.rank for t in dto.themes for _ in t.paper_ids]
    if len(set(labels)) < 2:
        return _result("S3", ["fewer than two themes: no silhouette exists"], details)
    samples = rules.silhouette_samples(np.stack([vectors[p] for p in pids]), labels)
    own = float(samples.mean())
    details["evaluator"] = own
    if abs(own - dto.clustering.silhouette) > rules.SILHOUETTE_TOLERANCE:
        failures.append(
            f"silhouette {dto.clustering.silhouette} reported, {own} recomputed "
            f"(tolerance {rules.SILHOUETTE_TOLERANCE})"
        )
    lab = np.asarray(labels)
    for theme in dto.themes:
        mean = float(samples[lab == theme.rank].mean())
        if theme.coherence is None or abs(theme.coherence - mean) > rules.SILHOUETTE_TOLERANCE:
            failures.append(f"theme rank {theme.rank}: coherence {theme.coherence}, own {mean}")
    c = dto.clustering
    candidates = {int(k): float(v) for k, v in c.candidate_silhouettes.items()}
    themes = {int(k): int(v) for k, v in c.candidate_themes.items()}
    details["candidates"] = candidates
    details["candidate_themes"] = themes
    outside = sorted(k for k in candidates if not rules.K_MIN <= k <= rules.K_MAX)
    if outside:
        failures.append(f"candidate k outside [{rules.K_MIN}, {rules.K_MAX}]: {outside}")
    if set(themes) != set(candidates):
        failures.append(
            f"candidate_themes keys {sorted(themes)} differ from candidate_silhouettes "
            f"keys {sorted(candidates)}"
        )
    if not candidates:
        failures.append("no candidate silhouettes reported")
    else:
        expected = rules.chosen_k(candidates, themes)
        if c.k_before_merge != expected:
            failures.append(
                f"k_before_merge {c.k_before_merge}, but the declared rule over the reported "
                f"candidates chooses {expected}"
            )
        if c.k_before_merge in themes and themes[c.k_before_merge] != c.k:
            failures.append(
                f"k = {c.k}, candidate_themes[{c.k_before_merge}] = {themes[c.k_before_merge]}"
            )
        chosen = candidates.get(c.k_before_merge)
        if chosen is None:
            failures.append(f"k_before_merge {c.k_before_merge} is not a reported candidate")
        elif abs(chosen - c.silhouette) > rules.SILHOUETTE_TOLERANCE:
            failures.append(
                f"silhouette {c.silhouette}, candidate_silhouettes[{c.k_before_merge}] = {chosen}"
            )
    return _result("S3", failures, details)


# ------------------------------------------------------------------------- S4 to S7


def check_s4(dto: LandscapeDTO) -> CheckResult:
    """S4: every marker in the final overview valid, every sentence cited with at least one
    valid and no invalid or malformed marker; the allowed set inside the landscape's papers and
    (2026-11-17) equal, as a list, to the ids of the markers printed in the overview fact sheet
    (`coverage.overview.sheet`), which is the protocol's definition of the allowed set."""
    allowed = _coverage(dto, "overview", "allowed_ids")
    if not isinstance(allowed, list):
        return _result("S4", ["coverage.overview.allowed_ids is missing"])
    failures: list[str] = []
    landscape = {p.paper_id for p in dto.papers}
    outside = sorted(set(allowed) - landscape)
    if outside:
        failures.append(f"allowed ids outside the landscape's papers: {outside}")
    sheet = sheet_text(dto)
    listed: list[str] | None = None
    if sheet is None:
        failures.append(MISSING_SHEET)
    else:
        listed = rules.sheet_ids(sheet)
        if listed != list(allowed):
            failures.append(
                f"coverage.overview.allowed_ids {list(allowed)} differ from the ids of the "
                f"markers in the fact sheet {listed}"
            )
    split = rules.split_sentences(dto.overview_md)
    found = rules.markers(dto.overview_md, allowed)
    bad = [s for s in split.sentences if not rules.sentence_ok(s, allowed)]
    marker_share = len(found.valid) / found.total if found.total else None
    sentence_share = 1 - len(bad) / len(split.sentences) if split.sentences else None
    if not split.sentences:
        failures.append("the final overview has no sentence")
    if marker_share is None:
        failures.append("the final overview has no marker")
    elif marker_share < 1.0:
        failures.append(f"invalid {list(found.invalid)} / malformed {list(found.malformed)}")
    failures += [f"sentence not validly cited: {s!r}" for s in bad]
    # Beside S4, no target: shown sentences that break a condition of `stripped_unsafe`, the
    # number condition included (recomputed from the sheet since 2026-11-17). The plain-text
    # condition is reported by S18, so it is left out here.
    numbers = known_numbers(dto)
    unsafe = [
        {"sentence": s, "reasons": reasons}
        for s in split.sentences
        if (
            reasons := [
                r for r in rules.unsafe_reasons(s, allowed, numbers.numbers) if r != rules.NOT_PLAIN
            ]
        )
    ]
    return _result(
        "S4",
        failures,
        {
            "overview_source": dto.overview_source,
            "markers": found.total,
            "valid_markers": len(found.valid),
            "marker_validity": marker_share,
            "sentences": len(split.sentences),
            "headings": len(split.headings),
            "sentence_validity": sentence_share,
            "sheet_ids": listed,
            "sheet_delimited": rules.sheet_delimited(sheet) if sheet is not None else None,
            "split_disagreements": split_disagreements(dto),
            "shown_unsafe_sentences": unsafe,
        },
    )


MISSING_SHEET = (
    "coverage.overview.sheet is missing: contract failure (2026-11-17); the allowed ids and "
    "the fact sheet's numbers cannot be recomputed"
)


def sheet_text(dto: LandscapeDTO) -> str | None:
    sheet = _coverage(dto, "overview", "sheet")
    return sheet if isinstance(sheet, str) else None


@dataclass(frozen=True)
class SheetNumbers:
    numbers: frozenset[str]
    contract_failure: str | None  # set when the sheet is missing (subset fallback in use)


def known_numbers(dto: LandscapeDTO) -> SheetNumbers:
    """The fact sheet's numbers (contract section 3), recomputed by the evaluator: the number
    tokens of `coverage.overview.sheet` plus the selected-paper count and every theme's rank and
    paper count. Without the sheet only that subset is known, and `contract_failure` says so:
    every caller must report it, never use the subset silently."""
    sizes = {t.rank: len(t.paper_ids) for t in dto.themes}
    sheet = sheet_text(dto)
    if sheet is None:
        return SheetNumbers(rules.sheet_numbers("", len(dto.papers), sizes), MISSING_SHEET)
    return SheetNumbers(rules.sheet_numbers(sheet, len(dto.papers), sizes), None)


def _shown_reply(dto: LandscapeDTO) -> Mapping[str, Any] | None:
    replies = _coverage(dto, "overview", "replies") or []
    if dto.overview_source == "llm":
        return replies[0] if replies else None
    if dto.overview_source == "llm_retry":
        return replies[1] if len(replies) > 1 else None
    return None


def split_disagreements(dto: LandscapeDTO) -> list[dict[str, Any]]:
    """Beside S4: where the evaluator's split of the shown reply's kept text differs from the
    application's sentences (template overviews: the evaluator's split of the overview only)."""
    reply = _shown_reply(dto)
    if reply is None:
        return []
    theirs = [s.get("text", "") for s in reply.get("sentences", []) if s.get("status") == "kept"]
    ours = list(rules.split_sentences(dto.overview_md).sentences)
    if ours == [t.strip() for t in theirs]:
        return []
    return [{"evaluator": ours, "application": theirs}]


_RESIDUE_LINE = re.compile(r"^\s*$")  # paragraphs only: no headings or bullets (contract)


def check_s5(dto: LandscapeDTO) -> CheckResult:
    """S5: a model-written overview is exactly the kept sentences of the reply it came from, in
    order, as paragraphs: once they are removed in order, only whitespace may remain."""
    template = _coverage(dto, "overview", "template")
    failures: list[str] = []
    if template is not (dto.overview_source == "template"):
        failures.append(f"coverage template {template!r} but overview_source {dto.overview_source}")
    if dto.overview_source == "template":
        if failures:
            return _result("S5", failures)
        return _not_applicable("S5", "template overview: no reply to compare with")
    reply = _shown_reply(dto)
    if reply is None:
        return _result("S5", [*failures, f"no recorded reply for {dto.overview_source}"])
    text = dto.overview_md
    position = 0
    residue: list[str] = []
    for sentence in reply.get("sentences", []):
        body = str(sentence.get("text", "")).strip()
        where = text.find(body, position) if body else -1
        if sentence.get("status") == "kept":
            if where < 0:
                failures.append(f"kept sentence missing or out of order: {body!r}")
                continue
            residue.append(text[position:where])
            position = where + len(body)
        elif body and body in text:
            failures.append(f"stripped sentence shown: {body!r}")
    residue.append(text[position:])
    leftover = [
        line for chunk in residue for line in chunk.splitlines() if not _RESIDUE_LINE.match(line)
    ]
    failures += [f"text that is not a kept sentence: {line!r}" for line in leftover]
    return _result("S5", failures)


def check_s6(dto: LandscapeDTO) -> CheckResult:
    """S6: every final title has a content word; a fallback label is exactly the one its stated
    basis gives (contract, changed 2026-11-16): from the theme's rendered vocabulary in
    coverage, plain concept labels (title: the first 2 joined by " & "; description: up to 5
    joined by ", "); else the best-ranked plain member title other than `(untitled)` (title: its
    first 6 words; description: the whole title); else `Theme <rank>` / `A group of <n>
    papers.`. Strings that fail the plain-text rule are skipped whole."""
    failures: list[str] = []
    entries = _label_entries(dto)
    final_violations: list[dict[str, Any]] = []
    over_cap: list[int] = []
    for theme in dto.themes:
        if not rules.content_words(theme.title):
            failures.append(f"theme rank {theme.rank}: title {theme.title!r} has no content word")
        entry = entries.get(theme.rank)
        if entry is not None and entry.get("label_source") != theme.label_source:
            failures.append(
                f"theme rank {theme.rank}: label_source {theme.label_source}, "
                f"coverage {entry.get('label_source')}"
            )
        if entry is not None and entry.get("fallback_basis") != theme.fallback_basis:
            failures.append(
                f"theme rank {theme.rank}: fallback_basis {theme.fallback_basis}, "
                f"coverage {entry.get('fallback_basis')}"
            )
        if rules.word_count(theme.title) > rules.TITLE_WORD_CAP:
            over_cap.append(theme.rank)
        vocab = _vocabulary(entry)
        if theme.label_source != "fallback":
            words = rules.violations(theme.title, vocab) + rules.violations(
                theme.description, vocab
            )
            if words:
                final_violations.append({"rank": theme.rank, "words": words})
            continue
        if entry is None:
            failures.append(
                f"theme rank {theme.rank}: fallback label but no coverage.labels entry, so its "
                "basis cannot be verified"
            )
            continue
        supplied = entry.get("vocabulary") or {}
        want = rules.expected_fallback(
            theme.rank,
            [str(c) for c in supplied.get("concepts", [])],
            [str(t) for t in supplied.get("titles", [])],
            len(theme.paper_ids),
        )
        if theme.fallback_basis != want.basis:
            failures.append(
                f"theme rank {theme.rank}: fallback basis {theme.fallback_basis}, the rendered "
                f"vocabulary gives {want.basis}"
            )
        if theme.title != want.title:
            failures.append(
                f"theme rank {theme.rank}: fallback title {theme.title!r} is not the one its "
                f"basis gives ({want.basis}): expected {want.title!r}"
            )
        if theme.description != want.description:
            failures.append(
                f"theme rank {theme.rank}: fallback description {theme.description!r}, "
                f"expected {want.description!r}"
            )
    return _result(
        "S6",
        failures,
        {
            "fallback_themes": sum(t.label_source == "fallback" for t in dto.themes),
            "fallback_bases": dict(
                sorted(
                    Counter(
                        t.fallback_basis for t in dto.themes if t.fallback_basis is not None
                    ).items()
                )
            ),
            "final_vocabulary_violations": final_violations,  # beside S6; no target
            "titles_over_word_cap": over_cap,  # beside S6; no target
        },
    )


def check_s7(dto: LandscapeDTO, session: Session) -> CheckResult:
    """S7: every supplied concept is a concept of a member paper (reached by a landscape-scoped
    edge), every supplied title is a member's stored title, both as rendered in the fact sheet
    (the contract's sanitisation, `rules.rendered_concept` / `rules.rendered_title`)."""
    failures: list[str] = []
    entries = _label_entries(dto)
    edges = scoped_edges(session, dto.landscape_id)
    concept_ids = {int(e.dst_id) for e in edges if e.dst_type == NodeType.CONCEPT}
    labels = {
        c.id: c.canonical_label
        for c in session.scalars(select(Concept).where(Concept.id.in_(concept_ids)))
    }
    for theme in dto.themes:
        entry = entries.get(theme.rank)
        if entry is None:
            failures.append(f"theme rank {theme.rank}: no coverage.labels entry")
            continue
        members = set(theme.paper_ids)
        reached = {
            rules.rendered_concept(labels[int(e.dst_id)])
            for e in edges
            if e.src_type == NodeType.PAPER
            and e.src_id in members
            and e.dst_type == NodeType.CONCEPT
            and int(e.dst_id) in labels
        }
        stored = dict(
            session.execute(select(Paper.id, Paper.title).where(Paper.id.in_(members))).all()
        )
        supplied = entry.get("vocabulary") or {}
        for concept in supplied.get("concepts", []):
            if concept not in reached:
                failures.append(f"theme rank {theme.rank}: concept {concept!r} not of a member")
        member_titles = {rules.rendered_title(t or "") for t in stored.values()}
        for title in supplied.get("titles", []):
            if title not in member_titles:
                failures.append(f"theme rank {theme.rank}: title {title!r} is not a member's")
    return _result("S7", failures)


# ------------------------------------------------------------------------------- S8


@dataclass(frozen=True)
class Limitation:
    paper_id: str
    paper_rank: int
    insight_id: int
    index: int  # position in `insights.limitations`
    text: str
    span_id: int | None = None  # the smallest `limitations[index]` span id (non-blank quote)


_LIMITATION_FIELD = re.compile(r"limitations\[(\d+)\]")


def limitation_spans(session: Session, insight_ids: Sequence[int]) -> dict[tuple[int, int], int]:
    """(insight id, limitation index) -> the smallest evidence-span id whose field is
    `limitations[index]` and whose quote is not blank (contract, clarified 2026-11-16)."""
    out: dict[tuple[int, int], int] = {}
    rows = session.scalars(select(EvidenceSpan).where(EvidenceSpan.insight_id.in_(insight_ids)))
    for span in rows:
        match = _LIMITATION_FIELD.fullmatch(span.field)
        if match is None or not (span.quote or "").strip():
            continue
        key = (span.insight_id, int(match.group(1)))
        if key not in out or span.id < out[key]:
            out[key] = span.id
    return out


def usable_limitations(
    session: Session,
    inputs: BuildInputs,
    ranks: Mapping[str, int],
    excluded: list[Limitation] | None = None,
) -> list[Limitation]:
    """Every stored limitation of a usable paper that has a `limitations[i]` evidence span with
    a non-blank quote, in paper rank order, then list order. A limitation without one is
    excluded before grouping (contract, clarified 2026-11-16) and appended to `excluded`."""
    ids = [p.insight_id for p in inputs.usable if p.insight_id is not None]
    rows = {r.id: r for r in session.scalars(select(Insight).where(Insight.id.in_(ids)))}
    spans = limitation_spans(session, ids)
    found: list[Limitation] = []
    for paper in sorted(inputs.usable, key=lambda p: (ranks.get(p.paper_id, p.rank), p.position)):
        row = rows.get(paper.insight_id) if paper.insight_id is not None else None
        if row is None:
            continue
        for i, text in enumerate(row.limitations or []):
            item = Limitation(
                paper.paper_id,
                ranks.get(paper.paper_id, paper.rank),
                row.id,
                i,
                text,
                spans.get((row.id, i)),
            )
            if item.span_id is None:
                if excluded is not None:
                    excluded.append(item)
                continue
            found.append(item)
    return found


@dataclass(frozen=True)
class Group:
    members: tuple[int, ...]  # indices into the limitation list
    representative: int
    frequency: int


def replay_groups(
    items: Sequence[Limitation], vectors: np.ndarray, threshold: float
) -> list[Group]:
    """The declared rule (protocol section 3): greedy complete linkage in input order; groups
    ordered by frequency, best member paper rank, earliest member; representative by highest
    mean cosine to the other members, ties by paper rank then list order. All groups."""
    unit = rules.unit_rows(vectors) if len(items) else np.zeros((0, 1))
    cosine = unit @ unit.T if len(items) else np.zeros((0, 0))
    groups: list[list[int]] = []
    for i in range(len(items)):
        best, best_min = -1, -np.inf
        for g, members in enumerate(groups):
            low = float(min(cosine[i, m] for m in members))
            if low > best_min:
                best, best_min = g, low
        if best >= 0 and best_min >= threshold:
            groups[best].append(i)
        else:
            groups.append([i])
    out = []
    for members in groups:
        if len(members) == 1:
            rep = members[0]
        else:
            means = {m: float(np.mean([cosine[m, o] for o in members if o != m])) for m in members}
            rep = min(members, key=lambda m: (-means[m], items[m].paper_rank, m))
        papers = {items[m].paper_id for m in members}
        out.append(Group(tuple(members), rep, len(papers)))
    out.sort(
        key=lambda g: (
            -g.frequency,
            min(items[m].paper_rank for m in g.members),
            g.members[0],
        )
    )
    return out


def _member_key(member: ProblemMemberDTO) -> tuple[str, int, str, int | None]:
    return (member.paper_id, member.insight_id, member.text, member.evidence_span_id)


def _item_key(item: Limitation) -> tuple[str, int, str, int | None]:
    """The replay's member: the shown span is the smallest qualifying span id (2026-11-16)."""
    return (item.paper_id, item.insight_id, item.text, item.span_id)


def check_s8(
    dto: LandscapeDTO,
    session: Session,
    inputs: BuildInputs,
    encoder: TextEncoder,
    threshold: float = rules.OPEN_PROBLEM_THRESHOLD,
) -> CheckResult:
    """S8: open-problem provenance, and the groups equal the evaluator's replay."""
    failures: list[str] = []
    usable = {p.paper_id for p in inputs.usable}
    selected = {p.paper_id for p in inputs.selected}
    papers = {p.id: p for p in session.scalars(select(Paper).where(Paper.id.in_(selected)))}
    if len(dto.open_problems) > rules.OPEN_PROBLEMS_SHOWN:
        failures.append(f"{len(dto.open_problems)} open problems shown, more than 5")
    for problem in dto.open_problems:
        where = f"open problem rank {problem.rank}"
        distinct = len({m.paper_id for m in problem.members})
        if problem.frequency != distinct:
            failures.append(f"{where}: frequency {problem.frequency}, {distinct} distinct papers")
        for member in problem.members:
            failures += [f"{where}: {m}" for m in _member_failures(session, member, papers, usable)]
    ranks = {p.paper_id: p.rank for p in dto.papers}
    excluded: list[Limitation] = []
    items = usable_limitations(session, inputs, ranks, excluded)
    shown_keys = {(m.insight_id, m.text) for p in dto.open_problems for m in p.members}
    shown_keys -= {(i.insight_id, i.text) for i in items}
    for item in excluded:
        if (item.insight_id, item.text) in shown_keys:
            failures.append(
                f"limitation {item.paper_id}/{item.insight_id}[{item.index}] has no "
                "limitations evidence span with a quote but is shown"
            )
    vectors = (
        np.asarray(encoder.encode([i.text for i in items], is_query=False), dtype=np.float64)
        if items
        else np.zeros((0, 1))
    )
    groups = replay_groups(items, vectors, threshold)
    shown = groups[: rules.OPEN_PROBLEMS_SHOWN]
    if len(dto.open_problems) != len(shown):
        failures.append(f"{len(dto.open_problems)} open problems shown, replay gives {len(shown)}")
    for n, (problem, group) in enumerate(zip(dto.open_problems, shown, strict=False), start=1):
        if problem.rank != n:
            failures.append(f"open problem at position {n} has rank {problem.rank}")
        want = [_item_key(items[m]) for m in group.members]
        got = [_member_key(m) for m in problem.members]
        if got != want:
            failures.append(f"open problem rank {problem.rank}: members {got}, replay {want}")
        if _member_key(problem.representative) != _item_key(items[group.representative]):
            failures.append(f"open problem rank {problem.rank}: representative differs")
    unit = rules.unit_rows(vectors) if items else vectors
    index = {_item_key(it): k for k, it in enumerate(items)}
    chained = 0
    for problem in dto.open_problems:
        ks = [index[_member_key(m)] for m in problem.members if _member_key(m) in index]
        pairs = [(a, b) for x, a in enumerate(ks) for b in ks[x + 1 :]]
        low = [(a, b) for a, b in pairs if float(unit[a] @ unit[b]) < threshold]
        if low:
            chained += 1
            failures.append(
                f"open problem rank {problem.rank}: {len(low)} pair(s) below {threshold}"
            )
    borderline = []
    if items:
        cos = unit @ unit.T
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                if abs(float(cos[a, b]) - threshold) < 1e-6:
                    borderline.append([a, b, float(cos[a, b])])
    grouped = sum(len(g.members) for g in groups if len(g.members) >= 2)
    return _result(
        "S8",
        failures,
        {
            "limitations": len(items),
            "limitations_without_span": len(excluded),  # expected 0: grounding stores a span
            "groups": len(groups),
            "groups_size_2_plus": sum(len(g.members) >= 2 for g in groups),
            "share_grouped": grouped / len(items) if items else None,
            "shown_groups_with_pair_below_threshold": chained,
            "borderline_pairs": borderline,
        },
    )


def _member_failures(
    session: Session,
    member: ProblemMemberDTO,
    papers: Mapping[str, Paper],
    usable: set[str],
) -> list[str]:
    who = f"member {member.paper_id}/{member.insight_id}"
    insight = session.get(Insight, member.insight_id)
    if insight is None:
        return [f"{who}: insight does not exist"]
    out = []
    if insight.paper_id != member.paper_id:
        out.append(f"{who}: insight belongs to {insight.paper_id}")
    if insight.status is not InsightStatus.OK:
        out.append(f"{who}: insight status {insight.status.value}")
    if member.paper_id not in papers:
        out.append(f"{who}: not a selected paper")
    elif member.paper_id not in usable:
        out.append(f"{who}: paper is not usable")
    limitations = list(insight.limitations or [])
    if member.text not in limitations:
        out.append(f"{who}: text is not a stored limitation: {member.text!r}")
    span = session.get(EvidenceSpan, member.evidence_span_id)
    if span is None:
        return [*out, f"{who}: evidence span {member.evidence_span_id} does not exist"]
    if span.insight_id != member.insight_id:
        out.append(f"{who}: span {span.id} belongs to insight {span.insight_id}")
    match = re.fullmatch(r"limitations\[(\d+)\]", span.field)
    if match is None:
        out.append(f"{who}: span field {span.field!r} is not a limitation")
    else:
        i = int(match.group(1))
        if i >= len(limitations) or limitations[i] != member.text:
            out.append(f"{who}: span field {span.field} does not hold this limitation")
    if span.quote != member.quote:
        out.append(f"{who}: quote differs from the stored span's")
    paper = papers.get(member.paper_id)
    if paper is not None:
        source = paper.title if span.source is EvidenceSource.TITLE else paper.abstract
        if span.source is EvidenceSource.FULLTEXT:
            out.append(f"{who}: span source is fulltext, which is not stored")
        elif not 0 <= span.char_start < span.char_end <= len(source):
            out.append(f"{who}: span offsets {span.char_start}-{span.char_end} outside the text")
    return out


# ------------------------------------------------------------------------------- S9


def check_s9(dto: LandscapeDTO, session: Session, inputs: BuildInputs) -> CheckResult:
    """S9: timeline arithmetic, completeness and `new_concepts` by the declared rule, from the
    landscape's stored edges and paper dates; the pruned set is `graph.nodes[]`."""
    failures: list[str] = []
    pids = [p.paper_id for p in dto.papers]
    dates = dict(
        session.execute(select(Paper.id, Paper.published_at).where(Paper.id.in_(pids))).all()
    )
    years = {pid: (d.year if d else None) for pid, d in dates.items()}
    dated = [y for y in years.values() if y is not None]
    undated = sum(1 for pid in pids if years.get(pid) is None)
    buckets = [b.year for b in dto.timeline]
    total = sum(b.count for b in dto.timeline) + dto.undated_papers
    if total != len(inputs.selected):
        failures.append(f"bucket counts + undated = {total}, {len(inputs.selected)} selected")
    if dto.undated_papers != undated:
        failures.append(f"undated {dto.undated_papers}, recomputed {undated}")
    expected_years = list(range(min(dated), max(dated) + 1)) if dated else []
    if buckets != expected_years:
        missing = sorted(set(expected_years) - set(buckets))
        failures.append(f"years {buckets}, expected {expected_years} (missing {missing})")
    by_rank = sorted(dto.papers, key=lambda p: p.rank)
    top_diag: list[int] = []
    for bucket in dto.timeline:
        count = sum(1 for y in years.values() if y == bucket.year)
        if bucket.count != count:
            failures.append(f"{bucket.year}: count {bucket.count}, recomputed {count}")
        wrong = [p for p in bucket.top_paper_ids if years.get(p) != bucket.year]
        if wrong:
            failures.append(f"{bucket.year}: top papers of another year {wrong}")
        if len(bucket.top_paper_ids) > 3:
            failures.append(f"{bucket.year}: {len(bucket.top_paper_ids)} top papers")
        best = [p.paper_id for p in by_rank if years.get(p.paper_id) == bucket.year][:3]
        if bucket.top_paper_ids != best:
            top_diag.append(bucket.year)
    shown = {int(n.id.split(":", 1)[1]): n.label for n in dto.graph.nodes if n.type == "concept"}
    first: dict[int, datetime] = {}
    mentions: dict[int, set[str]] = {}
    for edge in scoped_edges(session, dto.landscape_id):
        if edge.src_type != NodeType.PAPER or edge.dst_type != NodeType.CONCEPT:
            continue
        concept, when = int(edge.dst_id), dates.get(edge.src_id)
        if edge.src_id in dates:
            mentions.setdefault(concept, set()).add(edge.src_id)
        if (
            concept in shown
            and when is not None
            and (concept not in first or when < first[concept])
        ):
            first[concept] = when
    expected: dict[int, list[int]] = {}
    for concept, when in first.items():
        expected.setdefault(when.year, []).append(concept)
    # Order within a bucket (contract, clarified 2026-11-16): distinct landscape papers that
    # mention the concept, descending, then concept id.
    for year in expected:
        expected[year].sort(key=lambda c: (-len(mentions.get(c, ())), c))
    for bucket in dto.timeline:
        got = [c.id for c in bucket.new_concepts]
        want = expected.get(bucket.year, [])
        if set(got) != set(want):
            failures.append(f"{bucket.year}: new concepts {sorted(got)}, recomputed {sorted(want)}")
        elif got != want:
            failures.append(f"{bucket.year}: new concepts in order {got}, declared order {want}")
        for c in bucket.new_concepts:
            if c.id in shown and shown[c.id] != c.label:
                failures.append(f"{bucket.year}: concept {c.id} labelled {c.label!r}")
    return _result(
        "S9",
        failures,
        {"years": buckets, "undated": undated, "top_papers_not_best_by_rank": top_diag},
    )


# ------------------------------------------------------------------------------ S10


_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?(?![\w])")


def expected_numbers(
    dto: LandscapeDTO, session: Session, inputs: BuildInputs, *, landscape_model: str
) -> dict[str, Any]:
    """The evaluator's recomputation of `coverage.numbers` (definitions: module docstring)."""
    counts = {"ok": 0, "unusable": 0, "failed": 0, "missing": 0}
    for paper in inputs.selected:
        counts[paper.status or "missing"] += 1
    years = [p.year for p in inputs.selected if p.year is not None]
    calls = (
        session.scalars(select(LLMCall).where(LLMCall.job_id == _uuid(dto.job_id))).all()
        if dto.job_id
        else []
    )
    versions = {
        prefix: sorted({c.prompt_version for c in calls if c.purpose.startswith(prefix)})
        for prefix in ("label", "overview")
    }
    embedding = sorted(
        set(
            session.scalars(
                select(PaperEmbedding.model).where(
                    PaperEmbedding.paper_id.in_([p.paper_id for p in inputs.selected])
                )
            )
        )
    )
    queries = inputs.search.get("queries_used")
    pool = inputs.search.get("paper_ids", [])
    return {
        "queries": len(queries) if isinstance(queries, list) else len(inputs.expanded_queries),
        "papers_found": int(inputs.search.get("unique_count", len(pool))),
        "papers_ranked": len(pool),
        "papers_selected": len(inputs.selected),
        "papers_usable": len(inputs.usable),
        "extraction": counts,
        "year_min": min(years) if years else None,
        "year_max": max(years) if years else None,
        "generated_on": dto.provenance.generated_at.date().isoformat(),
        "extraction_model": inputs.extract.get("model"),
        "extraction_prompt_version": inputs.extract.get("prompt_version"),
        "embedding_model": embedding[0] if len(embedding) == 1 else embedding,
        "landscape_model": landscape_model,
        "label_prompt_version": versions["label"][0] if len(versions["label"]) == 1 else None,
        "overview_prompt_version": (
            versions["overview"][0] if len(versions["overview"]) == 1 else None
        ),
    }


def _uuid(value: str) -> uuid.UUID:
    return uuid.UUID(value)


def statement_numbers(text: str, strings: Sequence[str]) -> tuple[list[str], list[str]]:
    """(dates, numbers) in the statement, after removing known strings (models, versions,
    topic text) that contain digits."""
    clean = text
    for s in sorted({s for s in strings if s}, key=len, reverse=True):
        clean = clean.replace(s, " ")
    dates = _DATE.findall(clean)
    clean = _DATE.sub(" ", clean)
    return dates, [n.replace(",", "") for n in _NUMBER.findall(clean)]


def check_s10(
    dto: LandscapeDTO,
    session: Session,
    inputs: BuildInputs,
    *,
    landscape_model: str,
    topic_text: str,
    reserved_worst_inr: float | None = None,
) -> CheckResult:
    """S10: every number in the statement and every structured coverage field equals the
    evaluator's recomputation from the database and the run's records."""
    failures: list[str] = []
    numbers = _coverage(dto, "numbers")
    statement = _coverage(dto, "statement")
    expected = expected_numbers(dto, session, inputs, landscape_model=landscape_model)
    if not isinstance(numbers, Mapping):
        failures.append("coverage.numbers is missing")
        numbers = {}
    for key, want in expected.items():
        if key in ("label_prompt_version", "overview_prompt_version") and want is None:
            continue  # no request of that section was made: nothing to recompute from
        if key not in numbers:
            failures.append(f"coverage.numbers.{key} is missing")
        elif numbers[key] != want:
            failures.append(f"coverage.numbers.{key} = {numbers[key]!r}, recomputed {want!r}")
    if not isinstance(statement, str) or not statement.strip():
        failures.append("coverage.statement is missing or empty")
    else:
        strings = [topic_text, dto.topic, dto.slug] + [
            v for v in expected.values() if isinstance(v, str)
        ]
        strings += [str(v) for v in numbers.values() if isinstance(v, str)]
        dates, found = statement_numbers(statement, strings)
        values = {str(v) for k, v in expected.items() if isinstance(v, int) and k != "extraction"}
        values |= {str(v) for v in expected["extraction"].values()}
        for date in dates:
            if date != expected["generated_on"]:
                failures.append(f"statement date {date}, generated on {expected['generated_on']}")
        for number in found:
            if number not in values:
                failures.append(f"statement number {number} matches no recomputed figure")
    failures += _llm_failures(dto, session, reserved_worst_inr)
    failures += _copy_failures(dto, session)
    return _result("S10", failures, {"recomputed": expected})


def _llm_failures(
    dto: LandscapeDTO, session: Session, reserved_worst_inr: float | None
) -> list[str]:
    llm = _coverage(dto, "llm")
    if not isinstance(llm, Mapping):
        return ["coverage.llm is missing"]
    calls = (
        session.scalars(select(LLMCall).where(LLMCall.job_id == _uuid(dto.job_id))).all()
        if dto.job_id
        else []
    )
    out = []
    if llm.get("requests") != len(calls):
        out.append(f"coverage.llm.requests {llm.get('requests')}, {len(calls)} llm_calls rows")
    known = sum(c.cost_inr or 0.0 for c in calls)
    if abs(float(llm.get("cost_inr") or 0.0) - known) > 1e-9:
        out.append(f"coverage.llm.cost_inr {llm.get('cost_inr')}, ledger {known}")
    unknown = sum(1 for c in calls if c.cost_usd is None)
    if llm.get("unknown_cost_requests") != unknown:
        out.append(
            f"coverage.llm.unknown_cost_requests {llm.get('unknown_cost_requests')}, {unknown}"
        )
    if reserved_worst_inr is not None and (
        abs(float(llm.get("unknown_cost_worst_inr") or 0.0) - reserved_worst_inr) > 1e-6
    ):
        out.append(
            f"coverage.llm.unknown_cost_worst_inr {llm.get('unknown_cost_worst_inr')}, "
            f"recorded reservations {reserved_worst_inr}"
        )
    for event in llm.get("events") or []:
        if event.get("section") not in ("label", "overview") or event.get("kind") not in (
            "unusable",
            "transport",
            "budget",
        ):
            out.append(f"unknown failure event {event}")
    return out


def _copy_failures(dto: LandscapeDTO, session: Session) -> list[str]:
    out = []
    if _coverage(dto, "clustering") != dto.clustering.model_dump(mode="json"):
        out.append("coverage.clustering differs from the document's")
    if _coverage(dto, "overview_source") != dto.overview_source:
        out.append("coverage.overview_source differs from the document's")
    if _coverage(dto, "undated_papers") != dto.undated_papers:
        out.append("coverage.undated_papers differs from the document's")
    for n, reply in enumerate(_coverage(dto, "overview", "replies") or []):
        sentences = reply.get("sentences", [])
        statuses = [s.get("status") for s in sentences]
        if reply.get("total") != len(sentences):
            out.append(f"overview reply {n}: total {reply.get('total')}, {len(sentences)} listed")
        unknown = sorted({str(s) for s in statuses if s not in SENTENCE_STATUSES})
        if unknown:
            out.append(f"overview reply {n}: unknown sentence statuses {unknown}")
        for kind in ("stripped_invalid", "stripped_uncited", "stripped_unsafe"):
            if reply.get(kind) != statuses.count(kind):
                out.append(f"overview reply {n}: {kind} {reply.get(kind)}, {statuses.count(kind)}")
    out += _retried_failures(dto, session)
    return out


SENTENCE_STATUSES = ("kept", "stripped_invalid", "stripped_uncited", "stripped_unsafe")


def _retried_failures(dto: LandscapeDTO, session: Session) -> list[str]:
    """`coverage.labels.retried` against the records (reading fixed 2026-11-16): a usable retry
    reply leaves a `retry` record, but an unusable one leaves none (only an event), so the
    ledger's `label_retry` requests are read as well. True is required when either exists;
    False is required when neither exists, unless a label budget event shows the retry may have
    been refused before any request (the contract does not say which value that gives)."""
    entries = _label_entries(dto)
    record = any(e.get("retry") is not None for e in entries.values())
    calls = (
        session.scalars(select(LLMCall).where(LLMCall.job_id == _uuid(dto.job_id))).all()
        if dto.job_id
        else []
    )
    requested = any(c.purpose == "label_retry" for c in calls)
    events = _coverage(dto, "llm", "events") or []
    budget = any(e.get("section") == "label" and e.get("kind") == "budget" for e in events)
    value = _coverage(dto, "labels", "retried")
    if not isinstance(value, bool):
        return [f"coverage.labels.retried is {value!r}, not a bool"]
    if (record or requested) and value is not True:
        return [f"coverage.labels.retried False, but retry record {record}, request {requested}"]
    if not (record or requested or budget) and value is not False:
        return ["coverage.labels.retried True, but no retry record, request or budget event"]
    return []


# ----------------------------------------------------------------------- S11 to S16

VOLATILE_LLM_KEYS = ("cost_inr", "unknown_cost_worst_inr")


def stable_view(dto: LandscapeDTO) -> dict[str, Any]:
    """The DTO with the volatile fields of contract C5 masked. The generation date inside the
    coverage numbers and statement is derived from `generated_at` and is masked with it."""
    data: dict[str, Any] = json.loads(to_json(dto))
    mask = "<volatile>"
    for key in ("landscape_id", "version", "job_id"):
        data[key] = mask
    data["provenance"]["generated_at"] = mask
    for theme in data["themes"]:
        theme["id"] = mask
    for paper in data["papers"]:
        paper["theme_id"] = mask
    for node in data["graph"]["nodes"]:
        if node.get("theme_id") is not None:
            node["theme_id"] = mask
    coverage = data.get("coverage", {})
    numbers = coverage.get("numbers")
    if isinstance(numbers, dict) and isinstance(numbers.get("generated_on"), str):
        day = numbers["generated_on"]
        numbers["generated_on"] = mask
        if isinstance(coverage.get("statement"), str):
            coverage["statement"] = coverage["statement"].replace(day, mask)
    llm = coverage.get("llm")
    if isinstance(llm, dict):
        for key in list(llm):
            if key in VOLATILE_LLM_KEYS or "latency" in key or "seconds" in key:
                llm[key] = mask
    if dto.job_id:
        data = _replace_value(data, dto.job_id, mask)
    return data


def _replace_value(value: Any, old: str, new: str) -> Any:
    if isinstance(value, dict):
        return {k: _replace_value(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace_value(v, old, new) for v in value]
    return new if value == old else value


def _diff(a: Any, b: Any, path: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append(f"{path}.{key}: present in one only")
            else:
                out += _diff(a[key], b[key], f"{path}.{key}")
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: {len(a)} vs {len(b)} items"]
        return [
            d
            for n, (x, y) in enumerate(zip(a, b, strict=True))
            for d in _diff(x, y, f"{path}[{n}]")
        ]
    return [] if a == b else [f"{path}: {a!r} vs {b!r}"]


def check_s11(first: LandscapeDTO, second: LandscapeDTO, *, sections: str = "all") -> CheckResult:
    """S11: two builds from the same snapshot and replies give the same JSON, volatile fields
    excepted. `sections="deterministic"` compares only what no model writes (B0 against B1)."""
    a, b = stable_view(first), stable_view(second)
    if sections == "deterministic":
        a, b = _deterministic(a), _deterministic(b)
    differences = _diff(a, b)
    return _result("S11", differences[:50], {"differences": len(differences), "sections": sections})


def _deterministic(view: dict[str, Any]) -> dict[str, Any]:
    keep = (
        "clustering",
        "papers",
        "graph",
        "timeline",
        "undated_papers",
        "open_problems",
        "slug",
    )
    out = {k: view.get(k) for k in keep}
    out["themes"] = [
        {k: t.get(k) for k in ("rank", "paper_ids", "concept_ids", "concept_labels", "coherence")}
        for t in view.get("themes", [])
    ]
    numbers = dict(view.get("coverage", {}).get("numbers") or {})
    out["coverage_numbers"] = numbers
    return out


def check_s12(before: DbState, after: DbState, *, reused: bool | None) -> CheckResult:
    """S12: a second run on the same database adds no request and no landscape, and keeps the
    same current row."""
    failures = []
    if after.llm_calls != before.llm_calls:
        failures.append(f"{after.llm_calls - before.llm_calls} llm_calls rows added")
    if len(after.landscapes) != len(before.landscapes):
        failures.append(f"{len(after.landscapes) - len(before.landscapes)} landscapes added")
    if after.current != before.current:
        failures.append(f"current landscape {before.current} -> {after.current}")
    if reused is False:
        failures.append("the stage reports that it rebuilt")
    return _result("S12", failures, {"reused": reused})


def check_s13(
    session: Session, dto: LandscapeDTO, inputs: BuildInputs, previous: Sequence[int]
) -> CheckResult:
    """S13: one current landscape per topic, earlier versions kept and not current; every
    scoped edge has an insight; their count equals the topic's provenance-carrying edges at
    build time (usable selected papers' checkpoint insights only); no scoped edge has another
    source or insight; no stored RELATED_TO anywhere. Run on the landscape just built, straight
    after its build (older versions' edges may later lose their insight: ON DELETE SET NULL)."""
    session.expire_all()
    failures = []
    rows = session.scalars(select(Landscape).where(Landscape.topic_id == inputs.topic_id)).all()
    current = [r.id for r in rows if r.is_current]
    if current != [dto.landscape_id]:
        failures.append(f"current landscapes {current}, expected [{dto.landscape_id}]")
    ids = {r.id: r for r in rows}
    for old in previous:
        if old not in ids:
            failures.append(f"earlier landscape {old} is gone")
        elif old != dto.landscape_id and ids[old].is_current:
            failures.append(f"earlier landscape {old} is still current")
    edges = scoped_edges(session, dto.landscape_id)
    missing = sum(1 for e in edges if e.insight_id is None)
    if missing:
        failures.append(f"{missing} landscape-scoped edges without insight_id")
    if len(edges) != inputs.provenance_edges:
        failures.append(
            f"{len(edges)} landscape-scoped edges, {inputs.provenance_edges} provenance-carrying "
            "topic edges at build time"
        )
    outside = sorted(
        f"{e.src_type.value}:{e.src_id} (insight {e.insight_id})"
        for e in edges
        if e.insight_id is not None
        and (e.src_type != NodeType.PAPER or (e.src_id, e.insight_id) not in inputs.scoped_sources)
    )
    if outside:
        failures.append(
            "landscape-scoped edges not from a usable paper's checkpoint insight: "
            + ", ".join(outside)
        )
    # `RELATED_TO` is not a storable relation (the enum's CHECK constraint), so "no stored
    # RELATED_TO" is checked where it could break: the document must mark it as derived.
    if "RELATED_TO" in {r.value for r in Relation}:
        stored = _count(session, GraphEdge, GraphEdge.relation == "RELATED_TO")
        if stored:
            failures.append(f"{stored} stored RELATED_TO edges")
    undeclared = [
        f"{e.source}->{e.target}"
        for e in dto.graph.edges
        if e.relation == "RELATED_TO" and not e.derived
    ]
    if undeclared:
        failures.append(f"RELATED_TO edges shown as stored: {undeclared}")
    return _result("S13", failures, {"scoped_edges": len(edges), "versions": len(rows)})


def check_s14(
    before: DbState, after: DbState, *, raised: BaseException | None, case: str
) -> CheckResult:
    """S14: after a fatal provider error, the job is failed, no landscape, theme, paper or
    scoped-edge row is left, and the previous current landscape is unchanged."""
    failures = []
    if raised is None:
        failures.append(f"{case}: the build did not fail")
    new_jobs = {j: s for j, s in after.jobs if j not in dict(before.jobs)}
    if not new_jobs:
        failures.append(f"{case}: no job was created")
    elif any(s != JobStatus.FAILED.value for s in new_jobs.values()):
        failures.append(f"{case}: new job statuses {sorted(new_jobs.values())}")
    for name in ("themes", "landscape_papers", "scoped_edges"):
        if getattr(after, name) != getattr(before, name):
            failures.append(f"{case}: {name} {getattr(before, name)} -> {getattr(after, name)}")
    if after.landscapes != before.landscapes:
        failures.append(f"{case}: landscapes changed")
    return _result(
        "S14",
        failures,
        {"case": case, "error": type(raised).__name__ if raised else None},
    )


@dataclass(frozen=True)
class AbstentionCase:
    topic_id: str
    group: str  # in_scope | out_of_scope | too_few | no_papers
    usable: int | None  # the evaluator's count (contract C3); None if no extraction
    error_type: str | None  # None when a landscape was built
    error_usable: int | None  # what an insufficient-coverage error carried
    error_minimum: int | None
    requests_added: int
    landscapes_added: int
    typed: bool  # the error is one of the stage's typed errors


def check_s15(cases: Sequence[AbstentionCase], minimum: int = rules.MIN_USABLE) -> CheckResult:
    """S15: every topic under the minimum abstains with the typed error and no request; no topic
    at or above it abstains; the no-paper topics fail typed with no request."""
    failures = []
    for c in cases:
        who = f"{c.topic_id} ({c.group}, usable {c.usable})"
        if c.group == "no_papers":
            if c.error_type is None or not c.typed:
                failures.append(f"{who}: expected a typed failure, got {c.error_type}")
        elif c.usable is not None and c.usable < minimum:
            if c.error_type != "InsufficientCoverage":
                failures.append(f"{who}: expected InsufficientCoverage, got {c.error_type}")
            elif c.error_usable != c.usable or c.error_minimum != minimum:
                failures.append(
                    f"{who}: error carries usable {c.error_usable}, minimum {c.error_minimum}"
                )
        elif c.error_type is not None:
            failures.append(f"{who}: abstained or failed with {c.error_type}")
        if c.error_type is not None and (c.requests_added or c.landscapes_added):
            failures.append(
                f"{who}: failed but added {c.requests_added} requests, "
                f"{c.landscapes_added} landscapes"
            )
    return _result("S15", failures, {"cases": [asdict(c) for c in cases]})


def check_s16(loaded: LandscapeDTO, out_file: Path) -> CheckResult:
    """S16: `data/out/<slug>.json` equals the DTO reloaded from the database."""
    if not out_file.is_file():
        return _result("S16", [f"{out_file} does not exist"])
    text = out_file.read_text(encoding="utf-8")
    failures = []
    try:
        parsed = LandscapeDTO.model_validate_json(text)
    except ValueError as exc:
        return _result("S16", [f"{out_file} is not a LandscapeDTO: {exc}"])
    if parsed != loaded:
        failures.append("the file's document differs from the one reloaded from the database")
    if text != to_json(loaded):
        failures.append("the file's text is not the reloaded document's stable JSON")
    return _result("S16", failures)


# ----------------------------------------------------------------------- S18 and S19


def check_s18(dto: LandscapeDTO) -> CheckResult:
    """S18 (2026-11-17): shown model text is plain. Every shown theme title, description and
    `distinguishes_from` clause, and every sentence of the final overview (the evaluator's split
    on the text as shown, `rules.shown_sentences`; its residue after removing well-formed
    markers, nothing else changed, so a line break or tab inside a sentence fails) satisfies the
    evaluator's plain-text rule. Fallback labels and template overviews are included: the
    contract promises the rule for every shown string."""
    failures: list[str] = []
    not_plain: list[dict[str, Any]] = []
    strings = 0
    for theme in dto.themes:
        shown = {"title": theme.title, "description": theme.description}
        if theme.distinguishes_from is not None:
            shown["distinguishes_from"] = theme.distinguishes_from
        for field_name, text in shown.items():
            strings += 1
            if faults := rules.plain_faults(text):
                not_plain.append(
                    {"rank": theme.rank, "field": field_name, "text": text, "faults": faults}
                )
                failures.append(f"theme rank {theme.rank}: {field_name} {text!r} is not plain")
    for sentence in rules.shown_sentences(dto.overview_md):
        strings += 1
        if faults := rules.plain_faults(rules.residue(sentence)):
            not_plain.append({"field": "overview", "text": sentence, "faults": faults})
            failures.append(f"overview sentence {sentence!r} is not plain")
    return _result("S18", failures, {"strings": strings, "not_plain": not_plain})


def check_s19(dto: LandscapeDTO, inputs: BuildInputs) -> CheckResult:
    """S19 (2026-11-17): usable flags. `papers[]` is exactly the selected papers of the source
    job's rank checkpoint, in rank order (the checkpoint's `rank`, else its position); each
    `usable` flag equals the evaluator's C3 recomputation (the checkpoint insight exists and is
    `ok`); `coverage.numbers.papers_usable` equals the number of true flags."""
    failures: list[str] = []
    want = [p.paper_id for p in sorted(inputs.selected, key=lambda p: (p.rank, p.position))]
    got = [p.paper_id for p in dto.papers]
    if got != want:
        missing = [pid for pid in want if pid not in got]
        extra = [pid for pid in got if pid not in want]
        repeated = sorted(pid for pid, n in Counter(got).items() if n > 1)
        if missing:
            failures.append(f"selected papers missing from papers[]: {missing}")
        if extra:
            failures.append(f"papers[] holds papers that are not selected: {extra}")
        if repeated:
            failures.append(f"papers[] repeats {repeated}")
        if not (missing or extra or repeated):
            failures.append(f"papers[] order {got}, rank order {want}")
    usable = {p.paper_id: p.usable for p in inputs.selected}
    for paper in dto.papers:
        if paper.paper_id in usable and paper.usable != usable[paper.paper_id]:
            failures.append(
                f"{paper.paper_id}: usable {paper.usable}, C3 gives {usable[paper.paper_id]}"
            )
    flags = sum(p.usable for p in dto.papers)
    reported = _coverage(dto, "numbers", "papers_usable")
    if reported != flags:
        failures.append(f"coverage.numbers.papers_usable {reported!r}, {flags} true usable flags")
    return _result(
        "S19",
        failures,
        {"papers": len(got), "usable_flags": flags, "usable_c3": sum(usable.values())},
    )
