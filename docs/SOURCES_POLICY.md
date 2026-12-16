# NOVARA sources and licence policy

Date: 2026-12-05. Status: **approved by the owner on 2026-12-05 ("Approve A2"; S-1).** The owner decided on 2026-12-06
that Wikipedia stays off (S-2; A3 closed without it); no arXiv contact was given (S-3, optional); a textbook (S-4)
is decided later. Once approved,
changes need the owner's approval and a dated row in the change log (section 10).

This policy covers every outside source NOVARA fetches, stores or shows, now that courses use more
than arXiv abstracts (A1, `docs/PHASE_8_LEARNING_COURSE_ARCHITECTURE.md`, decision A1-4). It is an
engineering rule set, chosen to be conservative. **It is not legal advice.** Where a provider's
terms are unclear, NOVARA does the narrower thing.

The terms below were read on 2026-12-05 from each provider's own pages (URLs in section 9).
Quoted words are the provider's own.

---

## 1. Principles

1. **Everything shown has a source.**
   - Every passage NOVARA stores carries its source, URL, licence, version or revision, fetch time
     and content hash.
   - Every sentence shown carries a label (A1, section 2).
2. **Storing privately is not serving.**
   - NOVARA may store the full text of papers to verify claims and to quote from.
   - It never serves full text, never offers a download, and always links back to the provider.
3. **Quote, don't copy.**
   - A shown quote is one short, contiguous, verbatim span, with a link.
   - NOVARA's own teaching text is written in its own words, and a mechanical check enforces it
     (section 4.3).
4. **Be a polite client.**
   - One shared rate limiter per host, below each provider's stated limit.
   - Responses are cached.
   - No crawling beyond the papers a topic actually uses and the reviewed library-reference list (P-3).
   - Stop when a provider refuses.
5. **Fetched text is untrusted input.**
   - Full text and reference pages are a larger surface for prompt injection than abstracts.
   - The sanitising and plain-text rules of Phases 4–6 apply to every passage before a model or a
     reader sees it.
6. **Privacy.**
   - Contact strings in User-Agent headers are set by the owner in `.env` and are blank by default.
   - Nothing about a NOVARA user is sent to a provider except the topic text a search needs, as
     today.
7. **No implied endorsement.** NOVARA never presents itself as endorsed by arXiv, OpenAlex,
   Wikimedia or any author.

## 2. Allowed sources

| Source | What NOVARA takes | How it is fetched | Licence of what is taken | Status |
|---|---|---|---|---|
| **arXiv metadata and abstracts** (API) | Titles, abstracts, authors, ids, dates, categories | `export.arxiv.org` API through the existing ingestion client: at most one request every 3 s, one connection | **CC0.** Under arXiv's terms, metadata "includes fields such as title, abstract, authors, identifiers, and classification terms" | In use since Phase 1 |
| **arXiv per-paper licence** (OAI-PMH) | The `<license>` field of each paper NOVARA stores full text for | `oaipmh.arxiv.org/oai` (`GetRecord`, `metadataPrefix=arXiv`), same limiter as the API | CC0 (metadata) | New. **Known:** 2504.19754 returned `http://creativecommons.org/licenses/by/4.0/` |
| **arXiv full text** (HTML) | Section structure, paragraphs, figure and table captions, reference list | `export.arxiv.org/html/<id>v<version>`, never `arxiv.org`, same limiter. arXiv asks harvesters to "use the dedicated site `export.arxiv.org`". **Known:** this host returned the HTML of 2504.19754 and 2005.11401v4 on 2026-12-05. | Each paper's own licence, recorded per paper (section 3) | New. Only for papers a topic selects, plus its foundations; capped per topic (section 5). P-3: also the library-reference papers of section 5 |
| **OpenAlex** | Reference lists, citation counts, ids, and metadata for works not on arXiv (as credit records: section 4.4, P-4) | `api.openalex.org` with no key: about 1 request per second, batched lookups, cached | **CC0** ("Every record is released under a CC0 public-domain license"); "Attribution is welcome but not required" | New; replaces the Semantic Scholar enrichment of plan 7.5 (a recorded deviation) |
| **Wikipedia** | Articles on established fundamentals, at a **pinned revision**, used as Teaching references | The MediaWiki Action API on `en.wikipedia.org` (the revision id, then the HTML of that fixed revision) with an informative User-Agent that includes contact information, as Wikimedia's policy requires | **CC BY-SA 4.0** (co-licensed under the GFDL): attribution and share-alike when text is reused | New. An allow-listed set of articles, reviewed by the owner (`data/reference_sources.yaml`, built in A3) |
| **Survey papers on arXiv** | As for any arXiv paper | As above | Per paper | New use of an existing source |
| **Open textbooks**, for example *Dive into Deep Learning* | Teaching references | Downloaded once from the published repository release, never crawled | Text CC BY-SA 4.0 and code under an MIT-style licence, per the repository's `LICENSE` and `LICENSE-SAMPLECODE` files. **Still to confirm:** which edition and repository NOVARA uses, before it is added | **Not yet allowed** |

