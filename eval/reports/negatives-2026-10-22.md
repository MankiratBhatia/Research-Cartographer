# Known-negative evaluation (exploratory)

Generated 2026-10-22. Seed 0, 30 negatives per topic. **Separate from the baseline gates; no variant is declared better here.** Intrusion and win rate are shown next to the existing relevance and diversity metrics. Positives for topics without gold labels are machine-derived and exploratory.

- `intrusion@40`: known negatives in the top 40 (lower is better).
- `win_rate`: share of (positive, negative) pairs ranked the right way round (0.5 = random, 1.0 = perfect). `best neg rank`: where the top negative sits.
- `rule`: the proposed check versus `current` (at most +1 intrusion and at most -0.01 win rate). A check, not a verdict.

## diffusion-models

Positives: 134 (machine-derived positives (exploratory)). Pool 149 + 30 negatives (hard 15, easy 15); quarantined 39; by source {'grpo': 7, 'mi': 7, 'rag': 8, 'speculative-decoding': 8}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 149 | 1.000 | 0.975 | 0.025 | n/a | 0.833 | n/a |
| semantic_only | 0 (0 / 0) | 1.000 (1.000 / 0.999) | 145 | 1.000 | 1.000 | 0.000 | n/a | 0.859 | n/a |
| rrf | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 147 | 1.000 | 1.000 | 0.000 | n/a | 0.850 | n/a |
| hybrid | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 149 | 1.000 | 1.000 | 0.000 | n/a | 0.853 | n/a |
| hybrid_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 149 | 1.000 | 1.000 | 0.000 | n/a | 0.849 | n/a |
| current | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 149 | 1.000 | 1.000 | 0.000 | n/a | 0.849 | ok |
| foundations | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 149 | 1.000 | 1.000 | 0.000 | n/a | 0.849 | ok |
| centred_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.840 | ok |
| both | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 150 | 1.000 | 1.000 | 0.000 | n/a | 0.840 | ok |
| random (mean of 20) | 6.3 | 0.497 | 5.8 | 0.744 | 0.748 | 0.253 | n/a | 0.768 | |

**Saturated:** every method keeps all negatives out of the top 40 and wins at least 99% of hard pairs, so this topic cannot tell the methods apart. A harder test needs negatives from closer neighbouring topics.

The ndcg, precision and off-topic columns here use only the strict machine-derived positives (topic in the title). They are not comparable to the gold-labelled topics.

Citation cross-check (optional): counts known for 57% of the pool; Spearman of rank vs citations (known only, n=85): 0.111. Unknown counts are left out, not treated as zero.

## grpo

Positives: 118 (existing gold labels). Pool 150 + 30 negatives (hard 15, easy 15); quarantined 4; by source {'diffusion-models': 7, 'mi': 7, 'rag': 8, 'speculative-decoding': 8}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 0.984 (0.973 / 0.995) | 138 | 0.810 | 0.875 | 0.075 | 0.900 | 0.864 | n/a |
| semantic_only | 0 (0 / 0) | 0.969 (0.964 / 0.973) | 132 | 0.957 | 0.925 | 0.025 | 0.700 | 0.880 | n/a |
| rrf | 0 (0 / 0) | 0.986 (0.981 / 0.992) | 141 | 0.924 | 0.875 | 0.075 | 0.700 | 0.877 | n/a |
| hybrid | 0 (0 / 0) | 0.988 (0.986 / 0.989) | 136 | 0.929 | 0.850 | 0.100 | 0.700 | 0.877 | n/a |
| hybrid_mmr | 0 (0 / 0) | 0.987 (0.982 / 0.991) | 135 | 0.897 | 0.850 | 0.100 | 0.700 | 0.876 | n/a |
| current | 0 (0 / 0) | 0.987 (0.982 / 0.991) | 135 | 0.897 | 0.850 | 0.100 | 0.700 | 0.876 | ok |
| foundations | 0 (0 / 0) | 0.987 (0.982 / 0.991) | 135 | 0.897 | 0.850 | 0.100 | 0.700 | 0.876 | ok |
| centred_mmr | 0 (0 / 0) | 0.987 (0.984 / 0.991) | 133 | 0.861 | 0.850 | 0.100 | 0.800 | 0.870 | ok |
| both | 0 (0 / 0) | 0.987 (0.984 / 0.991) | 133 | 0.861 | 0.850 | 0.100 | 0.800 | 0.870 | ok |
| random (mean of 20) | 6.8 | 0.483 | 7.7 | 0.584 | 0.649 | 0.304 | 0.880 | 0.783 | |

