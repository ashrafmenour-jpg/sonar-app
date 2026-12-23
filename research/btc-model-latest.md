# Sonar BTC model — 2026-12-23T17:56:03Z
BTC 48033.8 · regime REBOUND · last closed day 2026-12-22

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.526 | 0.495 | 0.518 | 0.503 | ✅ |
| d1 | big | gbm | 0.652 | 0.609 | 0.873 | 0.875 | ❌ |
| d3 | up | blend | 0.525 | 0.482 | 0.531 | 0.533 | ❌ |
| d3 | big | logit | 0.598 | 0.628 | 0.865 | 0.865 | ❌ |
| d7 | up | logit | 0.537 | 0.486 | 0.511 | 0.529 | ❌ |
| d7 | big | blend | 0.663 | 0.709 | 0.852 | 0.849 | ❌ |

Today (probability, experimental): up_d1 0.476, big_d1 0.061, up_d3 0.497, big_d3 0.084, up_d7 0.503, big_d7 0.032
