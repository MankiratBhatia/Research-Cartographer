"""A topic's foundation papers, citation counts and reference lists (learning step A3).

`make foundations TOPIC=...` (`scripts/foundations.py`). Order of work
(`docs/PHASE_8_LEARNING_A3_PLAN.md`, section 6):

1. **Read** the map papers (the topic's current complete landscape, as the course stage reads
   them), their `paper_external` rows, their stored references and the topic's stored
   foundations; then end the read transaction.
2. **Network, no transaction open.**
   - OpenAlex: the works of the map papers that need a lookup (no `paper_external` row with
     an OpenAlex fetch time, or one older than `openalex_cache_ttl_days`), by arXiv DOI in
     batches of 50, then the metadata of the works they reference, in batches of 50.
   - The rule `foundations_v2` (`app.sources.citations`) over every map paper's references
     (stored for the papers not looked up again): works that are one paper (the same arXiv
     id, or a title match with an arXiv work) are counted as one.
   - arXiv, only for candidates: a candidate with no arXiv id and no stored foundation row
     gets one title search (`ti:"<title key>"`, matched by `text_clean.title_key`).
     Candidates that resolve to the same arXiv id are then merged (the list can get shorter).
     The abstracts of candidate arXiv ids **not already in `papers`** come from
     `ArxivClient.fetch_ids`. An existing paper row is never fetched again or upserted.
3. **Writes, one transaction per document:** each looked-up map paper (its `paper_external`
   row and its references), each new foundation paper (inserted, never updated), then the
   topic's foundations (replaced only when they changed, and only when every lookup, title
   search and id fetch of the run succeeded).

A 403 or 429 from any arXiv host (the arXiv API after its Phase 1 ladder included) stops every
arXiv request for the rest of the run; the skipped searches and id fetch count as failed, so
the foundations are kept and the next run tries again.

Invariants: citation counts go to `paper_external` only, so `papers.citation_count` stays
NULL and no ranking changes; the rank pool (the `search` checkpoint) is never touched; a
re-run within the TTL sends nothing and changes nothing (stored rows decide it, not the
response cache); a duplicate insert from a concurrent run is skipped and reported.

No job is created (a documented departure from A1 section 4.1, like the course stage); A8
wires the stage into the orchestrator. Never imports the model client.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.topic import QuerySpec, expand_topic
from app.ingestion.arxiv_client import ArxivClient, ArxivError, ArxivHTTPError
from app.ingestion.models import PaperDTO
from app.ingestion.text_clean import title_key
from app.sources.citations import (
    RULE_VERSION,
    WorkKey,
    merge_resolved,
    same_work,
    select_foundations,
    years_close,
)
from app.sources.http import ARXIV_GROUP, HostGate
from app.sources.openalex import Lookup, OpenAlexClient, Work
from app.storage.models import LandscapeStatus, Topic, utcnow
from app.storage.repositories import (
    FoundationRecord,
    LandscapeRepository,
    PaperExternalRepository,
    PaperReferenceRepository,
    PaperRepository,
    ReferenceRecord,
    TopicFoundationRepository,
    TopicRepository,
)

log = structlog.get_logger(__name__)

TITLE_SEARCH_RESULTS = 5


class FoundationsError(Exception):
    """The topic cannot be read (not stored, or no current landscape)."""


def map_paper_ids(session: Session, topic: Topic) -> list[str]:
    """The paper ids of the topic's current complete landscape, in landscape rank order."""
    landscapes = LandscapeRepository(session)
    landscape = landscapes.current_for_topic(topic.id)
    if landscape is None or landscape.status is not LandscapeStatus.COMPLETE:
        raise FoundationsError(
            f"topic {topic.slug!r} has no current landscape; run `make landscape` first"
        )
    return list(dict.fromkeys(lp.paper_id for lp in landscapes.papers(landscape.id)))


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they are stored as UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class _Ref:
    openalex_id: str
    arxiv_id: str | None
    doi: str | None
    title: str | None
    year: int | None


@dataclass(frozen=True)
class _Stored:
    paper_id: str | None
    title: str
    year: int | None
    cited_by_pool: int
    rank: int
    rule_version: str


@dataclass(frozen=True)
class FoundationLine:
    rank: int
    openalex_id: str
    title: str
    year: int | None
    cited_by_pool: int
    arxiv_id: str | None
    paper_id: str | None  # set when the work is on arXiv and stored
    resolved_by: str  # openalex | title_match | stored | none
    merged: tuple[str, ...] = ()  # other OpenAlex works counted as this paper (not stored)


