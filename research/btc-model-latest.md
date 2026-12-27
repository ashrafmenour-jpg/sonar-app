# Sonar BTC model — 2026-12-27T10:25:19Z
BTC 49345.8 · regime DOWN · last closed day 2026-12-26

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.527 | 0.495 | 0.518 | 0.503 | ✅ |
| d1 | big | gbm | 0.653 | 0.61 | 0.874 | 0.875 | ❌ |
| d3 | up | blend | 0.524 | 0.483 | 0.531 | 0.534 | ❌ |
| d3 | big | logit | 0.596 | 0.626 | 0.865 | 0.865 | ❌ |
| d7 | up | logit | 0.535 | 0.484 | 0.51 | 0.53 | ❌ |
| d7 | big | blend | 0.664 | 0.709 | 0.852 | 0.85 | ❌ |

Today (probability, experimental): up_d1 0.52, big_d1 0.085, up_d3 0.601, big_d3 0.116, up_d7 0.512, big_d7 0.106
