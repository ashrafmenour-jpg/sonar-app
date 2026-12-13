# Sonar BTC model — 2026-12-13T05:09:43Z
BTC 47625.4 · regime REBOUND · last closed day 2026-12-12

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.529 | 0.494 | 0.519 | 0.504 | ✅ |
| d1 | big | gbm | 0.651 | 0.609 | 0.873 | 0.875 | ❌ |
| d3 | up | blend | 0.526 | 0.482 | 0.53 | 0.533 | ❌ |
| d3 | big | logit | 0.595 | 0.625 | 0.864 | 0.864 | ❌ |
| d7 | up | logit | 0.535 | 0.485 | 0.512 | 0.531 | ❌ |
| d7 | big | blend | 0.66 | 0.706 | 0.851 | 0.848 | ❌ |

Today (probability, experimental): up_d1 0.547, big_d1 0.048, up_d3 0.555, big_d3 0.027, up_d7 0.599, big_d7 0.013
