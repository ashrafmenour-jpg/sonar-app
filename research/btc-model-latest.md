# Sonar BTC model — 2026-12-07T12:47:03Z
BTC 46428.7 · regime DOWN · last closed day 2026-12-06

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.528 | 0.495 | 0.519 | 0.503 | ✅ |
| d1 | big | gbm | 0.65 | 0.607 | 0.873 | 0.874 | ❌ |
| d3 | up | blend | 0.527 | 0.484 | 0.53 | 0.533 | ❌ |
| d3 | big | logit | 0.593 | 0.623 | 0.864 | 0.864 | ❌ |
| d7 | up | logit | 0.533 | 0.485 | 0.511 | 0.532 | ❌ |
| d7 | big | blend | 0.666 | 0.713 | 0.852 | 0.85 | ❌ |

Today (probability, experimental): up_d1 0.515, big_d1 0.063, up_d3 0.528, big_d3 0.038, up_d7 0.57, big_d7 0.023