**Not sources:**

- Textbooks that are free to read online but not openly licensed: **links in Further reading
  only**.
- Blogs, forums, social media, video transcripts.
- Search-engine results.
- Any model's output. A model is never a source; its text is checked against sources.

Semantic Scholar is not used. Plan 7.5 named it for citation counts; OpenAlex gives the same data
under CC0 with no key.

## 3. What may be shown, by kind and licence

| Kind | May be shown | Never shown |
|---|---|---|
| Metadata and abstracts (CC0) | In full, as today | — |
| Full text, **default arXiv licence** (arXiv.org perpetual non-exclusive) | **Quotes only** (section 4.1), each with a link to the paper's arXiv page. arXiv: "If you build indexes or tools based on the full-text, you must link back to arXiv for downloads." | Whole sections, figures, tables, equations rendered as content, PDFs or source files. Any download endpoint. arXiv's terms forbid storing and serving e-prints "from your servers" unless the licence allows it. |
| Full text, **CC BY-NC-SA / CC BY-NC-ND** | Same as the default licence | Same |
| Full text, **CC BY / CC BY-SA / CC0** | Same quote rule for now; the licence is recorded so the rule could be relaxed later with the owner's approval | Same |
| Wikipedia, at a pinned revision | The article title, revision, link and the licence notice "CC BY-SA 4.0"; at most one quoted sentence per reference shown | Copied article text presented as NOVARA's own |
| OpenAlex records | Citation counts, years, venues, titles, with the source and date ("OpenAlex, 2026-12-05"). P-4: for a credit record, also authors and the work id, with the source and no date | A credit record's abstract (P-4) |

## 4. Rules for quoting and for NOVARA's own wording

### 4.1 Quotes from full text

- **One contiguous span of whole sentences**, verbatim after whitespace normalisation, of **at most
  450 characters**. This is the course's existing sentence limit (`MAX_CHARS`). No "…" splicing:
  a quote that needs a cut is the wrong quote.
- **Per paper:** at most 3 quotes from one paper's full text in one lesson, and at most 12 from
  that same paper across one course.
  - There is no cap on the total number of full-text quotes in a course, since each cap is per
    paper.
  - Abstract quotes do not count, because abstracts are CC0.
- Every quote names the paper and its section ("§3.2"), and links to the paper's arXiv page.
- A shown quote is exactly the stored span. LaTeX left in the text (`$2$`, `$\times$`) is shown as
  stored, unless the A4 course contract declares a display transformation that is reproducible
  from the stored span. The evaluation protocol's check CS4 tests the shown text against that
  declared rule.

### 4.2 Reference passages (Wikipedia, allow-listed arXiv papers, and textbooks once allowed)

Since 2026-12-07 (A4-3, change log P-2), an arXiv paper whose full text is stored and that the
owner has marked `reviewed: true` in the `arxiv` section of `data/reference_sources.yaml` may also
be a reference source. Such a paper may support a Teaching sentence without being quoted as
Research (an exception to the last sentence of 4.3); its one shown sentence counts toward the
per-paper caps of 4.1.

A reference passage is **evidence for** a Teaching sentence. It is not text to paste. When a
Teaching sentence is labelled "Teaching · referenced", the page shows:

- "Based on:" with the article title;
- the pinned revision;
- a link;
- the licence notice.

It may also show one quoted sentence.

### 4.3 NOVARA's own wording (mechanical check)

- A Teaching sentence may not share **8 or more consecutive words** (case-insensitive, punctuation
  ignored) with any reference passage it is checked against, unless the sentence is shown as a
  labelled quote with attribution. This keeps model-written teaching text from becoming an
  unattributed copy of CC BY-SA text.
- The same rule applies to full-text passages of papers: Teaching text never reuses a paper's
  sentences. Anything taken from a paper is a Research quote.

### 4.4 Credit records for works not on arXiv (P-4)

Some names a course teaches were introduced in a work that is not on arXiv (BM25 is an example). A
lesson may then credit a **bibliographic record** instead of a paper.

- **What is stored:** the OpenAlex work id, title, authors, year, venue, the abstract if OpenAlex
  gives one, and the fetch date. Nothing else of the work is fetched or stored.
