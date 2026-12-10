"""The evaluator's stage inputs, written from contract C17 (a) to (e) (protocol D-10) only.

- **Files** (C17 (a)), every root under the harness's `data_dir`: the concept library
  `curriculum/concepts.yaml`, library lessons `curriculum/lessons/<slug>.yaml`, the outline
  `courses/<topic>/outline.yaml`, topic lessons `courses/<topic>/lessons/<id>.yaml` and the
  reference list `reference_sources.yaml` (C10). A file's place decides its key.
- **Formats** (C17 (b) to (d)): `FileEncoder.library`, `.outline` and `.lesson_file` write
  exactly the declared keys. `lesson_file_problems` is the evaluator's own reading of (d)'s
  load errors, so a planted file is known to be valid (or invalid on purpose) before a build.
- **Replies** (C17 (e)): `plan_v1`, `lesson_v1`, `check_v1` and `deep_extract_v1` replies,
  written where `FixtureProvider` replays them for CC7's fixture keys (`plan:<slug>`,
  `lesson:<key>`, `check:<key>`, the paper id). A `lesson_v1` block carries every declared
  field, unused ones null or empty (`writer_block`).
- **World** (`seed_world`): the stored facts a build reads (topic, papers, authors, a current
  complete landscape, arXiv full-text sources and passages), inserted through the storage
  models into a database the harness made. It never opens `data/app.db` (callers pass a
  session on an evaluation database).
- `hash_embedder`: the application's `Embedder` (CC1's declared parameter type, a Phase 3
  module) over a deterministic offline backend.

Nothing here imports `app.learn` or a course stage (protocol section 14).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml.embedder import Embedder
from app.storage.models import (
    Author,
    Landscape,
    LandscapePaper,
    LandscapeStatus,
    Paper,
    PaperAuthor,
    PaperRole,
    Passage,
    PassageKind,
    Source,
    SourceKind,
    Topic,
)
from eval import course_rules as R
from eval.course_providers import write_script

# ------------------------------------------------------------------------- paths (C17 (a))


def library_path(data_dir: Path) -> Path:
    return data_dir / "curriculum" / "concepts.yaml"


def library_lesson_path(data_dir: Path, slug: str) -> Path:
    return data_dir / "curriculum" / "lessons" / f"{slug}.yaml"


def outline_path(data_dir: Path, topic: str) -> Path:
    return data_dir / "courses" / topic / "outline.yaml"


def topic_lesson_path(data_dir: Path, topic: str, lesson_id: str) -> Path:
    return data_dir / "courses" / topic / "lessons" / f"{lesson_id}.yaml"


def references_path(data_dir: Path) -> Path:
    return data_dir / "reference_sources.yaml"


def output_path(data_dir: Path, topic: str) -> Path:
    return data_dir / "out" / f"{topic}.course2.json"


def lesson_path(data_dir: Path, key: str) -> Path:
    """The place a lesson key's file has (C17 (a)): `library/<slug>` or `<topic>/<id>`."""
    scope, _, name = key.partition("/")
    if scope == "library":
        return library_lesson_path(data_dir, name)
    return topic_lesson_path(data_dir, scope, name)


# ------------------------------------------------------------------- formats (C17 (b)-(d))

CONCEPT_KINDS = ("foundation", "technique", "architecture", "evaluation", "application")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,80}")
BLOCK_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,40}")
DEV_WRITER = "development session"
LESSON_KEYS = frozenset({"key", "title", "writer", "concept_ids", "prerequisites", "blocks"})
BLOCK_COMMON = frozenset({"id", "layer", "label", "kind"})
# Kind -> (required fields, optional fields) of C17 (d)'s table.
BLOCK_FIELDS: Mapping[str, tuple[frozenset[str], frozenset[str]]] = {
    "prose": (frozenset({"sentences"}), frozenset()),
    "steps": (frozenset({"sentences"}), frozenset()),
    "comparison": (frozenset({"header", "rows"}), frozenset()),
    "diagram": (frozenset({"diagram_type", "nodes"}), frozenset({"edges"})),
    "widget": (frozenset({"widget", "inputs"}), frozenset({"sentences"})),
    "example": (frozenset({"sentences", "records"}), frozenset()),
    "computed": (frozenset({"rule", "query"}), frozenset({"paper_ids", "sentences"})),
    "research": (
        frozenset({"paper_id", "char_start", "char_end", "quote", "sentences"}),
        frozenset({"passage_id", "abstract", "short_name"}),
    ),
    "metadata": (frozenset({"paper_id", "fields"}), frozenset()),
    "check": (frozenset({"question", "answer", "check_kind"}), frozenset()),
    "misconception": (frozenset({"belief", "correction"}), frozenset()),
    "code": (frozenset({"lines"}), frozenset()),
    "gap": (frozenset(), frozenset()),
}


