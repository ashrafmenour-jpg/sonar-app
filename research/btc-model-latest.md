# Sonar BTC model — 2026-12-29T02:45:00Z
BTC 49024.3 · regime REBOUND · last closed day 2026-12-28

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.526 | 0.496 | 0.517 | 0.502 | ✅ |
| d1 | big | gbm | 0.653 | 0.61 | 0.874 | 0.875 | ❌ |
| d3 | up | blend | 0.524 | 0.483 | 0.531 | 0.534 | ❌ |
| d3 | big | logit | 0.597 | 0.627 | 0.865 | 0.865 | ❌ |
| d7 | up | logit | 0.534 | 0.484 | 0.51 | 0.531 | ❌ |
| d7 | big | blend | 0.665 | 0.71 | 0.852 | 0.85 | ❌ |

Today (probability, experimental): up_d1 0.486, big_d1 0.121, up_d3 0.525, big_d3 0.136, up_d7 0.513, big_d7 0.108
