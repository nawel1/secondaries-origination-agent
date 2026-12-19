# Check of the analyst notes

Runs of data/runs_batch_agent_v7.db with a ranking. Errors are certain. The rest is to be read: it can be right.

One run per mandate: a difference of one answer or one finding between two reports is within noise.
A figure passes when it is in the data given to the model, even if it is quoted under the wrong label: a NAV quoted as distributions would pass.

| Runs | Answers | Figures | Citations | Errors | Answers with an error | To read |
|---|---|---|---|---|---|---|
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | 17 | 685 | 122 | 0 | 0 | 11 |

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
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Global buyout funds from the 2010s with  | 5 | **5. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Any strategy except venture, NAV above $ | 1 | **Shared reasons.** Ranks 1 to 3 are OPERF positions with the same score. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Any strategy except venture, NAV above $ | 3 | **Shared reasons.** Ranks 1 to 3 are OPERF positions with the same score. |

### Comparison or group statement (0)

Oldest, largest, a range of ages, the strength of a signal.


### Decision of the LP (8)

Fine when the sentence denies it.

| Runs | Mandate | Found | Sentence |
|---|---|---|---|
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Buyout funds, vintage 2014 to 2018, NAV  | chose | It does not mean the LP chose not to reinvest. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Asian funds of any strategy with at leas | chose | It does not mean the LP chose not to reinvest. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | European healthcare buyout funds | chose | It doesn't say the LP chose not to reinvest. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Venture or growth funds younger than 8 y | chose | The reports don't say whether the LP chose not to invest again. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Fund-of-funds positions, any region | chose | It does not say the LP chose not to reinvest. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Secondaries funds | re-up | The score is 0.0 because both the age signal and the signal for no re-up in a later fund are 0.0. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Mid-life buyout funds, between 5 and 9 y | chose | It does not say the LP chose not to reinvest. |
| claude-sonnet-5-5, agent_v7 (OPERF + WSIB) | Any strategy except venture, NAV above $ | chose | The report doesn't say OPERF chose not to reinvest. |
