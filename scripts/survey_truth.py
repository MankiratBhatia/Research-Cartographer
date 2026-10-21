"""Fetch outside evidence for evaluation from Semantic Scholar: `python -m scripts.survey_truth "rag"`.

For a stored topic this finds the most-cited survey of it, reads the survey's reference list, and
records which pooled papers the survey cites, plus a citation count for every pooled paper. The
survey authors' choices are evidence that does not depend on this project's own labelling.

Writes eval/truth/<slug>.json. Needs the topic to be ingested. Hits the Semantic Scholar API
(network), politely and with retries. Candidate surveys are printed so the choice is auditable.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.pipeline.rank import RankError, stored_pool  # noqa: E402
from app.storage.db import make_engine  # noqa: E402

API = "https://api.semanticscholar.org/graph/v1"
TRUTH_DIR = Path(__file__).resolve().parents[1] / "eval" / "truth"
SURVEY_WORDS = re.compile(r"\b(survey|review|overview|taxonomy|roadmap|systematic)\b", re.I)
MIN_REFS_IN_POOL = 5


def _get(client: httpx.Client, path: str, params: dict[str, Any]) -> dict[str, Any]:
    status = 0
    for attempt in range(8):
        resp = client.get(f"{API}{path}", params=params)
        status = resp.status_code
        if status == 429 or status >= 500:
            time.sleep(min(60, float(resp.headers.get("Retry-After", 5 * (attempt + 1)))))
            continue
        if status == 404:
            return {}
        resp.raise_for_status()
        time.sleep(3)
        return resp.json()  # type: ignore[no-any-return]
    raise RuntimeError(f"Semantic Scholar kept failing for {path} (last HTTP status {status})")


def _post(client: httpx.Client, path: str, params: dict[str, Any], body: dict[str, Any]) -> Any:
    status = 0
    for attempt in range(8):
        resp = client.post(f"{API}{path}", params=params, json=body)
        status = resp.status_code
        if status == 429 or status >= 500:
            time.sleep(min(60, float(resp.headers.get("Retry-After", 5 * (attempt + 1)))))
            continue
        resp.raise_for_status()
        time.sleep(3)
        return resp.json()
    raise RuntimeError(f"Semantic Scholar kept failing for {path} (last HTTP status {status})")


def _arxiv(item: dict[str, Any] | None) -> str | None:
    value = ((item or {}).get("externalIds") or {}).get("ArXiv")
    return str(value) if value else None


def find_surveys(client: httpx.Client, query: str, name_words: list[str]) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for q in (f"{query} survey", f"survey of {query}", f"{query} review"):
        data = _get(
            client,
            "/paper/search",
            {"query": q, "limit": 40, "fields": "title,year,citationCount,externalIds"},
        )
        for item in data.get("data", []):
            title = item.get("title") or ""
            arxiv = _arxiv(item)
            if not arxiv or not SURVEY_WORDS.search(title):
                continue
            lowered = title.lower()
            if not all(w in lowered for w in name_words):
                continue
            found[arxiv] = {
                "arxiv": arxiv,
                "title": title,
                "year": item.get("year"),
                "citations": item.get("citationCount") or 0,
                "paper_id": item["paperId"],
            }
    return sorted(found.values(), key=lambda s: -s["citations"])


def references(client: httpx.Client, paper_id: str) -> list[str]:
    ids: list[str] = []
    offset = 0
    while True:
        data = _get(
            client,
            f"/paper/{paper_id}/references",
            {"fields": "externalIds", "limit": 500, "offset": offset},
        )
        rows = data.get("data", [])
        ids += [a for r in rows if (a := _arxiv(r.get("citedPaper")))]
        if "next" not in data or not rows:
            return ids
        offset = data["next"]


def citation_counts(client: httpx.Client, arxiv_ids: list[str]) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    for i in range(0, len(arxiv_ids), 400):
        chunk = arxiv_ids[i : i + 400]
        rows = _post(
            client,
            "/paper/batch",
            {"fields": "citationCount"},
            {"ids": [f"ARXIV:{a}" for a in chunk]},
        )
        for arxiv, row in zip(chunk, rows, strict=True):
            out[arxiv] = None if row is None else row.get("citationCount")
    return out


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
    words = name_words or [w.lower() for w in re.findall(r"[A-Za-z]+", topic) if len(w) > 2]

    api_key = get_settings().s2_api_key
    headers = {"User-Agent": "research-cartographer-eval"}
    if api_key:
        headers["x-api-key"] = api_key
    else:
        print("note: S2_API_KEY is not set; unauthenticated requests are heavily rate-limited")
    with httpx.Client(timeout=60, headers=headers) as client:
        candidates = find_surveys(client, " ".join(name_words) if name_words else topic, words)
        print(f"{slug}: {len(candidates)} candidate surveys")
        chosen: list[dict[str, Any]] = []
        cited: set[str] = set()
        for cand in candidates[:8]:
            refs = references(client, cand["paper_id"])
            hits = sorted({bare[a] for a in refs if a in bare})
            print(
                f"  {cand['citations']:>6} cites  {cand['arxiv']:<12} refs={len(refs):>4} "
                f"in-pool={len(hits):>3}  {cand['title'][:70]}"
            )
            if len(hits) >= MIN_REFS_IN_POOL and len(chosen) < 3:
                chosen.append({**cand, "references": len(refs), "in_pool": hits})
                cited.update(hits)
        counts = citation_counts(client, list(bare))

    TRUTH_DIR.mkdir(parents=True, exist_ok=True)
    out = TRUTH_DIR / f"{slug}.json"
    out.write_text(
        json.dumps(
            {
                "topic": slug,
                "fetched": time.strftime("%Y-%m-%d"),
                "pool_size": len(pool_ids),
                "surveys": [{k: v for k, v in s.items() if k != "paper_id"} for s in chosen],
                "survey_cited": sorted(cited),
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
    parser.add_argument("--name-words", nargs="*", help="words a survey title must contain")
    args = parser.parse_args()
    sys.exit(main(args.topic, args.name_words))
