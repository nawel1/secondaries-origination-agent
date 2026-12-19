# Evaluation data

## extraction_labels.csv

Blind labels for `eval/extraction_eval.py`, written by `eval/make_extraction_sheet.py`
(the script refuses to overwrite an existing file). Each row is located by
`source_file`, `page` and `row_position` (1 = first fund row of the page); `sample` is
`random` or `hard`, and `rule` names the hard case.

Random sample: 40 rows, seed 0, stratified: one row per report (22), then 18 drawn
uniformly over the remaining rows. Hard rows are selected by rule on the PDF text and
never overlap the random rows.

Labelling rules:

- Find the row by report file, page and row position (1 = first fund row of the page).
- fund_name: copy the name as printed, without the "*" or "#" marker in front and
  without a stray footnote marker after it (e.g. the "1" in "Fund VI, L.P. 1").
- vintage: the year in the vintage column. sold: y if the row starts with "*", else n.
- Amounts (millions of USD) as printed: "$1,234.5", "1234.5", "($0.8)" or "-0.8".
  Parentheses mean negative.
- tvpi and irr as printed, with or without "x" / "%": "1.23x", "-2.8%".
  "NM" or "n.m." -> write nm. A single "n.m." with no TVPI means nm in both tvpi and irr.
- Leave a whole row empty to skip it; a partly filled row is an error.

## match_labels.csv

Blind labels for the WSIB -> OPERF fund matching, written by `eval/make_match_sheet.py`
(it refuses to overwrite an existing file) before the matching code was written. 40 WSIB
funds of the Q2 2026 report, seed 0:

- `random_shared` (20): the first word of the name is also the first word of an OPERF fund or
  manager name;
- `random_other` (8): it is not;
- `hard` (12): two per rule. vehicle_letter ("VII-B"), ordinal_word ("Sixth Fund"), extra_row
  (secondary purchase, second commitment), no_number, abbreviation ("HIPEP", "OCM"), no_date.

An exploratory name comparison had been run to plan the matching: the funds discussed from it
are left out (NOT_BLIND in the script).
`match_operf_funds.csv` lists the 455 OPERF funds, to find and copy the fund_key.

Labelling rules:

- operf_fund_key: copy it from match_operf_funds.csv, or write none if OPERF does not hold
  the fund. A fund of the same manager with another number is none.
- match_type, when there is a fund_key:
  - same: the same fund. Differences in wording, legal suffix or numerals do not matter. A
    second commitment or a secondary purchase of the fund is also same;
  - parallel_vehicle: the same fund through another legal vehicle (VII-B and VII C, XII and
    XII-AB, a feeder, a USD or EUR version).
  A direct fund and a partnership fund of one program are different funds: none.
- unsure: yes if you cannot decide, even after checking public sources; the row is then left
  out of the accuracy. Explain in note.
- Do not look at the output of the matching code before every row is filled.

### What the matching evaluation can and cannot show

`eval/match_eval.py` compares the labels with the matching before any correction. Results are
in eval/results/match_eval.md.

