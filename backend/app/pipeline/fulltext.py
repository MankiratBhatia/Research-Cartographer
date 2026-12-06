"""Full text of a topic's papers: licence, arXiv HTML, passages and passage vectors (A3).

`make fulltext TOPIC=...` (`scripts/fulltext.py`). The papers are the topic's map papers
(its current complete landscape, in rank order) followed by its stored foundations that are
on arXiv, at most `fulltext_max_papers_per_topic` (the policy cap, 60).

Order of work (`docs/PHASE_8_LEARNING_A3_PLAN.md`, section 6):

1. **Read** the papers and their stored sources, then end the read transaction. A paper that
   already holds an `arxiv_html` source for its current version (`papers.latest_version`)
   and the current parser version is skipped with no request at all: stored rows decide
   re-runs, not the response cache, so a re-run sends nothing even after the cache expired.
2. **One document at a time**, so at most one is held in memory:
   - **fetch**, no transaction open: the HTML at that version (`export.arxiv.org`), then,
     only when there is HTML, the licence (OAI-PMH). Both hosts are the one `arxiv` host
     group, on one limiter and one gate: a 403 or 429 from either, or 3 consecutive documents
     failing with 5xx or timeouts, stops every arXiv request for the rest of the run. A 404
     leaves the paper abstract-only; any other failure is that paper's outcome only. A page
     over 15 MB, or a document over the element or passage bound, is `invalid`.
   - **parse** (`latexml_v1`) and **embed** its passages with the local embedder (offline),
     still with no transaction open, so SQLite's write lock is never held while the model
     works;
   - **write** in its own transaction: the `sources` row (replacing the paper's rows for
     another version or parser version), its `passages` and `passage_embeddings`, and the
     licence in `paper_external`. An IntegrityError is reported as `duplicate` when a row
     with the same unique key exists after the rollback (a concurrent run stored it), else as
     `failed`.

Stored text is the storage normaliser's output only (`app.sources.text`); the Phase 6
`sanitise()` is never applied on this path. No job is created (as for the course stage); A8
wires the stage into the orchestrator. Never imports the model client.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import expand_topic
from app.ml.embedder import Embedder, get_embedder, text_hash
from app.pipeline.foundations import FoundationsError, map_paper_ids
from app.sources.arxiv_html import PARSER_VERSION, ArxivHtmlClient, NoHtmlVersion, parse_latexml
from app.sources.document import ParsedDocument
from app.sources.dom import DocumentTooLarge
from app.sources.http import (
    HostGate,
    HostStopped,
    InvalidResponse,
    SourceError,
    SourceRefused,
)
from app.sources.oaipmh import OaiPmhClient
from app.storage.models import PassageKind, SourceKind, utcnow
from app.storage.repositories import (
    PaperExternalRepository,
    PaperRepository,
    PassageRecord,
    SourceRecord,
    SourceRepository,
    TopicFoundationRepository,
    TopicRepository,
)

log = structlog.get_logger(__name__)


class FulltextError(Exception):
    """The topic cannot be read, or the embedding model cannot be loaded (nothing stored)."""


@dataclass(frozen=True)
class PaperOutcome:
    paper_id: str
    status: str  # stored | skipped | no_html | refused | failed | unparseable | duplicate | ...
    passages: int = 0
    licence: str | None = None
    detail: str = ""


@dataclass
class FulltextReport:
    slug: str
    papers: int  # map papers plus stored foundations, after the cap
    capped: int  # papers left out by the cap
    outcomes: list[PaperOutcome] = field(default_factory=list)
    html_coverage: float = 0.0  # papers holding a current source after the run / papers
    requests: dict[str, int] = field(default_factory=dict)
    cache_hits: dict[str, int] = field(default_factory=dict)
    refused_hosts: list[str] = field(default_factory=list)
    sections_skipped: int = 0
    seconds: float = 0.0

    def count(self, status: str) -> int:
        return sum(1 for o in self.outcomes if o.status == status)

    @property
    def licences(self) -> Counter[str]:
        return Counter(o.licence for o in self.outcomes if o.status == "stored" and o.licence)


@dataclass(frozen=True)
class _Target:
    paper_id: str
    version: int | None


@dataclass(frozen=True)
class _Fetched:
    target: _Target
    url: str
    sha256: str
    licence: str
    document: ParsedDocument
    title: str


def fulltext_targets(session: Session, slug: str, cap: int) -> tuple[list[_Target], int]:
    """The topic's map papers, then its stored foundations on arXiv; (capped list, left out)."""
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise FulltextError(f"topic {slug!r} has not been ingested; run `make ingest`")
    try:
        ids = map_paper_ids(session, topic)
    except FoundationsError as exc:
        raise FulltextError(str(exc)) from exc
    foundations = [
        f.paper_id for f in TopicFoundationRepository(session).for_topic(topic.id) if f.paper_id
    ]
    ordered = list(dict.fromkeys([*ids, *foundations]))
    papers = {p.id: p for p in PaperRepository(session).get_by_ids(ordered)}
    targets = [_Target(pid, papers[pid].latest_version) for pid in ordered if pid in papers]
    return targets[:cap], max(len(targets) - cap, 0)


