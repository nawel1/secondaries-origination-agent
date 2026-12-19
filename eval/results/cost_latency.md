# Cost and latency

Costs are indicative: token counts at the list prices in src/agent.py, as of 2026-12-19 (https://platform.claude.com/docs/en/about-claude/pricing).

## Agent runs (data/runs_batch_agent_v7.db)

Latency and cost per run are over all runs, failed ones included. Cost per successful run = total cost of all runs / number of ok runs. n/a: no price for the model.

### claude-sonnet-5-5, agent_v7 (OPERF + WSIB)

- Runs: 18 (ok 18, max_steps 0, error 0, no_criteria 0)
- Latency p50 / p95: 19.1 s / 22.2 s (n=18)
- Cost per run mean / p50 / p95: $0.0600 / $0.0622 / $0.0814 (n=18)
- Cost per successful run: $0.0600 (18 ok of 18)
- Mean tokens: 18861 in / 2230 out
- Mean model calls / tool calls: 1.9 / 4.4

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
