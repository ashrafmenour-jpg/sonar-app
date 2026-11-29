# Sonar BTC model — 2026-11-29T04:12:35Z
BTC 59373.3 · regime DOWN · last closed day 2026-11-28

| horizon | target | best | AUC 2023+ | best baseline AUC | acc 2023+ | best baseline acc | beats baselines |
|---|---|---|---|---|---|---|---|
| d1 | up | gbm | 0.53 | 0.496 | 0.519 | 0.503 | ✅ |
| d1 | big | gbm | 0.652 | 0.615 | 0.872 | 0.874 | ❌ |
| d3 | up | logit | 0.53 | 0.491 | 0.519 | 0.528 | ❌ |
| d3 | big | logit | 0.595 | 0.632 | 0.867 | 0.867 | ❌ |
| d7 | up | logit | 0.541 | 0.493 | 0.513 | 0.524 | ❌ |
| d7 | big | blend | 0.665 | 0.705 | 0.852 | 0.85 | ❌ |

Today (probability, experimental): up_d1 0.485, big_d1 0.076, up_d3 0.53, big_d3 0.088, up_d7 0.471, big_d7 0.071
