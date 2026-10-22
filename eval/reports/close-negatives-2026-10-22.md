# Close-neighbour known-negative evaluation (exploratory)

Generated 2026-10-22. Seed 0, 20 negatives per topic. Negatives come only from each topic's pre-chosen neighbouring research topics (`eval/pool_neighbours/`), so they share much of the target's vocabulary. This report is separate from the 30-negative report and is never merged into it. The test counts as **informative** for a topic only if some method lets a negative into the top 40, or has a hard-pair win rate below 0.99 (decided before running it). **Separate from the baseline gates; no variant is declared better here.** Intrusion and win rate are shown next to the existing relevance and diversity metrics. Positives for topics without gold labels are machine-derived and exploratory.

- `intrusion@40`: known negatives in the top 40 (lower is better).
- `win_rate`: share of (positive, negative) pairs ranked the right way round (0.5 = random, 1.0 = perfect). `best neg rank`: where the top negative sits.
- `rule`: the proposed check versus `current` (at most +1 intrusion and at most -0.01 win rate). A check, not a verdict.

## diffusion-models

Positives: 134 (machine-derived positives (exploratory)). Pool 149 + 20 negatives (hard 16, easy 4); quarantined 4; by source {'gan': 20}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 148 | 1.000 | 0.975 | 0.025 | n/a | 0.833 | n/a |
| semantic_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 147 | 1.000 | 1.000 | 0.000 | n/a | 0.859 | n/a |
| rrf | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.852 | n/a |
| hybrid | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.853 | n/a |
| hybrid_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.849 | n/a |
| current | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.849 | ok |
| foundations | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.849 | ok |
| centred_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.843 | ok |
| both | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.843 | ok |
| random (mean of 20) | 5.0 | 0.493 | 7.2 | 0.774 | 0.784 | 0.216 | n/a | 0.776 | |

Informativeness (pre-declared rule): **not informative (saturated)**. Methods with a negative in the top 40: none; methods with hard win rate below 0.99: none.

**Saturated:** every method keeps all negatives out of the top 40 and wins at least 99% of hard pairs, so this topic cannot tell the methods apart. A harder test needs negatives from closer neighbouring topics.

The ndcg, precision and off-topic columns here use only the strict machine-derived positives (topic in the title). They are not comparable to the gold-labelled topics.

Citation cross-check (optional): counts known for 57% of the pool; Spearman of rank vs citations (known only, n=85): 0.118. Unknown counts are left out, not treated as zero.

## grpo

Positives: 118 (existing gold labels). Pool 150 + 20 negatives (hard 7, easy 13); quarantined 8; by source {'dpo': 10, 'ppo': 10}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 0.842 (0.850 / 0.837) | 104 | 0.812 | 0.850 | 0.100 | 0.800 | 0.866 | n/a |
| semantic_only | 0 (0 / 0) | 0.617 (0.659 / 0.595) | 46 | 0.957 | 0.925 | 0.025 | 0.700 | 0.880 | n/a |
| rrf | 0 (0 / 0) | 0.735 (0.772 / 0.714) | 74 | 0.926 | 0.850 | 0.100 | 0.700 | 0.876 | n/a |
| hybrid | 0 (0 / 0) | 0.781 (0.791 / 0.775) | 80 | 0.929 | 0.850 | 0.100 | 0.700 | 0.876 | n/a |
| hybrid_mmr | 0 (0 / 0) | 0.779 (0.806 / 0.764) | 78 | 0.900 | 0.850 | 0.100 | 0.700 | 0.876 | n/a |
| current | 0 (0 / 0) | 0.779 (0.806 / 0.764) | 78 | 0.900 | 0.850 | 0.100 | 0.700 | 0.876 | ok |
| foundations | 0 (0 / 0) | 0.779 (0.806 / 0.764) | 78 | 0.900 | 0.850 | 0.100 | 0.700 | 0.876 | ok |
| centred_mmr | 0 (0 / 0) | 0.818 (0.824 / 0.815) | 80 | 0.945 | 0.850 | 0.100 | 0.800 | 0.870 | ok |
| both | 0 (0 / 0) | 0.818 (0.824 / 0.815) | 80 | 0.945 | 0.850 | 0.100 | 0.800 | 0.870 | ok |
| random (mean of 20) | 4.5 | 0.498 | 11.4 | 0.601 | 0.688 | 0.260 | 0.930 | 0.807 | |

Informativeness (pre-declared rule): informative. Methods with a negative in the top 40: none; methods with hard win rate below 0.99: ['bm25_only', 'semantic_only', 'rrf', 'hybrid', 'hybrid_mmr', 'current', 'foundations', 'centred_mmr', 'both'].

