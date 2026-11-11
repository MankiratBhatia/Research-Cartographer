# Phase 4 closeout: built, four of five automatic targets met, groundedness missed

Closed 2026-11-11 on branch `phase-4-extraction`. Evaluated under the pre-registered protocol
(`docs/EVALUATION_PROTOCOL.md`); every deviation is in its section 16. Phase 5 (knowledge graph) is
next.

> Nothing here is verified precision on our own topics (decisions D2 and D4: no human review, no AI
> judge). Every number carries its evidence level.

## What was built
- **LLM client** (`app/llm/`): one logical call with up to 4 attempts, a request ledger, a budget
  policy priced in INR, fixture replay, and prompts pinned by sha256.
- **Extraction** (`app/extraction/`, `app/pipeline/extract.py`): a repair ladder, span grounding
  (claims without a real quote are dropped, not softened), an insight cache keyed by prompt
  version, and `make extract`.
- **Stage E evaluation** (`eval/`): topic frame, runner with its own database per run, recordings
  for offline replay, offline report, SciREX scoring and the section 9 calibration
  (`python -m eval.scirex_run calibrate`).
- The system under test was commit `71933f6`, prompt `extract_v3`, model `claude-haiku-5-5`
  (effort low). Tests: 1132 passing, lint and mypy clean.

## Results on the test set (`test-1`, 22 topics, scored once)

16 topics completed and 6 failed (see "Search finding" below). Intervals are 95% topic-level
bootstraps.

| Target | Verdict | Evidence |
|---|---|---|
| Groundedness ≥ 0.95 | **missed** | 0.921 (0.907 to 0.934). Diagnostic: claims kept ÷ claims returned |
| Extraction failure rate ≤ 5% | met (with confidence) | 0.015 (0.004 to 0.028) |
| Cost ≤ ₹15 per topic | met (with confidence) | median ₹3.40, highest ₹4.36 (in-scope topics that ran) |
| Re-run makes 0 calls | met (with confidence) | 15 of 15 topics sent 0 requests |
| ≤ 90 s for 40 papers (extraction) | met (with confidence) | p50 31.6 s, p95 43.7 s |
| Field precision ≥ 0.85, our topics | **not verified** | D2, D4: no judgement of correctness is available |
| `datasets` precision, our topics | **not measured** | section 9's conditions fail (below) |
| Precision of free-text claims | **not measured** | |
| Hallucinated-quote test passes | met | unit tests |

### Field precision, verified on other papers (SciREX run `scirex-2`, 150 abstracts)

The primary rule counts an item correct if it overlaps a *salient* gold entity; strict and lenient
bounds are in the run's output. These are SciREX papers from 2020 or earlier, abstracts only, and
are reported **next to** the 0.85 target, never in its place.

| Field | Precision (primary) | Recall |
|---|---|---|
| `method_name` | 0.659 (0.553 to 0.761) | 0.635 |
| `datasets` | 0.580 (0.506 to 0.656) | 0.659 |
| metric names | 0.515 (0.367 to 0.671) | 0.553 |
| `tasks` | 0.441 (0.381 to 0.506) | 0.773 |

SciREX gold covers only salient entities, so these are lower bounds. For example, 27 of 69
unmatched `datasets` items come from papers with no salient dataset in the abstract at all, such as
LFW, CoNLL-2003 and COCO. Under D2 and D4 we cannot say those items are correct, only that the gold
does not cover them.

### Section 9 calibration (`datasets` role rule): not reported
- 58 positive and 42 negative calibration items, so 50 of each were not reached.
- Youden index lower bound −0.09, against the 0.6 required.
- The correction is undefined in some bootstrap draws.

Only the role-cue flag rate stands, as a diagnostic: 0.491 (0.411 to 0.571).

## Why groundedness was missed
The safety net works: almost no dropped claim had an invented quote (none of 80 in pilot-2, and 2
of 69 in pilot-3 had a quote not found word for word in the text). The misses come from two
sources:
1. **Verbatim quotes over the verifier's 25-word limit.** The model often quotes a true passage a few
   words too long, and the quote is rejected. In pilot-2 this was 55 of 80 drops. Prompt v3 asks for
   at most 20 words, which cut these to 41 but did not remove them.