Citation cross-check (optional): counts known for 84% of the pool; Spearman of rank vs citations (known only, n=126): 0.034. Unknown counts are left out, not treated as zero.

## mi

Positives: 51 (machine-derived positives (exploratory)). Pool 150 + 30 negatives (hard 15, easy 15); quarantined 9; by source {'diffusion-models': 7, 'grpo': 7, 'rag': 8, 'speculative-decoding': 8}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 143 | 0.488 | 0.375 | 0.625 | n/a | 0.734 | n/a |
| semantic_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 95 | 0.853 | 0.800 | 0.200 | n/a | 0.836 | n/a |
| rrf | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 136 | 0.816 | 0.725 | 0.275 | n/a | 0.817 | n/a |
| hybrid | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 111 | 0.826 | 0.775 | 0.225 | n/a | 0.833 | n/a |
| hybrid_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 108 | 0.829 | 0.800 | 0.200 | n/a | 0.831 | n/a |
| current | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 108 | 0.829 | 0.800 | 0.200 | n/a | 0.831 | ok |
| foundations | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 108 | 0.829 | 0.800 | 0.200 | n/a | 0.831 | ok |
| centred_mmr | 0 (0 / 0) | 0.998 (0.996 / 1.000) | 87 | 0.792 | 0.700 | 0.300 | n/a | 0.827 | ok |
| both | 0 (0 / 0) | 0.998 (0.996 / 1.000) | 87 | 0.792 | 0.700 | 0.300 | n/a | 0.827 | ok |
| random (mean of 20) | 5.9 | 0.509 | 8.3 | 0.271 | 0.276 | 0.724 | n/a | 0.727 | |

**Saturated:** every method keeps all negatives out of the top 40 and wins at least 99% of hard pairs, so this topic cannot tell the methods apart. A harder test needs negatives from closer neighbouring topics.

The ndcg, precision and off-topic columns here use only the strict machine-derived positives (topic in the title). They are not comparable to the gold-labelled topics.

Citation cross-check (optional): counts known for 69% of the pool; Spearman of rank vs citations (known only, n=103): -0.159. Unknown counts are left out, not treated as zero.

## rag

Positives: 107 (existing gold labels). Pool 150 + 30 negatives (hard 15, easy 15); quarantined 13; by source {'diffusion-models': 8, 'grpo': 7, 'mi': 7, 'speculative-decoding': 8}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 151 | 0.802 | 0.750 | 0.250 | 1.000 | 0.843 | n/a |
| semantic_only | 0 (0 / 0) | 0.993 (0.989 / 0.997) | 140 | 0.936 | 0.900 | 0.100 | 0.889 | 0.862 | n/a |
| rrf | 0 (0 / 0) | 1.000 (1.000 / 0.999) | 148 | 0.941 | 0.875 | 0.125 | 1.000 | 0.857 | n/a |
| hybrid | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 151 | 0.941 | 0.875 | 0.125 | 0.889 | 0.853 | n/a |
| hybrid_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 151 | 0.935 | 0.850 | 0.150 | 0.889 | 0.850 | n/a |
| current | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 151 | 0.935 | 0.850 | 0.150 | 0.889 | 0.850 | ok |
| foundations | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 151 | 0.935 | 0.850 | 0.150 | 0.889 | 0.850 | ok |
| centred_mmr | 0 (0 / 0) | 0.999 (0.998 / 1.000) | 141 | 0.908 | 0.825 | 0.175 | 1.000 | 0.845 | ok |
| both | 0 (0 / 0) | 0.999 (0.998 / 1.000) | 141 | 0.908 | 0.825 | 0.175 | 1.000 | 0.845 | ok |
| random (mean of 20) | 7.6 | 0.486 | 4.5 | 0.534 | 0.586 | 0.414 | 0.917 | 0.780 | |

Citation cross-check (optional): counts known for 64% of the pool; Spearman of rank vs citations (known only, n=96): 0.030. Unknown counts are left out, not treated as zero.

## speculative-decoding

Positives: 108 (machine-derived positives (exploratory)). Pool 136 + 30 negatives (hard 15, easy 15); quarantined 1; by source {'diffusion-models': 7, 'grpo': 8, 'mi': 8, 'rag': 7}; shortfall none.

