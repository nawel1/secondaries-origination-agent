# Check of the analyst notes

Runs of data/runs_heldout_agent_v6.db with a ranking. Errors are certain. The rest is to be read: it can be right.

One run per mandate: a difference of one answer or one finding between two reports is within noise.
A figure passes when it is in the data given to the model, even if it is quoted under the wrong label: a NAV quoted as distributions would pass.

| Runs | Answers | Figures | Citations | Errors | Answers with an error | To read |
|---|---|---|---|---|---|---|
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | 2 | 91 | 18 | 0 | 0 | 3 |

## Errors

### Figure not in the data (0)

No fund, allocation or criterion given to the model has it.


### Percentage not in the data (0)

Calculated by the model.


### Date not in the data (0)


### Citation of another fund (0)

That page is not the source of a fund named in the passage.


### Allocation cited to a report (0)

The fund reports do not give the allocation.


### Internal field name (0)


## To read

### Figure of another fund (3)

It exists, but for a fund not named in the passage.

| Runs | Mandate | Found | Sentence |
|---|---|---|---|
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | Looking for mature funds, 2013 vintage o | 3 | **Ranks 1–3 (OPERF, same score).** Each position is scored on OPERF's own portfolio. |
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | Looking for mature funds, 2013 vintage o | 4 | **Ranks 4–8 (WSIB, same score).** Each position is scored on WSIB's portfolio. |
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | Looking for mature funds, 2013 vintage o | 8 | **Ranks 4–8 (WSIB, same score).** Each position is scored on WSIB's portfolio. |

### Comparison or group statement (0)

Oldest, largest, a range of ages, the strength of a signal.


### Decision of the LP (0)

Fine when the sentence denies it.

