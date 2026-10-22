# Retrieval evaluation, 2026-10-20

Topics: grpo, rag
Config: `{"weights": {"semantic": 0.45, "lexical": 0.2, "recency": 0.15, "influence": 0.2}, "mmr_lambda": 0.7, "half_life_years": 3.0}`

**Verdict: FAIL**: vs arxiv_order: mean +0.101, wins 2/2; vs semantic_only: mean +0.007, wins 1/2

## Label quality

- `grpo`: 0 human-reviewed, 108 machine-labelled (evidence-verified), 42 uncertain (28%), scored as a range
- `rag`: 0 human-reviewed, 108 machine-labelled (evidence-verified), 42 uncertain (28%), scored as a range

### Baseline gates for `grpo`: NOT READY

- pass evidence: 1.0 (needs: every accepted label has a verified quote (100%))
- pass independent_check: {'human_audit': {'sample': 20, 'yes': 0, 'no': 0, 'cant_tell': 0, 'pending': 20}, 'checker_agreement': 0.9, 'checker_papers': 120} (needs: a human audit with at most 1 'no', or the rule-based checker agreeing on 85% of at least 20 papers)
- **FAIL** uncertainty: 0.28 (needs: at most 15% uncertain, unless the range gate passes)
- **FAIL** range: 0.0641 (needs: baseline nDCG range no wider than 0.05)
- **FAIL** stability: False (needs: sensitivity reruns keep every verdict)
- warning: baseline is machine-verified (rule-based checker); no person has checked the labels

### Baseline gates for `rag`: NOT READY

- pass evidence: 1.0 (needs: every accepted label has a verified quote (100%))
- pass independent_check: {'human_audit': {'sample': 20, 'yes': 0, 'no': 0, 'cant_tell': 0, 'pending': 20}, 'checker_agreement': 0.9908, 'checker_papers': 109} (needs: a human audit with at most 1 'no', or the rule-based checker agreeing on 85% of at least 20 papers)
- pass uncertainty: 0.28 (needs: at most 15% uncertain, unless the range gate passes)
- pass range: 0.0188 (needs: baseline nDCG range no wider than 0.05)
- **FAIL** stability: False (needs: sensitivity reruns keep every verdict)
- warning: 28% of the pool is uncertain (limit 15%); allowed because the baseline score range is only 0.019
- warning: baseline is machine-verified (rule-based checker); no person has checked the labels

_Absolute scores partly rest on machine-made labels, so treat them as provisional._

### Sensitivity to label mistakes

200 reruns with 15% of the machine-made labels moved by one grade (human labels and uncertain papers untouched).
**Stable: NO** (a verdict must hold in at least 95% of the reruns).

- current: verdict `BASELINE` held in 100% of reruns
- foundations: verdict `NOT EVALUABLE` held in 100% of reruns
- centred_mmr: verdict `PASS` held in 72% of reruns
- both: verdict `PASS` held in 72% of reruns

Review these papers first; their labels swing the result most:
- grpo:2604.18518 (flips the result in 52% of the reruns where it was changed)
- grpo:2502.01652 (flips the result in 47% of the reruns where it was changed)
- grpo:2511.16955 (flips the result in 47% of the reruns where it was changed)
- grpo:2605.01402 (flips the result in 45% of the reruns where it was changed)
- rag:2503.14649 (flips the result in 44% of the reruns where it was changed)
- grpo:2605.17570 (flips the result in 44% of the reruns where it was changed)
- rag:2605.28222 (flips the result in 43% of the reruns where it was changed)
- grpo:2601.22582 (flips the result in 42% of the reruns where it was changed)
- grpo:2603.01162 (flips the result in 42% of the reruns where it was changed)
- grpo:2605.06375 (flips the result in 42% of the reruns where it was changed)

## Mean over topics (a range where uncertain papers could change the score)

