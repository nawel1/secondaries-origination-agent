# Data notes
 
## OPERF quarterly private equity reports
- Source: Oregon Treasury, Performance & Holdings page.
  https://www.oregon.gov/treasury/invested-for-oregon/Pages/Performance-Holdings.aspx
- Period used: Q1 2024 to Q2 2026 (10 quarters). Ranking uses the latest quarter (Q2 2026).
- Units: millions of USD. The "As of" date appears at the top of every page.
- Columns: Vintage Year, Partnership, Capital Commitment, Total Capital Contributed,
  Total Capital Distributed, Fair Market Value, Total Value Multiple, IRR.
- Figures are net of fees.

### Footnotes (checked on the Q1 2024 and Q2 2026 reports)
- Asterisk (*): fund sold in the secondary market. Its reported performance is not
  representative of the performance it would have had if held to natural liquidation.
- NM / n.m.: investments held less than three years generally have TVPI and IRR that are
  not meaningful.
- IRRs are calculated by Oregon, not approved by the general partners, and should not be
  used to assess or compare funds. IRR is therefore excluded from the score.

### Normal cases that must not be rejected
- Contributed > commitment (fees, recycled distributions). Examples: Aurora Equity Partners II,
  The Baring Asia Private Equity Fund VI (130.0 committed, 147.1 contributed).
- NAV = 0: fund fully realized or sold. Excluded from ranking, kept in the database.
- Contributed = 0: fund not yet started (e.g. Advent International GPE XI SCSp). Excluded
  from ranking, but used for the re-up signal.

### Formatting quirks within reports
- Negative amounts are written in parentheses: "($3.5)" means -3.5
  (e.g. BDCM Opportunity Fund NAV, Q2 2026). Negative IRRs use a minus sign: "-24.8%".
- Some fund names start with a year: "2000 Riverside Capital Appreciation Fund"
  (vintage 2000). The year is part of the name.
- When TVPI is missing, a single "n.m." stands for both TVPI and IRR
  (e.g. Advent Global Technology III).
- Stray footnote marker: "The Baring Asia Private Equity Fund VI, L.P. 1" carries a "1"
  after its name, referring to footnote 1 (NM rule), which does not apply to this fund.
  The marker is not part of the fund name and must be stripped during extraction.
- Inconsistent capitalization of manager names within the same report:
  "Encap Energy Capital Fund X" vs "EnCap Energy Capital Fund XI",
  "Harbourvest International PEP III" vs "HarbourVest Partners ...".
  Fund names are stored exactly as printed; grouping is case-insensitive.
- Some names are not the original fund name. "NOAL" is Novalpina Capital Partners In(vintage 2017), renamed after its LPs replaced the general partner in 2021. Such names cannot be classified from the name alone; see the corrections file.

### Variations across quarters
- Fund name changes: "AEP IV OPERS Co-Investments" (2024) vs "AEP IV OPERF Co-Investments" (2025).
- "NM" in older reports vs "n.m." in recent ones.
- Older reports (2024) use a Unicode hyphen (‐) in some fund names where recent reports use
  an ASCII hyphen (-). Funds are grouped across quarters on a normalized fund_key
  (dashes unified, lowercase, spaces collapsed); fund_name is stored exactly as printed.
- Oregon restates some vintages between reports (checked in the PDFs):
  BDCM Opportunity Fund III is 2011 in Q1 2024 and 2009 later;
  TCV VII is 2008 in Q1 2024 and 2007 later. 6 funds are affected.
  Vintage is therefore not part of the fund key; the latest reported vintage is used for scoring.
- File naming: original file names were inconsistent (underscores until Q3 2025,
  hyphens from Q4 2025). All quarterly PE reports were renamed to a single format
  in data/raw/: operf_pe_YYYYQn.pdf.
- Handled with config/fund_aliases.csv (the only renamed fund over the period: 
  every other fund appears in the latest report).

### Funds sold in the secondary market (asterisk)
- 94 funds are marked with an asterisk in the Q2 2026 report. Sold funds stay in later
  reports, so all past sales accumulate in the latest one.
- Sold funds are mostly old: by vintage, 9 from 1990-1999, 54 from 2000-2009,
  30 from 2010-2019, 1 from 2020 or later.
- Exceptions: 7 funds with vintage 2016 or later were sold, including
  Thoma Bravo Fund XIV (2021), sold at 5 years old or less.
- Several Asia-focused funds were sold: Affinity Asia Pacific Fund III,
  Asia Opportunity Fund III, The Baring Asia Private Equity Fund V and VI.
