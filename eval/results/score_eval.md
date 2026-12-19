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

Same test with one weight per manager (11 managers: a manager selling several funds counts once): p-value < 0.0001.

## Signal ablation

The same candidates ranked by each signal alone and by simpler rules. Percentile of the sold funds, lower is better.

| Ranking | Mean | Median |
|---|---|---|
| Full score | 26% | 17% |
| No successor only | 28% | 17% |
| Age only | 35% | 37% |
| NAV only | 36% | 31% |
| Oldest first | 38% | 37% |

## What this evaluation cannot show

- Anything constant for one LP at one date, such as its private equity allocation: every ranking here is within one report date of one LP. This is why the allocation was removed from the score on 2026-12-16.
- The order between two LPs (the merged "All" view): no sale is observed across LPs.
- WSIB positions: WSIB reports do not mark sold funds.
- The size of the score: only the order within a date is tested, not whether 0.7 means a likelier sale than 0.5 in another report.
- Precision beyond the sample: 17 sold funds at 4 of the 5 sale dates, from 11 managers. The p-values say the score beats chance; they do not measure how much better it is.

## Score constants

The score constants (weights 0.5 and 0.5, age signal from 5 to 12 years, NAV of at least $1M) were fixed in commit cc2d0de on 2026-12-04, a week before this evaluation existed (commit aec5e7b, 2026-12-11), and were not changed after it. One rule was refined the same day, 45 minutes before the evaluation was committed: a successor must have the same vehicle type (commit 8a4e94f). Git cannot show whether that rule was written with the evaluation in view.
