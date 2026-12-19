# Cost and latency

Restored from git history (commit 59a49d9). It covers the three agent_v6 batches of 2026-12-14 in data/runs_batch_agent_v6.db: the 18 mandates of data/eval/mandates.jsonl with Haiku on both LPs, Sonnet on both LPs and Sonnet on OPERF only. It predates the score change of 2026-12-16 (allocation pressure removed from the score); cost_latency.md covers the runs after it.

Costs are indicative: token counts at the list prices of the time of the run.

## Agent runs (data/runs_batch_agent_v6.db)

Latency and cost per run are over all runs, failed ones included. Cost per successful run = total cost of all runs / number of ok runs. n/a: no price for the model.

### claude-haiku-5-5, agent_v6 (OPERF + WSIB)

- Runs: 18 (ok 17, max_steps 0, error 0, no_criteria 1)
- Latency p50 / p95: 15.1 s / 21.2 s (n=18)
- Cost per run mean / p50 / p95: $0.0031 / $0.0034 / $0.0042 (n=18)
- Cost per successful run: $0.0033 (17 ok of 18)
- Mean tokens: 15774 in / 3019 out
- Mean model calls / tool calls: 1.8 / 3.3

### claude-sonnet-5-5, agent_v6 (OPERF + WSIB)

- Runs: 18 (ok 17, max_steps 0, error 0, no_criteria 1)
- Latency p50 / p95: 16.9 s / 20.4 s (n=18)
- Cost per run mean / p50 / p95: $0.0531 / $0.0599 / $0.0692 (n=18)
- Cost per successful run: $0.0562 (17 ok of 18)
- Mean tokens: 16068 in / 2092 out
- Mean model calls / tool calls: 1.8 / 4.0

### claude-sonnet-5-5, agent_v6 (OPERF)

- Runs: 18 (ok 17, max_steps 0, error 0, no_criteria 1)
- Latency p50 / p95: 13.6 s / 17.4 s (n=18)
- Cost per run mean / p50 / p95: $0.0438 / $0.0516 / $0.0575 (n=18)
- Cost per successful run: $0.0464 (17 ok of 18)
- Mean tokens: 13781 in / 1628 out
- Mean model calls / tool calls: 1.7 / 3.7

## Extraction (data/portfolio.db, extraction_runs)

WSIB reports are parsed by code (src/wsib.py): no model cost.

Columns not recorded: cost_usd, duration_s.
Cost is computed from the token counts at the current prices.

| Report | Model | Prompt | Input tokens | Output tokens | Cost | Duration |
|---|---|---|---|---|---|---|
| operf_pe_2021Q1.pdf | claude-sonnet-5-5 | extract_v1 | 39985 | 44528 | $0.5252 | n/a |
| operf_pe_2021Q2.pdf | claude-sonnet-5-5 | extract_v1 | 40180 | 44289 | $0.5232 | n/a |
| operf_pe_2021Q3.pdf | claude-sonnet-5-5 | extract_v1 | 43209 | 47873 | $0.5651 | n/a |
| operf_pe_2021Q4.pdf | claude-sonnet-5-5 | extract_v1 | 43382 | 47357 | $0.5603 | n/a |
| operf_pe_2022Q1.pdf | claude-sonnet-5-5 | extract_v1 | 40898 | 50559 | $0.5874 | n/a |
| operf_pe_2022Q2.pdf | claude-sonnet-5-5 | extract_v1 | 41144 | 48765 | $0.5699 | n/a |
| operf_pe_2022Q3.pdf | claude-sonnet-5-5 | extract_v1 | 43982 | 48332 | $0.5713 | n/a |
| operf_pe_2022Q4.pdf | claude-sonnet-5-5 | extract_v1 | 44173 | 49615 | $0.5845 | n/a |
| operf_pe_2023Q1.pdf | claude-sonnet-5-5 | extract_v1 | 44408 | 49989 | $0.5887 | n/a |
| operf_pe_2023Q2.pdf | claude-sonnet-5-5 | extract_v1 | 41849 | 52695 | $0.6106 | n/a |
| operf_pe_2023Q3.pdf | claude-sonnet-5-5 | extract_v1 | 44850 | 51415 | $0.6038 | n/a |
| operf_pe_2023Q4.pdf | claude-sonnet-5-5 | extract_v1 | 45049 | 50674 | $0.5968 | n/a |
| operf_pe_2024Q1.pdf | claude-sonnet-5-5 | extract_v1 | 45057 | 55948 | $0.6496 | n/a |
| operf_pe_2024Q2.pdf | claude-sonnet-5-5 | extract_v1 | 45140 | 53877 | $0.6290 | n/a |
| operf_pe_2024Q3.pdf | claude-sonnet-5-5 | extract_v1 | 45227 | 53680 | $0.6273 | n/a |
| operf_pe_2024Q4.pdf | claude-sonnet-5-5 | extract_v1 | 45320 | 52148 | $0.6121 | n/a |
| operf_pe_2025Q1.pdf | claude-sonnet-5-5 | extract_v1 | 45320 | 52431 | $0.6149 | n/a |
| operf_pe_2025Q2.pdf | claude-sonnet-5-5 | extract_v1 | 45355 | 52363 | $0.6143 | n/a |
| operf_pe_2025Q3.pdf | claude-sonnet-5-5 | extract_v1 | 45399 | 56247 | $0.6533 | n/a |
| operf_pe_2025Q4.pdf | claude-sonnet-5-5 | extract_v1 | 45579 | 51612 | $0.6073 | n/a |
| operf_pe_2026Q1.pdf | claude-sonnet-5-5 | extract_v1 | 45664 | 52779 | $0.6191 | n/a |
| operf_pe_2026Q2.pdf | claude-sonnet-5-5 | extract_v1 | 45714 | 53481 | $0.6262 | n/a |
| **Total (22 rows)** | | | 966884 | 1120657 | $13.1403 | n/a |