Citation cross-check (optional): counts known for 84% of the pool; Spearman of rank vs citations (known only, n=126): 0.034. Unknown counts are left out, not treated as zero.

## mi

Positives: 51 (machine-derived positives (exploratory)). Pool 150 + 20 negatives (hard 7, easy 13); quarantined 29; by source {'feature-attribution': 10, 'model-editing': 10}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 141 | 0.456 | 0.325 | 0.675 | n/a | 0.730 | n/a |
| semantic_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 87 | 0.853 | 0.800 | 0.200 | n/a | 0.836 | n/a |
| rrf | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 129 | 0.811 | 0.725 | 0.275 | n/a | 0.811 | n/a |
| hybrid | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 111 | 0.824 | 0.775 | 0.225 | n/a | 0.833 | n/a |
| hybrid_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 106 | 0.820 | 0.800 | 0.200 | n/a | 0.831 | n/a |
| current | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 106 | 0.820 | 0.800 | 0.200 | n/a | 0.831 | ok |
| foundations | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 106 | 0.820 | 0.800 | 0.200 | n/a | 0.831 | ok |
| centred_mmr | 0 (0 / 0) | 0.995 (0.994 / 0.995) | 87 | 0.792 | 0.700 | 0.300 | n/a | 0.827 | ok |
| both | 0 (0 / 0) | 0.995 (0.994 / 0.995) | 87 | 0.792 | 0.700 | 0.300 | n/a | 0.827 | ok |
| random (mean of 20) | 3.9 | 0.526 | 9.8 | 0.306 | 0.310 | 0.690 | n/a | 0.733 | |

Informativeness (pre-declared rule): **not informative (saturated)**. Methods with a negative in the top 40: none; methods with hard win rate below 0.99: none.

**Saturated:** every method keeps all negatives out of the top 40 and wins at least 99% of hard pairs, so this topic cannot tell the methods apart. A harder test needs negatives from closer neighbouring topics.

The ndcg, precision and off-topic columns here use only the strict machine-derived positives (topic in the title). They are not comparable to the gold-labelled topics.

Citation cross-check (optional): counts known for 69% of the pool; Spearman of rank vs citations (known only, n=103): -0.160. Unknown counts are left out, not treated as zero.

## rag

Positives: 107 (existing gold labels). Pool 150 + 20 negatives (hard 11, easy 9); quarantined 31; by source {'dense-retrieval': 10, 'long-context-language-models': 10}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 0.828 | 0.775 | 0.225 | 1.000 | 0.844 | n/a |
| semantic_only | 0 (0 / 0) | 0.906 (0.958 / 0.841) | 93 | 0.936 | 0.900 | 0.100 | 0.889 | 0.862 | n/a |
| rrf | 0 (0 / 0) | 0.984 (0.995 / 0.971) | 129 | 0.936 | 0.900 | 0.100 | 1.000 | 0.856 | n/a |
| hybrid | 0 (0 / 0) | 0.993 (0.994 / 0.992) | 137 | 0.944 | 0.925 | 0.075 | 0.889 | 0.857 | n/a |
| hybrid_mmr | 0 (0 / 0) | 0.996 (0.996 / 0.997) | 137 | 0.941 | 0.900 | 0.100 | 0.889 | 0.854 | n/a |
| current | 0 (0 / 0) | 0.996 (0.996 / 0.997) | 137 | 0.941 | 0.900 | 0.100 | 0.889 | 0.854 | ok |
| foundations | 0 (0 / 0) | 0.996 (0.996 / 0.997) | 137 | 0.941 | 0.900 | 0.100 | 0.889 | 0.854 | ok |
| centred_mmr | 0 (0 / 0) | 0.987 (0.981 / 0.994) | 124 | 0.909 | 0.875 | 0.125 | 0.889 | 0.853 | ok |
| both | 0 (0 / 0) | 0.987 (0.981 / 0.994) | 124 | 0.909 | 0.875 | 0.125 | 0.889 | 0.853 | ok |
| random (mean of 20) | 4.7 | 0.525 | 10.2 | 0.569 | 0.631 | 0.369 | 0.917 | 0.805 | |

Informativeness (pre-declared rule): informative. Methods with a negative in the top 40: none; methods with hard win rate below 0.99: ['semantic_only', 'centred_mmr', 'both'].

Citation cross-check (optional): counts known for 64% of the pool; Spearman of rank vs citations (known only, n=96): 0.098. Unknown counts are left out, not treated as zero.