- **Ablation.** Three columns: code only (identical names; the funds left to Claude count as
  not matched), Claude only (every labelled fund is sent with all the OPERF funds of its
  manager, without the code's acceptance, number and date rules), code + Claude
  (production). The Claude column still relies on the code to find the manager. Of the 20
  funds OPERF does not hold, 12 have funds to reject; the other 8 have none.
- **The first sheet is not blind for the code.** The labels were drawn and filled before the
  code existed, but Claude Code, which wrote the code and the prompt, read them, and one
  rule (secondary purchases) came from the labelling. No labelled fund is an example in the
  prompt and no rule was added to fix a single label.
- **It says little about Claude's part in production.** Only 3 of the 40 funds are left to
  Claude, so every answer of Claude is also reviewed by hand (fund_matches_review.csv).

## match_labels_heldout.csv

Second sheet, same columns and labelling rules, written by
`python -m eval.make_match_sheet --held-out` once the matching code and match_v1 are frozen:
20 random funds, seed 1 (14 random_shared, 6 random_other). It is reported separately, as the
blind result. If the code or the prompt changes afterwards, it is no longer blind.

- Left out: the funds of match_labels.csv, those discussed while planning (NOT_BLIND and
  DISCUSSED in the script), and those left to Claude, whose candidates were printed.
- Limit 1: the names themselves were not hidden. The full list of 481 WSIB names was printed
  in the session that wrote the code. What Claude Code has not seen is their labels or the
  matching result for them.
- Limit 2: with those exclusions no fund of this sheet is left to Claude in production. It
  tests the code, and Claude only through the "Claude only" column, on easier names.

## fund_matches_corrections.csv

Manual decisions (`lp,fund_name,fund_key,match_type,note`; fund_key is `none` when OPERF does
not hold the fund). They always win over the code and Claude. `build_db` applies them.
`fund_matches_review.csv` (not in git) is rewritten by `scripts/match_funds.py`: do not edit it.

## classification_labels_wsib.csv

Blind labels for `python -m eval.classification_eval --wsib`, written by
`python -m eval.make_classification_sheet --wsib` before classify_v4 was run on any fund.
20 funds drawn at random (seed 0) among those only WSIB holds with a NAV of $1M or more.
Left out: the funds whose series is named in classify_v4 and those it was written for
(IN_PROMPT in the script).

Same rules as classification_labels.csv, plus is_evergreen:

- strategy: buyout, growth, venture, credit, other.
- vehicle_type: direct, fund_of_funds, secondaries, co_investment.
- region: north_america, europe, asia, latin_america, global, other.
- is_evergreen: yes or no.
- "?" for one field that cannot be decided: it is left out for that fund only.
  unsure = yes leaves out the whole row.
- Label from public sources, before seeing any classify_v4 output.
- vintage is the year of WSIB's first investment: the true vintage can be a year earlier.
- The sheet does not show the WSIB section: Claude receives it as a hint, and the labels should
  not depend on it.

## mandates_heldout_agent.jsonl

Held-out test of the analyst notes: 5 mandates written by the user once agent_v6 was final, and
not used to write agent_v6 or the check. They are development cases since mandate_v5, which was
written from their results: a new held-out set is needed to test it. One JSON object per line: {"id": 1, "text": "..."}.

- One Sonnet batch on both LPs, into its own database, then the figure check:
  `python -m eval.run_mandate_batch --model claude-sonnet-5-5 --lp OPERF WSIB
  --input data/eval/mandates_heldout_agent.jsonl --runs-db data/runs_heldout_agent_v6.db`
  `python -m eval.answer_check --runs-db data/runs_heldout_agent_v6.db
  --out eval/results/answer_check_heldout.md`
- The user reads the 5 answers in full. The prompt is not changed after this test: errors go to
  Known limitations in docs/data_notes.md.
- The figure check proves that each figure is in the data given to the model, not that it is
  quoted under the right label.

## agent_v7

agent_v7 follows a change of the system, not an adjustment to test cases: since 2026-12-16 the
score no longer uses the LP's allocation (see docs/data_notes.md, Scoring several LPs), and
agent_v6 still told the model that it did. agent_v7 is agent_v6 with only that wording changed:
the allocation, the target and its note are context about the LP, never a reason for a score or
a rank. It was not written from the answers of any batch.

- One Sonnet batch on both LPs, on the 18 mandates of mandates.jsonl, into its own database, then
  the answer check and the cost report:
  `python -m eval.run_mandate_batch --model claude-sonnet-5-5 --input data/eval/mandates.jsonl
  --runs-db data/runs_batch_agent_v7.db`
  `python -m eval.answer_check --runs-db data/runs_batch_agent_v7.db
  --out eval/results/answer_check_batch_2026-12-19.md`
  `python -m eval.cost_latency --runs-db data/runs_batch_agent_v7.db`
- The answer check proves that each figure is in the data given to the model, not that it is
  quoted under the right label; with one run per mandate, a difference of one answer or one
  finding between two batches is within noise.

## mandates.jsonl, mandates_exclusions.jsonl, mandates_v5.jsonl

Mandates with the expected output of the parser, for `python -m eval.mandate_eval`. A field that
"expected" does not name must stay empty.

- mandates_v5.jsonl: 17 development cases for mandate_v5 (managers, TVPI, "globally"). The first 5
  are those of mandates_heldout_agent.jsonl.
- mandates_v6.jsonl: 12 development cases for mandate_v6 and mandate_v7 (fund names).
- mandates_heldout_v7.jsonl: 10 held-out mandates for mandate_v7, written by the user after the
  prompt was frozen, saved as written (typos included) with the user's expected output.
- Mandate 15 of mandates_v5.jsonl ("KKR North America Fund XI"): the expected output changed with
  mandate_v6, because the fund filter now exists. It was an unsupported criterion; it is now
  include_funds. The results of mandate_v5 were measured against the old expected output.
- Mandate 10 of mandates.jsonl ("Funds managed by KKR or Apollo"): the expected output changed
  with mandate_v5, because the manager filter now exists. It was two unsupported criteria; it is now
  include_managers: KKR, Apollo. The results of mandate_v4 and before were measured against the
  old expected output.

## Run databases

Agent runs are saved in data/runs.db, which is not tracked by git (*.db). The database used until
2026-12-16 (242 runs, 7 decisions) is kept as data/archive/runs_2026-12-16.db, and data/runs.db
started empty that day. The batch databases (data/runs_batch_agent_v5.db, runs_batch_agent_v6.db,
runs_heldout_agent_v6.db, runs_heldout_v7.db and the test databases) stay where they are.

The code that read older run formats was removed on 2026-12-16: rankings saved before every
candidate was ranked (search_positions), runs saved before WSIB was ranked, and runs saved before
the prompt versions were recorded (the --agent-prompt option). Reports built from old run
databases need the code version of that time: commit a9f59fa or earlier. This applies to
answer_check_agent_v5.md, answer_check_agent_v6.md, answer_check_heldout.md and cost_latency.md
(data/archive/runs_2026-12-16.db, runs_batch_agent_v5.db, runs_batch_agent_v6.db,
runs_heldout_agent_v6.db, runs_step5_test.db): the current code stops with an error on them. The
current code still reads runs_heldout_v7.db, runs_mandate_v5_test.db and runs_mandate_v6_test.db.