@dataclass
class FoundationsReport:
    slug: str
    map_papers: int
    looked_up: int = 0  # map papers sent to OpenAlex this run
    openalex_found: int = 0
    openalex_missing: int = 0  # asked, OpenAlex has no work for it
    lookups_failed: list[str] = field(default_factory=list)
    searches_failed: int = 0  # arXiv title searches that failed or were skipped (next run)
    fetch_failed: bool = False  # the arXiv id lookup failed or was skipped (next run)
    papers_written: int = 0  # map papers whose counts and references were stored
    papers_inserted: list[str] = field(default_factory=list)  # new foundation papers
    duplicates: list[str] = field(default_factory=list)  # skipped: a concurrent run won
    failed: list[str] = field(default_factory=list)  # a write failed, nothing was stored
    foundations: list[FoundationLine] = field(default_factory=list)
    foundations_changed: bool = False
    foundations_kept: bool = False  # not rebuilt: a lookup, search or id fetch failed
    merged_after_search: int = 0  # candidates merged once resolved to the same arXiv id
    requests: dict[str, int] = field(default_factory=dict)
    cache_hits: dict[str, int] = field(default_factory=dict)
    refused_hosts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def arxiv_foundations(self) -> int:
        return sum(1 for f in self.foundations if f.paper_id is not None)

    @property
    def metadata_only(self) -> int:
        return sum(1 for f in self.foundations if f.paper_id is None)


def _ref(work_id: str, meta: Work | None) -> _Ref:
    if meta is None:
        return _Ref(work_id, None, None, None, None)
    return _Ref(work_id, meta.arxiv_id, meta.doi, meta.title, meta.year)


