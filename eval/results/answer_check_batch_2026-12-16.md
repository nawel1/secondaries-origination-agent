# Check of the analyst notes

Runs of data/runs_batch_nopressure.db with a ranking. Errors are certain. The rest is to be read: it can be right.

One run per mandate: a difference of one answer or one finding between two reports is within noise.
A figure passes when it is in the data given to the model, even if it is quoted under the wrong label: a NAV quoted as distributions would pass.

| Runs | Answers | Figures | Citations | Errors | Answers with an error | To read |
|---|---|---|---|---|---|---|
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | 17 | 629 | 112 | 1 | 1 | 3 |

## Errors

### Figure not in the data (0)

No fund, allocation or criterion given to the model has it.


### Percentage not in the data (0)

Calculated by the model.


### Date not in the data (0)


### Citation of another fund (1)

That page is not the source of a fund named in the passage.

| Runs | Mandate | Found | Sentence |
|---|---|---|---|
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | Secondaries funds | operf_pe_2026Q2.pdf p.3 | - **OPERF context:** OPERF holds Co-investment Partnership I and II, not Evergreen Park (operf_pe_2026Q2.pdf, p. 3). |

### Allocation cited to a report (0)

The fund reports do not give the allocation.


### Internal field name (0)


## To read

### Figure of another fund (0)

It exists, but for a fund not named in the passage.


### Comparison or group statement (0)

Oldest, largest, a range of ages, the strength of a signal.


### Decision of the LP (3)

Fine when the sentence denies it.

| Runs | Mandate | Found | Sentence |
|---|---|---|---|
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | Co-investment vehicles in North America | chose | It doesn't mean OPERF chose not to reinvest. |
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | Energy funds in the US, at least 5 years | chose | It doesn't mean the LP chose not to reinvest. |
| claude-sonnet-5-5, agent_v6 (OPERF + WSIB) | Secondaries funds | declined | It doesn't show that WSIB declined to invest again, because the reports don't say that. |
