"""Allow-listed Wikipedia articles at pinned revisions (learning step A3).

`make references [FORCE=1]` (`scripts/references.py`). The list is
`<data_dir>/reference_sources.yaml` (entries `concept`, `title`, `lang: en`), reviewed by the
owner before anything is fetched (A3-4).

- Refuses before reading anything when no Wikimedia contact is set (policy S-2).
- An article is **pinned on first fetch**: its revision id is `sources.version_label`. Later
  runs skip it with no request at all. `force` (FORCE=1) asks for the current revision and
  re-pins when it changed (logged); an article stored by an older parser version is parsed
  again at its pinned revision without re-pinning.
- One article at a time: fetch and parse, embed its passages (no transaction open during
  either), then write it in its own transaction. An IntegrityError is reported as
  `duplicate` when a row with the same unique key exists after the rollback (a concurrent
  run stored it), else as `failed`. A 403/429 stops Wikipedia for the run, and so do 3
  consecutive articles failing with 5xx or timeouts.

No job is created; never imports the model client.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
import structlog
import yaml
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.ml.embedder import Embedder, get_embedder
from app.pipeline.fulltext import FulltextError, embed_passages, passage_records
from app.sources.document import ParsedDocument
from app.sources.dom import DocumentTooLarge
from app.sources.http import (
    HostGate,
    HostStopped,
    InvalidResponse,
    SourceError,
    SourceRefused,
)
from app.sources.wikipedia import (
    LICENCE,
    PARSER_VERSION,
    FetchedArticle,
    WikimediaContactMissing,
    WikipediaClient,
    article_url,
    parse_wiki,
)
from app.storage.models import SourceKind, utcnow
from app.storage.repositories import SourceRecord, SourceRepository, SourceStamp

log = structlog.get_logger(__name__)

LIST_NAME = "reference_sources.yaml"


class ReferencesError(Exception):
    """The allow-list is missing or invalid, or the embedder cannot be loaded."""


@dataclass(frozen=True)
class ReferenceEntry:
    concept: str
    title: str
    lang: str


@dataclass(frozen=True)
class ArticleOutcome:
    title: str
    status: str  # stored | repinned | reparsed | pinned | unchanged | refused | failed | ...
    revision: int | None = None
    previous_revision: int | None = None
    passages: int = 0
    detail: str = ""


@dataclass
class ReferencesReport:
    articles: int
    outcomes: list[ArticleOutcome] = field(default_factory=list)
    requests: int = 0
    cache_hits: int = 0
    refused_hosts: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def count(self, status: str) -> int:
        return sum(1 for o in self.outcomes if o.status == status)


def load_reference_list(path: Path) -> list[ReferenceEntry]:
    """The allow-list. Raises `ReferencesError` for a missing or malformed file."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ReferencesError(f"no reference list at {path}") from exc
    except yaml.YAMLError as exc:
        raise ReferencesError(f"{path} is not valid YAML") from exc
    items = raw.get("articles") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ReferencesError(f"{path} must hold an `articles` list")
    entries: list[ReferenceEntry] = []
    seen: set[str] = set()
    for i, item in enumerate(items):
        if not isinstance(item, dict) or set(item) != {"concept", "title", "lang"}:
            raise ReferencesError(f"entry {i} must have exactly `concept`, `title` and `lang`")
        concept, title, lang = item["concept"], item["title"], item["lang"]
        if not all(isinstance(v, str) and v.strip() for v in (concept, title, lang)):
            raise ReferencesError(f"entry {i}: `concept`, `title` and `lang` must be text")
        if lang != "en":
            raise ReferencesError(f"entry {i}: only English Wikipedia (`lang: en`) is allowed")
        if title.strip().casefold() in seen:
            raise ReferencesError(f"entry {i}: {title!r} is listed twice")
        seen.add(title.strip().casefold())
        entries.append(ReferenceEntry(concept.strip(), title.strip(), lang))
    return entries


@dataclass(frozen=True)
class _Fetched:
    entry: ReferenceEntry
    article: FetchedArticle
    document: ParsedDocument
    status: str
    previous: int | None


