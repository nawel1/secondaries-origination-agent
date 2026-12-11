# Fund classification evaluation

Hand labels vs raw model output (fund_profiles__classify_v2__claude-sonnet-5-5.json), before any manual correction.

## Blind check

These labelled funds are in the corrections file, so their labels may not be blind:
- kkr north america fund xi
- kkr millennium fund
- sherpa healthcare fund i
- tpg healthcare partners
- tpg healthcare partners ii

## Accuracy per field (40 labelled funds, unsure rows excluded)

A field labelled '?' is excluded for that fund and counted as unknown.

| Field | Correct | Unknown ('?') |
|---|---|---|
| strategy | 38/40 (95%) | 0 |
| vehicle_type | 38/40 (95%) | 0 |
| region | 32/36 (89%) | 4 |

## Accuracy by model confidence

Fully correct: every field with a known label matches.

| Confidence | Funds | Fields correct | Funds fully correct |
|---|---|---|---|
| high | 25 | 73/73 (100%) | 25/25 (100%) |
| medium | 15 | 35/43 (81%) | 8/15 (53%) |
| low | 0 | n/a | n/a |

## Disagreements

| Fund | Field | Label | Model | Confidence | Note |
|---|---|---|---|---|---|
| HarbourVest Partners VI - Partnership Fund | region | north_america | global | medium | HarbourVest US fund-of-funds program, diversified (buyout and venture) |
| Essex Woodlands Health Ventures Fund VIII | strategy | growth | venture | medium | US healthcare firm, mostly growth equity (2009 release); region unclear, London office, no allocation data |
| Sherpa Healthcare Fund I | strategy | venture | growth | medium | China-based early-stage healthcare investor (same manager as the co-investment fund) |
| Sherpa Healthcare Fund I | region | asia | north_america | medium | China-based early-stage healthcare investor (same manager as the co-investment fund) |
| Francisco Partners Agility II | region | north_america | global | medium | FP mid-market fund (smaller tech deals), same PE strategy as FP VI; mostly buyouts, some growth equity |
| TPG Healthcare Partners | vehicle_type | co_investment | direct | medium | Healthcare sidecar investing alongside TPG Partners VIII (2019 close); US healthcare companies |
| First Reserve Fund IX | region | north_america | global | medium | Energy private equity flagship fund (energy -> other) |
| TPG Healthcare Partners II | vehicle_type | co_investment | direct | medium | Successor of THP I, raised alongside TPG Partners IX; same healthcare sidecar structure (inferred from THP I) |

## Unsure labels (0, not counted)

none
