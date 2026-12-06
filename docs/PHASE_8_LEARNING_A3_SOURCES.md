# NOVARA learning, step A3: sources (record)

Date: 2026-12-05. Branch `phase-8-a3-sources` (from `origin/main` 1a5588c). Plan:
`docs/PHASE_8_LEARNING_A3_PLAN.md`. Policy: `docs/SOURCES_POLICY.md`.

**Status: built and merged (PR #20); A3-5 live runs done on 2026-12-06 for `make foundations`
and `make fulltext` (section 8). `make references` has not run (A3-4 review and S-2 contact
pending).** No model request was sent.

## 1. Approvals

| Item | Decision |
|---|---|
| A3 go-ahead | Owner, "Merged, start A3", 2026-12-05 |
| A3-1 schema (migration `0007`), A3-2 no new dependency, A3-3 settings | Owner, "Approve all three", 2026-12-05 |
| A3-4 the reference list `data/reference_sources.yaml` | **Open**: drafted (25 articles), awaiting the owner's review. Titles were written offline and are unchecked; a missing title is reported as failed, never guessed. |
| A3-5 live runs (backup of `data/app.db`, then `make foundations`, `make fulltext`, `make references` for the four demo topics) | Owner, "Merged, start the A3 live runs", 2026-12-06. Foundations and full text done (section 8). `make references` waits for A3-4 and `WIKIMEDIA_CONTACT` (policy S-2). |

## 2. What was built

- **Schema** (`0007`): `sources`, `passages`, `passage_embeddings`, `paper_external`,
  `paper_references`, `topic_foundations`. The downgrade refuses while `sources` holds rows.
- **`app/sources/`** (network, no DB):
  - `text.py`: the storage normaliser.
  - `dom.py`: a tolerant `html.parser` tree with depth and size caps.
  - `document.py`: passages and offsets.
  - `http.py`: the polite fetcher (shared limiter, host stops, same-host redirects, body caps).
  - `arxiv_html.py` (`latexml_v1`), `oaipmh.py`, `openalex.py`, `wikipedia.py` (`wiki_v1`).
  - `citations.py`: the `foundations_v1` rule.
- **`ArxivClient.fetch_ids`** (`id_list`, batches of 50) and an optional file suffix on
  `ResponseCache`. Both are backward compatible.
- **Stages and commands:** `app/pipeline/foundations.py`, `fulltext.py` and `references.py`, run
  by `make foundations`, `make fulltext` and `make references`.
- **Repositories** for the new tables, plus `PaperRepository.insert_missing`, which never
  updates a stored paper.
- **Recorded test fixtures** (`backend/tests/fixtures/sources/`, see its README): the CC BY
  paper 2504.19754, two OAI-PMH records and two OpenAlex responses. They were recorded once on
  2026-12-05 with a generic User-Agent. The Wikipedia fixtures are hand-written.

## 3. Decisions the plan left open (recorded here)

1. **Foundations may include map papers.** The rule counts every cited work, as the plan says.
   The full-text stage does not fetch a paper twice.
2. **Licence after HTML.** A paper's licence is fetched only after its HTML has been fetched
   and parsed. If the licence fails, nothing is stored for that paper, and it is retried on
   the next run.
3. **Foundation papers' own counts are not stored.** `paper_external` holds only the map
   papers' rows.
4. **`fulltext --purge` deletes all `arxiv_html` sources**, not only one topic's, because its
   purpose is the `0007` downgrade. Licences stay.
5. **Canonical text.** Each passage is normalised, and the passages are joined by "\n\n".
   Headings are kept only in `section_path`, joined by " > ". The whole text is never
   normalised again.
6. **Foundations are not replaced when any lookup fails** (OpenAlex, arXiv title search or
   `fetch_ids`), so a temporary failure is never stored as "not on arXiv".
7. **A candidate whose arXiv id never comes back from `id_list`** (withdrawn, or a wrong id) is
   asked again on each run.
8. **The Wikipedia limiter** is a module constant (1 s), not a setting.
9. **One extra constraint:** `uq_topic_foundations_rank` (unique rank per topic), beyond the
   plan's section 2 table.
10. **The downgrade refuses only over `sources` rows.** It drops `paper_external`,
    `paper_references` and `topic_foundations` without checking. They are refetched for free.

## 4. Deviation from the plan's test list

Plan section 7 says a re-run "sends nothing ... including after the cache TTL". That holds for
every paper with stored rows. **A paper with no HTML on arXiv (404) has no stored row.** Its
"no HTML" answer is cached for 7 days and then asked again, because arXiv is still backfilling
HTML. This was chosen deliberately over marking such papers abstract-only for good. The 7 days
replace the 90-day full-text TTL, after the security review.

## 5. Reviews

Both reviewers passed the change with notes. Every finding was fixed except those recorded as
decisions in section 3.

- **Invariant reviewer:**
  - a race that could have updated an existing paper row;
  - a `fetch_ids` failure that still replaced the foundations;
  - mislabelled integrity errors;
  - the `Source` docstring;
  - two missing tests (no course, landscape or graph row changes; the foundations duplicate
    path).
- **Security reviewer:**
  - one stop shared by all arXiv hosts;
  - no retries against a throttled arXiv in the title search;
  - memory bounds: the HTML body cap, element and passage caps, and one document in memory at
    a time;
  - a 5xx circuit breaker;
  - the 404 marker TTL;
  - a cap on references per paper;
  - the licence string cap.

  Entity expansion in OAI-PMH XML is safe: the runtime's expat is 2.9.0, and the protection
  arrived in 2.4.1.

## 6. Checks

`make check` passes: ruff clean, mypy clean on 156 files, 2,754 backend tests (119 of them
A3's). The tests never touch the network.

**Known point, not changed:** with SQLite's default driver settings, a savepoint opened before
anything is written starts the transaction itself, so `insert_missing` commits each new paper
when its savepoint ends. Foundations commits after each paper anyway, so nothing is lost. The
usual fix (SQLAlchemy's documented SQLite transaction setting in `make_engine`) would change
transaction behaviour across the whole app, so it is left for a separate decision.

## 7. Not done, and next

- A3-4: the owner reviews the reference list; then `make references` once `WIKIMEDIA_CONTACT`
  is set (S-2).
- The duplicate-foundation defect (section 8.4) needs a fix (a new rule version).
- A4 (the curriculum and verification core) needs its own go-ahead.

## 8. Live runs (A3-5), 2026-12-06

Run from a worktree of `main` at 6ca566c against `data/app.db`, after the backup
`data/app.db.backup-2026-12-06-pre-a3` (sha256 `736eaff4…`, integrity check ok; listed in
`docs/DEVELOPMENT_MODE.md`). Generic User-Agent, no contact (none set). Migration `0007` was
applied by the first command. Order: `make foundations` for the four topics, then
`make fulltext` for the four. Total wall time about 28 minutes.

### 8.1 Foundations (OpenAlex, rule `foundations_v1`)

| Topic | Map papers found on OpenAlex | Foundations | On arXiv and stored | Metadata only | New papers inserted |
|---|---|---|---|---|---|
| rag | 38 of 40 | 15 | 13 | 2 | 11 |
| transformers | 39 of 40 | 15 | 13 | 2 | 11 |
| hyperspectral-image-fusion | 40 of 40 | 15 | 5 | 10 | 4 |
| text-to-motion-diffusion-model | 5 of 6 | 6 | 5 | 1 | 5 |

The top foundations match the field's well-known papers: for rag, the RAG paper (2005.11401,
cited by 23 map papers), the RAG survey 2312.10997, Self-RAG, DPR, GPT-4, chain-of-thought,
TriviaQA, HotpotQA, Natural Questions and BM25 (both metadata only); for transformers, ViT,
ResNet, BERT, layer normalisation, GPT-3, DETR, Swin, T5, Longformer, ImageNet and LSTM (metadata
only). Hyperspectral image fusion's foundations are mostly journal papers outside arXiv, so 10 of
15 are metadata only. **These are rule outputs, not judged by anyone.**

### 8.2 Full text (arXiv HTML, parser `latexml_v1`)

| Topic | Papers (map + foundations) | Stored | No HTML | Coverage |
|---|---|---|---|---|
| rag | 51 | 49 | 2 | 96% |
| transformers | 51 | 49 | 2 (2307.00067, 0908.2901) | 96% |
| hyperspectral-image-fusion | 44 | 40 | 4 (2603.11530, 1310.5965, 2607.23136, 2102.11228) | 91% |
| text-to-motion-diffusion-model | 11 | 11 | 0 | 100% |
| **All** | **157** | **149** | **8** | **95%** |

No paper was refused, unavailable, invalid, unparseable or failed. Stored: 149 sources,
16,609 passages and vectors, 8.6 million characters. The database grew from 14 MB to 70 MB.

Licences of the 149 stored papers: arXiv's default non-exclusive licence 80, CC BY 4.0 52,
CC BY-SA 4.0 8, CC BY-NC-SA 4.0 5, CC BY-NC-ND 4.0 3, CC0 1.

**Embedding note:** 539 of the 16,609 passages are longer than the embedder's 512-token window,
so their vectors cover the start of the passage only. The stored text is complete. A4's
retrieval should split long passages for embedding (a decision for the A4 contract).

### 8.3 Requests and checks

- Requests: OpenAlex 110 (about 11% of the free daily budget without a key), arXiv API 25,
  arXiv HTML 157, OAI-PMH 149. No 403, 429 or 5xx.
- Re-run (text-to-motion, both commands): 0 requests, nothing written.
- Checked against the backup: none of the 1,951 existing `papers` rows changed (title,
  abstract, version, timestamps); 31 papers were added; `papers.citation_count` is NULL
  everywhere; row counts of courses, landscapes, landscape papers, themes, graph edges,
  concepts, insights, evidence sentences and jobs are unchanged.

### 8.4 Defect found: duplicate foundations

OpenAlex sometimes holds two works for one paper (the arXiv preprint and the published
version). `foundations_v1` counts them separately, so the same arXiv paper appears twice and
uses two of the 15 places, each with a split count: rag lists 2005.11401 (ranks 1 and 6) and
1809.09600 (9 and 15); transformers lists 1810.04805 (3 and 4) and 2010.11929 (1 and 7). The
fix is a new rule version that merges works resolving to the same arXiv id (the union of the
map papers citing either), then re-runs `make foundations` (no new arXiv full-text request is
needed for the duplicates). Not done: it needs the owner's go-ahead.
