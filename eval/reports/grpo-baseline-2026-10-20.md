# Retrieval evaluation, 2026-10-20

Topics: grpo
Config: `{"weights": {"semantic": 0.45, "lexical": 0.2, "recency": 0.15, "influence": 0.2}, "mmr_lambda": 0.7, "half_life_years": 3.0}`

**Verdict: NOT EVALUATED**: needs at least 2 fully graded gold topics

## Label quality

- `grpo`: 0 human-reviewed, 108 machine-labelled (evidence-verified), 42 uncertain (28%), scored as a range

### Baseline gates for `grpo`: NOT READY

- pass evidence: 1.0 (needs: every accepted label has a verified quote (100%))
- pass independent_check: {'human_audit': {'sample': 20, 'yes': 0, 'no': 0, 'cant_tell': 0, 'pending': 20}, 'checker_agreement': 0.9, 'checker_papers': 120} (needs: a human audit with at most 1 'no', or the rule-based checker agreeing on 85% of at least 20 papers)
- **FAIL** uncertainty: 0.28 (needs: at most 15% uncertain, unless the range gate passes)
- **FAIL** range: 0.0641 (needs: baseline nDCG range no wider than 0.05)
- **FAIL** stability: False (needs: sensitivity reruns keep every verdict)
- warning: baseline is machine-verified (rule-based checker); no person has checked the labels

_Absolute scores partly rest on machine-made labels, so treat them as provisional._

### Sensitivity to label mistakes

200 reruns with 15% of the machine-made labels moved by one grade (human labels and uncertain papers untouched).
**Stable: NO** (a verdict must hold in at least 95% of the reruns).

- current: verdict `BASELINE` held in 100% of reruns
- foundations: verdict `NOT EVALUABLE` held in 100% of reruns
- centred_mmr: verdict `PASS` held in 74% of reruns
- both: verdict `PASS` held in 74% of reruns

Review these papers first; their labels swing the result most:
- grpo:2604.18518 (flips the result in 54% of the reruns where it was changed)
- grpo:2510.19807 (flips the result in 50% of the reruns where it was changed)
- grpo:2604.04142 (flips the result in 42% of the reruns where it was changed)
- grpo:2511.04439 (flips the result in 40% of the reruns where it was changed)
- grpo:2610.11502 (flips the result in 40% of the reruns where it was changed)
- grpo:2509.21240 (flips the result in 39% of the reruns where it was changed)
- grpo:2606.04560 (flips the result in 38% of the reruns where it was changed)
- grpo:2610.21018 (flips the result in 38% of the reruns where it was changed)
- grpo:2607.23364 (flips the result in 38% of the reruns where it was changed)
- grpo:2507.12642 (flips the result in 37% of the reruns where it was changed)

## Mean over topics (a range where uncertain papers could change the score)

| method | ndcg@20 | precision@40 | off_topic_rate@40 | recall@40 | mrr | diversity@40 | subtopic_coverage@40 | subtopics_covered@40 | largest_subtopic_share@40 | foundational_recall@40 | foundational_best_rank | foundational_mean_rank |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| arxiv_order | 0.834 to 1.000 | 0.950 to 1.000 | 0.000 to 0.025 | 0.282 to 0.322 | 0.500 to 1.000 | 0.853 | 0.900 | 9.000 | 0.382 | n/a | n/a | n/a |
| bm25_only | 0.820 to 0.972 | 0.925 to 0.975 | 0.000 to 0.025 | 0.275 to 0.314 | 1.000 | 0.866 | 0.800 | 8.000 | 0.529 | n/a | n/a | n/a |
| semantic_only | 0.949 to 1.000 | 0.950 to 0.975 | 0.000 to 0.025 | 0.275 to 0.322 | 1.000 | 0.880 | 0.700 | 7.000 | 0.541 | n/a | n/a | n/a |
| rrf | 0.879 to 0.971 | 0.950 to 0.975 | 0.000 to 0.025 | 0.275 to 0.322 | 1.000 | 0.877 | 0.700 | 7.000 | 0.543 | n/a | n/a | n/a |
| hybrid | 0.934 to 1.000 | 0.925 to 0.975 | 0.000 to 0.025 | 0.275 to 0.314 | 1.000 | 0.876 | 0.700 | 7.000 | 0.559 | n/a | n/a | n/a |
| hybrid_mmr | 0.907 to 0.971 | 0.925 to 0.975 | 0.000 to 0.025 | 0.275 to 0.314 | 1.000 | 0.876 | 0.700 | 7.000 | 0.559 | n/a | n/a | n/a |
| random (grpo, mean of 20) | 0.663 | 0.767 | 0.156 | 0.260 | 0.863 | 0.820 | 0.850 | 8.500 | 0.369 | n/a | n/a | n/a |

## Ranking fixes: current vs foundations vs centred MMR vs both

_A single graded topic is a sanity check, not proof._

| variant | ndcg@20 | precision@40 | off_topic_rate@40 | recall@40 | mrr | diversity@40 | subtopic_coverage@40 | subtopics_covered@40 | largest_subtopic_share@40 | foundational_recall@40 | foundational_best_rank | foundational_mean_rank | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| current | 0.907 to 0.971 | 0.925 to 0.975 | 0.000 to 0.025 | 0.275 to 0.314 | 1.000 | 0.876 | 0.700 | 7.000 | 0.559 | n/a | n/a | n/a | BASELINE |
| foundations | 0.907 to 0.971 | 0.925 to 0.975 | 0.000 to 0.025 | 0.275 to 0.314 | 1.000 | 0.876 | 0.700 | 7.000 | 0.559 | n/a | n/a | n/a | NOT JUDGED |
| centred_mmr | 0.965 to 1.000 | 0.925 to 0.975 | 0.000 to 0.025 | 0.275 to 0.314 | 1.000 | 0.870 | 0.800 | 8.000 | 0.529 | n/a | n/a | n/a | NOT JUDGED |
| both | 0.965 to 1.000 | 0.925 to 0.975 | 0.000 to 0.025 | 0.275 to 0.314 | 1.000 | 0.870 | 0.800 | 8.000 | 0.529 | n/a | n/a | n/a | NOT JUDGED |

Rule results (vs `current`; a verdict must hold at both ends of the uncertainty range):

- **foundations**: NOT JUDGED (low NOT EVALUABLE, high NOT EVALUABLE), baseline gates failed: grpo: uncertainty, range, stability (nDCG@20 +0.000, precision@40 +0.000, subtopics +0, foundational in top 40: 0/0)
- **centred_mmr**: NOT JUDGED (low PASS, high PASS), baseline gates failed: grpo: uncertainty, range, stability (nDCG@20 +0.058, precision@40 +0.000, subtopics +1, foundational in top 40: 0/0)
- **both**: NOT JUDGED (low PASS, high PASS), baseline gates failed: grpo: uncertainty, range, stability (nDCG@20 +0.058, precision@40 +0.000, subtopics +1, foundational in top 40: 0/0)

Foundational-paper ranks (position in the full ordering; `-` = not in the pool):

- grpo / current: none confirmed (not evaluable); top 3 = ['2505.22257', '2603.01162', '2606.06058']
- grpo / foundations: none confirmed (not evaluable); top 3 = ['2505.22257', '2603.01162', '2606.06058']
- grpo / centred_mmr: none confirmed (not evaluable); top 3 = ['2505.22257', '2602.10048', '2603.01162']
- grpo / both: none confirmed (not evaluable); top 3 = ['2505.22257', '2602.10048', '2603.01162']
