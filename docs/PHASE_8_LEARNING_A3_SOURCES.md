# NOVARA learning, step A3: sources (record)

Date: 2026-12-05. Branch `phase-8-a3-sources` (from `origin/main` 1a5588c). Plan:
`docs/PHASE_8_LEARNING_A3_PLAN.md`. Policy: `docs/SOURCES_POLICY.md`.

**Status: closed on 2026-12-06 without Wikipedia** (owner, "Close A3 without Wikipedia").
Built and merged (PR #20); live runs of `make foundations` and `make fulltext` done (section 8);
the duplicate-foundation fix merged (PR #22, section 8.5). `make references` is built and tested
but never run: Wikipedia stays off (section 9). No model request was sent.

## 1. Approvals

| Item | Decision |
|---|---|
| A3 go-ahead | Owner, "Merged, start A3", 2026-12-05 |
| A3-1 schema (migration `0007`), A3-2 no new dependency, A3-3 settings | Owner, "Approve all three", 2026-12-05 |
| A3-4 the reference list `data/reference_sources.yaml` | **Not reviewed; not needed while Wikipedia is off** (owner, 2026-12-06). The draft (25 articles, unchecked titles) stays in the repository for a later decision. |
| A3-5 live runs (backup of `data/app.db`, then `make foundations`, `make fulltext`, `make references` for the four demo topics) | Owner, "Merged, start the A3 live runs", 2026-12-06. Foundations and full text done (section 8). `make references` not run: Wikipedia off (S-2, section 9). |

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

See section 9 (close-out). A4 started with its build plan on 2026-12-06
(`docs/PHASE_8_LEARNING_A4_PLAN.md`).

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
map papers citing either), then re-runs `make foundations`. **Fixed in 8.5** (owner, "Yes, fix
it", 2026-12-06).

### 8.5 Fix: rule `foundations_v2`, and the re-run (2026-12-06)

**Rule** (`app/sources/citations.py`). A paper is counted once per citing map paper even when
OpenAlex holds it twice. The live duplicates were all of one shape: the preprint carries the
arXiv id, and the published copy has none and was found by the title search.

- **Before ranking:** works with the same arXiv id are one paper. A work without an arXiv id
  joins the single arXiv paper whose works share its title key, when the years are at most 2
  apart (or one is unknown). Works without an arXiv id are never merged with each other.
- **After the title search:** candidates resolved to the same arXiv id, with close years, are
  merged. The list can then be shorter; the places are not refilled.
- **Later runs:** a candidate whose title key and year match exactly one stored foundation
  takes its arXiv id, so a merged-away copy is not searched again.
- **Representative:** the copy carrying the arXiv id (lowest OpenAlex id) is stored. The other
  copies are printed ("also counted") but not stored; `paper_references` keeps every work as
  OpenAlex gave it.

**Review.** The invariant reviewer first required one change: a copy merged after the search
had no stored row, so every later run searched for it again. That is fixed by the stored-title
step above, with a test that fails without it. The re-check passed with these notes, left as
they are:

- A copy whose own title differs from the representative's (or matches two stored rows) is
  still searched on later runs, with the same result.
- Two copies resolved to one arXiv id but more than 2 years apart stay as two lines.
- The title search takes the first exact title-key match and ignores the year, as in v1.
- Only the representative's OpenAlex id is stored, so joining a map paper's reference to the
  published copy back to its foundation needs the rule run again. This is a question for the
  A4 contract ("what this builds on").

**Checks.** `make check` passes (2,760 backend tests).

**Re-run.**
- **Backup:** `data/app.db.backup-2026-12-06-pre-foundations-v2` (sha256 `65a59d39…`,
  integrity ok).
- **`make foundations` for the four topics:** 0 OpenAlex requests (the lookups were within
  their 7-day TTL) and 2 arXiv id lookups. A second run sent nothing and wrote nothing.
- **Merged:** RAG (now cited by 31 map papers, up from 23), HotpotQA (13), ViT (22), BERT (21);
  also Ragas, DeiT and Adam, whose copies v1 had split.
- **Places freed and refilled:**
  - rag gains Ragas (2309.15217) and FiD (2007.01282);
  - transformers gains DeiT (2012.12877) and Attention Is All You Need (1706.03762).
- **Nothing dropped:** no foundation v1 listed was dropped.
- **No duplicates left:** no topic lists one arXiv paper twice. Hyperspectral image fusion and
  text-to-motion keep the same papers.
- **`make fulltext` for the four topics:** stored the four new foundation papers (218
  passages; licences CC BY 1, arXiv default 3); 4 HTML and 4 OAI-PMH requests.
  - Coverage: rag 51/53, transformers 51/53, hyperspectral image fusion 40/44, text-to-motion
    11/11; 153 of 161, 95%.

| Topic | Foundations | On arXiv and stored | Metadata only |
|---|---|---|---|
| rag | 15 | 13 | 2 |
| transformers | 15 | 13 | 2 |
| hyperspectral-image-fusion | 15 | 5 | 10 |
| text-to-motion-diffusion-model | 6 | 5 | 1 |

- **Checked against the backup:**
  - none of the 1,982 existing `papers` rows and none of the 157 existing `paper_external` rows
    changed;
  - 3 papers and 4 licence rows were added;
  - `papers.citation_count` is NULL everywhere;
  - courses, landscapes, landscape papers, themes, graph edges, concepts, insights, jobs and
    references are identical;
  - all 51 foundation rows are `foundations_v2`.

## 9. Close-out (2026-12-06)

The owner closed A3 without Wikipedia ("Close A3 without Wikipedia and start the A4 plan").

**Against the plan's definition of done** (plan section 29.3):

| Item | Result |
|---|---|
| Each command runs on rag at ₹0 and a second run sends nothing | **Met** for `make foundations` and `make fulltext` (section 8.3, 8.5). `make references`: tested on recorded data only, **never run live**; it refuses to start without `WIKIMEDIA_CONTACT` |
| HTML full-text coverage measured on the map and foundation papers of the four demo topics | **Met**: 153 of 161 papers, 95% (section 8.5) |
| `papers.citation_count` unchanged | **Met**: NULL everywhere |
| Tests use recorded responses only | **Met** |

**What closing without Wikipedia means:**

- No reference library is stored: `sources` holds only `arxiv_html` rows.
- Policy S-2 is settled as "Wikipedia stays off" (`docs/SOURCES_POLICY.md`, change log).
- No Teaching sentence can be labelled "Teaching · referenced" until some reference source is
  allowed, even when a checker model runs. Every Teaching sentence is "Teaching · standard". The
  A4 plan proposes a way out (allow-listed arXiv survey papers, already stored, as references:
  decision A4-3) for the owner to decide.
- The Wikipedia code (`app/sources/wikipedia.py`, `app/pipeline/references.py`, `make
  references`) stays, tested and unused. Turning it on later needs only a contact in `.env`, the
  owner's review of `data/reference_sources.yaml` (A3-4) and a run.

**Carried into A4:**

- 539 passages are longer than the embedder's 512-token window (section 8.2): A4 decision A4-6.
- A foundation stores only its representative OpenAlex id (section 8.5): decision A4-7 proposes handling it in A6, where "Builds on" needs it.