async def build_references(
    session: Session,
    *,
    settings: Settings | None = None,
    client: WikipediaClient | None = None,
    embedder: Embedder | None = None,
    now: datetime | None = None,
    force: bool = False,
    list_path: Path | None = None,
) -> ReferencesReport:
    """Fetch, parse, embed and store the allow-listed articles. Raises
    `WikimediaContactMissing` (no contact set) or `ReferencesError` before any request."""
    started = time.monotonic()
    settings = settings or get_settings()
    if client is None and settings.wikimedia_user_agent is None:
        raise WikimediaContactMissing(
            "Wikipedia fetching is refused: set WIKIMEDIA_CONTACT (docs/SOURCES_POLICY.md S-2)"
        )
    entries = load_reference_list(list_path or settings.data_dir / LIST_NAME)

    # ---- 1. read
    urls = {e.title: article_url(e.title) for e in entries}
    stored = SourceRepository(session).stamps_for_urls(SourceKind.WIKIPEDIA, urls.values())
    session.rollback()

    report = ReferencesReport(articles=len(entries))
    gate = HostGate()
    own = client is None
    wiki = client or WikipediaClient.from_settings(settings, gate=gate)
    stamp = now or utcnow()
    try:
        for entry in entries:
            # One article at a time: fetch, parse and embed with no transaction open, then
            # write it in its own transaction.
            outcome = await _fetch_one(wiki, entry, stored.get(urls[entry.title]), force)
            if isinstance(outcome, ArticleOutcome):
                report.outcomes.append(outcome)
                continue
            if embedder is None:
                embedder = get_embedder()
            try:
                (vectors,) = embed_passages(embedder, [outcome.document])
            except FulltextError as exc:
                raise ReferencesError(str(exc)) from exc
            report.outcomes.append(_write(session, outcome, vectors, embedder.model_name, stamp))
    finally:
        report.requests, report.cache_hits = wiki.requests_made, wiki.cache_hits
        report.refused_hosts = sorted(wiki.gate.stopped)
        if own:
            await wiki.aclose()

    order = {e.title: i for i, e in enumerate(entries)}
    report.outcomes.sort(key=lambda o: order.get(o.title, len(order)))
    report.seconds = time.monotonic() - started
    return report


def _write(
    session: Session, item: _Fetched, vectors: np.ndarray, model: str, stamp: datetime
) -> ArticleOutcome:
    """One article in its own transaction; `duplicate` only when a row with the same unique
    key exists after the rollback, else `failed`."""
    article = item.article
    version_label = str(article.revision)
    sources = SourceRepository(session)
    try:
        sources.store(
            SourceRecord(
                kind=SourceKind.WIKIPEDIA,
                paper_id=None,
                url=article.url,
                version_label=version_label,
                licence=LICENCE,
                title=article.title,
                text=item.document.text,
                sha256=article.sha256,
                parser_version=item.document.parser_version,
                fetched_at=stamp,
            ),
            passage_records(item.document, vectors),
            embedding_model=model,
            created_at=stamp,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        duplicate = sources.exists(SourceKind.WIKIPEDIA, article.url, version_label)
        session.rollback()
        if duplicate:
            return ArticleOutcome(item.entry.title, "duplicate", detail="stored by another run")
        return ArticleOutcome(
            item.entry.title, "failed", detail=f"integrity error ({type(exc.orig).__name__})"
        )
    except BaseException:
        session.rollback()
        raise
    if item.status == "repinned":
        log.info(
            "reference_repinned",
            title=item.entry.title,
            previous=item.previous,
            revision=article.revision,
        )
    return ArticleOutcome(
        item.entry.title,
        item.status,
        revision=article.revision,
        previous_revision=item.previous,
        passages=len(item.document.passages),
    )


async def _fetch_one(
    wiki: WikipediaClient, entry: ReferenceEntry, stored: SourceStamp | None, force: bool
) -> _Fetched | ArticleOutcome:
    pinned = int(stored.version_label) if stored is not None else None
    current_parser = stored is not None and stored.parser_version == PARSER_VERSION
    if stored is not None and current_parser and not force:
        return ArticleOutcome(entry.title, "pinned", revision=pinned)
    try:
        if stored is not None and not force:
            revision, status = pinned, "reparsed"  # older parser: same revision, parsed again
        else:
            _, revision = await wiki.current_revision(entry.title)
            if stored is None:
                status = "stored"
            elif revision == pinned and current_parser:
                return ArticleOutcome(entry.title, "unchanged", revision=revision)
            else:
                status = "repinned" if revision != pinned else "reparsed"
        assert revision is not None
        article = await wiki.fetch_revision(entry.title, revision)
    except SourceRefused as exc:
        return ArticleOutcome(entry.title, "refused", detail=str(exc))
    except HostStopped as exc:
        return ArticleOutcome(entry.title, "unavailable", detail=str(exc))
    except InvalidResponse as exc:
        return ArticleOutcome(entry.title, "invalid", detail=str(exc))
    except SourceError as exc:
        return ArticleOutcome(entry.title, "failed", detail=str(exc))
    try:
        document = parse_wiki(article.html, title=article.title)
    except DocumentTooLarge as exc:
        return ArticleOutcome(entry.title, "invalid", revision=revision, detail=str(exc))
    except Exception as exc:  # an unreadable article fails this article only
        return ArticleOutcome(entry.title, "unparseable", revision=revision, detail=repr(exc))
    if not document.passages:
        return ArticleOutcome(entry.title, "unparseable", revision=revision)
    return _Fetched(entry, article, document, status, pinned)


def purge_references(session: Session) -> int:
    """Delete every stored reference article (passages and vectors by cascade). Commits."""
    try:
        deleted = SourceRepository(session).purge(SourceKind.WIKIPEDIA)
        session.commit()
    except BaseException:
        session.rollback()
        raise
    return deleted