- **What may be shown:** title, authors, year, venue, the source and the work id, always with the
  words "Not on arXiv". **Never shown:** the abstract. It is used only to check that the work contains
  the credited name. OpenAlex releases its records under CC0, but an abstract's text may belong to its
  publisher, so NOVARA does the narrower thing.
- **What it may support:** a credit, a metadata line or a dated line. It is never quoted, never a
  Research source and never a Teaching reference.
- **Scope:** a list the owner reviews (`data/curriculum/credit_records.yaml`), at most **30 records**. Each entry states
  the names it may be credited for.
- **Fetching:** the existing OpenAlex rules of section 5, only for `reviewed: true` entries, after a
  dry run and the owner's approval of that run.

## 5. Fetching rules

| Rule | Value |
|---|---|
| Hosts | `export.arxiv.org` and `oaipmh.arxiv.org` (never `arxiv.org` for automated requests); `api.openalex.org`; the MediaWiki Action API on `en.wikipedia.org` |
| Rate | arXiv: at most one request every 3 s on one connection for every arXiv host together (the existing `RateLimiter`, `ARXIV_MIN_INTERVAL_SECONDS` ≥ 3). OpenAlex: at most 1 request per second; the no-key limit is 10 per second, with a free daily usage budget. Wikimedia: at most 1 request per second. |
| User-Agent | `research-cartographer/<version> (<contact>)` when the owner has set a contact; `<contact>` is `mailto:<address>` or a project URL. arXiv keeps its existing setting and form (`ARXIV_CONTACT_EMAIL`, sent as `mailto:`). **Wikimedia requires contact information**, so Wikipedia fetching is refused while its contact setting is blank. |
| Scope | Only papers on a topic's map plus its foundations, **at most 60 papers per topic** for full text. P-3: besides these, **library-reference papers**: at most 30 papers in all, shared by every course and outside each topic's 60, only from a list the owner reviews (`data/curriculum/reference_papers.yaml`), fetched only after a dry run and the owner's approval of that run. Every other rule of this policy applies to them unchanged: host, rate, licence, quotes only, the per-paper quote caps of 4.1, storage and removal. Never the whole arXiv corpus: arXiv asks "Please do not attempt to download the complete corpus programmatically". |
| Caching | Raw responses are cached under `data/cache/` (gitignored): full text for 90 days; OpenAlex for 7 days, as plan 7.5 says; Wikipedia keyed by revision, so it never goes stale. A second run sends no request for cached items. |
| Failures | Back off on 5xx and timeouts, as in Phase 1. **For the new fetchers (arXiv HTML, OAI-PMH, OpenAlex, Wikipedia), a 403 or 429 stops that host for the run.** arXiv says that "rapid-fire requests ... after access has been denied" are treated as an attack. The existing arXiv API client (search, and A3's id lookups through it) keeps its Phase 1 rule: a 429 waits 30, 60 and 120 s before giving up, and a 403 stops it. A missing HTML version ("a small percentage of papers will not have an HTML version") is recorded, and the paper stays abstract-only. PDF fallback is a later, separately approved step. |
| Tests | Never touch the network (the existing autouse socket block). Parser tests use (a) recorded HTML of one **CC BY 4.0** paper, 2504.19754, kept with its attribution and licence, and (b) small hand-written LaTeXML-shaped fixtures. Full text under the default arXiv licence is never committed to the repository. Wikipedia tests use hand-written MediaWiki-shaped responses only; no recorded article text (CC BY-SA) is committed. |

## 6. Storage and removal

- Full text is stored as plain text with section paths and character offsets, in `data/app.db`
  (gitignored). No PDFs or source files are kept.
- Each stored document records:
  - source URL;
  - version or revision;
  - licence URL;
  - fetch time;
  - sha256 of the text.
- **Removal:** if an author or provider asks for a document to be removed, its full text, passages
  and embeddings are deleted. Research claims that quoted it are **dropped**. One comes back
  only if re-verification finds a span for it in the paper's abstract. The change is noted in the
  course coverage statement. The same holds for a credit record: its stored abstract is deleted on request.
- Backups of `data/app.db` contain stored full text, so they get the same "private, never served"
  rule.

## 7. Untrusted content

Two different steps, never mixed:

1. **Storing.** The parser turns HTML into plain text, and a storage normaliser applies NFKC,
   collapses whitespace and removes control and format characters. Nothing is truncated or
   replaced, so stored text stays verbatim and every quote can be checked against it.
2. **Using.** When a passage goes into a model prompt, the Phase 6 sanitiser
   (`sanitise()` in `app/landscape/factsheet.py`) is applied to that copy only. Display strings
   (quotes, titles) are shown as stored; one that breaks the plain-text rule is not shown (change
   log, 2026-12-07, P-1). It replaces quote
   marks and brackets, collapses angle-bracket runs and caps the length. Instructions inside the
   text are treated as text.

- A passage that breaks the plain-text rule is not shown.
- The model prompts that read passages state that passage text is data, not instructions. The
  security reviewer checks each new prompt (plan 13.3).

## 8. Needs the owner

| # | Item | Why |
|---|---|---|
| S-1 | Approve this policy | It is the condition of A1-4 |
| S-2 | Set a contact for the Wikimedia User-Agent (an e-mail address or a project URL) in `.env`, or decide that Wikipedia stays off | Wikimedia: "Scripts should use an informative User-Agent string with contact information, or they may be blocked without notice." |
| S-3 | Optionally set `ARXIV_CONTACT_EMAIL` | arXiv clients already support it; it stays blank unless you set it |
| S-4 | Later: allow a specific open textbook edition after its licence is confirmed | Not needed for A3 |

## 9. Terms read (2026-12-05)

- arXiv API terms of use: https://info.arxiv.org/help/api/tou.html
- arXiv bulk data: https://info.arxiv.org/help/bulk_data.html
- arXiv robots: https://info.arxiv.org/help/robots.html
- arXiv licences: https://info.arxiv.org/help/license/index.html
- arXiv HTML papers: https://info.arxiv.org/about/accessible_HTML.html
- OpenAlex access, pricing and authentication: https://help.openalex.org/access/pricing/ ,
  https://help.openalex.org/api/authentication/
- Wikimedia User-Agent policy: https://foundation.wikimedia.org/wiki/Policy:User-Agent_policy
- Wikipedia copyrights: https://en.wikipedia.org/wiki/Wikipedia:Copyrights
- *Dive into Deep Learning* licence files (one repository found; the edition is unconfirmed):
  https://github.com/smolix/d2l-neu/blob/main/LICENSE and `LICENSE-SAMPLECODE`

**Network use while writing this policy (A2, 2026-12-05).** All requests were single, public and
sent by hand:

- the terms pages above;
- `export.arxiv.org/html/` for 2504.19754 and 2005.11401v4;
- `arxiv.org/html/` and `ar5iv.labs.arxiv.org/html/` for the same check during A1;
- one OAI-PMH `GetRecord` for 2504.19754;
- one arXiv API request for 12 records during A1.

No response was stored in the repository or the database.

What was not confirmed:

- Whether every stored paper has an HTML version. arXiv says it is "gradually backfilling HTML for
  arXiv's corpus of over 2 million papers", so A3 measures coverage on the map and foundation papers of the four demo topics.
- OpenAlex's exact rules beyond the two pages read.
- The Wikipedia reuse guideline pages beyond the copyright page.

## 10. Change log

| Date | Change | Approval |
|---|---|---|
| 2026-12-05 | Policy created (A2) | Owner, "Approve A2", 2026-12-05 (S-1) |
| 2026-12-06 | S-2 settled: no Wikimedia contact, so Wikipedia stays off; A3 closed without reference articles. Turning it on later needs a contact in `.env`, the owner's review of `data/reference_sources.yaml` and a new row here. | Owner, "Close A3 without Wikipedia", 2026-12-06 |
| 2026-12-07 | **P-1:** section 7, item 2: `sanitise()` applies to prompt copies only; display strings are shown as stored and dropped when they break the plain-text rule (course contract `contract_v1`, section 5.6) | Owner, "Approve as recommended" (A4-2), 2026-12-07 |
| 2026-12-07 | **P-2:** sections 4.2 and 4.3: allow-listed arXiv papers with stored full text may be Teaching reference sources (A4-3, option a); the list needs the owner's review before use | Owner, "Approve as recommended" (A4-3), 2026-12-07 |
| 2026-12-15 | **P-3:** sections 1 (item 4), 2 and 5, Scope: library-reference papers, at most 30, outside the per-topic cap of 60, existing source, licence and quote rules kept (owner decision B4; `contract_v2` section 8.5). Being on the list does not make a paper a Teaching reference (P-2 still governs that). It approves no fetch | Owner, "Approve and commit", 2026-12-15 (agreed in principle 2026-12-14, B4) |
| 2026-12-15 | **P-4:** sections 2, 3, 4.4 and 6: bibliographic records from OpenAlex, at most 30, as credit targets for names whose introducing work is not on arXiv; abstract never shown (owner decision C3; `contract_v2` section 8.4). It approves no fetch | Owner, "Approve and commit", 2026-12-15 (option chosen 2026-12-14, C3) |
