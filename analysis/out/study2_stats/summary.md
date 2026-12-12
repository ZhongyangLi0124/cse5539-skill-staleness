# Tier-1 results (UI-TARS-1.5-7B) — skill-benefit decay vs UI overlap

Episodes analyzed (clean): 252. Metric: checkpoint_rate (weak model ~never fully succeeds, so partial credit).


## note  (queries 2, 7)

| level (overlap) | C1 | C2R1 | C4 | skill benefit (C2R1−C1), p |
|---|---|---|---|---|
| L0 (o=0) | 0.21 | 0.29 | 0.27 | +0.08, p=0.00 |
| L1 (o=0) | 0.21 | 0.29 | 0.29 | +0.08, p=0.00 |
| L2 (o=0.4) | 0.19 | 0.29 | 0.29 | +0.10, p=0.00 |
| L3 (o=1) | 0.19 | 0.21 | 0.21 | +0.02, p=0.61 |

benefit~overlap slope (query-level) = -0.055  CI[-0.125,+0.027]  p=0.267  (n=16)

## ecom  (queries 1, 6, 8)

| level (overlap) | C1 | C2R1 | C4 | skill benefit (C2R1−C1), p |
|---|---|---|---|---|
| L0 (o=0) | 0.29 | 0.40 | 0.40 | +0.11, p=0.58 |
| L1 (o=0) | 0.29 | 0.40 | 0.40 | +0.11, p=0.57 |
| L2 (o=0.333333) | 0.29 | 0.29 | 0.29 | +0.00, p=1.00 |
| L3 (o=1) | 0.36 | 0.40 | 0.42 | +0.04, p=0.80 |

benefit~overlap slope (query-level) = -0.065  CI[-0.193,+0.046]  p=0.350  (n=24)

## POOLED (note+ecom)

benefit~overlap slope = -0.061  CI[-0.140,+0.014]  p=0.162  n=40 points; zero-crossing o=1.51

Primary paired contrast (benefit low-overlap L0/L1 vs high-overlap L3, by query, n=5 queries):
  low-overlap benefit = +0.098, high-overlap = +0.042, DROP = +0.056 CI[-0.087,+0.223], p=0.752

per-query low vs high:
  note_q2: low=+0.17  high=+0.00  drop=+0.17
  note_q7: low=-0.01  high=+0.04  drop=-0.05
  ecom_q1: low=+0.33  high=+0.00  drop=+0.33
  ecom_q6: low=+0.00  high=+0.17  drop=-0.17
  ecom_q8: low=+0.00  high=+0.00  drop=+0.00