def embed_passages(embedder: Embedder, documents: list[ParsedDocument]) -> list[np.ndarray]:
    """One `(passages, dim)` array per document, all encoded before anything is written."""
    texts = [p.text for doc in documents for p in doc.passages]
    try:
        vectors = embedder.encode(texts) if texts else np.empty((0, 1), dtype=np.float32)
    except OSError as exc:
        raise FulltextError(
            f"the embedding model {embedder.model_name!r} could not be loaded; it must be "
            "cached locally (run `make rank` once with network access)"
        ) from exc
    out: list[np.ndarray] = []
    start = 0
    for doc in documents:
        out.append(vectors[start : start + len(doc.passages)])
        start += len(doc.passages)
    return out


def passage_records(document: ParsedDocument, vectors: np.ndarray) -> list[PassageRecord]:
    return [
        PassageRecord(
            idx=p.idx,
            section_path=p.section_path,
            kind=PassageKind(p.kind),
            text=p.text,
            char_start=p.char_start,
            char_end=p.char_end,
            vector=vectors[i],
            text_hash=text_hash(p.text),
        )
        for i, p in enumerate(document.passages)
    ]


async def build_fulltext(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    html_client: ArxivHtmlClient | None = None,
    licence_client: OaiPmhClient | None = None,
    embedder: Embedder | None = None,
    now: datetime | None = None,
) -> FulltextReport:
    """Fetch, parse, embed and store the full text of the topic's papers."""
    started = time.monotonic()
    settings = settings or get_settings()
    slug = expand_topic(topic_text).slug

    # ---- 1. read
    targets, capped = fulltext_targets(session, slug, settings.fulltext_max_papers_per_topic)
    stamps = SourceRepository(session).stamps_for_papers([t.paper_id for t in targets])
    session.rollback()  # no transaction stays open during the network work

    report = FulltextReport(slug=slug, papers=len(targets), capped=capped)
    todo: list[_Target] = []
    for target in targets:
        if target.version is None:
            report.outcomes.append(PaperOutcome(target.paper_id, "no_version"))
        elif any(
            s.version_label == f"v{target.version}" and s.parser_version == PARSER_VERSION
            for s in stamps.get(target.paper_id, [])
        ):
            report.outcomes.append(PaperOutcome(target.paper_id, "skipped"))
        else:
            todo.append(target)

    # ---- 2. one document at a time: fetch -> parse -> embed -> write
    html, licences, own = _clients(settings, html_client, licence_client)
    titles = {
        p.id: p.title for p in PaperRepository(session).get_by_ids([t.paper_id for t in todo])
    }
    session.rollback()
    stamp = now or utcnow()
    try:
        for target in todo:
            # No transaction is open while fetching or embedding (SQLite's write lock is never
            # held during network or model work), and at most one document is in memory.
            outcome = await _fetch_one(html, licences, target, titles.get(target.paper_id, ""))
            if isinstance(outcome, PaperOutcome):
                report.outcomes.append(outcome)
                continue
            report.sections_skipped += outcome.document.sections_skipped
            if embedder is None:
                embedder = get_embedder()
            (vectors,) = embed_passages(embedder, [outcome.document])
            report.outcomes.append(_write(session, outcome, vectors, embedder.model_name, stamp))
    finally:
        report.requests = {"arxiv_html": html.requests_made, "oaipmh": licences.requests_made}
        report.cache_hits = {"arxiv_html": html.cache_hits, "oaipmh": licences.cache_hits}
        report.refused_hosts = sorted(html.gate.stopped)
        if own:
            await html.aclose()
            await licences.aclose()

    current = SourceRepository(session).stamps_for_papers([t.paper_id for t in targets])
    session.rollback()
    held = sum(
        1
        for t in targets
        if any(
            s.version_label == f"v{t.version}" and s.parser_version == PARSER_VERSION
            for s in current.get(t.paper_id, [])
        )
    )
    report.html_coverage = held / len(targets) if targets else 0.0
    order = {t.paper_id: i for i, t in enumerate(targets)}
    report.outcomes.sort(key=lambda o: order.get(o.paper_id, len(order)))
    report.seconds = time.monotonic() - started
    log.info(
        "fulltext_done",
        topic=slug,
        stored=report.count("stored"),
        skipped=report.count("skipped"),
        no_html=report.count("no_html"),
        requests=report.requests,
    )
    return report


