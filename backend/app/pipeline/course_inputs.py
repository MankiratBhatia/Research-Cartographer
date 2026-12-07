"""What the A4 course stage reads from storage and from the reference allow-list (A4.4).

Read only: nothing here writes a row, sends a request or reads the clock. The stage
(`app.pipeline.course_build`) calls it before any write.

**Papers** (`load_papers`): for each stored paper, the facts the verifier needs
(`app.learn.verify.PaperFacts`: title, abstract, authors as stored in `authors.name` in author
order, method and dataset names), the metadata records (`PaperMetadata`), the passages of its
stored `arxiv_html` full text (stored text, never a sanitised copy) with any stored passage
vector, and a fingerprint of everything that can change what a lesson shows or how it is
verified (the re-run key, plan section 5).

- Method names: `method_name` of every `ok` insight of the paper (whatever its model or prompt
  version: more names can only drop more, contract 5.4 items 7 and 8), and the `method` field of
  every finding of every `ok` deep insight. Dataset names: `datasets[]` of those insights and the
  `dataset` field of those findings.

  # contract: 5.4 names "a method field" and "a dataset field" of an `ok` deep insight; CC8 names
  # the finding fields `method` and `dataset`. Deep insights are A4.5's (`deep_extract_v1`); this
  # reads `document["findings"][i]["method"]` and `["dataset"]` (non-empty strings only) and must
  # stay in step with A4.5's schema.
- Metadata (contract 3.4): `published_on` is `papers.published_at`; the arXiv record's fetch
  date is the date of `papers.updated_at` (the last time ingestion changed the row);
  OpenAlex's count and licence come from `paper_external` with their own fetch dates.

  # contract: 3.4 gives the arXiv sentence's source as `papers.published_at` and a `fetched_on`
  # date without naming its column; `papers.updated_at` is this module's reading.

**Allow-list** (`load_allow_list`, contract 5.8, plan decision A4-3): the `arxiv` section of
`<data_dir>/reference_sources.yaml`, a list of entries `{arxiv_id: "2312.10997", reviewed:
true}` with an optional `title` (for the reader). Only entries with `reviewed: true` count, and
only once their `arxiv_html` full text is stored. The file's Wikipedia `articles` section is
ignored: Wikipedia is off (policy S-2). A missing file is an empty allow-list (sha256 None); a
malformed `arxiv` section is refused.

  # contract: 5.8 and plan A4-3 name the `arxiv` section and `reviewed: true` but not the entry's
  # other keys; `arxiv_id` (version-stripped, as `papers.id`) and an optional `title` are this
  # module's choice. No such section exists yet: the owner reviews the list first.

Dependency rule: storage, `app.learn` (models only), `app.ml.embedder` (`text_hash`), PyYAML.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.learn.verify import PaperFacts, PaperMetadata, PassageFacts
from app.ml.embedder import text_hash
from app.storage.models import (
    Author,
    DeepInsight,
    Insight,
    InsightStatus,
    Paper,
    PaperAuthor,
    PaperExternal,
    Passage,
    PassageEmbedding,
    Source,
    SourceKind,
)

_T = TypeVar("_T")
_IN_CHUNK = 500  # stays under SQLite's bound-parameter limit on any version
_ARXIV_ID = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z][a-z.-]*/\d{7})$")


def _chunks(items: Iterable[_T]) -> list[list[_T]]:
    seq = list(items)
    return [seq[i : i + _IN_CHUNK] for i in range(0, len(seq), _IN_CHUNK)]


def digest(obj: Any) -> str:
    """sha256 of an object's canonical JSON (sorted keys, compact, UTF-8)."""
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _sha(text: str | None) -> str | None:
    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


def _day(value: datetime | None) -> date | None:
    return None if value is None else value.date()


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


@dataclass(frozen=True)
class StoredVector:
    model: str
    text_hash: str
    vector: np.ndarray


@dataclass(frozen=True)
class StoredPaper:
    facts: PaperFacts
    metadata: PaperMetadata
    passages: tuple[PassageFacts, ...]
    source_ids: tuple[int, ...]
    vectors: dict[int, StoredVector]  # by passage id
    fingerprint: str