## speculative-decoding

Positives: 108 (machine-derived positives (exploratory)). Pool 136 + 20 negatives (hard 17, easy 3); quarantined 2; by source {'kv-cache-compression': 20}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 135 | 0.811 | 0.850 | 0.150 | n/a | 0.846 | n/a |
| semantic_only | 0 (0 / 0) | 1.000 (0.999 / 1.000) | 133 | 0.965 | 0.950 | 0.050 | n/a | 0.896 | n/a |
| rrf | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 135 | 0.927 | 0.900 | 0.100 | n/a | 0.877 | n/a |
| hybrid | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.882 | 0.850 | 0.150 | n/a | 0.872 | n/a |
| hybrid_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.880 | 0.850 | 0.150 | n/a | 0.865 | n/a |
| current | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.880 | 0.850 | 0.150 | n/a | 0.865 | ok |
| foundations | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.884 | 0.850 | 0.150 | n/a | 0.866 | ok |
| centred_mmr | 0 (0 / 0) | 0.998 (0.998 / 0.997) | 130 | 0.892 | 0.900 | 0.100 | n/a | 0.870 | ok |
| both | 0 (0 / 0) | 0.998 (0.998 / 0.997) | 130 | 0.924 | 0.900 | 0.100 | n/a | 0.870 | ok |
| random (mean of 20) | 4.6 | 0.530 | 8.6 | 0.692 | 0.675 | 0.325 | n/a | 0.835 | |

Informativeness (pre-declared rule): **not informative (saturated)**. Methods with a negative in the top 40: none; methods with hard win rate below 0.99: none.

**Saturated:** every method keeps all negatives out of the top 40 and wins at least 99% of hard pairs, so this topic cannot tell the methods apart. A harder test needs negatives from closer neighbouring topics.

The ndcg, precision and off-topic columns here use only the strict machine-derived positives (topic in the title). They are not comparable to the gold-labelled topics.

Citation cross-check (optional): counts known for 76% of the pool; Spearman of rank vs citations (known only, n=103): -0.074. Unknown counts are left out, not treated as zero.

## Sensitivity to which negatives were drawn

200 redraws of the negatives (seeds 1 to 200). They come from the same five pools, so this shows how much the result depends on the draw. It is **not independent evidence that a result generalises**.

| variant | topic | intrusion@40 mean (max) | win rate mean (min) | draws within rule |
|---|---|---|---|---|
| current | diffusion-models | 0.00 (0) | 1.000 (1.000) | n/a |
| current | grpo | 0.00 (0) | 0.805 (0.744) | n/a |
| current | mi | 0.00 (0) | 0.999 (0.994) | n/a |
| current | rag | 0.00 (0) | 0.984 (0.948) | n/a |
| current | speculative-decoding | 0.00 (0) | 1.000 (1.000) | n/a |
| foundations | diffusion-models | 0.00 (0) | 1.000 (1.000) | 100% |
| foundations | grpo | 0.00 (0) | 0.805 (0.744) | 100% |
| foundations | mi | 0.00 (0) | 0.999 (0.994) | 100% |
| foundations | rag | 0.00 (0) | 0.984 (0.948) | 100% |
| foundations | speculative-decoding | 0.00 (0) | 1.000 (1.000) | 100% |
| centred_mmr | diffusion-models | 0.00 (0) | 1.000 (1.000) | 100% |
| centred_mmr | grpo | 0.00 (0) | 0.822 (0.753) | 99% |
| centred_mmr | mi | 0.00 (0) | 0.995 (0.985) | 98% |
| centred_mmr | rag | 0.00 (0) | 0.975 (0.934) | 70% |
| centred_mmr | speculative-decoding | 0.00 (0) | 0.997 (0.995) | 100% |
| both | diffusion-models | 0.00 (0) | 1.000 (1.000) | 100% |
| both | grpo | 0.00 (0) | 0.822 (0.753) | 99% |
| both | mi | 0.00 (0) | 0.995 (0.985) | 98% |
| both | rag | 0.00 (0) | 0.975 (0.934) | 70% |
| both | speculative-decoding | 0.00 (0) | 0.997 (0.995) | 100% |

## How to read this

- A variant is **not** better or worse on these metrics alone; compare them with the baseline report, whose gates are still the authority.
- Easy negatives (a different research area) are expected to be ranked low by any method. Look at the hard column.
- Quarantined papers (possible cross-topic relevance) are listed in `eval/negative_sets/<topic>.ambiguous.csv` (`<topic>.close.ambiguous.csv` for the close test) and were not used.