| method | ndcg@20 | precision@40 | off_topic_rate@40 | recall@40 | mrr | diversity@40 | subtopic_coverage@40 | subtopics_covered@40 | largest_subtopic_share@40 | foundational_recall@40 | foundational_best_rank | foundational_mean_rank |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| arxiv_order | 0.858 to 0.991 | 0.962 to 1.000 | 0.000 to 0.013 | 0.277 to 0.304 | 0.750 to 1.000 | 0.851 | 0.950 | 9.000 | 0.336 | n/a | n/a | n/a |
| bm25_only | 0.831 to 0.976 | 0.938 to 0.988 | 0.000 to 0.013 | 0.273 to 0.296 | 1.000 | 0.853 | 0.900 | 8.500 | 0.365 | n/a | n/a | n/a |
| semantic_only | 0.952 to 0.989 | 0.962 to 0.988 | 0.000 to 0.013 | 0.273 to 0.304 | 1.000 | 0.871 | 0.794 | 7.500 | 0.437 | n/a | n/a | n/a |
| rrf | 0.903 to 0.968 | 0.962 to 0.988 | 0.000 to 0.013 | 0.273 to 0.304 | 1.000 | 0.866 | 0.850 | 8.000 | 0.429 | n/a | n/a | n/a |
| hybrid | 0.945 to 0.987 | 0.950 to 0.988 | 0.000 to 0.013 | 0.273 to 0.300 | 1.000 | 0.865 | 0.794 | 7.500 | 0.418 | n/a | n/a | n/a |
| hybrid_mmr | 0.927 to 0.968 | 0.938 to 0.988 | 0.000 to 0.013 | 0.273 to 0.296 | 1.000 | 0.862 | 0.794 | 7.500 | 0.408 | n/a | n/a | n/a |
| random (grpo, mean of 20) | 0.663 | 0.767 | 0.156 | 0.260 | 0.863 | 0.820 | 0.850 | 8.500 | 0.369 | n/a | n/a | n/a |
| random (rag, mean of 20) | 0.745 | 0.919 | 0.037 | 0.270 | 0.950 | 0.816 | 0.961 | 8.650 | 0.205 | n/a | n/a | n/a |

## Leave-one-topic-out (weights tuned without the topic)

| topic | default hybrid | tuned (held out) | tuned weights |
|---|---|---|---|
| grpo | 0.934 | 0.943 | `{"semantic": 0.45, "lexical": 0.1, "recency": 0.25, "influence": 0.2}` |
| rag | 0.955 | 0.974 | `{"semantic": 0.55, "lexical": 0.1, "recency": 0.15, "influence": 0.2}` |

## Ranking fixes: current vs foundations vs centred MMR vs both

| variant | ndcg@20 | precision@40 | off_topic_rate@40 | recall@40 | mrr | diversity@40 | subtopic_coverage@40 | subtopics_covered@40 | largest_subtopic_share@40 | foundational_recall@40 | foundational_best_rank | foundational_mean_rank | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| current | 0.927 to 0.968 | 0.938 to 0.988 | 0.000 to 0.013 | 0.273 to 0.296 | 1.000 | 0.862 | 0.794 | 7.500 | 0.408 | n/a | n/a | n/a | BASELINE |
| foundations | 0.927 to 0.968 | 0.938 to 0.988 | 0.000 to 0.013 | 0.273 to 0.296 | 1.000 | 0.862 | 0.794 | 7.500 | 0.408 | n/a | n/a | n/a | NOT JUDGED |
| centred_mmr | 0.953 to 0.989 | 0.938 to 0.988 | 0.000 to 0.013 | 0.273 to 0.296 | 1.000 | 0.861 | 0.844 | 8.000 | 0.408 | n/a | n/a | n/a | NOT JUDGED |
| both | 0.953 to 0.989 | 0.938 to 0.988 | 0.000 to 0.013 | 0.273 to 0.296 | 1.000 | 0.861 | 0.844 | 8.000 | 0.408 | n/a | n/a | n/a | NOT JUDGED |

Rule results (vs `current`; a verdict must hold at both ends of the uncertainty range):

- **foundations**: NOT JUDGED (low NOT EVALUABLE, high NOT EVALUABLE), baseline gates failed: grpo: uncertainty, range, stability; rag: stability (nDCG@20 +0.000, precision@40 +0.000, subtopics +0, foundational in top 40: 0/0)
- **centred_mmr**: NOT JUDGED (low PASS, high PASS), baseline gates failed: grpo: uncertainty, range, stability; rag: stability (nDCG@20 +0.026, precision@40 +0.000, subtopics +1, foundational in top 40: 0/0)
- **both**: NOT JUDGED (low PASS, high PASS), baseline gates failed: grpo: uncertainty, range, stability; rag: stability (nDCG@20 +0.026, precision@40 +0.000, subtopics +1, foundational in top 40: 0/0)

Foundational-paper ranks (position in the full ordering; `-` = not in the pool):

- grpo / current: none confirmed (not evaluable); top 3 = ['2505.22257', '2603.01162', '2606.06058']
- grpo / foundations: none confirmed (not evaluable); top 3 = ['2505.22257', '2603.01162', '2606.06058']
- grpo / centred_mmr: none confirmed (not evaluable); top 3 = ['2505.22257', '2602.10048', '2603.01162']
- grpo / both: none confirmed (not evaluable); top 3 = ['2505.22257', '2602.10048', '2603.01162']
- rag / current: none confirmed (not evaluable); top 3 = ['2602.18734', '2607.01852', '2410.11321']
- rag / foundations: none confirmed (not evaluable); top 3 = ['2602.18734', '2607.01852', '2410.11321']
- rag / centred_mmr: none confirmed (not evaluable); top 3 = ['2602.18734', '2607.01852', '2509.21336']
- rag / both: none confirmed (not evaluable); top 3 = ['2602.18734', '2607.01852', '2509.21336']
