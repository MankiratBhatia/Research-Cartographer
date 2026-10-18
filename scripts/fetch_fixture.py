"""Regenerate recorded arXiv fixtures by hand (never run in CI or tests).

    cd backend && python -m scripts.fetch_fixture   # from repo root: PYTHONPATH=backend

Makes polite, rate-limited live requests and writes raw Atom XML to
backend/tests/fixtures/.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.topic import QuerySpec  # noqa: E402
from app.ingestion.arxiv_client import ArxivClient, get_default_limiter  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "backend" / "tests" / "fixtures"


async def main() -> None:
    client = ArxivClient(
        user_agent="research-cartographer/0.1 (fixture script)", limiter=get_default_limiter()
    )
    captured: dict[str, str] = {}

    async def capture(params: dict[str, str | int]) -> str:
        body = await ArxivClient._get(client, params)
        captured["body"] = body
        return body

    client._get = capture  # type: ignore[method-assign]
    async with client:
        await client.fetch(QuerySpec('abs:"retrieval augmented generation"', max_results=50))
        (FIXTURES / "arxiv_rag.xml").write_text(captured["body"], encoding="utf-8")
        print("wrote arxiv_rag.xml")
        await client.fetch(QuerySpec('abs:"zzqxvbn nonexistent topic zzqxvbn"', max_results=5))
        (FIXTURES / "arxiv_empty.xml").write_text(captured["body"], encoding="utf-8")
        print("wrote arxiv_empty.xml")


if __name__ == "__main__":
    asyncio.run(main())
