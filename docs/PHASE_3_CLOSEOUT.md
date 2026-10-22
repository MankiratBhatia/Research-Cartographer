# Phase 3 closeout: built, evaluation inconclusive

Closed 2026-10-22 on branch `phase-3-ranking-evaluation` (not merged to `main`). Phase 4 is next.

## What was built
- **Ranking** (`app/ml/`, `app/ranking/`, `app/pipeline/rank.py`, `config/ranking.yaml`): bge-small embeddings cached in
  `paper_embeddings`, BM25, weighted fusion (semantic 0.45, lexical 0.20, recency 0.15, influence 0.20),
  MMR (lambda 0.7), paper roles, `make rank`. Numpy replaced FAISS (approved; FAISS stays an option for a
  global index). Ranking 150 papers takes about 0.05 s; a cold `make rank` takes about 8 s end to end,
  mostly model loading and embedding.
- **Two optional fixes, both OFF by default:** foundation slots and centred MMR.
- **Evaluation** (`eval/`): frozen pools, gold files with provenance, metrics, six baselines, leave-one-topic-out
  tuning, sensitivity reruns, baseline gates, two-pass labelling with an independent rule checker, and a
  separate known-negative report (standard and close-neighbour).
- Tests: 682 passing; lint and mypy clean.

## Results
| question | answer |
|---|---|
| Relevant papers in the top 40 | precision@40 about 0.94 to 0.96 for the current ranking (mean of the two gold topics, a range because uncertain papers are scored both ways); random orderings score 0.77 (GRPO) and 0.92 (RAG) |
| Hybrid beats arXiv order and the best single signal (the revised done criterion)? | **Not demonstrated.** +0.032 nDCG vs arXiv order and +0.006 vs semantic-only, winning on 1 of 2 topics each. The pools are nearly all relevant, so there is little headroom |
| Do known negatives reach the top 40? | **No**, in any topic, in any of 200 redraws, for both the standard and the close-neighbour sets |
| Baseline gates | GRPO: evidence, independent check, uncertainty (12%) and range (0.024) pass; **stability fails**. RAG: stability fails. Trust label: machine-verified |
| Either ranking fix better? | **Not judged.** Centred MMR helps GRPO (win rate 0.78 to 0.82) and slightly hurts RAG; its gain flips under label noise (verdict held in 69% of reruns, 95% needed) |

## Why "inconclusive"
The pools are too easy to separate good rankers from mediocre ones. Far-away negatives are always ranked last (saturated);
only the close-neighbour test for GRPO and RAG was informative. Three of five topics have no human-labelled gold, so
their positives are machine-derived and exploratory.

## Decisions to keep
- Defaults stay: weights as in `config/ranking.yaml`, both fixes off.
- No approved gate was weakened to obtain a pass.
- AI labels are never silently treated as approved. GRPO has 23 human decisions; the 20-paper human audit is still pending.

## Deferred (not blocking Phase 4)
- Human audit of the AI-agreed labels (a friend, labels hidden); optionally a second AI model as a third labeller.
- Gold labels for `mi`, `diffusion-models`, `speculative-decoding`.
- Citation enrichment (Semantic Scholar needs an API key; OpenAlex counts cover 57% to 84% of pools and are used only as a cross-check).
- Revisit weights and the two fixes once Phase 4 gives end-to-end output to judge.
- The baseline stability gate is expected to keep failing until labels improve or a larger gap between variants exists.

## First task of Phase 4
Replace the fixed 20-minute stale-job check with a heartbeat/lease (new column, new Alembic revision), as recorded in
`CLAUDE.md` under "Future requirements".

## Where the evidence is
`eval/reports/baseline-grpo-rag-2026-10-22.md`, `eval/reports/negatives-2026-10-22.md`,
`eval/reports/close-negatives-2026-10-22.md`, `docs/PHASE_3_EXPLAINED.md`.
