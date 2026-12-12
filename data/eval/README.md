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
