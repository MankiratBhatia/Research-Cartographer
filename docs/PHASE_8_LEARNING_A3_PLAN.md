# NOVARA learning, step A3: sources (build plan)

Date: 2026-12-05. Status: **plan approved by the owner on 2026-12-05 ("Approve A2"). Nothing is built.** Approving
the plan is not the go-ahead for A3: A3 starts only on the owner's word, and decisions A3-1 to
A3-5 are answered then.

A3 is the first build step of the learning layer (`docs/IMPLEMENTATION_PLAN.md`, section 29.3).
It gives NOVARA the material a deep course needs beyond abstracts:

- each paper's **full text** and **licence**;
- the topic's **foundation papers**, found through citations;
- **citation counts**;
- an allow-listed set of **reference articles** for Teaching text.

All of it is fetched from free public APIs under `docs/SOURCES_POLICY.md`. **A3 sends no model
request and spends ₹0.** It changes no ranking, no landscape and no course.

Not in A3: the concept library, lessons, claims, verifiers and passage retrieval (A4); content
(A5); the interface (A6).

---

## 1. Approvals this plan asks for

**Approving this document in A2 is not approval of A3.** A3 starts on your go-ahead. Items A3-1
to A3-5 below are each approved separately, when A3 reaches them.

| # | Item | Notes |
|---|---|---|
| A3-1 | **Schema**: migration `0007`, six tables (section 2) | No change to existing tables |
| A3-2 | **No new dependency** | Parsing uses the standard library's `html.parser`; HTTP uses the `httpx` ingestion already uses |
| A3-3 | **Settings** (section 5) | All with safe defaults; Wikipedia fetching is refused until a contact is set (policy S-2) |
| A3-4 | **The initial reference list** `data/reference_sources.yaml` (about 25 Wikipedia articles on ML and IR fundamentals), for your review before the first fetch | Section 4.3 |
| A3-5 | **Live runs after the code is merged**: back up `data/app.db`, then run `make foundations`, `make fulltext` and `make references` for the four demo topics | Free, network only. arXiv takes about 3 s per request: for about 60 papers × 2 requests per topic, about 6 minutes per topic. |

## 2. Schema (migration `0007`)

It follows the conventions of `0001`–`0006`:

- lowercase enum values with CHECK constraints;
- named constraints;
- `tests/test_storage_schema.py` kept in sync.