@dataclass(frozen=True)
class ConceptEntry:
    """A concept library entry (C17 (b))."""

    slug: str
    label: str
    kind: str
    level: int
    aliases: tuple[str, ...] = ()
    link_terms: tuple[str, ...] = ()
    prerequisites: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "label": self.label,
            "aliases": list(self.aliases),
            "link_terms": list(self.link_terms),
            "kind": self.kind,
            "level": self.level,
            "prerequisites": list(self.prerequisites),
        }


def lesson_file_problems(document: Mapping[str, Any], key: str) -> list[str]:
    """The evaluator's reading of C17 (d)'s load errors for one lesson file at `key`'s place.
    Empty when the file is valid. A sentence that breaks the plain-text rule is not a load
    error (the verifier drops it), so it is not listed here; a title that is not plain text
    is."""
    problems: list[str] = []
    unknown = set(document) - LESSON_KEYS
    if unknown:
        problems.append(f"unknown keys {sorted(unknown)}")
    for name in ("key", "title", "writer", "blocks"):
        if name not in document:
            problems.append(f"missing {name}")
    if document.get("key") != key:
        problems.append(f"key {document.get('key')!r} is not {key!r}")
    if document.get("writer") != DEV_WRITER:
        problems.append(f"writer {document.get('writer')!r}")
    title = document.get("title")
    if not isinstance(title, str) or not title.strip() or R.sentence_problems(title):
        problems.append("title is empty or not plain text")
    for name in ("concept_ids", "prerequisites"):
        values = document.get(name, [])
        if not isinstance(values, list) or len(set(map(str, values))) != len(values):
            problems.append(f"{name} is not a list without repeats")
    raw_blocks = document.get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        problems.append("no blocks")
        return problems
    ids: list[str] = []
    for i, block in enumerate(raw_blocks):
        where = f"block {i}"
        if not isinstance(block, Mapping):
            problems.append(f"{where} is not a mapping")
            continue
        ids.append(str(block.get("id")))
        if not BLOCK_ID.fullmatch(str(block.get("id", ""))):
            problems.append(f"{where}: id {block.get('id')!r}")
        kind = block.get("kind")
        if kind not in BLOCK_FIELDS:
            problems.append(f"{where}: unknown kind {kind!r}")
            continue
        if block.get("layer") not in R.LAYERS:
            problems.append(f"{where}: unknown layer {block.get('layer')!r}")
        if block.get("label") not in R.KIND_LABELS[str(kind)]:
            problems.append(f"{where}: label {block.get('label')!r} not allowed for {kind}")
        required, optional = BLOCK_FIELDS[str(kind)]
        if kind == "research" and ("passage_id" in block) == bool(block.get("abstract")):
            problems.append(f"{where}: needs either passage_id or abstract: true")
        extra = set(block) - BLOCK_COMMON - required - optional
        if extra:
            problems.append(f"{where}: unknown fields {sorted(extra)}")
        for name in sorted(required):
            value = block.get(name)
            if value is None or value == "" or value == []:
                problems.append(f"{where}: missing {name}")
    if len(set(ids)) != len(ids):
        problems.append("block ids repeat")
    return problems


# ------------------------------------------------------------------- replies (C17 (e))

PLAN_PROMPT, LESSON_PROMPT, CHECK_PROMPT, DEEP_PROMPT = (
    "plan_v1",
    "lesson_v1",
    "check_v1",
    "deep_extract_v1",
)
WRITER_FIELDS: tuple[str, ...] = (
    "kind",
    "layer",
    "label",
    "sentences",
    "header",
    "rows",
    "diagram_type",
    "nodes",
    "edges",
    "question",
    "answer",
    "check_kind",
    "belief",
    "correction",
    "lines",
    "source",
    "quote",
    "short_name",
    "paper_id",
    "fields",
    "rule",
    "query",
)
_LIST_FIELDS = frozenset({"sentences", "header", "rows", "nodes", "edges", "lines", "fields"})


def writer_block(**given: Any) -> dict[str, Any]:
    """A `lesson_v1` block with every declared field, the unused ones null or empty."""
    unknown = set(given) - set(WRITER_FIELDS)
    if unknown:
        raise ValueError(f"not lesson_v1 block fields: {sorted(unknown)}")
    return {name: given.get(name, [] if name in _LIST_FIELDS else None) for name in WRITER_FIELDS}


def research_source(passage_id: int | None = None, *, abstract_of: str | None = None) -> str:
    """A Research block's `source` (C17 (e)): `p<passage id>` or `a:<paper id>`."""
    if (passage_id is None) == (abstract_of is None):
        raise ValueError("name exactly one of a passage and an abstract")
    return f"p{passage_id}" if passage_id is not None else f"a:{abstract_of}"