2. **Paraphrased names** (for example "Function approximation"), which are correctly dropped.

Relaxing the verifier after seeing results was rejected, because it would move the yardstick.

## Search finding (not an extraction result)
Five of the 16 seed test topics got no papers, so their jobs failed. When the exact phrase matches
nothing, the keyword fallback (`app/core/topic.py`, `build_queries`) ANDs every word, including stop
words. arXiv matches nothing for words like "for", "in" and "to", so the query returns 0. Checked on
live arXiv: "visual token pruning video llms" finds 46 papers; with "for" added it finds 0. These
topics count as failed, not excluded, because the failure is inside the system (protocol section 15).
The sixth failure, *purple gradient symphony* (nonsense), correctly found no papers but ended as an
error rather than a graceful "insufficient coverage". The test results stand as run; the fix is a
separate change on its own branch.

## Other diagnostics worth knowing (test set)
- Repair rate 0.183. Shown claims per paper 9.2. Papers with a `method_name` 0.60, with a dataset
  0.32, with a task 0.81. Number mismatch 0.010.
- Lexical drift is high on seed topics (0.89): many selected papers contain none of the topic's
  phrasings. This is a weak signal (synonyms count as drift), but worth a look in later ranking work.
- Three seed topics found only 1 to 3 papers, so their phrases were narrow.
- *Monetary policy* (out of scope) produced a full map from 110 papers: there is no abstention yet
  (section 15, plan item L9).

## Changes made during the evaluation (all logged in section 16)
| Date | Change | Why |
|---|---|---|
| 2026-11-11 | arXiv client uses https and waits 30/60/120 s after a 429 | http redirected, doubling every request, and the frame build was throttled |
| 2026-11-11 | Prompt `extract_v2`: claims of at most 15 words | `pilot-1`: 73% of first replies broke the 120-character limit, 12 papers were skipped for budget, and re-runs made calls |
| 2026-11-11 | Run report scores first-run outcomes | the report stopped when a re-run finished skipped papers |
| 2026-11-11 | Prompt `extract_v3`: quotes of at most 20 words | `pilot-2`: most drops were verbatim quotes over 25 words |

The request cap stayed at 60 per job (plan section 10.6) and the verifier was not changed.

## Spending (cap ₹150; `data/eval/spend.json`)
| Run | INR |
|---|---|
| Topic frame (three attempts) | 0.34 |
| `pilot-1` (v1) | 11.87 |
| `pilot-2` (v2) | 6.77 |
| `scirex-1` (v2) | 12.12 |
| `pilot-3` (v3) | 7.23 |
| `scirex-2` (v3) | 12.17 |
| `test-1` (v3) | 46.39 |
| **Total** | **96.89** (₹53.11 unused) |

## Decisions to keep
- `extract_v3` is the current prompt. Any further prompt change needs a new version and a newly
  drawn test set.
- The verifier's 5 to 25 word quote limit and the 120-character claim limit stay; so does the
  60-request cap per job.
- Nothing is reported as verified precision on our topics.

## Deferred
- **Fix stop words in the keyword query** (separate branch, with tests). This affects every topic
  phrase containing a common word.
- The `datasets` role wording in the prompt (section 15). It needs a new prompt version and a new
  test set.
- Abstention for out-of-scope or empty topics, including a graceful result when search finds
  nothing (plan item L9, Phase 6).
- Show each claim's verified quote beside it (section 15, Phases 6 and 8).
- Quotes still run past 25 words for about 6% of quotes. A model or schema-level fix could recover
  these claims later.

## Where the evidence is
Test report: `data/eval/runs/test-1/report-test.md` (with `report-test.json`). Pilots:
`data/eval/runs/pilot-{1,2,3}/report-pilot.md`. SciREX: `python -m eval.scirex_run score --run-id
scirex-2 --seed 20261110` and `calibrate ... --topic-run test-1`. All runs replay offline from their
recordings; `data/eval/` is gitignored, so these stay on this machine.
