"""Frozen candidate pools and gold labels for the retrieval evaluation (plan §17.2).

arXiv returns new papers every day, so a live search gives a different pool each run. A
*frozen pool* snapshots one topic's candidates (metadata, embeddings, query variants and
the date) so evaluation is offline and reproducible. Gold files grade **every** paper in
the pool: papers left ungraded would silently count as irrelevant and bias nDCG.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from sqlalchemy.orm import Session

from app.config import REPO_ROOT
from app.ml.embedder import Embedder
from app.pipeline.rank import embed_papers, query_variants, stored_pool
from app.ranking.models import Candidate
from eval.rubric import KINDS, ROLE_GRADE, ROLES, grade_range

EVAL_DIR = REPO_ROOT / "eval"
POOLS_DIR = EVAL_DIR / "pools"
GOLD_DIR = EVAL_DIR / "gold"
REPORTS_DIR = EVAL_DIR / "reports"
GRADES = (0, 1, 2, 3)  # 0 irrelevant, 1 marginal, 2 relevant, 3 essential
SOURCE_HUMAN = "human"  # a person graded or approved the paper
SOURCE_AI_AUDITED = "ai-audited"  # AI label accepted because a human audit sample agreed
# Two independent AI passes agreed, every quote was verified, and the paper was not flagged.
SOURCE_EVIDENCE_VERIFIED = "evidence-verified"
SOURCES = (SOURCE_HUMAN, SOURCE_AI_AUDITED, SOURCE_EVIDENCE_VERIFIED)
# Sources of a paper that stays uncertain: a person said "can't tell", or no one reviewed it.
SOURCE_CANT_TELL = "human-cant-tell"
SOURCE_UNREVIEWED = "unreviewed"
UNCERTAIN_SOURCES = (SOURCE_CANT_TELL, SOURCE_UNREVIEWED)


class EvalDataError(ValueError):
    """A pool or gold file is missing, malformed or incomplete."""


@dataclass(frozen=True)
class PoolPaper:
    id: str
    title: str
    abstract: str
    published_at: datetime | None
    citation_count: int | None


@dataclass(frozen=True)
class Pool:
    slug: str
    topic: str
    frozen_at: datetime
    model: str
    query_variants: list[str]
    arxiv_order: list[str]  # ids in the order the arXiv search returned them
    papers: list[PoolPaper]  # sorted by id; rows of `paper_vectors` line up with this
    paper_vectors: np.ndarray
    query_vectors: np.ndarray

    def candidates(self) -> list[Candidate]:
        return [
            Candidate(p.id, p.title, p.abstract, p.published_at, p.citation_count, vec)
            for p, vec in zip(self.papers, self.paper_vectors, strict=True)
        ]


def save_pool(pool: Pool, directory: Path = POOLS_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    meta = {
        "slug": pool.slug,
        "topic": pool.topic,
        "frozen_at": pool.frozen_at.isoformat(),
        "model": pool.model,
        "query_variants": pool.query_variants,
        "arxiv_order": pool.arxiv_order,
        "papers": [
            {
                "id": p.id,
                "title": p.title,
                "abstract": p.abstract,
                "published_at": p.published_at.isoformat() if p.published_at else None,
                "citation_count": p.citation_count,
            }
            for p in pool.papers
        ],
    }
    path = directory / f"{pool.slug}.json"
    path.write_text(json.dumps(meta, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    np.savez_compressed(
        directory / f"{pool.slug}.npz",
        paper_vectors=pool.paper_vectors.astype(np.float32),
        query_vectors=pool.query_vectors.astype(np.float32),
    )
    return path


def load_pool(path: Path) -> Pool:
    try:
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        with np.load(path.with_suffix(".npz")) as arrays:
            paper_vectors, query_vectors = arrays["paper_vectors"], arrays["query_vectors"]
    except (OSError, ValueError, KeyError) as exc:
        raise EvalDataError(f"cannot load pool {path}: {exc}") from exc
    papers = [
        PoolPaper(
            id=p["id"],
            title=p["title"],
            abstract=p["abstract"],
            published_at=datetime.fromisoformat(p["published_at"]) if p["published_at"] else None,
            citation_count=p["citation_count"],
        )
        for p in meta["papers"]
    ]
    if len(papers) != len(paper_vectors):
        raise EvalDataError(
            f"pool {path.stem}: {len(papers)} papers but {len(paper_vectors)} vectors"
        )
    return Pool(
        slug=meta["slug"],
        topic=meta["topic"],
        frozen_at=datetime.fromisoformat(meta["frozen_at"]),
        model=meta["model"],
        query_variants=list(meta["query_variants"]),
        arxiv_order=list(meta["arxiv_order"]),
        papers=papers,
        paper_vectors=paper_vectors,
        query_vectors=query_vectors,
    )


def freeze_pool(
    session: Session, topic_text: str, embedder: Embedder, *, now: datetime | None = None
) -> Pool:
    """Snapshot a topic's stored candidates. Embeds papers (reusing the cache) and commits it."""
    stored = stored_pool(session, topic_text)
    vectors, _ = embed_papers(session, embedder, stored.papers)
    variants = query_variants(topic_text, stored.topic.expanded_queries)
    query_vectors = embedder.encode(variants, is_query=True)
    session.commit()
    return Pool(
        slug=stored.topic.slug,
        topic=stored.topic.raw_query,
        frozen_at=now or datetime.now(UTC),
        model=embedder.model_name,
        query_variants=variants,
        arxiv_order=stored.arxiv_order,
        papers=[
            PoolPaper(p.id, p.title, p.abstract, p.published_at, p.citation_count)
            for p in stored.papers
        ],
        paper_vectors=np.stack([vectors[p.id] for p in stored.papers]),
        query_vectors=query_vectors,
    )