def _deep_names(document: Any) -> tuple[list[str], list[str]]:
    methods: list[str] = []
    datasets: list[str] = []
    findings = document.get("findings") if isinstance(document, dict) else None
    if not isinstance(findings, list):
        return methods, datasets
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        method, dataset = finding.get("method"), finding.get("dataset")
        if isinstance(method, str) and method.strip():
            methods.append(method)
        if isinstance(dataset, str) and dataset.strip():
            datasets.append(dataset)
    return methods, datasets


def load_papers(session: Session, ids: Collection[str]) -> dict[str, StoredPaper]:
    """Every stored paper of `ids` (module docstring); ids not stored are left out."""
    wanted = sorted(set(ids))
    papers: dict[str, Paper] = {}
    for chunk in _chunks(wanted):
        for paper in session.scalars(select(Paper).where(Paper.id.in_(chunk))):
            papers[paper.id] = paper
    found = sorted(papers)
    authors: dict[str, list[str]] = {pid: [] for pid in found}
    insights: dict[str, list[Insight]] = {pid: [] for pid in found}
    deep: dict[str, list[DeepInsight]] = {pid: [] for pid in found}
    sources: dict[str, list[Source]] = {pid: [] for pid in found}
    external: dict[str, PaperExternal] = {}
    for chunk in _chunks(found):
        rows = session.execute(
            select(PaperAuthor.paper_id, Author.name)
            .join(Author, Author.id == PaperAuthor.author_id)
            .where(PaperAuthor.paper_id.in_(chunk))
            .order_by(PaperAuthor.paper_id, PaperAuthor.position)
        ).all()
        for pid, name in rows:
            authors[pid].append(name)
        for ins in session.scalars(
            select(Insight)
            .where(Insight.paper_id.in_(chunk), Insight.status == InsightStatus.OK)
            .order_by(Insight.id)
        ):
            insights[ins.paper_id].append(ins)
        for di in session.scalars(
            select(DeepInsight)
            .where(DeepInsight.paper_id.in_(chunk), DeepInsight.status == InsightStatus.OK)
            .order_by(DeepInsight.id)
        ):
            deep[di.paper_id].append(di)
        for src in session.scalars(
            select(Source)
            .where(Source.kind == SourceKind.ARXIV_HTML, Source.paper_id.in_(chunk))
            .order_by(Source.id)
        ):
            sources[str(src.paper_id)].append(src)
        for row in session.scalars(select(PaperExternal).where(PaperExternal.paper_id.in_(chunk))):
            external[row.paper_id] = row
    source_ids = [s.id for rows in sources.values() for s in rows]
    passages: dict[int, list[Passage]] = {sid: [] for sid in source_ids}
    for sid_chunk in _chunks(source_ids):
        for p in session.scalars(
            select(Passage)
            .where(Passage.source_id.in_(sid_chunk))
            .order_by(Passage.source_id, Passage.idx)
        ):
            passages[p.source_id].append(p)
    passage_ids = [p.id for rows in passages.values() for p in rows]
    vectors: dict[int, StoredVector] = {}
    for pid_chunk in _chunks(passage_ids):
        for emb in session.scalars(
            select(PassageEmbedding).where(PassageEmbedding.passage_id.in_(pid_chunk))
        ):
            vectors[emb.passage_id] = StoredVector(
                model=emb.model,
                text_hash=emb.text_hash,
                vector=np.frombuffer(emb.vector, dtype=np.float32),
            )

    out: dict[str, StoredPaper] = {}
    for pid in found:
        paper = papers[pid]
        methods: list[str] = []
        datasets: list[str] = []
        for ins in insights[pid]:
            if ins.method_name and ins.method_name.strip():
                methods.append(ins.method_name)
            datasets.extend(d for d in ins.datasets if isinstance(d, str) and d.strip())
        for di in deep[pid]:
            m, d = _deep_names(di.document)
            methods.extend(m)
            datasets.extend(d)
        abstract = paper.abstract if paper.abstract and paper.abstract.strip() else None
        facts = PaperFacts(
            paper_id=pid,
            title=paper.title,
            abstract=abstract,
            authors=tuple(authors[pid]),
            methods=tuple(dict.fromkeys(methods)),
            datasets=tuple(dict.fromkeys(datasets)),
        )
        ext = external.get(pid)
        meta = PaperMetadata(
            paper_id=pid,
            published_on=_day(paper.published_at),
            arxiv_fetched_on=_day(paper.updated_at),
            cited_by_count=ext.cited_by_count if ext else None,
            cited_by_fetched_on=_day(ext.openalex_fetched_at) if ext else None,
            openalex_id=ext.openalex_id if ext else None,
            licence_url=ext.arxiv_licence if ext else None,
            licence_fetched_on=_day(ext.licence_fetched_at) if ext else None,
        )
        own_sources = sources[pid]
        facts_passages = tuple(
            PassageFacts(passage_id=p.id, paper_id=pid, source_id=s.id, text=p.text)
            for s in own_sources
            for p in passages[s.id]
        )
        record = {
            "title": paper.title,
            "abstract_sha256": _sha(abstract),
            "authors": list(facts.authors),
            "methods": list(facts.methods),
            "datasets": list(facts.datasets),
            "insights": [ins.id for ins in insights[pid]],
            "deep_insights": [[di.id, di.source_sha256] for di in deep[pid]],
            "sources": [[s.id, s.sha256, s.parser_version, s.version_label] for s in own_sources],
            "passages": digest([[p.passage_id, text_hash(p.text)] for p in facts_passages]),
            "metadata": {
                "published_on": _iso(meta.published_on),
                "arxiv_fetched_on": _iso(meta.arxiv_fetched_on),
                "cited_by_count": meta.cited_by_count,
                "cited_by_fetched_on": _iso(meta.cited_by_fetched_on),
                "openalex_id": meta.openalex_id,
                "licence_url": meta.licence_url,
                "licence_fetched_on": _iso(meta.licence_fetched_on),
            },
        }
        out[pid] = StoredPaper(
            facts=facts,
            metadata=meta,
            passages=facts_passages,
            source_ids=tuple(s.id for s in own_sources),
            vectors={
                p.passage_id: vectors[p.passage_id]
                for p in facts_passages
                if p.passage_id in vectors
            },
            fingerprint=digest(record),
        )
    return out


