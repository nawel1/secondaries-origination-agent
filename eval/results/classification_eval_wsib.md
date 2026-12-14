# Fund classification evaluation: funds only WSIB holds

Hand labels vs raw model output (fund_profiles__classify_v4__claude-sonnet-5-5.json), before any manual correction.

## Blind check

OK: no labelled fund is in the corrections file.

## Accuracy per field (20 labelled funds, unsure rows excluded)

A field labelled '?' is excluded for that fund and counted as unknown.

| Field | Correct | Unknown ('?') |
|---|---|---|
| strategy | 19/20 (95%) | 0 |
| vehicle_type | 19/19 (100%) | 1 |
| region | 18/20 (90%) | 0 |
| is_evergreen | 20/20 (100%) | 0 |

## Accuracy by model confidence

Fully correct: every field with a known label matches.

| Confidence | Funds | Fields correct | Funds fully correct |
|---|---|---|---|
| high | 14 | 56/56 (100%) | 14/14 (100%) |
| medium | 6 | 20/23 (87%) | 3/6 (50%) |
| low | 0 | n/a | n/a |

## Disagreements

| Fund | Field | Label | Model | Confidence | Note |
|---|---|---|---|---|---|
| BGH Capital Fund II | region | asia | other | medium | Mid-market buyout fund in Australia and New Zealand; Oceania labelled asia (Asia-Pacific), as usual in private equity. |
| Silver Lake Partners VII, L.P. | region | north_america | global | medium |  |
| TPG Rise Climate II, L.P. | strategy | growth | buyout | medium | Main fund of TPG's climate platform (power, transport, industrials, services), with a Global South initiative. Mixes growth and control deals. |

## Unsure labels (0, not counted)

none