async def build_foundations(
    topic_text: str,
    session: Session,
    *,
    settings: Settings | None = None,
    openalex: OpenAlexClient | None = None,
    arxiv: ArxivClient | None = None,
    now: datetime | None = None,
) -> FoundationsReport:
    """Look up the map papers on OpenAlex, store counts and references, and store the
    topic's foundations. Raises `FoundationsError` before any request or write."""
    started = time.monotonic()
    settings = settings or get_settings()
    now = now or utcnow()
    slug = expand_topic(topic_text).slug

    # ---- 1. read
    topic = TopicRepository(session).get_by_slug(slug)
    if topic is None:
        raise FoundationsError(f"topic {slug!r} has not been ingested; run `make ingest`")
    topic_id = topic.id
    ids = map_paper_ids(session, topic)
    ttl = timedelta(days=settings.openalex_cache_ttl_days)
    externals = PaperExternalRepository(session).get_many(ids)
    need: list[str] = []
    read_at: dict[str, datetime | None] = {}
    for pid in ids:
        row = externals.get(pid)
        looked_up_at = as_utc(row.openalex_fetched_at) if row is not None else None
        read_at[pid] = looked_up_at
        if looked_up_at is None or now - looked_up_at >= ttl:
            need.append(pid)
    stored_refs: dict[str, list[_Ref]] = {}
    for row_ref in PaperReferenceRepository(session).for_papers(ids):
        stored_refs.setdefault(row_ref.citing_paper_id, []).append(
            _Ref(
                row_ref.cited_openalex_id,
                row_ref.cited_arxiv_id,
                row_ref.cited_doi,
                row_ref.cited_title,
                row_ref.cited_year,
            )
        )
    stored_foundations = {
        f.openalex_id: _Stored(f.paper_id, f.title, f.year, f.cited_by_pool, f.rank, f.rule_version)
        for f in TopicFoundationRepository(session).for_topic(topic_id)
    }
    session.rollback()  # no transaction stays open during the network work

    report = FoundationsReport(slug=slug, map_papers=len(ids), looked_up=len(need))
    # One gate for the run: an injected OpenAlex client brings its own. The arXiv API client
    # has its own Phase 1 ladder; a 403 or 429 it ends with stops the `arxiv` group here, so
    # no further arXiv request is sent this run.
    gate = openalex.gate if openalex is not None else HostGate()
    own_openalex = openalex is None
    own_arxiv = arxiv is None
    oa = openalex or OpenAlexClient.from_settings(settings, gate=gate)
    ax = arxiv or ArxivClient.from_settings(settings)
    try:
        # ---- 2a. OpenAlex
        complete: dict[str, tuple[Work | None, list[_Ref]]] = {}
        if need:
            lookup = await oa.works_for_arxiv_ids(need)
            report.warnings.extend(lookup.errors)
            referenced = list(
                dict.fromkeys(r for w in lookup.works.values() for r in w.referenced_works)
            )
            meta = await oa.works(referenced) if referenced else Lookup()
            report.warnings.extend(meta.errors)
            for pid in need:
                if pid in lookup.failed:
                    report.lookups_failed.append(pid)
                    continue
                work = lookup.works.get(pid)
                if work is None:
                    complete[pid] = (None, [])
                    report.openalex_missing += 1
                    continue
                if any(r in meta.failed for r in work.referenced_works):
                    report.lookups_failed.append(pid)
                    continue
                report.openalex_found += 1
                complete[pid] = (
                    work,
                    [_ref(r, meta.works.get(r)) for r in work.referenced_works],
                )

        cited: dict[str, list[str]] = {}
        info: dict[str, _Ref] = {}
        for pid in ids:
            refs = complete[pid][1] if pid in complete else stored_refs.get(pid, [])
            cited[pid] = [r.openalex_id for r in refs]
            for r in refs:
                if r.openalex_id not in info or pid in complete:
                    info[r.openalex_id] = r
        keys = {
            wid: WorkKey(r.arxiv_id, title_key(r.title) if r.title else "", r.year)
            for wid, r in info.items()
        }
        candidates = select_foundations(
            cited,
            min_citing=settings.foundations_min_citing,
            max_count=settings.foundations_max,
            groups=same_work(keys),
        )

        # ---- 2b. arXiv, for candidates only
        arxiv_of: dict[str, str | None] = {}
        resolved_by: dict[str, str] = {}
        searched: dict[str, PaperDTO] = {}
        for cand in candidates:
            ref = info[cand.openalex_id]
            if ref.arxiv_id:
                arxiv_of[cand.openalex_id], resolved_by[cand.openalex_id] = ref.arxiv_id, "openalex"
            elif cand.openalex_id in stored_foundations:
                stored = stored_foundations[cand.openalex_id]
                arxiv_of[cand.openalex_id] = stored.paper_id
                resolved_by[cand.openalex_id] = "stored" if stored.paper_id else "none"
            elif same_title := _stored_title_match(ref, stored_foundations):
                # A copy an earlier run merged after its search: no new search.
                arxiv_of[cand.openalex_id], resolved_by[cand.openalex_id] = same_title, "stored"
            elif ref.title and title_key(ref.title):
                match = await _title_search(ax, ref.title, report, gate)
                arxiv_of[cand.openalex_id] = match.id if match else None
                resolved_by[cand.openalex_id] = "title_match" if match else "none"
                if match is not None:
                    searched[match.id] = match
            else:
                arxiv_of[cand.openalex_id], resolved_by[cand.openalex_id] = None, "none"
        merged = merge_resolved(
            candidates, arxiv_of, {c.openalex_id: info[c.openalex_id].year for c in candidates}
        )
        report.merged_after_search = len(candidates) - len(merged)
        candidates = merged

        wanted = sorted({a for a in arxiv_of.values() if a})
        existing = PaperRepository(session).existing_ids(wanted)
        session.rollback()
        to_fetch = [a for a in wanted if a not in existing and a not in searched]
        fetched: dict[str, PaperDTO] = {a: searched[a] for a in wanted if a in searched}
        if to_fetch and gate.is_stopped(ARXIV_GROUP):
            report.fetch_failed = True
            report.warnings.append("arXiv id lookup skipped: arXiv is stopped for this run")
        elif to_fetch:
            try:
                fetched.update({p.id: p for p in await ax.fetch_ids(to_fetch)})
            except ArxivError as exc:
                report.fetch_failed = True
                _stop_arxiv_on_refusal(exc, gate)
                report.warnings.append(f"arXiv id lookup failed: {exc}")
                log.warning("foundations_fetch_ids_failed", error=str(exc))
        new_papers = [fetched[a] for a in sorted(fetched) if a not in existing]
    finally:
        report.requests = {"openalex": oa.requests_made, "arxiv": ax.requests_made}
        report.cache_hits = {"openalex": oa.cache_hits, "arxiv": ax.cache_hits}
        report.refused_hosts = sorted(gate.stopped)
        if own_openalex:
            await oa.aclose()
        if own_arxiv:
            await ax.aclose()

    # ---- 3. writes, one transaction per document
    externals_repo = PaperExternalRepository(session)
    refs_repo = PaperReferenceRepository(session)
    for pid in ids:
        if pid not in complete:
            continue
        work, refs = complete[pid]
        try:
            externals_repo.record_openalex(
                pid,
                openalex_id=work.openalex_id if work else None,
                cited_by_count=work.cited_by_count if work else None,
                fetched_at=now,
            )
            refs_repo.replace(
                pid,
                [ReferenceRecord(r.openalex_id, r.arxiv_id, r.doi, r.title, r.year) for r in refs],
            )
            session.commit()
            report.papers_written += 1
        except IntegrityError:
            session.rollback()
            # A duplicate only when another run stored this paper's lookup meanwhile.
            row = externals_repo.get_many([pid]).get(pid)
            concurrent = row is not None and as_utc(row.openalex_fetched_at) not in (
                None,
                read_at[pid],
            )
            session.rollback()
            (report.duplicates if concurrent else report.failed).append(pid)
    papers_repo = PaperRepository(session)
    for dto in new_papers:
        try:
            result = papers_repo.insert_missing([dto])
            session.commit()
        except IntegrityError:
            session.rollback()
            exists = bool(papers_repo.existing_ids([dto.id]))
            session.rollback()
            (report.duplicates if exists else report.failed).append(dto.id)
            continue
        report.papers_inserted.extend(result.inserted)
        report.duplicates.extend(result.skipped)
        report.failed.extend(result.failed)

    stored_now = papers_repo.existing_ids([a for a in arxiv_of.values() if a])
    lines: list[FoundationLine] = []
    for cand in candidates:
        ref = info[cand.openalex_id]
        arxiv_id = arxiv_of.get(cand.openalex_id)
        title = ref.title or (stored_foundations.get(cand.openalex_id) or _NO_TITLE).title
        lines.append(
            FoundationLine(
                rank=cand.rank,
                openalex_id=cand.openalex_id,
                title=title or cand.openalex_id,
                year=ref.year,
                cited_by_pool=cand.cited_by_pool,
                arxiv_id=arxiv_id,
                paper_id=arxiv_id if arxiv_id in stored_now else None,
                resolved_by=resolved_by[cand.openalex_id],
                merged=cand.members[1:],
            )
        )
    report.foundations = lines
    if report.lookups_failed or report.searches_failed or report.fetch_failed:
        # Incomplete evidence never replaces the stored list, and a search or id lookup that
        # failed (or was skipped once arXiv stopped) is never recorded as "not on arXiv": the
        # next run tries again.
        report.foundations_kept = True
    elif _changed(lines, stored_foundations):
        try:
            TopicFoundationRepository(session).replace(
                topic_id,
                [
                    FoundationRecord(
                        line.openalex_id,
                        line.paper_id,
                        line.title,
                        line.year,
                        line.cited_by_pool,
                        line.rank,
                    )
                    for line in lines
                ],
                rule_version=RULE_VERSION,
                built_at=now,
            )
            session.commit()
            report.foundations_changed = True
        except IntegrityError:
            session.rollback()
            # A duplicate only when a concurrent run stored exactly these foundations.
            now_stored = {
                f.openalex_id: _Stored(
                    f.paper_id, f.title, f.year, f.cited_by_pool, f.rank, f.rule_version
                )
                for f in TopicFoundationRepository(session).for_topic(topic_id)
            }
            session.rollback()
            same = bool(now_stored) and not _changed(lines, now_stored)
            (report.duplicates if same else report.failed).append(f"topic_foundations:{slug}")
    else:
        session.rollback()
    report.seconds = time.monotonic() - started
    log.info(
        "foundations_built",
        topic=slug,
        foundations=len(lines),
        changed=report.foundations_changed,
        requests=report.requests,
    )
    return report


