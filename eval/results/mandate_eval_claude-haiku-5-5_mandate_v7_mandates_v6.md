# Mandate parsing evaluation: claude-haiku-5-5, prompt mandate_v7

One run per case: a difference of one case between two reports is within noise.
Costs are indicative: token counts at the list prices of the time of the run.

| # | Mandate | Result |
|---|---|---|
| 1 | Who holds Cinven VI, and would they sell? | pass |
| 2 | Looking for Rhone V or Silver Lake IV | pass |
| 3 | KKR North America XI positions above $50M NAV | pass |
| 4 | Francisco Partners funds, plus Vista Foundation III | pass |
| 5 | All KKR Asian funds | include_funds: expected [KKR Asian], got [All KKR Asian funds] |
| 6 | Blackstone buyout funds | pass |
| 7 | Funds of General Atlantic | pass |
| 8 | NOAL | include_managers: expected [], got [NOAL]; include_funds: expected [NOAL], got [] |
| 9 | Buyout funds, but not KKR Asian Fund III | pass |
| 10 | The latest TPG fund | pass |
| 11 | Any exposure to BCP VII? | pass |
| 12 | Buyout funds with a TVPI above 2x, nothing from Apollo | pass |

## Per-field accuracy

A mandate that failed to parse counts as wrong on every field.

| Field | Correct |
|---|---|
| vintage_min | 12/12 |
| vintage_max | 12/12 |
| age_min_years | 12/12 |
| age_max_years | 12/12 |
| nav_min_musd | 12/12 |
| nav_max_musd | 12/12 |
| tvpi_min | 12/12 |
| tvpi_max | 12/12 |
| strategies | 12/12 |
| vehicle_types | 12/12 |
| regions | 12/12 |
| exclude_strategies | 12/12 |
| exclude_vehicle_types | 12/12 |
| exclude_regions | 12/12 |
| include_managers | 11/12 |
| exclude_managers | 12/12 |
| include_funds | 10/12 |
| unsupported_criteria | 12/12 |

## Added criteria (filled although the mandate did not ask)

- #8: include_managers

## Summary

- Mandates fully correct: 10/12
- Parse errors: 0
- Added criteria: 1
- Tokens: 47724 in / 3684 out
- Total cost: $0.0066
- Latency p50 / p95: 1.61 s / 2.78 s