# ------------------------------------------------------------------------------ gold
@dataclass(frozen=True)
class Gold:
    """Human-checked labels for one topic.

    `relevance` holds the grade of every *resolved* paper. A paper whose role is genuinely
    uncertain has no grade; its plausible roles are in `plausible` and the evaluation scores
    it both ways (`resolved("low")` / `resolved("high")`) instead of forcing a grade.
    """

    topic: str
    must_include: list[str]
    relevance: dict[str, int | None]  # None = not graded yet (or uncertain, see `plausible`)
    expected_themes: list[str]
    subtopics: dict[str, str | None] = field(default_factory=dict)
    subtopic_vocab: list[str] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)  # id -> a source (default: human)
    audit: dict[str, Any] = field(default_factory=dict)  # recorded when AI labels were accepted
    roles: dict[str, str] = field(default_factory=dict)  # id -> role (rubric v2)
    plausible: dict[str, list[str]] = field(default_factory=dict)  # uncertain id -> roles
    kind: str | None = None  # method | family | field (rubric v2)
    foundational: list[str] = field(default_factory=list)  # Axis B: confirmed foundations
    foundational_confirmed_by: dict[str, str] = field(default_factory=dict)
    labelling: dict[str, Any] = field(default_factory=dict)  # quality numbers for the gates

    def source(self, pid: str) -> str:
        return self.sources.get(pid, SOURCE_HUMAN)

    def provenance(self) -> dict[str, int]:
        """How many graded papers came from each source (uncertain ones are counted apart)."""
        counts = dict.fromkeys(SOURCES, 0)
        for pid in self.grades():
            counts[self.source(pid)] = counts.get(self.source(pid), 0) + 1
        return counts

    def is_uncertain(self, pid: str) -> bool:
        return pid in self.plausible

    def unlabelled(self, pool_ids: list[str]) -> list[str]:
        """Pool papers with neither a grade nor a recorded uncertainty."""
        return [
            pid for pid in pool_ids if self.relevance.get(pid) is None and pid not in self.plausible
        ]

    def grades(self) -> dict[str, int]:
        return {pid: g for pid, g in self.relevance.items() if g is not None}

    def uncertain_share(self, pool_ids: Sequence[str]) -> float:
        return sum(pid in self.plausible for pid in pool_ids) / len(pool_ids) if pool_ids else 0.0

    def resolved(self, mode: str) -> Gold:
        """A copy where every uncertain paper takes its lowest ("low") or highest ("high")
        plausible grade. Scoring both bounds turns uncertainty into a range."""
        if mode not in ("low", "high"):
            raise ValueError("mode must be 'low' or 'high'")
        relevance = dict(self.relevance)
        for pid, roles in self.plausible.items():
            low, high = grade_range(roles)
            relevance[pid] = low if mode == "low" else high
        return replace(self, relevance=relevance, plausible={})


