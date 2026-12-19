# Mandate parsing evaluation: claude-sonnet-5-5, prompt mandate_v7

One run per case: a difference of one case between two reports is within noise.
Costs are indicative: token counts at the list prices of the time of the run.

| # | Mandate | Result |
|---|---|---|
| 1 | Hellman & Friedman Capital Partners VII, L.P fund | pass |
| 2 | BC European Capital VII  and TowerBrook Investors VI | pass |
| 3 | is there any Mayfield fund started in 2025? | pass |
| 4 | I'm looking for venture funds, but I don't want anything managed by OVP Venture Partners | pass |
| 5 | give me funds with TVPI above 2.5 | pass |
| 6 | i wanna know all funds that do not operate in north america | pass |
| 7 | return funds that are not older than 5 years | pass |
| 8 | return funds that operates in asia but not in healthcare | pass |
| 9 | returns funds that have co investement vehicle | pass |
| 10 | which fund in taiwan | regions: expected [], got [asia] |

## Per-field accuracy

A mandate that failed to parse counts as wrong on every field.

| Field | Correct |
|---|---|
| vintage_min | 10/10 |
| vintage_max | 10/10 |
| age_min_years | 10/10 |
| age_max_years | 10/10 |
| nav_min_musd | 10/10 |
| nav_max_musd | 10/10 |
| tvpi_min | 10/10 |
| tvpi_max | 10/10 |
| strategies | 10/10 |
| vehicle_types | 10/10 |
| regions | 9/10 |
| exclude_strategies | 10/10 |
| exclude_vehicle_types | 10/10 |
| exclude_regions | 10/10 |
| include_managers | 10/10 |
| exclude_managers | 10/10 |
| include_funds | 10/10 |
| unsupported_criteria | 10/10 |

## Added criteria (filled although the mandate did not ask)

- #10: regions

## Summary

- Mandates fully correct: 9/10
- Parse errors: 0
- Added criteria: 1
- Tokens: 39799 in / 2218 out
- Total cost: $0.1018
- Latency p50 / p95: 1.97 s / 4.37 s
