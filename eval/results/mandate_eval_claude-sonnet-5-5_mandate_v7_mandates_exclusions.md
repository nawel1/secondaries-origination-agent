# Mandate parsing evaluation: claude-sonnet-5-5, prompt mandate_v7

One run per case: a difference of one case between two reports is within noise.
Costs are indicative: token counts at the list prices of the time of the run.

| # | Mandate | Result |
|---|---|---|
| 1 | Buyout funds excluding China | pass |
| 2 | Venture funds, no Latin America | pass |
| 3 | Growth funds, excluding global and Asian funds | pass |
| 4 | Anything but venture and credit | pass |
| 5 | Buyout funds in Africa | pass |

## Per-field accuracy

A mandate that failed to parse counts as wrong on every field.

| Field | Correct |
|---|---|
| vintage_min | 5/5 |
| vintage_max | 5/5 |
| age_min_years | 5/5 |
| age_max_years | 5/5 |
| nav_min_musd | 5/5 |
| nav_max_musd | 5/5 |
| tvpi_min | 5/5 |
| tvpi_max | 5/5 |
| strategies | 5/5 |
| vehicle_types | 5/5 |
| regions | 5/5 |
| exclude_strategies | 5/5 |
| exclude_vehicle_types | 5/5 |
| exclude_regions | 5/5 |
| include_managers | 5/5 |
| exclude_managers | 5/5 |
| include_funds | 5/5 |
| unsupported_criteria | 5/5 |

## Added criteria (filled although the mandate did not ask)

none

## Summary

- Mandates fully correct: 5/5
- Parse errors: 0
- Added criteria: 0
- Tokens: 19871 in / 929 out
- Total cost: $0.0490
- Latency p50 / p95: 1.78 s / 2.27 s
