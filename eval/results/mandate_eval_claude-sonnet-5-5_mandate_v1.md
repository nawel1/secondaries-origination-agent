# Mandate parsing evaluation: claude-sonnet-5-5, prompt mandate_v1

One run per case: a difference of one case between two reports is within noise.
Costs are indicative: token counts at the list prices of the time of the run.

| # | Mandate | Result |
|---|---|---|
| 1 | Buyout funds, vintage 2014 to 2018, NAV above $100M | pass |
| 2 | Asian funds of any strategy with at least $20M of NAV | pass |
| 3 | European healthcare buyout funds | pass |
| 4 | Latin American funds | pass |
| 5 | Credit funds of vintage 2023 or later with NAV above $500M | pass |
| 6 | Tail-end positions: funds older than 10 years | pass |
| 7 | Venture or growth funds younger than 8 years, NAV between $50M and $1.5bn | pass |
| 8 | Co-investment vehicles in North America | pass |
| 9 | Fund-of-funds positions, any region | pass |
| 10 | Funds managed by KKR or Apollo | pass |
| 11 | Global buyout funds from the 2010s with a discount of at least 20% to NAV | pass |
| 12 | Energy funds in the US, at least 5 years old | pass |
| 13 | Anything with NAV over $250 million | pass |
| 14 | Secondaries funds | pass |
| 15 | Mid-life buyout funds, between 5 and 9 years old, excluding Asia | regions: expected [], got [europe, global, north_america, other]; unsupported_criteria: expected [asia], got [] |
| 16 | Any strategy except venture, NAV above $30M | strategies: expected [], got [buyout, credit, growth, other]; unsupported_criteria: expected [venture], got [] |
| 17 | Funds outside North America, vintage 2015 or later | regions: expected [], got [asia, europe, other]; unsupported_criteria: expected [north america], got [] |
| 18 | Non-credit buyout or growth funds in Europe | unsupported_criteria: expected [credit], got [] |

## Per-field accuracy

A mandate that failed to parse counts as wrong on every field.

| Field | Correct |
|---|---|
| vintage_min | 18/18 |
| vintage_max | 18/18 |
| age_min_years | 18/18 |
| age_max_years | 18/18 |
| nav_min_musd | 18/18 |
| nav_max_musd | 18/18 |
| strategies | 17/18 |
| vehicle_types | 18/18 |
| regions | 16/18 |
| unsupported_criteria | 14/18 |

## Added criteria (filled although the mandate did not ask)

- #15: regions
- #16: strategies
- #17: regions

## Summary

- Mandates fully correct: 14/18
- Parse errors: 0
- Added criteria: 3
- Tokens: 33214 in / 2627 out
- Total cost: $0.0927
- Latency p50 / p95: 1.32 s / 3.29 s
