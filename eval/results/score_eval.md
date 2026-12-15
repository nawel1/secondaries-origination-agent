# Sale score evaluation on real secondary sales

For each sale date D, candidates are ranked at the previous report P (same candidate rule as the score). Percentile 0% = top of the list, random = 50% expected. Ties in the score are broken by NAV (larger first).

## Sold at 2021-06-30 (ranked at 2021-03-31)

186 candidates, 0 sold candidates.

Sold but not candidates at P (not counted):
- Warburg Pincus Private Equity X: NAV 0.0 < 1.0

## Sold at 2021-12-31 (ranked at 2021-09-30)

197 candidates, 5 sold candidates.

| Fund | Score | Score rank | Score pct | Oldest-first rank | Oldest-first pct |
|---|---|---|---|---|---|
| New Mountain Partners III | 1.00 | 3 | 1% | 21 | 10% |
| The Baring Asia Private Equity Fund VI, L.P. | 0.57 | 28 | 14% | 94 | 47% |
| The Baring Asia Private Equity Fund V | 0.43 | 61 | 31% | 36 | 18% |
| Tailwind Capital Partners II | 0.21 | 88 | 44% | 76 | 38% |
| Tailwind Capital Partners III | 0.00 | 141 | 71% | 132 | 67% |

## Sold at 2022-09-30 (ranked at 2022-06-30)

203 candidates, 3 sold candidates.

| Fund | Score | Score rank | Score pct | Oldest-first rank | Oldest-first pct |
|---|---|---|---|---|---|
| Providence Equity Partners VII | 0.86 | 21 | 10% | 61 | 30% |
| Nordic Capital VIII | 0.79 | 23 | 11% | 75 | 37% |
| Apollo Investment Fund VIII | 0.29 | 87 | 43% | 67 | 33% |

## Sold at 2024-09-30 (ranked at 2024-06-30)

207 candidates, 2 sold candidates.

| Fund | Score | Score rank | Score pct | Oldest-first rank | Oldest-first pct |
|---|---|---|---|---|---|
| Apollo Investment Fund IX | 0.57 | 36 | 17% | 114 | 55% |
| Thoma Bravo Fund XIV | 0.00 | 146 | 70% | 168 | 81% |

## Sold at 2025-06-30 (ranked at 2025-03-31)

216 candidates, 7 sold candidates.

| Fund | Score | Score rank | Score pct | Oldest-first rank | Oldest-first pct |
|---|---|---|---|---|---|
| EnCap Energy Capital Fund XI | 0.79 | 22 | 10% | 81 | 37% |
| Apax IX | 0.79 | 23 | 10% | 82 | 38% |
| GI Partners Fund V | 0.71 | 26 | 12% | 94 | 43% |
| Green Equity Investors VII | 0.71 | 30 | 13% | 101 | 47% |
| Green Equity Investors VI | 0.50 | 47 | 21% | 25 | 11% |
| GI Partners Fund IV | 0.50 | 52 | 24% | 46 | 21% |
| Encap Energy Capital Fund X | 0.36 | 101 | 47% | 72 | 33% |

## Summary

5 decisions, 17 sold candidates (1 other sales excluded). Mean / median percentile: score 26% / 17%, oldest-first 38% / 37%, random 50% / 50%. Permutation p-value (score, 10000 shuffles within each date): 0.0002.