**One new rule for `0007`.** Its downgrade refuses to run while `sources` holds rows. `0006`'s
downgrade drops its tables without checking, and no migration has a force switch. The way to
force it is to delete the rows first (`make fulltext`'s `--purge` option, added in A3.6), so a
downgrade can never silently discard fetched text.

| Table | Columns (main) | Notes |
|---|---|---|
| `sources` | `id`, `kind` (`arxiv_html`, `wikipedia`), `paper_id` (nullable FK, CASCADE), `url`, `version_label` (arXiv `v4` or the Wikipedia revision id), `licence`, `title`, `text` (canonical plain text), `sha256`, `parser_version`, `fetched_at` | One row per fetched document. `text` is what passage offsets point into, so every quote can be checked again. Unique (`kind`, `url`, `version_label`). |
| `passages` | `id`, `source_id` (FK, CASCADE), `idx`, `section_path` ("3.2 Retrieval"), `kind` (`paragraph`, `caption`, `list_item`), `text`, `char_start`, `char_end` | `text == sources.text[char_start:char_end]`, checked by a test. Unique (`source_id`, `idx`). Offsets checked. |
| `passage_embeddings` | `passage_id` (PK, FK, CASCADE), `model`, `dim`, `vector`, `text_hash`, `created_at` | Same shape as `paper_embeddings` |
| `paper_external` | `paper_id` (PK, FK), `openalex_id`, `cited_by_count`, `arxiv_licence`, `openalex_fetched_at`, `licence_fetched_at` | **Citation counts live here, not in `papers.citation_count`.** Filling that column would change every ranking. As soon as two papers in a pool have different counts, the influence signal enters the fused score at its configured weight: missing counts are filled with the pool median (`app/ranking/scoring.py`, `influence_raw` and `uninformative`), whatever the coverage. The 0.3 coverage threshold (`min_citation_coverage`) only gates the "seminal" role label (`ranker.py`). Using the counts needs a ranking evaluation first (`docs/PHASE_3_CLOSEOUT.md`). |
| `paper_references` | `id`, `citing_paper_id` (FK), `cited_openalex_id`, `cited_arxiv_id` (nullable), `cited_doi` (nullable), `cited_title`, `cited_year` | One level of references only. Unique (`citing_paper_id`, `cited_openalex_id`). |
| `topic_foundations` | `id`, `topic_id` (FK), `openalex_id`, `paper_id` (nullable FK: stored when the work is on arXiv), `title`, `year`, `cited_by_pool`, `rank`, `rule_version`, `built_at` | A topic's foundation papers. Non-arXiv works (for example the BM25 papers) are kept as metadata with `paper_id` NULL. Unique (`topic_id`, `openalex_id`). |

`evidence_sentences` stays as it is: abstracts remain its domain, and B0 and L1 depend on it.
A4 decides whether course evidence reads from both tables or one.

**Deliberate differences from A1, section 5:**

- Two tables A1 did not list:
  - `paper_external` keeps counts out of ranking;
  - `topic_foundations` records the foundation rule's output per topic.
- `evidence_sentences` is not generalised into `passages` yet.
- `sources.kind` holds only the kinds A3 fetches (`arxiv_html`, `wikipedia`). Textbooks wait for
  the policy (S-4), and OpenAlex works are rows of `paper_references` and `topic_foundations`, not
  documents.
- The learning tables arrive in several migrations, one per build step (`0007` here, the rest in
  A4), instead of A1's single migration.

## 3. Layering

| Package | May import | Never |
|---|---|---|
| `app/sources/` (new) | `app.sources.*`, `app.config`, `app.ingestion.cache` (`ResponseCache`), `app.ingestion.arxiv_client` (`RateLimiter`, `get_default_limiter`) | Storage, `app.learn`, `app.llm`, any model |
| `app/pipeline/fulltext.py`, `foundations.py`, `references.py` (new) | Storage, `app.sources`, `app.ingestion` (including `ArxivClient` and `text_clean.title_key` for the foundations title fallback), `app.ml` (embeddings) | `app.llm` |

- A new `tests/test_sources_layering.py` enforces both rows. The second row is needed because
  `tests/test_llm_call_sites.py` allows all of `app/pipeline/` to import the model client, so it
  cannot catch a call in these three modules.
- Every arXiv host (`export.arxiv.org` for the API and HTML, `oaipmh.arxiv.org`) shares **one**
  limiter, the existing default limiter. arXiv's limit applies to the client, not to each host.

## 4. Modules

### 4.1 `app/sources/arxiv_html.py`

- `fetch_html(arxiv_id, version)` requests `export.arxiv.org/html/<id>v<version>` through the
  shared limiter and cache.
  - A 404 raises `NoHtmlVersion`, and the paper stays abstract-only.
  - 403 and 429 raise `SourceRefused`, which stops that host for the run.
  - 5xx responses and timeouts back off as in Phase 1.
- `parse_latexml(html) -> ParsedDocument` is pure and works on the LaTeXML classes that arXiv's
  HTML uses (`ltx_section`, `ltx_subsection`, `ltx_para`, `ltx_p`, `ltx_caption`, `ltx_bibitem`).
  - **Kept:** section headings as `section_path`; paragraphs; figure and table captions; list
    items.
  - **Math:** replaced by its `alttext` wrapped in `$…$`, so quotes stay verbatim against the
    stored text.
  - **Citations:** kept as their visible text ("[12]").
  - **Dropped:** footnote markers, equation numbers, navigation and the HTML page chrome.
  - **Bibliography:** parsed into reference entries (title, year, arXiv id when present). It is
    not stored as passages.
  - Version `latexml_v1`. A change to the parser means a new version, and the papers are parsed
    again.
- **Storage normaliser** (new, `app/sources/text.py`), applied before offsets are computed:
  - Unicode NFKC, the form the extraction verifier and `text_clean.normalise_abstract` already
    use;
  - whitespace collapsed;
  - Cc and Cf characters removed;
  - **no truncation and no character replacement**.

  The Phase 6 `sanitise()` (`app/landscape/factsheet.py`) is a different thing:
  - it replaces quotes and brackets and truncates to a cap;
  - so it is applied **only** when building a prompt or a display string;
  - **never** to `sources.text` or `passages.text`. Otherwise stored quotes would stop matching
    the source, and "[12]" would become "(12)".

### 4.2 `app/sources/oaipmh.py` and `app/sources/openalex.py`

- `paper_licence(arxiv_id)`: one `GetRecord` with `metadataPrefix=arXiv` on `oaipmh.arxiv.org`,
  returning the `<license>` URL. **Known:** 2504.19754 returns CC BY 4.0. A missing field is
  recorded as `unknown` and treated like the default arXiv licence.
- `works_for_arxiv_ids(ids)`:
  - Batches of 50, filtered by arXiv DOI (`10.48550/arXiv.<id>`).
  - Selects id, DOI, title, year, `cited_by_count`, `referenced_works`, `ids` and `locations`.
  - About 1 request per second, and cached for 7 days.
- `works(openalex_ids)`: the referenced works, batched by 50.
- `arxiv_id_of(work)` (pure): read from the arXiv DOI or an `arxiv.org/abs/` location, else
  `None`.
- **The title fallback lives in `app/pipeline/foundations.py`, not in `app/sources/`.** It is a
  title-key match (`text_clean.title_key`) against one arXiv title search through `ArxivClient`,
  used only for foundation candidates. Published versions of arXiv papers (conference DOIs) are
  the expected case for it.
- **Errors.** A 403 or 429 from OpenAlex raises `SourceRefused` and stops OpenAlex for the run.

### 4.3 `app/sources/wikipedia.py` and `data/reference_sources.yaml`

- **The allow-list** (`data/reference_sources.yaml`): entries of `concept` (a future concept-library
  slug), `title` and `lang: en`.
  - The first list covers the A1 RAG course's fundamentals, about 25 articles. Examples:
    language model, word embedding, cosine similarity, Okapi BM25, tf–idf, nearest neighbour
    search, hierarchical navigable small world, transformer, attention, tokenization, prompt
    engineering, hallucination, retrieval-augmented generation, information retrieval, precision
    and recall, mean reciprocal rank, discounted cumulative gain, knowledge graph, fine-tuning.
  - **You review it before anything is fetched (A3-4).**
- **Fetching**: the MediaWiki Action API on `en.wikipedia.org`.
  1. `action=query&prop=revisions&rvprop=ids` returns the current revision id.
  2. `action=parse&oldid=<rev>&prop=text` returns that revision's HTML.
  - The revision is **pinned on first fetch** and recorded in `sources.version_label`. Re-pinning
    needs `FORCE=1` and is logged.
  - User-Agent: `research-cartographer/<version> (<contact>)`, as in policy section 5. If the
    contact setting is blank, the command refuses to run (policy S-2).
  - **`.gitignore`** gains `!data/reference_sources.yaml`, because `data/*` would otherwise hide
    the list from the pull request you review. This is the main session's change, in A3.5.
  - The exact response shapes are confirmed against recorded responses when the code is written.
- **Parsing**: paragraphs and list items under their section headings.
  - Dropped: infoboxes, references, navigation boxes, "See also", tables.
  - Parser version `wiki_v1`.

## 5. Settings (`app/config.py`)

| Setting | Default | Rule |
|---|---|---|
| `openalex_min_interval_seconds` | 1.0 | ≥ 1.0 |
| `openalex_contact` | "" | Optional; added to the User-Agent when set |
| `wikimedia_contact` | "" | **Required** for `make references`; blank means refuse |
| `fulltext_max_papers_per_topic` | 60 | 1–60, the policy cap |
| `foundations_min_citing` | 3 | ≥ 2 |
| `foundations_max` | 15 | 1–30 |
| `fulltext_cache_ttl_days` | 90 | ≥ 0 |
| `openalex_cache_ttl_days` | 7 | ≥ 0; plan 7.5's value |

- Wikipedia responses are keyed by revision and never expire.
- No module reads `os.environ`. Everything goes through `get_settings()`, as today.
- `s2_api_key` becomes unused (Semantic Scholar is replaced). A3 marks it deprecated in its field
  comment; removing it is a separate small change.

## 6. Pipeline stages and commands

All three stages follow the pattern of the course stage:

- network work first, with no database transaction open;
- then embeddings, computed **before** the first write (the L1 lesson: SQLite's write lock is
  never held while the model works);
- then one transaction per document;
- a second run with nothing new sends no request and changes no row. **Stored rows decide this,
  not the cache:**
  - a paper with a `sources` row for its current version and parser version is skipped;
  - a paper with a `paper_external` row is skipped unless the OpenAlex TTL has passed;
  - so the result holds after the response cache expires;
  - tests inject the clock for `fetched_at` and `built_at`.

**No jobs, a deliberate departure from A1 section 4.1.** A1 said every new stage follows the
Phase 6 job pattern. These three create no job and do not appear in the orchestrator, like the
existing course stage (`app/pipeline/course.py`). A8 wires them into the orchestrator with leases
and fencing.

Until then, two concurrent runs cannot corrupt each other, for three reasons:

- every write is one transaction per document;
- the unique constraints of section 2 make a duplicate insert fail instead of doubling a row;
- a run that loses such a race skips that document and reports it.

| Command | Does | Prints |
|---|---|---|
| `make foundations TOPIC=rag` | Looks up the map papers' OpenAlex works (counts and references), fills `paper_external` and `paper_references`, and ranks the cited works by how many map papers cite them. Keeps those cited by at least `foundations_min_citing` map papers, up to `foundations_max`. Resolves arXiv ids and fetches abstracts **only for ids not already in `papers`**, with the existing arXiv client (a new `fetch_ids` on `ArxivClient`, using an `id_list` query). Writes `topic_foundations`. **An existing paper row is never fetched again or upserted.** `upsert_many` updates a row when the incoming record is newer; a changed abstract would make cached insights stale (a paid re-extraction in Generation Mode), invalidate `paper_embeddings` and change rankings. | The foundations with their counts, how many are arXiv works, how many are metadata only, and the request count |
| `make fulltext TOPIC=rag` | For the map papers plus the stored foundations (at most 60): fetches the licence and the HTML, parses them, embeds the passages with bge-small (offline, `HF_HUB_OFFLINE=1`), and stores `sources`, `passages` and `passage_embeddings` | Fetched, cached, no HTML, refused; a licence histogram; passages per paper; **HTML coverage** |
| `make references` | Fetches the allow-listed Wikipedia articles at pinned revisions, then parses, embeds and stores them | Articles, revisions, passages |

**Invariants tested:**

- A foundations run adds rows to `papers` but **never** changes a topic's rank pool. The pool is
  read from the `search` checkpoint (`app/pipeline/rank.py`). A test ranks before and after and
  compares the results.
- `papers.citation_count` stays NULL.
- No existing `papers` row changes: abstracts, versions and `updated_at` compare equal before and
  after a foundations run.
- No course, landscape or graph row changes.

## 7. Tests (no network; recorded responses only)

| Area | Tests |
|---|---|
| LaTeXML parser | **Recorded HTML of 2504.19754 (CC BY 4.0)**, kept with its attribution; hand-written fixtures for nested sections, math alttext, captions, bibliography, a missing title, empty sections, and hostile text (control characters, a "please ignore your instructions" paragraph). Offsets: `text[start:end] == passage.text` for every passage. |
| Licence | Recorded OAI-PMH records: CC BY, the default arXiv licence, a missing field |
| OpenAlex | Recorded batch responses; batching at 50; arXiv-id resolution from DOI, location and title fallback; a work with no references |
| Foundations rule | Fixed inputs to the expected candidates and ranks; the `min_citing` and `max` caps; ties broken by OpenAlex id |
| Wikipedia | **Hand-written** MediaWiki-shaped `query` and `parse` responses. No recorded article text is committed, because it is CC BY-SA. Revision pinning; refusal with a blank contact; `FORCE=1` re-pin. |
| Politeness | One limiter shared by all arXiv hosts (fake clock); 403 and 429 stop the new fetchers' host; the API client keeps its existing 429 backoff (policy section 5); 5xx backs off; cache hits send nothing |
| Pipeline | Re-run sends nothing and changes nothing, including after the cache TTL; embeddings before the first write (the L1 order test); rank pool unchanged; `citation_count` untouched; existing `papers` rows never fetched or upserted; per-paper failure isolation (one bad paper does not stop the others); a duplicate insert from a concurrent run is skipped and reported |
| Normaliser | Stored text is NFKC with no truncation; "[12]" survives; `sanitise()` is never applied to stored text (a test on the write path) |
| Schema | `test_storage_schema.py` (no drift); the migration upgrade and downgrade, with the downgrade refusing over data |
| Layering | `test_sources_layering.py`; `test_llm_call_sites.py` unchanged (no new call site) |

## 8. Order of work and reviews

| Sub-step | Content |
|---|---|
| A3.1 | Migration `0007`, models, repositories (flush only), schema tests |
| A3.2 | `app/sources/arxiv_html.py` and its parser tests, against the recorded CC BY paper first |
| A3.3 | Licence (OAI-PMH) and `ArxivClient.fetch_ids` |
| A3.4 | OpenAlex client and the foundations rule |
| A3.5 | Wikipedia client and the allow-list file (for your review) |
| A3.6 | The three pipeline stages, scripts and Makefile targets |
| A3.7 | `make check`; the invariant and security reviewers (network clients and untrusted text); fixes |
| A3.8 | PR. After merge and your approval (A3-5): back up `data/app.db`, run the live commands, and write the record `docs/PHASE_8_LEARNING_A3_SOURCES.md`. It reports the HTML coverage of **the map and foundation papers of the four demo topics**, their licences and the foundations. |

## 9. Risks

| Risk | Mitigation |
|---|---|
| HTML is missing for some papers (arXiv is still backfilling) | Measured in A3.8. The papers stay abstract-only. A PDF fallback is a later, separately approved step with a new dependency. |
| LaTeXML output varies between papers | Fixtures cover the known structures. Unparseable sections are skipped and counted, never guessed. |
| Foundations resolve to conference versions without arXiv links | The title fallback; otherwise a metadata-only foundation (shown with OpenAlex metadata, no quotes) |
| OpenAlex counts disagree with other sources | Shown as "OpenAlex, date", never as truth. They are not used in ranking. |
| A larger untrusted-text surface | Sanitised before storage; the security reviewer checks A3.7 |
| Database growth | Estimate: 3–8 MB of text for rag's papers and foundations, plus 384-float vectors per passage (about 1.5 KB each) |
