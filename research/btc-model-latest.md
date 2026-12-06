# Sonar BTC model — 2026-12-06T04:21:31Z
BTC 43078.7 · regime DOWN · last closed day 2026-12-05

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.528 | 0.495 | 0.519 | 0.503 | ✅ |
| d1 | big | gbm | 0.65 | 0.607 | 0.873 | 0.874 | ❌ |
| d3 | up | blend | 0.526 | 0.484 | 0.529 | 0.534 | ❌ |
| d3 | big | logit | 0.591 | 0.627 | 0.864 | 0.864 | ❌ |
| d7 | up | logit | 0.532 | 0.484 | 0.511 | 0.532 | ❌ |
| d7 | big | blend | 0.666 | 0.713 | 0.853 | 0.851 | ❌ |

Today (probability, experimental): up_d1 0.531, big_d1 0.107, up_d3 0.454, big_d3 0.069, up_d7 0.618, big_d7 0.048
