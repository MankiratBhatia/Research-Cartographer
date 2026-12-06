"""Outside sources for the learning layer (step A3, `docs/SOURCES_POLICY.md`).

Network clients and pure parsers: arXiv HTML full text (`arxiv_html`), arXiv licences over
OAI-PMH (`oaipmh`), OpenAlex works and references (`openalex`), the foundations rule
(`citations`) and allow-listed Wikipedia articles (`wikipedia`). Nothing here touches the
database or a model; the stages in `app/pipeline/{fulltext,foundations,references}.py` store
what these modules return.

Dependency rule (`tests/test_sources_layering.py`): may import only `app.sources.*`,
`app.config`, `app.ingestion.cache` (`ResponseCache`) and `app.ingestion.arxiv_client`
(`RateLimiter`, `get_default_limiter`). Parsing uses the standard library only.
"""
