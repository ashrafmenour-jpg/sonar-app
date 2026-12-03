# Sonar BTC model — 2026-12-03T11:41:12Z
BTC 58934.8 · regime DOWN · last closed day 2026-12-02

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.529 | 0.494 | 0.52 | 0.504 | ✅ |
| d1 | big | gbm | 0.646 | 0.613 | 0.874 | 0.875 | ❌ |
| d3 | up | blend | 0.525 | 0.483 | 0.53 | 0.535 | ❌ |
| d3 | big | logit | 0.598 | 0.634 | 0.866 | 0.866 | ❌ |
| d7 | up | logit | 0.532 | 0.483 | 0.512 | 0.533 | ❌ |
| d7 | big | blend | 0.663 | 0.714 | 0.854 | 0.852 | ❌ |

Today (probability, experimental): up_d1 0.502, big_d1 0.227, up_d3 0.494, big_d3 0.1, up_d7 0.411, big_d7 0.093
