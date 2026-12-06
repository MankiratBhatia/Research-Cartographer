# NOVARA learning, step A3: sources (record)

Date: 2026-12-05. Branch `phase-8-a3-sources` (from `origin/main` 1a5588c). Plan:
`docs/PHASE_8_LEARNING_A3_PLAN.md`. Policy: `docs/SOURCES_POLICY.md`.

**Status: built, A3.1 to A3.7 done; A3.8's live runs not done.** The code sends no model request.
Nothing in this step has run against the live services or `data/app.db`. The coverage figures
the plan asks for come from the live runs (A3-5) and will be added here after them.

## 1. Approvals

| Item | Decision |
|---|---|
| A3 go-ahead | Owner, "Merged, start A3", 2026-12-05 |
| A3-1 schema (migration `0007`), A3-2 no new dependency, A3-3 settings | Owner, "Approve all three", 2026-12-05 |
| A3-4 the reference list `data/reference_sources.yaml` | **Open**: drafted (25 articles), awaiting the owner's review. Titles were written offline and are unchecked; a missing title is reported as failed, never guessed. |
| A3-5 live runs (backup of `data/app.db`, then `make foundations`, `make fulltext`, `make references` for the four demo topics) | **Open**: after this branch is merged. `make references` also needs `WIKIMEDIA_CONTACT` (policy S-2). |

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

- A3-4: the owner reviews the reference list.
- A3-5, after merge: back up `data/app.db`, then run the three commands for the four demo
  topics. Add to this record the HTML coverage of the map and foundation papers, their
  licences, the foundations per topic, the request counts and OpenAlex's daily budget use.
- A4 (the curriculum and verification core) needs its own go-ahead.
