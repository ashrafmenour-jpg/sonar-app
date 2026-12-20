# Sonar BTC model — 2026-12-20T04:00:59Z
BTC 47076.7 · regime DOWN · last closed day 2026-12-19

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.526 | 0.494 | 0.518 | 0.504 | ✅ |
| d1 | big | gbm | 0.653 | 0.611 | 0.874 | 0.875 | ❌ |
| d3 | up | logit | 0.524 | 0.483 | 0.516 | 0.532 | ❌ |
| d3 | big | logit | 0.597 | 0.627 | 0.865 | 0.865 | ❌ |
| d7 | up | logit | 0.537 | 0.486 | 0.511 | 0.529 | ❌ |
| d7 | big | blend | 0.662 | 0.708 | 0.851 | 0.849 | ❌ |

Today (probability, experimental): up_d1 0.492, big_d1 0.048, up_d3 0.475, big_d3 0.089, up_d7 0.5, big_d7 0.05
