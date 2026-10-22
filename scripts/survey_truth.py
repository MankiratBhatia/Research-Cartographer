"""Fetch outside evidence for evaluation from OpenAlex: `make truth TOPIC="rag" WORDS="retrieval augmented"`.

For a stored topic this finds the most-cited surveys of it, reads their reference lists, and
records which pooled papers the surveys cite, plus a citation count for every pooled paper. The
survey authors' choices are evidence that does not depend on this project's own labelling.

Writes eval/truth/<slug>.json. Needs the topic to be ingested. Hits the OpenAlex API (network,
free, no key), politely, with an on-disk cache so a rerun never repeats a request. Candidate
surveys are printed so the choice is auditable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.pipeline.rank import RankError, stored_pool  # noqa: E402
from app.storage.db import make_engine  # noqa: E402
from eval.truth import title_matches  # noqa: E402

API = "https://api.openalex.org"
TRUTH_DIR = Path(__file__).resolve().parents[1] / "eval" / "truth"
CACHE_DIR = get_settings().cache_dir / "openalex"
ARXIV_DOI = re.compile(r"10\.48550/arxiv\.(.+)$", re.I)
ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf)/([^\s?#]+?)(?:\.pdf)?$", re.I)
MAX_SURVEYS = 30
BATCH = 50
PACE_SECONDS = 0.5


def _get(client: httpx.Client, path: str, params: dict[str, Any]) -> dict[str, Any]:
    """One API call with an on-disk cache so a rerun never repeats a request."""
    mailto = get_settings().arxiv_contact_email
    query = {**params, **({"mailto": mailto} if mailto else {})}
    key = hashlib.sha256(json.dumps([path, params], sort_keys=True).encode()).hexdigest()[:32]
    cached = CACHE_DIR / f"{key}.json"
    if cached.exists():
        return json.loads(cached.read_text())  # type: ignore[no-any-return]
    status = 0
    for attempt in range(8):
        resp = client.get(f"{API}{path}", params=query)
        status = resp.status_code
        if status == 429 or status >= 500:
            time.sleep(min(60, 5 * (attempt + 1)))
            continue
        resp.raise_for_status()
        result: dict[str, Any] = resp.json()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cached.write_text(json.dumps(result))
        time.sleep(PACE_SECONDS)
        return result
    raise RuntimeError(f"OpenAlex kept failing for {path} (last HTTP status {status})")


def arxiv_id(work: dict[str, Any]) -> str | None:
    """The arXiv id of an OpenAlex work (from its DataCite DOI or an arXiv location), if any."""
    match = ARXIV_DOI.search(work.get("doi") or "")
    if match:
        return re.sub(r"v\d+$", "", match.group(1))
    for loc in work.get("locations") or []:
        match = ARXIV_URL.search(loc.get("landing_page_url") or "")
        if match:
            return re.sub(r"v\d+$", "", match.group(1))
    return None


def find_surveys(client: httpx.Client, query: str, phrases: list[str]) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for q in (f"{query} survey", f"survey of {query}", f"{query} review"):
        data = _get(
            client,
            "/works",
            {
                "search": q,
                "per-page": 50,
                "select": "id,title,publication_year,cited_by_count,referenced_works",
            },
        )
        for item in data.get("results", []):
            title = item.get("title") or ""
            if not title_matches(title, phrases):
                continue
            found[item["id"]] = {
                "openalex": item["id"].rsplit("/", 1)[-1],
                "title": title,
                "year": item.get("publication_year"),
                "citations": item.get("cited_by_count") or 0,
                "referenced": item.get("referenced_works") or [],
            }
    return sorted(found.values(), key=lambda s: -s["citations"])


def reference_arxiv_ids(client: httpx.Client, referenced: list[str]) -> list[str]:
    """Resolve a survey's OpenAlex reference ids to arXiv ids (references without one drop out)."""
    out: list[str] = []
    short = [r.rsplit("/", 1)[-1] for r in referenced]
    for i in range(0, len(short), BATCH):
        data = _get(
            client,
            "/works",
            {
                "filter": "openalex_id:" + "|".join(short[i : i + BATCH]),
                "per-page": BATCH,
                "select": "id,doi,locations",
            },
        )
        out += [a for w in data.get("results", []) if (a := arxiv_id(w))]
    return out


