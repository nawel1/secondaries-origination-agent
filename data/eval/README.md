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