def _check_id(path: Path, pid: object) -> str:
    """arXiv ids must be quoted in YAML: unquoted `2410.10000` is read as the float 2410.1."""
    if not isinstance(pid, str):
        raise EvalDataError(f'{path}: arXiv id {pid!r} must be quoted, e.g. "2410.10000"')
    return pid


def _check_grade(path: Path, pid: str, grade: object) -> None:
    if grade is not None and grade not in GRADES:
        raise EvalDataError(f"{path}: grade for {pid} must be one of {GRADES} or null")


def _read_paper_entry(
    path: Path, pid: str, entry: dict[str, Any], vocab: list[str]
) -> tuple[int | None, str | None, str | None, list[str] | None, str]:
    """`(grade, subtopic, role, plausible_roles, source)` from one `papers:` entry."""
    grade, tag, role = entry.get("grade"), entry.get("subtopic"), entry.get("role")
    plausible = entry.get("plausible_roles")
    _check_grade(path, pid, grade)
    if tag is not None and vocab and tag not in vocab:
        raise EvalDataError(f"{path}: subtopic {tag!r} for {pid} is not in subtopic_vocab")
    source = entry.get("source", SOURCE_HUMAN)
    uncertain = entry.get("status") == "uncertain"
    if uncertain:
        if not isinstance(plausible, list) or not plausible:
            raise EvalDataError(f"{path}: uncertain paper {pid} needs plausible_roles")
        if any(r not in ROLES for r in plausible):
            raise EvalDataError(f"{path}: plausible_roles for {pid} must be among {ROLES}")
        if grade is not None or role is not None:
            raise EvalDataError(f"{path}: uncertain paper {pid} must not carry a role or grade")
        if source not in UNCERTAIN_SOURCES:
            raise EvalDataError(
                f"{path}: source for uncertain {pid} must be one of {UNCERTAIN_SOURCES}"
            )
        return None, None if tag is None else str(tag), None, [str(r) for r in plausible], source
    if source not in SOURCES:
        raise EvalDataError(f"{path}: source for {pid} must be one of {SOURCES}")
    if role is not None:
        if role not in ROLES:
            raise EvalDataError(f"{path}: role for {pid} must be one of {ROLES}")
        if grade is not None and grade != ROLE_GRADE[role]:
            raise EvalDataError(f"{path}: grade {grade} contradicts role {role} for {pid}")
        grade = ROLE_GRADE[role]
    return grade, None if tag is None else str(tag), role, None, source