def citation_counts(client: httpx.Client, arxiv_ids: list[str]) -> dict[str, int | None]:
    counts: dict[str, int | None] = dict.fromkeys(arxiv_ids)
    for i in range(0, len(arxiv_ids), BATCH):
        chunk = arxiv_ids[i : i + BATCH]
        data = _get(
            client,
            "/works",
            {
                "filter": "doi:" + "|".join(f"https://doi.org/10.48550/arXiv.{a}" for a in chunk),
                "per-page": BATCH,
                "select": "doi,cited_by_count",
            },
        )
        for work in data.get("results", []):
            match = ARXIV_DOI.search(work.get("doi") or "")
            if match and (key := match.group(1).lower()) in {a.lower() for a in chunk}:
                original = next(a for a in chunk if a.lower() == key)
                counts[original] = work.get("cited_by_count")
    return counts


def main(topic: str, name_words: list[str] | None) -> int:
    with Session(make_engine()) as session:
        try:
            pool = stored_pool(session, topic)
        except RankError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        slug = pool.topic.slug
        pool_ids = [p.id for p in pool.papers]
    bare = {re.sub(r"v\d+$", "", pid.removeprefix("arXiv:")): pid for pid in pool_ids}
    # The topic's full phrase must appear in a survey's title; a single shared word is not enough.
    phrases = [" ".join(name_words)] if name_words else [topic]

    with httpx.Client(timeout=60, headers={"User-Agent": "research-cartographer-eval"}) as client:
        candidates = find_surveys(client, phrases[0], phrases)
        print(f"{slug}: {len(candidates)} candidate surveys")
        chosen: list[dict[str, Any]] = []
        cited_by: dict[str, int] = {}
        for cand in candidates[:MAX_SURVEYS]:
            refs = reference_arxiv_ids(client, cand["referenced"])
            hits = sorted({bare[a] for a in refs if a in bare})
            print(
                f"  {cand['citations']:>6} cites  {cand['openalex']:<14} "
                f"refs={len(cand['referenced']):>4} arxiv={len(refs):>4} in-pool={len(hits):>3}  "
                f"{cand['title'][:60]}"
            )
            if hits:
                entry = {k: v for k, v in cand.items() if k != "referenced"}
                chosen.append({**entry, "references": len(cand["referenced"]), "in_pool": hits})
                for h in hits:
                    cited_by[h] = cited_by.get(h, 0) + 1
        cited = set(cited_by)
        counts = citation_counts(client, list(bare))

    TRUTH_DIR.mkdir(parents=True, exist_ok=True)
    out = TRUTH_DIR / f"{slug}.json"
    out.write_text(
        json.dumps(
            {
                "topic": slug,
                "source": "openalex",
                "fetched": time.strftime("%Y-%m-%d"),
                "pool_size": len(pool_ids),
                "surveys": chosen,
                "survey_cited": sorted(cited),
                "survey_cited_by": dict(sorted(cited_by.items())),
                "citation_counts": {bare[a]: c for a, c in counts.items()},
            },
            indent=1,
        )
    )
    known = sum(c is not None for c in counts.values())
    print(
        f"surveys used: {len(chosen)}; pool papers cited by them: {len(cited)}/{len(pool_ids)}; "
        f"citation counts found: {known}/{len(pool_ids)}"
    )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("topic")
    parser.add_argument("--name-words", nargs="*", help="the topic phrase a survey title must contain whole, e.g. diffusion model")
    args = parser.parse_args()
    sys.exit(main(args.topic, args.name_words))