def _clients(
    settings: Settings, html: ArxivHtmlClient | None, licences: OaiPmhClient | None
) -> tuple[ArxivHtmlClient, OaiPmhClient, bool]:
    """Both arXiv clients on ONE gate, so a refusal or an open breaker on either arXiv host
    stops every arXiv request of the run."""
    if html is not None and licences is not None:
        if html.gate is not licences.gate:
            raise ValueError("the HTML and licence clients must share one HostGate")
        return html, licences, False
    if html is None and licences is None:
        gate = HostGate()
        return (
            ArxivHtmlClient.from_settings(settings, gate=gate),
            OaiPmhClient.from_settings(settings, gate=gate),
            True,
        )
    raise ValueError("pass both arXiv clients or neither")


def _write(
    session: Session, item: _Fetched, vectors: np.ndarray, model: str, stamp: datetime
) -> PaperOutcome:
    """One document in its own transaction. An IntegrityError is a duplicate only when a row
    with the same unique key exists after the rollback; anything else is a failure."""
    pid = item.target.paper_id
    version_label = f"v{item.target.version}"
    sources = SourceRepository(session)
    try:
        sources.store(
            SourceRecord(
                kind=SourceKind.ARXIV_HTML,
                paper_id=pid,
                url=item.url,
                version_label=version_label,
                licence=item.licence,
                title=item.title,
                text=item.document.text,
                sha256=item.sha256,
                parser_version=item.document.parser_version,
                fetched_at=stamp,
            ),
            passage_records(item.document, vectors),
            embedding_model=model,
            created_at=stamp,
        )
        PaperExternalRepository(session).record_licence(pid, item.licence, fetched_at=stamp)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        duplicate = sources.exists(SourceKind.ARXIV_HTML, item.url, version_label)
        session.rollback()
        if duplicate:
            return PaperOutcome(pid, "duplicate", detail="stored by another run")
        return PaperOutcome(pid, "failed", detail=f"integrity error ({type(exc.orig).__name__})")
    except BaseException:
        session.rollback()
        raise
    return PaperOutcome(pid, "stored", passages=len(item.document.passages), licence=item.licence)


def _stopped(pid: str, exc: HostStopped) -> PaperOutcome:
    status = "refused" if isinstance(exc, SourceRefused) else "unavailable"
    return PaperOutcome(pid, status, detail=str(exc))


async def _fetch_one(
    html: ArxivHtmlClient, licences: OaiPmhClient, target: _Target, stored_title: str
) -> _Fetched | PaperOutcome:
    """One paper's HTML, licence and parse; a failure is this paper's outcome only."""
    pid, version = target.paper_id, target.version
    assert version is not None
    try:
        page = await html.fetch_html(pid, version)
    except NoHtmlVersion:
        return PaperOutcome(pid, "no_html")
    except HostStopped as exc:
        return _stopped(pid, exc)
    except InvalidResponse as exc:
        return PaperOutcome(pid, "invalid", detail=str(exc))
    except (SourceError, ValueError) as exc:
        return PaperOutcome(pid, "failed", detail=str(exc))
    try:
        document = parse_latexml(page.html)
    except DocumentTooLarge as exc:
        return PaperOutcome(pid, "invalid", detail=str(exc))
    except Exception as exc:  # an unreadable document fails this paper only
        return PaperOutcome(pid, "unparseable", detail=type(exc).__name__)
    if not document.passages:
        return PaperOutcome(pid, "unparseable", detail="no passage found")
    try:
        licence = await licences.paper_licence(pid)
    except HostStopped as exc:
        return _stopped(pid, exc)
    except SourceError as exc:
        return PaperOutcome(pid, "failed", detail=f"licence: {exc}")
    return _Fetched(
        target=target,
        url=page.url,
        sha256=page.sha256,
        licence=licence,
        document=document,
        title=document.title or stored_title,
    )


def purge_fulltext(session: Session) -> int:
    """Delete every stored arXiv full text (passages and vectors by cascade), so migration
    0007 can be downgraded. Licences in `paper_external` stay. Commits."""
    try:
        deleted = SourceRepository(session).purge(SourceKind.ARXIV_HTML)
        session.commit()
    except BaseException:
        session.rollback()
        raise
    return deleted