- Full hand-made list: data/eval/sold_funds.csv (ground truth for extraction and score evaluation).
- First quarter with an asterisk is computed by the fund_latest view (first_sold_as_of).
  85 funds were already marked in Q1 2024 (sold before the period).
  9 funds were sold within the period:
  - first marked 2024-09-30: Apollo Investment Fund IX (2018), Thoma Bravo Fund XIV (2021);
  - first marked 2025-06-30: Apax IX (2016), EnCap Energy Capital Fund XI (2016),
    Encap Energy Capital Fund X (2015), GI Partners Fund IV (2013), GI Partners Fund V (2017),
    Green Equity Investors VI (2011), Green Equity Investors VII (2017).
- The September 2024 sales happened while private equity was above the 27.5% upper bound (27.9%).
  The June 2025 sales include pairs of funds from the same managers, which suggests a single
  multi-fund secondary transaction.
- 9 dated sales is a small sample for score validation; adding 2021-2023 reports would give more.

## Extraction
- pdfplumber keeps each table row on one text line, with asterisks and "n.m." preserved.
  Page text (not images) is sent to Claude.
- Prompt extract_v1, model claude-sonnet-5-5.
- 10 reports, Q1 2024 to Q2 2026: 437 to 454 positions per report (4,462 in total).
- Tokens per report: ~45,000 input and ~52,000 to 56,000 output (output varies between runs).
- Estimated cost: ~$0.60 per report, ~$6 for the 10 quarters.
- Full extraction takes a while (about 90 sequential API calls); results are cached in
  data/interim/ so the database can be rebuilt without new API calls.

## Quality checks (src/checks.py)
- 0 rejected rows, 0 row count mismatch between page text and extracted rows.
- 0 TVPI mismatch with a rounding-aware check. A fixed 0.02 tolerance flagged 32 rows, all
  rounding effects: very small contributed amounts (e.g. GGV Discovery IV Asia, 0.8) or very
  high TVPIs (e.g. Union Square Ventures 2004, 13.82x, same gap in all 10 reports).
- contributed_above_commitment is informational (2,199 rows): common and normal in private equity.
- 51 rows to review, all with a negative NAV.

## OPERF monthly allocation reports
- Not stored in the repository. One row per quarter end is copied by hand into
  config/allocation.csv, with the source URL on each row.
- Units: thousands of USD for market values, percent for weights.
- Private equity target: 20.0% over the whole period (Q1 2024 to Q2 2026).
  A new 19% target was adopted in September 2026, after the period.
- Policy range lower bound: 17.5% until Sept 2025, 15% from Dec 2025. Upper bound: 27.5%.
- Private equity was above the 27.5% upper bound in March, June and September 2024
  (28.4%, 28.4%, 27.9%), then declined to 23.1% in June 2026.

## Fund classification

- Each fund (fund_key from the `fund_latest` view) is classified once from its name and
  vintage by Claude (prompt classify_v2, batches of 50). Results are cached in
  data/interim/fund_profiles__classify_v2__claude-sonnet-5-5.json.
- 454 funds: 276 high, 161 medium, 17 low confidence. The model flagged no fund as evergreen.
- Manual review, in data/eval/fund_profiles_corrections.csv (`fund_key,field,value`),
  applied on top of the model output. The raw output is never edited. Reviewed:
  - all low-confidence funds;
  - all non-direct vehicle types;
  - all funds with region "other".
  Funds with a NAV below $1M in the latest report were skipped (nothing left to sell),
  as were the 40 funds of data/eval/classification_eval_funds.csv (kept blind for evaluation).
- Findings:
  - In this portfolio, region "other" means Latin America (Advent Latin American, Exxel).
    The vocabulary has no latin_america value; adding one would need a new prompt version.
  - A fund program and its co-investment vehicles must be in different series
    (Pathway Private Equity Fund III-B vs the III-Co tranches), otherwise the co-investments
    count as successor funds in the re-up signal.
  - Several tranches of the same program share one series number with different vintages
    (Pathway III-Co Series A to G).
  - Public Pension Capital is an evergreen fund (no successor funds): set through the
    corrections file.
  - Some names hide the real fund: NOAL is Novalpina Capital Partners I (see above).
- Reports before 2024 (at least 2021-2023) compute TVPI net of recallable return of
  capital R: TVPI = (distributed - R + nav) / (contributed - R). The printed TVPI is
  therefore further from 1 than (distributed + nav) / contributed. The quality check
  accepts a row if the implied R is between 0 and min(contributed, distributed).
  The printed TVPI is not comparable across reports: use the TVPI recomputed from
  the amounts for any analysis over time.
## Open questions
- [x] Do commitments of EUR-denominated funds change across quarters with the exchange rate?
  No, at least for NOAL: the commitment of a EUR 200M fund is reported as $232.9M in all 10 reports. It is converted once and then kept fixed. Contributed, distributed and NAV do move with the exchange rate. A non-round USD commitment is a hint of a non-USD fund.
 