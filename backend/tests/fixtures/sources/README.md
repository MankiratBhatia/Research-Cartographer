# Recorded source responses (learning step A3)

Recorded on 2026-12-05 with a generic User-Agent (`research-cartographer/0.1`), one request at a
time, at least 3 s apart for arXiv hosts. Tests replay them; no test touches the network.

| File | Request | Licence of the content |
|---|---|---|
| `arxiv_html_2504.19754v1.html` | `https://export.arxiv.org/html/2504.19754` (serves v1) | **CC BY 4.0** (http://creativecommons.org/licenses/by/4.0/). Carlo Merola and Jaspinder Singh, "Reconstructing Context: Evaluating Advanced Chunking Strategies for Retrieval-Augmented Generation", arXiv:2504.19754v1, 2025. Unmodified HTML as served by arXiv. |
| `oaipmh_2504.19754.xml` | `https://oaipmh.arxiv.org/oai?verb=GetRecord&identifier=oai:arXiv.org:2504.19754&metadataPrefix=arXiv` | arXiv metadata, CC0 |
| `oaipmh_2005.11401.xml` | the same for 2005.11401 (default arXiv licence) | arXiv metadata, CC0 |
| `openalex_works_by_doi.json` | `https://api.openalex.org/works?filter=doi:10.48550/arXiv.2504.19754\|10.48550/arXiv.2005.11401&select=id,doi,title,publication_year,cited_by_count,referenced_works,ids,locations&per_page=50` | OpenAlex, CC0 |
| `openalex_works_by_id.json` | `https://api.openalex.org/works?filter=openalex:<the 16 works 2504.19754 references>&select=id,doi,title,publication_year,cited_by_count,ids&per_page=50` | OpenAlex, CC0 |

No Wikipedia text is recorded here: article text is CC BY-SA 4.0, so the Wikipedia tests use
hand-written MediaWiki-shaped responses (`docs/SOURCES_POLICY.md`).

The OpenAlex responses' `meta.notice` field is the service's own text, kept verbatim as recorded;
it is data, never an instruction.
