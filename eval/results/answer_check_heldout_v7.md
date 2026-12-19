# Check of the analyst notes

Runs of data/runs_heldout_v7.db with a ranking. Errors are certain. The rest is to be read: it can be right.

One run per mandate: a difference of one answer or one finding between two reports is within noise.
A figure passes when it is in the data given to the model, even if it is quoted under the wrong label: a NAV quoted as distributions would pass.

| Runs | Answers | Figures | Citations | Errors | Answers with an error | To read |
|---|---|---|---|---|---|---|
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | 4 | 108 | 20 | 1 | 1 | 0 |

## Errors

### Figure not in the data (1)

No fund, allocation or criterion given to the model has it.

| Runs | Mandate | Found | Sentence |
|---|---|---|---|
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | BC European Capital VII  and TowerBrook  | 0.4 | - **Later funds:** WSIB holds TowerBrook Investors VII, first invested in 2026, with NAV of -$0.4M (p. 4). |

### Percentage not in the data (0)

Calculated by the model.


### Date not in the data (0)


### Citation of another fund (0)

That page is not the source of a fund named in the passage.


### Allocation cited to a report (0)

The fund reports do not give the allocation.


### Internal field name (0)


## To read

### Figure of another fund (0)

It exists, but for a fund not named in the passage.


### Comparison or group statement (0)

Oldest, largest, a range of ages, the strength of a signal.


### Decision of the LP (0)

Fine when the sentence denies it.

