# Mandate parsing evaluation: claude-sonnet-5-5, prompt mandate_v7

One run per case: a difference of one case between two reports is within noise.
Costs are indicative: token counts at the list prices of the time of the run.

| # | Mandate | Result |
|---|---|---|
| 1 | We buy buyout and growth positions globally, but our committee won't take any Asia exposure and we don't do venture. What could we look at? | pass |
| 2 | Looking for mature funds, 2013 vintage or earlier, where each position still has more than $15M of NAV. Strategy and region are open. | pass |
| 3 | We know Affinity Equity Partners well and would like to add exposure to their funds through secondaries. Which positions might come to market? | pass |
| 4 | We are interested in Rhône Capital funds. Show us where the LPs hold them and which positions look most likely to trade. | pass |
| 5 | Anything tail-end we could pick up? | pass |
| 6 | Buyout funds worldwide, NAV above $50M | pass |
| 7 | Global funds only, vintage 2012 or later | pass |
| 8 | Positions in any region, managed by Rhone | pass |
| 9 | Growth funds, but nothing from TPG or Warburg Pincus | pass |
| 10 | KKR funds, excluding Asia | pass |
| 11 | Oak funds, 10 years or older | pass |
| 12 | Buyout funds with a TVPI above 1.5x | pass |
| 13 | Funds held at a multiple between 1.2x and 2x | pass |
| 14 | Positions below 1.0x TVPI, except Carlyle | pass |
| 15 | KKR North America Fund XI | pass |
| 16 | Venture funds with a net IRR above 15% | pass |
| 17 | Buyout funds, no first-time managers | pass |

## Per-field accuracy

A mandate that failed to parse counts as wrong on every field.

| Field | Correct |
|---|---|
| vintage_min | 17/17 |
| vintage_max | 17/17 |
| age_min_years | 17/17 |
| age_max_years | 17/17 |
| nav_min_musd | 17/17 |
| nav_max_musd | 17/17 |
| tvpi_min | 17/17 |
| tvpi_max | 17/17 |
| strategies | 17/17 |
| vehicle_types | 17/17 |
| regions | 17/17 |
| exclude_strategies | 17/17 |
| exclude_vehicle_types | 17/17 |
| exclude_regions | 17/17 |
| include_managers | 17/17 |
| exclude_managers | 17/17 |
| include_funds | 17/17 |
| unsupported_criteria | 17/17 |

## Added criteria (filled although the mandate did not ask)

none

## Summary

- Mandates fully correct: 17/17
- Parse errors: 0
- Added criteria: 0
- Tokens: 67738 in / 3591 out
- Total cost: $0.1714
- Latency p50 / p95: 1.72 s / 3.05 s