| method | intrusion@40 (hard / easy) | win rate (hard / easy) | best neg rank | ndcg@20 | precision@40 | off-topic@40 | subtopic cov. | diversity@40 | rule |
|---|---|---|---|---|---|---|---|---|---|
| bm25_only | 0 (0 / 0) | 0.979 (0.977 / 0.981) | 84 | 0.807 | 0.850 | 0.150 | n/a | 0.847 | n/a |
| semantic_only | 0 (0 / 0) | 0.999 (1.000 / 0.998) | 128 | 0.965 | 0.950 | 0.050 | n/a | 0.896 | n/a |
| rrf | 0 (0 / 0) | 0.999 (0.998 / 1.000) | 120 | 0.891 | 0.900 | 0.100 | n/a | 0.884 | n/a |
| hybrid | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.871 | 0.850 | 0.150 | n/a | 0.869 | n/a |
| hybrid_mmr | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.861 | 0.850 | 0.150 | n/a | 0.858 | n/a |
| current | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.861 | 0.850 | 0.150 | n/a | 0.858 | ok |
| foundations | 0 (0 / 0) | 1.000 (1.000 / 1.000) | 134 | 0.870 | 0.850 | 0.150 | n/a | 0.860 | ok |
| centred_mmr | 0 (0 / 0) | 0.997 (0.996 / 0.998) | 128 | 0.893 | 0.850 | 0.150 | n/a | 0.864 | ok |
| both | 0 (0 / 0) | 0.997 (0.996 / 0.998) | 128 | 0.893 | 0.850 | 0.150 | n/a | 0.865 | ok |
| random (mean of 20) | 7.3 | 0.492 | 4.2 | 0.662 | 0.651 | 0.349 | n/a | 0.808 | |

The ndcg, precision and off-topic columns here use only the strict machine-derived positives (topic in the title). They are not comparable to the gold-labelled topics.

Citation cross-check (optional): counts known for 76% of the pool; Spearman of rank vs citations (known only, n=103): -0.135. Unknown counts are left out, not treated as zero.

## Sensitivity to which negatives were drawn

200 redraws of the negatives (seeds 1 to 200). They come from the same five pools, so this shows how much the result depends on the draw. It is **not independent evidence that a result generalises**.

| variant | topic | intrusion@40 mean (max) | win rate mean (min) | draws within rule |
|---|---|---|---|---|
| current | diffusion-models | 0.00 (0) | 1.000 (0.998) | n/a |
| current | grpo | 0.00 (0) | 0.990 (0.979) | n/a |
| current | mi | 0.00 (0) | 1.000 (0.999) | n/a |
| current | rag | 0.00 (0) | 1.000 (0.998) | n/a |
| current | speculative-decoding | 0.00 (0) | 1.000 (0.999) | n/a |
| foundations | diffusion-models | 0.00 (0) | 1.000 (0.998) | 100% |
| foundations | grpo | 0.00 (0) | 0.990 (0.979) | 100% |
| foundations | mi | 0.00 (0) | 1.000 (0.999) | 100% |
| foundations | rag | 0.00 (0) | 1.000 (0.998) | 100% |
| foundations | speculative-decoding | 0.00 (0) | 1.000 (0.999) | 100% |
| centred_mmr | diffusion-models | 0.00 (0) | 0.999 (0.993) | 100% |
| centred_mmr | grpo | 0.00 (0) | 0.989 (0.975) | 100% |
| centred_mmr | mi | 0.00 (0) | 0.998 (0.993) | 100% |
| centred_mmr | rag | 0.00 (0) | 0.998 (0.993) | 100% |
| centred_mmr | speculative-decoding | 0.00 (0) | 0.998 (0.995) | 100% |
| both | diffusion-models | 0.00 (0) | 0.999 (0.993) | 100% |
| both | grpo | 0.00 (0) | 0.989 (0.975) | 100% |
| both | mi | 0.00 (0) | 0.998 (0.993) | 100% |
| both | rag | 0.00 (0) | 0.998 (0.993) | 100% |
| both | speculative-decoding | 0.00 (0) | 0.998 (0.995) | 100% |

## How to read this

- A variant is **not** better or worse on these metrics alone; compare them with the baseline report, whose gates are still the authority.
- Easy negatives (a different research area) are expected to be ranked low by any method. Look at the hard column.
- Quarantined papers (possible cross-topic relevance) are listed in `eval/negative_sets/<topic>.ambiguous.csv` (`<topic>.close.ambiguous.csv` for the close test) and were not used.
