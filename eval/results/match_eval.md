# WSIB -> OPERF fund matching evaluation

Hand labels vs match_v1 (claude-sonnet-5-5) and the code, before any manual correction. Code only: the funds left to Claude count as not matched. Claude only: every fund is sent with all the OPERF funds of the same manager, whatever their number or date.

## First sheet (rules known to the author of the code)

40 funds (0 unsure, left out), 20 held by OPERF. The right fund is among the candidates for 20/20 (100%). In production the code decides 37 of them and Claude 3.

### All (40 funds)

| | Code only | Claude only | Code + Claude |
|---|---|---|---|
| Precision (matches that are right) | 17/17 (100%) | 20/20 (100%) | 19/19 (100%) |
| Recall (held funds that are found) | 17/20 (85%) | 20/20 (100%) | 19/20 (95%) |
| Matched to another fund | 0 | 0 | 0 |
| Matched, but OPERF does not hold it | 0 | 0 | 0 |
| Match type, when the fund is right | 17/17 (100%) | 20/20 (100%) | 19/19 (100%) |

### random (28 funds)

| | Code only | Claude only | Code + Claude |
|---|---|---|---|
| Precision (matches that are right) | 10/10 (100%) | 12/12 (100%) | 11/11 (100%) |
| Recall (held funds that are found) | 10/12 (83%) | 12/12 (100%) | 11/12 (92%) |
| Matched to another fund | 0 | 0 | 0 |
| Matched, but OPERF does not hold it | 0 | 0 | 0 |
| Match type, when the fund is right | 10/10 (100%) | 12/12 (100%) | 11/11 (100%) |

### hard (12 funds)

| | Code only | Claude only | Code + Claude |
|---|---|---|---|
| Precision (matches that are right) | 7/7 (100%) | 8/8 (100%) | 8/8 (100%) |
| Recall (held funds that are found) | 7/8 (88%) | 8/8 (100%) | 8/8 (100%) |
| Matched to another fund | 0 | 0 | 0 |
| Matched, but OPERF does not hold it | 0 | 0 | 0 |
| Match type, when the fund is right | 7/7 (100%) | 8/8 (100%) | 8/8 (100%) |

### Errors

| Method | Fund | Label | Answer |
|---|---|---|---|
| Code only | Apax Europe VII-A, L.P. | apax europe vii parallel_vehicle | none (left to Claude) |
| Code only | Apax VIII | apax viii usd parallel_vehicle | none (left to Claude) |
| Code only | HarbourVest International PEP II - Partnership Fund, L.P. | harbourvest international pep ii same | none (left to Claude) |
| Code + Claude | HarbourVest International PEP II - Partnership Fund, L.P. | harbourvest international pep ii same | none |

## Held-out sheet (blind)

20 funds (0 unsure, left out), 6 held by OPERF. The right fund is among the candidates for 6/6 (100%). In production the code decides 20 of them and Claude 0.

### All (20 funds)

| | Code only | Claude only | Code + Claude |
|---|---|---|---|
| Precision (matches that are right) | 6/6 (100%) | 6/6 (100%) | 6/6 (100%) |
| Recall (held funds that are found) | 6/6 (100%) | 6/6 (100%) | 6/6 (100%) |
| Matched to another fund | 0 | 0 | 0 |
| Matched, but OPERF does not hold it | 0 | 0 | 0 |
| Match type, when the fund is right | 6/6 (100%) | 6/6 (100%) | 6/6 (100%) |

### Errors

none