_NO_TITLE = _Stored(None, "", None, 1, 1, RULE_VERSION)


def _changed(lines: Sequence[FoundationLine], stored: dict[str, _Stored]) -> bool:
    current = {
        line.openalex_id: (
            line.paper_id,
            line.title,
            line.year,
            line.cited_by_pool,
            line.rank,
            RULE_VERSION,
        )
        for line in lines
    }
    before = {
        wid: (s.paper_id, s.title, s.year, s.cited_by_pool, s.rank, s.rule_version)
        for wid, s in stored.items()
    }
    return current != before


def _stored_title_match(ref: _Ref, stored: dict[str, _Stored]) -> str | None:
    """The arXiv id of the one stored foundation (on arXiv) whose title key equals the work's,
    with close years; `None` when there is none or more than one."""
    key = title_key(ref.title) if ref.title else ""
    if not key:
        return None
    found = {
        s.paper_id
        for s in stored.values()
        if s.paper_id and title_key(s.title) == key and years_close(ref.year, s.year)
    }
    return found.pop() if len(found) == 1 else None


def _stop_arxiv_on_refusal(exc: ArxivError, gate: HostGate) -> None:
    """A 403 or 429 the arXiv client could not get past stops every arXiv host this run."""
    if isinstance(exc, ArxivHTTPError) and exc.status_code in (403, 429):
        gate.refuse(ARXIV_GROUP, exc.status_code)


async def _title_search(
    client: ArxivClient, title: str, report: FoundationsReport, gate: HostGate
) -> PaperDTO | None:
    """One arXiv title search; the first result whose title key equals the work's. Skipped
    (and counted as failed, so retried next run) once arXiv is stopped for the run."""
    if gate.is_stopped(ARXIV_GROUP):
        report.searches_failed += 1
        return None
    key = title_key(title)
    spec = QuerySpec(query=f'ti:"{key}"', max_results=TITLE_SEARCH_RESULTS)
    try:
        feed = await client.fetch(spec)
    except ArxivError as exc:
        report.searches_failed += 1
        _stop_arxiv_on_refusal(exc, gate)
        report.warnings.append(f"arXiv title search failed: {exc}")
        return None
    return next((p for p in feed.papers if title_key(p.title) == key), None)
