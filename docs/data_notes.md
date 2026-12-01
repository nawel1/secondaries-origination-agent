# Data notes

## OPERF quarterly private equity reports
- Source: Oregon Treasury, Performance & Holdings page.
  https://www.oregon.gov/treasury/invested-for-oregon/Pages/Performance-Holdings.aspx
- Period used: Q1 2024 to Q2 2026 (10 quarters). Ranking uses the latest quarter (Q2 2026).
- Units: millions of USD. The "As of" date appears at the top of each page.
- Columns: Vintage Year, Partnership, Capital Commitment, Total Capital Contributed,
  Total Capital Distributed, Fair Market Value, Total Value Multiple, IRR.
- Figures are net of fees.

### Footnotes (checked on the Q1 2024 report)
- Asterisk (*): fund sold in the secondary market. Its reported performance is not
  representative of the performance it would have had if held to natural liquidation.
- NM / n.m.: investments held less than three years generally have TVPI and IRR that are
  not meaningful.
- IRRs are calculated by Oregon, not approved by the general partners, and should not be
  used to assess or compare funds. IRR is therefore excluded from the score.
### Formatting quirks within reports
- Negative amounts are written in parentheses: "($3.5)" means -3.5 (e.g. BDCM Opportunity Fund NAV, Q2 2026). Negative IRRs use a minus sign: "-24.8%".
- Some fund names start with a year: "2000 Riverside Capital Appreciation Fund"(vintage 2000) — the year is part of the name.
- When TVPI is missing, a single "n.m." stands for both TVPI and IRR (e.g. Advent Global Technology III).

### Extraction method
- pdfplumber keeps each table row on one text line, with asterisks and "n.m." preserved. Page text (not images) is sent to Claude.

### Normal cases that must not be rejected
- Contributed > commitment (fees, recycled distributions). Example: Aurora Equity Partners II.
- NAV = 0: fund fully realized or sold. Excluded from ranking, kept in the database.
- Contributed = 0: fund not yet started (e.g. Advent International GPE XI SCSp). Excluded
  from ranking, but used for the re-up signal.

### Formatting quirks within reports
- Stray footnote marker: "The Baring Asia Private Equity Fund VI, L.P. 1" carries a "1"
  after its name, referring to footnote 1 (NM rule), which does not apply to this fund.
  The marker is not part of the fund name and must be stripped during extraction.
- Inconsistent capitalization of manager names within the same report:
  "Encap Energy Capital Fund X" vs "EnCap Energy Capital Fund XI",
  "Harbourvest International PEP III" vs "HarbourVest Partners ...".
  Fund names are stored exactly as printed; manager grouping must be case-insensitive.

### Variations across quarters
- Fund name changes: "AEP IV OPERS Co-Investments" (2024) vs "AEP IV OPERF Co-Investments" (2025).
- "NM" in older reports vs "n.m." in recent ones.
- File naming: original file names were inconsistent (underscores until Q3 2025,
  hyphens from Q4 2025). All quarterly PE reports were renamed to a single format
  in data/raw/: operf_pe_YYYYQn.pdf.

### Funds sold in the secondary market (asterisk)
- 94 funds are marked with an asterisk in the Q2 2026 report (all past sales accumulate there).
- Sold funds are mostly old: by vintage, 9 from 1990-1999, 54 from 2000-2009,
  30 from 2010-2019, 1 from 2020 or later.
- Exceptions: 7 funds with vintage 2016 or later were sold, including
  Thoma Bravo Fund XIV (2021), sold at 5 years old or less.
- Several Asia-focused funds were sold: Affinity Asia Pacific Fund III,
  Asia Opportunity Fund III, The Baring Asia Private Equity Fund V and VI.
- Full hand-made list: data/eval/sold_funds.csv (ground truth for extraction and score evaluation).
- TODO (after extraction, day 3): compute the first quarter each fund appears with an asterisk,
  to identify sales made between Q2 2024 and Q2 2026.

## OPERF monthly allocation reports
- One row copied by hand per quarter end into config/allocation.csv.
- Monthly allocation reports are not stored in the repository. Their values are copied
  by hand into config/allocation.csv, with the source URL on each row.
- Units: thousands of USD for market values, percent for weights.
- Private equity target: 20.0% over the whole period (Q1 2024 to Q2 2026).
  A new 19% target was adopted in September 2026, after the period.
- Policy range lower bound: 17.5% until Sept 2025, 15% from Dec 2025. Upper bound: 27.5%.
- Private equity was above the 27.5% upper bound in March, June and September 2024
  (28.4%, 28.4%, 27.9%), then declined to 23.1% in June 2026.

### Variations across quarters
- Oregon restates some vintages between reports: e.g. BDCM Opportunity Fund III is 2011
  in Q1 2024 and 2009 from later reports (checked in the PDFs). 6 funds are affected.
  Vintage is therefore not part of the fund key; the latest reported vintage is used for scoring.
  
## Open questions
- [ ] How many funds become marked with an asterisk between Q2 2024 and Q2 2026?
      If too few for score validation, extend history to 2021-2023 reports.
- [ ] Do commitments of EUR-denominated funds (Bridgepoint, Permira, CVC) change across
      quarters with the exchange rate?
- [ ] Do funds marked with an asterisk stay in later reports? Check 2-3 asterisk funds
      from the Q1 2024 report against data/eval/sold_funds.csv.