# --------------------------------------------------------------------------- allow-list
class ReferenceListError(ValueError):
    """The `arxiv` section of the reference allow-list is malformed."""


@dataclass(frozen=True)
class AllowList:
    sha256: str | None  # of the file's bytes; None when there is no file
    reviewed: tuple[str, ...]  # arXiv ids marked `reviewed: true`, sorted
    unreviewed: tuple[str, ...]


_ENTRY_KEYS = {"arxiv_id", "reviewed", "title"}


def load_allow_list(path: Path) -> AllowList:
    """The reviewed arXiv entries of the reference allow-list (module docstring)."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return AllowList(sha256=None, reviewed=(), unreviewed=())
    except OSError as exc:
        raise ReferenceListError(f"{path.name}: {exc.strerror}") from exc
    try:
        raw = yaml.safe_load(data.decode("utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ReferenceListError(f"{path.name}: not valid YAML") from exc
    if raw is not None and not isinstance(raw, dict):
        raise ReferenceListError(f"{path.name}: expected a mapping")
    entries = (raw or {}).get("arxiv", [])
    if entries is None:
        entries = []
    if not isinstance(entries, list):
        raise ReferenceListError(f"{path.name}: `arxiv` must be a list")
    reviewed: set[str] = set()
    unreviewed: set[str] = set()
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict) or not {"arxiv_id", "reviewed"} <= set(entry):
            raise ReferenceListError(f"arxiv entry {i}: needs `arxiv_id` and `reviewed`")
        extra = set(entry) - _ENTRY_KEYS
        if extra:
            raise ReferenceListError(f"arxiv entry {i}: unknown keys {sorted(extra)}")
        arxiv_id, flag = entry["arxiv_id"], entry["reviewed"]
        if not isinstance(arxiv_id, str) or not _ARXIV_ID.match(arxiv_id):
            raise ReferenceListError(f"arxiv entry {i}: `arxiv_id` must be a version-free id")
        if not isinstance(flag, bool):
            raise ReferenceListError(f"arxiv entry {i}: `reviewed` must be true or false")
        if "title" in entry and not isinstance(entry["title"], str):
            raise ReferenceListError(f"arxiv entry {i}: `title` must be text")
        if arxiv_id in reviewed or arxiv_id in unreviewed:
            raise ReferenceListError(f"arxiv entry {i}: {arxiv_id} is listed twice")
        (reviewed if flag else unreviewed).add(arxiv_id)
    return AllowList(
        sha256=hashlib.sha256(data).hexdigest(),
        reviewed=tuple(sorted(reviewed)),
        unreviewed=tuple(sorted(unreviewed)),
    )