@dataclass
class FileEncoder:
    """Writes planted or fixture inputs at the declared places. `fixtures_dir` is where
    scripted replies go (the directory a `FixtureProvider` replays)."""

    data_dir: Path
    fixtures_dir: Path | None = None
    written: list[Path] = field(default_factory=list)

    def _yaml(self, path: Path, value: Any) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(value, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        self.written.append(path)
        return path

    def library(self, entries: Sequence[ConceptEntry]) -> Path:
        return self._yaml(library_path(self.data_dir), {"concepts": [e.as_dict() for e in entries]})

    def outline(self, topic: str, parts: Mapping[str, Sequence[str]]) -> Path:
        return self._yaml(
            outline_path(self.data_dir, topic),
            {"topic": topic, "parts": {p: list(keys) for p, keys in parts.items()}},
        )

    def lesson_file(
        self,
        key: str,
        title: str,
        blocks: Sequence[Mapping[str, Any]],
        *,
        concept_ids: Sequence[str] = (),
        prerequisites: Sequence[str] = (),
        extra: Mapping[str, Any] | None = None,
    ) -> Path:
        document: dict[str, Any] = {
            "key": key,
            "title": title,
            "writer": DEV_WRITER,
            "concept_ids": list(concept_ids),
            "prerequisites": list(prerequisites),
            "blocks": [dict(b) for b in blocks],
            **(extra or {}),
        }
        return self._yaml(lesson_path(self.data_dir, key), document)

    def raw_lesson_file(self, key: str, document: Mapping[str, Any]) -> Path:
        """A lesson file written as given (for planted load errors)."""
        return self._yaml(lesson_path(self.data_dir, key), dict(document))

    def references(self, arxiv_ids: Sequence[str], *, reviewed: bool = True) -> Path:
        entries = [{"arxiv_id": a, "reviewed": reviewed} for a in arxiv_ids]
        return self._yaml(references_path(self.data_dir), {"arxiv": entries})

    # ---- scripted replies (C17 (e), CC7 fixture keys)

    def _script(self, prompt: str, key: str, responses: Sequence[Any]) -> Path:
        if self.fixtures_dir is None:
            raise ValueError("no fixtures_dir: scripted replies need one")
        path = write_script(self.fixtures_dir, prompt, key, list(responses))
        self.written.append(path)
        return path

    def planner_reply(self, slug: str, *replies: Mapping[str, Any] | str) -> Path:
        return self._script(PLAN_PROMPT, f"plan:{slug}", [_reply(r) for r in replies])

    def writer_reply(self, key: str, *replies: Mapping[str, Any] | str) -> Path:
        return self._script(LESSON_PROMPT, f"lesson:{key}", [_reply(r) for r in replies])

    def checker_reply(self, key: str, *replies: Mapping[str, Any] | str) -> Path:
        return self._script(CHECK_PROMPT, f"check:{key}", [_reply(r) for r in replies])

    def deep_reply(self, paper_id: str, *replies: Mapping[str, Any] | str) -> Path:
        return self._script(DEEP_PROMPT, paper_id, [_reply(r) for r in replies])


def _reply(reply: Mapping[str, Any] | str) -> dict[str, Any]:
    """A scripted reply: a mapping is the JSON object; a string is sent as raw text (for an
    unusable reply, or a fenced one: C17 (e))."""
    if isinstance(reply, str):
        return {"text": reply}
    return {"text": json.dumps(dict(reply))}


def plan_reply(parts: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:
    """`plan_v1`: `{parts: [{part, lessons: [{key, title, concept_ids, prerequisites, aim}]}]}`."""
    return {
        "parts": [
            {
                "part": part,
                "lessons": [
                    {
                        "key": lesson["key"],
                        "title": lesson["title"],
                        "concept_ids": list(lesson.get("concept_ids", [])),
                        "prerequisites": list(lesson.get("prerequisites", [])),
                        "aim": lesson.get("aim", lesson["title"]),
                    }
                    for lesson in lessons
                ],
            }
            for part, lessons in parts.items()
        ]
    }


def check_reply(
    sentences: Sequence[tuple[int, str, int | None, str | None]],
    claims: Sequence[tuple[int, bool]] = (),
) -> dict[str, Any]:
    """`check_v1`: `{sentences: [{sentence, verdict, passage_id, reference_quote}], claims:
    [{claim, states_it}]}`, where `sentence` and `claim` are the numbers of the request's
    `SENTENCE n:` and `CLAIM n:` lines, from 1 ("one verdict per sentence number", C17 (e)).
    `passage_id` is required with `supports`."""
    return {
        "sentences": [
            {"sentence": n, "verdict": v, "passage_id": p, "reference_quote": q}
            for n, v, p, q in sentences
        ],
        "claims": [{"claim": n, "states_it": ok} for n, ok in claims],
    }


# ------------------------------------------------------------------------ world


@dataclass(frozen=True)
class PaperSpec:
    id: str
    title: str
    abstract: str
    authors: tuple[str, ...] = ()
    published: datetime | None = None
    passages: tuple[str, ...] = ()  # full-text passages (storage-normalised already)
    in_map: bool = True


@dataclass
class SeededWorld:
    topic_id: int
    passage_ids: dict[str, list[int]]  # paper id -> passage ids in order
    source_ids: dict[str, int]


def seed_world(
    session: Session,
    slug: str,
    papers: Sequence[PaperSpec],
    *,
    raw_query: str | None = None,
    now: datetime | None = None,
) -> SeededWorld:
    """Insert a topic, its papers and authors, a current complete landscape of the `in_map`
    papers (rank order as given) and each paper's arXiv full text as one source with its
    passages joined by a blank line. Commits."""
    when = now or datetime(2026, 11, 14, tzinfo=UTC)
    topic = Topic(slug=slug, raw_query=raw_query or slug.replace("-", " "))
    session.add(topic)
    session.flush()
    authors: dict[str, Author] = {}
    for paper in papers:
        if session.get(Paper, paper.id) is not None:
            continue  # a paper shared with a topic seeded earlier (CS17's second course)
        session.add(
            Paper(
                id=paper.id,
                title=paper.title,
                abstract=paper.abstract,
                title_norm=paper.title.lower(),
                published_at=paper.published or datetime(2020, 1, 1, tzinfo=UTC),
                updated_at=when,
            )
        )
        session.flush()
        for position, name in enumerate(paper.authors):
            if name not in authors:
                authors[name] = Author(name=name, name_norm=name.lower())
                session.add(authors[name])
                session.flush()
            session.add(
                PaperAuthor(paper_id=paper.id, author_id=authors[name].id, position=position)
            )
    landscape = Landscape(
        topic_id=topic.id, version=1, status=LandscapeStatus.COMPLETE, is_current=True
    )
    session.add(landscape)
    session.flush()
    for rank, paper in enumerate([p for p in papers if p.in_map], start=1):
        session.add(
            LandscapePaper(
                landscape_id=landscape.id,
                paper_id=paper.id,
                rank=rank,
                final_score=1.0 / rank,
                role=PaperRole.CORE,
            )
        )
    passage_ids: dict[str, list[int]] = {}
    source_ids: dict[str, int] = {}
    for paper in papers:
        if not paper.passages:
            continue
        stored = session.scalar(select(Source).where(Source.paper_id == paper.id))
        if stored is not None:  # seeded with an earlier topic
            source_ids[paper.id] = stored.id
            passage_ids[paper.id] = [p.id for p in stored.passages]
            continue
        text = "\n\n".join(paper.passages)
        source = Source(
            kind=SourceKind.ARXIV_HTML,
            paper_id=paper.id,
            url=f"https://arxiv.org/html/{paper.id}v1",
            version_label="v1",
            licence="http://creativecommons.org/licenses/by/4.0/",
            title=paper.title,
            text=text,
            sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            parser_version="evaluator-fixture",
            fetched_at=when,
        )
        session.add(source)
        session.flush()
        source_ids[paper.id] = source.id
        offset = 0
        ids: list[int] = []
        for idx, body in enumerate(paper.passages):
            row = Passage(
                source_id=source.id,
                idx=idx,
                section_path="Body",
                kind=PassageKind.PARAGRAPH,
                text=body,
                char_start=offset,
                char_end=offset + len(body),
            )
            session.add(row)
            session.flush()
            ids.append(row.id)
            offset += len(body) + 2
        passage_ids[paper.id] = ids
    session.commit()
    return SeededWorld(topic.id, passage_ids, source_ids)


# ------------------------------------------------------------------- embedder stand-in


class HashBackend:
    """Deterministic, offline vectors for `app.ml.embedder.Embedder` (CC1 declares the
    `embedder` parameter as that type): a hashed bag of BM25 tokens. Never truncates."""

    def __init__(self, dim: int = 32) -> None:
        self._dim = dim

    @property
    def dim(self) -> int:
        return self._dim

    def encode(self, texts: list[str], batch_size: int) -> np.ndarray:
        out = np.zeros((len(texts), self._dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in R.bm25_tokens(text) or ["<empty>"]:
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                out[row, digest[0] % self._dim] += 1.0 if digest[1] % 2 else -1.0
        return out

    def count_truncated(self, texts: list[str]) -> int:
        return 0


def hash_embedder(dim: int = 32) -> Embedder:
    """The embedder a harness build is given, and the one the evaluator recomputes cosine
    rankings with (C17 (g)): the application's `Embedder` over `HashBackend`, no query
    prefix, so it never loads a model or touches the network."""
    return Embedder("evaluator-hash-embedder", backend=HashBackend(dim), query_prefix="")