def load_gold(path: Path) -> Gold:
    """Read a gold file in any of its formats.

    v2: `papers: {id: {role, subtopic, source}}` where the grade follows from the role, or
    `{status: uncertain, plausible_roles: [...]}` for a paper no one can place. v1:
    `papers: {id: {grade, subtopic}}`. Oldest: `relevance: {id: grade}`.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvalDataError(f"cannot read gold file {path}: {exc}") from exc
    if not isinstance(raw, dict) or ("relevance" not in raw and "papers" not in raw):
        raise EvalDataError(f"{path}: expected a mapping with a `papers` (or `relevance`) section")
    if "relevance" in raw and "papers" in raw:
        raise EvalDataError(f"{path}: use either `papers` or `relevance`, not both")
    kind = raw.get("kind")
    if kind is not None and kind not in KINDS:
        raise EvalDataError(f"{path}: kind must be one of {KINDS}")

    vocab = [str(t) for t in raw.get("subtopic_vocab") or []]
    relevance: dict[str, int | None] = {}
    subtopics: dict[str, str | None] = {}
    sources: dict[str, str] = {}
    roles: dict[str, str] = {}
    plausible: dict[str, list[str]] = {}
    if "papers" in raw:
        for pid, entry in (raw["papers"] or {}).items():
            _check_id(path, pid)
            if not isinstance(entry, dict):
                raise EvalDataError(
                    f"{path}: entry for {pid} must be a mapping with grade/subtopic"
                )
            grade, tag, role, uncertain_roles, source = _read_paper_entry(
                path, str(pid), entry, vocab
            )
            relevance[str(pid)] = grade
            subtopics[str(pid)] = tag
            if role is not None:
                roles[str(pid)] = role
            if uncertain_roles is not None:
                plausible[str(pid)] = uncertain_roles
            if source != SOURCE_HUMAN:
                sources[str(pid)] = source
    else:
        for pid, grade in (raw["relevance"] or {}).items():
            _check_id(path, pid)
            _check_grade(path, str(pid), grade)
            relevance[str(pid)] = grade

    foundational: list[str] = []
    confirmed_by: dict[str, str] = {}
    for item in raw.get("foundational") or []:
        pid = _check_id(path, item["id"] if isinstance(item, dict) else item)
        foundational.append(pid)
        confirmed_by[pid] = str(item.get("confirmed_by", "")) if isinstance(item, dict) else ""
    return Gold(
        topic=str(raw.get("topic", path.stem)),
        must_include=[_check_id(path, p) for p in raw.get("must_include") or []],
        relevance=relevance,
        expected_themes=[str(t) for t in raw.get("expected_themes") or []],
        subtopics=subtopics,
        subtopic_vocab=vocab,
        sources=sources,
        audit=dict(raw.get("audit") or {}),
        roles=roles,
        plausible=plausible,
        kind=kind,
        foundational=foundational,
        foundational_confirmed_by=confirmed_by,
        labelling=dict(raw.get("labelling") or {}),
    )


def write_label_sheet(session: Session, topic_text: str, path: Path) -> int:
    """Write a gold-file template with every pooled paper ungraded. Never overwrites.

    The grades are yours to assign; the sheet only lists the papers (id, year, title) so no
    paper is forgotten. Needs only the database, not the embedding model. For AI-assisted
    labelling with a review step, see `eval.label_review` instead.
    """
    if path.exists():
        raise EvalDataError(f"{path} already exists; refusing to overwrite hand-made labels")
    stored = stored_pool(session, topic_text)
    lines = [
        f"topic: {json.dumps(stored.topic.raw_query)}",
        "# Grade EVERY paper below: 0 = irrelevant, 1 = marginal, 2 = relevant, 3 = essential.",
        "# Replace each `null` grade; give papers graded 1-3 a subtopic from subtopic_vocab.",
        "# Papers left null are not treated as irrelevant: the evaluation skips a topic until",
        "# all of its pool is graded. Keep arXiv ids in quotes (2410.10000 would become 2410.1).",
        "must_include: []     # arXiv ids any good landscape must surface",
        "subtopic_vocab: []   # short tags, e.g. [algorithm-variant, theory, efficiency]",
        "papers:",
    ]
    for paper in stored.papers:
        year = paper.published_at.year if paper.published_at else "????"
        title = " ".join(paper.title.split())
        lines.append(f'  "{paper.id}": {{grade: null, subtopic: null}}  # {year} {title}')
    lines += ["expected_themes: []  # loose, for human review", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return len(stored.papers)
