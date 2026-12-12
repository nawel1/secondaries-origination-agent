# Extraction evaluation

## Labelling rules

- Find the row by report file, page and row position (1 = first fund row of the page).
- fund_name: copy the name as printed, without the "*" or "#" marker in front and
  without a stray footnote marker after it (e.g. the "1" in "Fund VI, L.P. 1").
- vintage: the year in the vintage column. sold: y if the row starts with "*", else n.
- Amounts (millions of USD) as printed: "$1,234.5", "1234.5", "($0.8)" or "-0.8".
  Parentheses mean negative.
- tvpi and irr as printed, with or without "x" / "%": "1.23x", "-2.8%".
  "NM" or "n.m." -> write nm. A single "n.m." with no TVPI means nm in both tvpi and irr.
- Leave a whole row empty to skip it; a partly filled row is an error.

## Comparison

- fund_name: same fund_key (case, spaces and dashes normalized).
- vintage: exact, against the vintage extracted for that position in that report (Oregon restates some vintages; fund_latest is not used).
- sold: exact. Amounts: |label - stored| <= 0.1. TVPI: <= 0.01. IRR: < 0.05.
- nm is stored as null: it matches only null, and a number never matches null.

Random sample: 40 rows, seed 0, stratified: one row per report (22), then 18 drawn uniformly over the remaining rows. Hard rows: selected by rule on the PDF text, never overlapping the random rows.

Skipped (unfilled) rows: 0. Unjoinable rows (page rows do not match the text): 0.

## Accuracy

| Field | random | hard |
|---|---|---|
| fund_name | 40/40 (100%) | 11/11 (100%) |
| vintage | 40/40 (100%) | 11/11 (100%) |
| sold | 40/40 (100%) | 11/11 (100%) |
| commitment | 40/40 (100%) | 11/11 (100%) |
| contributed | 40/40 (100%) | 11/11 (100%) |
| distributed | 40/40 (100%) | 11/11 (100%) |
| nav | 40/40 (100%) | 11/11 (100%) |
| tvpi | 40/40 (100%) | 11/11 (100%) |
| irr | 40/40 (100%) | 11/11 (100%) |
| **row (all fields correct)** | 40/40 (100%) | 11/11 (100%) |

### Hard rows by rule

| Rule | Rows all correct |
|---|---|
| negative_paren | 2/2 (100%) |
| nm | 1/1 (100%) |
| nm_lone | 1/1 (100%) |
| hash | 1/1 (100%) |
| footnote_marker | 2/2 (100%) |
| year_name | 2/2 (100%) |
| sold | 2/2 (100%) |

## Mismatches

none
