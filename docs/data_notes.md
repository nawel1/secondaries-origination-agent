# Data notes
 
## OPERF quarterly private equity reports
- Source: Oregon Treasury, Performance & Holdings page.
  https://www.oregon.gov/treasury/invested-for-oregon/Pages/Performance-Holdings.aspx
  The page lists Q1 2021 to Q2 2026. The OPERF archive page only holds monthly reports,
  so earlier quarterly PE reports are not used.
- Period used: Q1 2021 to Q2 2026 (22 quarters). Ranking uses the latest quarter (Q2 2026).
- Publication lag: private equity NAVs come from the general partners' quarterly
  statements, so a report is published months after its date. In December 2026 the page
  had no Q3 2026 report yet.
- Adding a quarter: put the PDF in data/raw/operf/ as operf_pe_YYYYQn.pdf, add its row to
  config/allocation.csv, then run build_db (extracts the new report), classify_funds
  (new funds only, classify_v3), and build_db again.
- Units: millions of USD. The "As of" date appears at the top of every page.
- Columns: Vintage Year, Partnership, Capital Commitment, Total Capital Contributed,
  Total Capital Distributed, Fair Market Value, Total Value Multiple, IRR.
- Figures are net of fees.
 
### Footnotes (checked on the Q1 2021, Q1 2024 and Q2 2026 reports)
- Asterisk (*): fund sold in the secondary market. Its reported performance is not
  representative of the performance it would have had if held to natural liquidation.
- NM / n.m.: investments held less than three years generally have TVPI and IRR that are
  not meaningful.
- IRRs are calculated by Oregon, not approved by the general partners, and should not be
  used to assess or compare funds. IRR is therefore excluded from the score.
- Footnote 1 of the 2021 reports: TVPI is calculated net of recallable return of capital
  (ROC) R: TVPI = (distributed - R + nav) / (contributed - R). The printed TVPI is
  therefore further from 1 than (distributed + nav) / contributed. The 2024-2026 reports
  match the plain formula. The printed TVPI is not comparable across reports: use the
  TVPI recomputed from the amounts for any analysis over time.
- One row in all 22 reports starts with "#" instead of "*": Union Square Ventures 2021
  in Q1 2021 (page 8), a new commitment with nothing called yet. The reports give no
  legend for it. It is accepted by the row-count check and not interpreted: only "*"
  means sold.
 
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
  after its name, referring to footnote 1, which does not apply to this fund.
  The marker is not part of the fund name and must be stripped during extraction.
- Inconsistent capitalization of manager names within the same report:
  "Encap Energy Capital Fund X" vs "EnCap Energy Capital Fund XI",
  "Harbourvest International PEP III" vs "HarbourVest Partners ...".
  Fund names are stored exactly as printed; grouping is case-insensitive.
- Some names are not the original fund name. "NOAL" is Novalpina Capital Partners I
  (vintage 2017), named "Novalpina Capital Fund I" in 2021 and renamed after its LPs
  replaced the general partner in 2021. Such names cannot be classified from the name
  alone; see the corrections file.
 
### Variations across quarters
- Fund renames are mapped in config/fund_aliases.csv (old fund_key -> latest fund_key):
  - AEP IV OPERS Co-Investments (2024) -> AEP IV OPERF Co-Investments (2025);
  - Novalpina Capital Fund I (2021) -> NOAL;
  - 9 funds renamed between the 2021-2023 and 2024-2026 reports, e.g. "VIP IV" ->
    "Vitruvian Investment Partnership IV", "USV 2014" -> "Union Square Ventures 2014",
    "KKR North America Fund XIII" -> "KKR Americas Fund XIII".
- Pathway Private Equity Fund III-Co is a single row until 2023, then split into
  Series A to G. It cannot be mapped to one tranche and is kept as a separate fund.
- "NM" in older reports vs "n.m." in recent ones.
- Some reports use a Unicode hyphen (‐) in fund names where others use an ASCII
  hyphen (-). Funds are grouped across quarters on a normalized fund_key
  (dashes unified, lowercase, spaces collapsed); fund_name is stored exactly as printed.
- Oregon restates some vintages between reports (checked in the PDFs):
  BDCM Opportunity Fund III is 2011 in Q1 2024 and 2009 later;
  TCV VII is 2008 in Q1 2024 and 2007 later; Hamilton Lane SMID Fund is 2010 in Q1 2021
  and 2009 later. Vintage is therefore not part of the fund key; the latest reported
  vintage is used for scoring.
- Sold funds are never removed from the reports: the number of positions grows from
  387 (Q1 2021) to 454 (Q2 2026).
- File naming: original file names were inconsistent across years (FOIA-..., OPERF-...,
  1Q23-..., underscores and hyphens). All quarterly PE reports were renamed to a single
  format in data/raw/operf/: operf_pe_YYYYQn.pdf.
 
### Funds sold in the secondary market (asterisk)
- 94 funds are marked with an asterisk in the Q2 2026 report. Sold funds stay in later
  reports, so all past sales accumulate in the latest one.
- Sold funds are mostly old: by vintage, 9 from 1990-1999, 54 from 2000-2009,
  30 from 2010-2019, 1 from 2020 or later.
- Exceptions: 7 funds with vintage 2016 or later were sold, including
  Thoma Bravo Fund XIV (2021), sold at 5 years old or less.
- Several Asia-focused funds were sold: Affinity Asia Pacific Fund III,
  Asia Opportunity Fund III, The Baring Asia Private Equity Fund V and VI.
- Full hand-made list: data/eval/sold_funds.csv (ground truth for extraction, built from
  the Q1 2024 report).
- First quarter with an asterisk is computed by the fund_latest view (first_sold_as_of).
  76 funds were already marked in Q1 2021 (sold before the period).
  18 funds were first marked between Q2 2021 and Q2 2026, in 5 sale decisions:
  - 2021-06-30: Warburg Pincus Private Equity X (2007);
  - 2021-12-31: New Mountain Partners III (2007), Tailwind Capital Partners II (2013),
    Tailwind Capital Partners III (2017), The Baring Asia Private Equity Fund V (2010),
    The Baring Asia Private Equity Fund VI (2015);
  - 2022-09-30: Apollo Investment Fund VIII (2013), Nordic Capital VIII (2013),
    Providence Equity Partners VII (2012);
  - 2024-09-30: Apollo Investment Fund IX (2018), Thoma Bravo Fund XIV (2021);
  - 2025-06-30: Apax IX (2016), EnCap Energy Capital Fund XI (2016),
    Encap Energy Capital Fund X (2015), GI Partners Fund IV (2013), GI Partners Fund V (2017),
    Green Equity Investors VI (2011), Green Equity Investors VII (2017).
- Sales often include several funds of the same manager (Tailwind II and III, Baring V
  and VI in Dec 2021; EnCap, GI Partners and Green Equity in Jun 2025), which suggests
  multi-fund secondary transactions.
- The 2021 sales happened while private equity was far above its upper bound
  (24.1% to 26.4% vs 21.5%); the September 2024 sales while it was above 27.5% (27.9%).
- Sales are decided in batches, so the effective sample for score validation is the number
  of sale decisions, not the number of funds.
- A sale needs something to sell: Warburg Pincus Private Equity X (June 2021) had a NAV
  of 0.0 in the previous report, so it was not a candidate and no score could rank it.
  The score evaluation therefore uses 17 sales in 4 decisions.
 
## WSIB private equity reports (second LP)
- Washington State Investment Board, "Private Equity Portfolio - Overview by Strategy", prepared
  by Hamilton Lane. Files: data/raw/wsib/wsib_YYYYQn.pdf. Only Q2 2026 is loaded
  (WSIB_PATHS in scripts/build_db.py); Q2 2024, Q2 2025 and Q4 2025 were only read as a test.
- WSIB rows are in other_lp_positions, never in positions (OPERF). They show which OPERF funds
  WSIB also holds; WSIB's own positions are ranked when WSIB is chosen.
- Seven pages: page 1 is text, pages 2 to 7 are one table ("Performance Summary By Strategy").
- Columns: Investment Name, Initial Investment Date, Capital Committed, Paid-in Capital (A),
  Unfunded Commitment, Current Market Value (B), Capital Distributed (C), Total Value (B+C),
  Total Value Multiple (B+C)/A, Gain Since Inception, Net IRR.
- Units: whole dollars (converted to millions by the code); the multiple has one decimal.
- 11 sections, each with a subtotal, then a portfolio total. Some are not equity (Distressed
  Debt, Mezzanine, Real Estate - Debt).
- Q2 2026: 481 funds, 250 with a positive market value, 228 at zero (some from the 1980s).
- Values are as of the report date. Page 1 mentions "a quarter lag", but for 46 funds held by
  both LPs, market value / paid-in is within 1% of OPERF's June 2026 figure for 29 funds, and
  of its March 2026 figure for 9. Funds first bought in April-June 2026 already have a value.
  The lag is a publication delay.

### Traps
- The column headers come out scrambled, and the first section heading carries hidden text.
- Growth Equity continues on the next page without repeating its heading. "Special Situation"
  ends with "Subtotal Special Situations".
- The initial investment date is not a vintage: it is usually the same year or one year later,
  sometimes two. Public Pension Capital (evergreen) is 2014 for OPERF and 2026 for WSIB.
- "N/A" as date: committed, nothing invested yet (11 funds). Spark Capital IX has a date after
  the report date and nothing paid in.
- Zero is "-" or "0". Negative amounts are in parentheses, a negative multiple is "-0.1x".
- IRR can be printed as "> 100%" (TPG Partners X, Q4 2025): stored as null, with a note.
- The Mezzanine and Real Estate - Debt subtotals print the gain with cents before Q2 2026.
- One fund can have several rows: "Second Commitment", "Secondary Purchase", "WSIB Secondary".
- Names that mislead: "Pathway Portfolio" is a fund, not a total; "Evergreen I" to "IV" are
  funds of the Venture Capital section, not evergreen vehicles. There is no marker for a fund sold on the secondary market.
- Capital distributed includes recallable capital (footnote 1), and the multiple is not net of it.

### Funds renamed by WSIB between reports (for when older reports are loaded)
Same investment date and commitment before and after:
- Trident VII, VIII, IX, X -> Stone Point Fund VII, VIII, IX, X (Q2 2025 -> Q4 2025)
- Menlo Special Opportunities Fund III -> Menlo Inflection III (Q2 2024 -> Q2 2025)
- KKR European Fund III and V, "L.P. - USD" -> "L.P." (Q4 2025 -> Q2 2026)

### Matching with OPERF funds (src/matching.py)
- Result in the fund_matches table: one row per WSIB fund, fund_key null when OPERF does not
  hold it. Manual corrections win, then the code, then Claude (prompt match_v1).
- The code accepts an identical name (case, accents, word order, legal suffix, numerals and
  row labels ignored, entity letter kept) with a date 0 to 2 years after the vintage.
- Otherwise it proposes the funds with the same manager (first word, or initials: TWCP), the
  same number and a plausible date. No candidate: none. Candidates: Claude decides.
- For "Secondary Purchase" and "WSIB Secondary" rows the date is the purchase date: it never
  excludes a fund. Evergreen funds and rows without a date have no window either.
- Q2 2026: 481 funds, 131 accepted by the code, 325 without candidate, 25 left to Claude.
- `python -m scripts.match_funds --dry-run` shows what would be sent. Answers are cached and
  reused as long as the candidates of the fund do not change.
- Q2 2026 call: 25 funds, 20 matched (9 same, 11 parallel vehicles), 5 none; $0.04. The
  ablation call (40 funds) cost $0.06. Results: eval/results/match_eval.md.
- HarbourVest International PEP II: the OPERF name does not say whether it is the Direct or
  the Partnership fund, so Claude answers none for both WSIB rows, with low confidence.
  Corrected by hand: both rows are matched to it, because OPERF reports the two funds on one line
  (its figures match a ~80/20 mix of the WSIB ones).
- Known limitation: the code does not read "HIPEP" as HarbourVest International PEP, so these
  WSIB rows get no candidate and are answered none without reaching Claude. No effect in Q2 2026:
  WSIB's three HIPEP rows are funds V and VI, and OPERF holds only PEP I to III. If a HIPEP
  fund held by both appears, add it to data/eval/fund_matches_corrections.csv.

### WSIB funds to rank (table other_lp_funds, src/other_lp.py)
- One row per LP, report and fund: second commitments and secondary purchases are added up.
  Q2 2026: 481 rows -> 471 funds, 148 also held by OPERF and 323 not; 223 have a NAV of $1M or more.
- Keys:
  - A fund OPERF also holds takes OPERF's fund_key, so both LPs share one profile.
  - A fund only WSIB holds gets "wsib: " plus its printed name in lower case, without row labels
    ("Secondary Purchase", "Second Commitment") and legal suffixes ("L.P."). Numerals stay as
    printed, as in OPERF keys: "wsib: affinity asia pacific fund iv".
  - Why the prefix: a WSIB fund can have the same name as an OPERF fund and still be judged a
    different one. Without it, the two would silently share a profile. No such case in Q2 2026.
  - The separator is ":" because it never appears in fund names, unlike " - "
    ("PEP III - Partnership").
  - If WSIB renames a fund or changes its numeral style, its key changes and it is classified
    again.
- Vintage: a fund OPERF holds takes OPERF's. The others get the year of WSIB's first investment
  (vintage_source = first_investment): it can be a year late, so the age a year too low. For
  the 149 matched rows with a date, it is OPERF's vintage for 100 and one year later for 44.
- The date of a secondary purchase is never used as vintage. Seven undated funds have no vintage;
  nothing is invested yet and their NAV is zero.
- A run uses the latest WSIB report dated on or before it.

### LPs in the app and the export
- Example runs: data/example_runs.db (5 runs of data/example_mandates.jsonl, Sonnet, both LPs,
  2026-06-30, mandate_v7 and agent_v7; $0.25, 112 KB) is committed, so that a clone without an
  API key can open runs once build_db has built portfolio.db. They are listed after the saved runs
  as "Example" and open read-only. A new mandate needs ANTHROPIC_API_KEY: without it the Run
  button is disabled and the app says so. tests/test_example_runs.py opens each one with the
  current code and expects the prompts in use: a new prompt version means new example runs.
- The sidebar chooses the LPs to rank in a new run: OPERF, WSIB or all (default, as for the command
  line and the batch; `--lp OPERF` there for OPERF only). A broad mandate can fill the merged top
  10 with one LP: in Q2 2026, with no criterion, 7 of the top 10 are WSIB positions (all 10 were
  OPERF while the score used the allocation, see Scoring several LPs).
- When both LPs are ranked, a line says that the WSIB age of a fund OPERF does not hold counts
  from WSIB's first investment year, which can be a year after the vintage.
- Decisions and notes are saved by run, LP and fund: the same fund at two LPs is two positions.
  Runs saved before WSIB was ranked are OPERF runs.
- "Other holders": the other LP holding the same fund, with its NAV. Information only: the score,
  the ranking and the agent do not use it.
- For a WSIB position, a fund OPERF no longer holds but marked sold shows "OPERF sold" in the
  table and "OPERF sold (first marked 2021Q1)" in the export. WSIB marks no sale, so an OPERF position never shows it. 2021Q1 is the first OPERF report: the fund may have been marked before. Q2 2026: 16
  of the 223 WSIB candidates (6 of them first marked in 2021Q1).
- Holders are looked up when a run is displayed, not saved with it: an old run shows the
  current matches, and a later correction or WSIB report can change what it shows.
- The WSIB report used is the latest one dated on or before the run's report date. If there is
  none, a line says so.
- The rows of one fund (second commitment, secondary purchase) are added up. The fund is shown
  only if the total NAV is positive, and marked if any row is a parallel vehicle.
- The app table shows the full fund name without its legal suffix. "¹" before the name marks a
  classification corrected by hand; a caption above the table explains it when a row has it. A
  long name is cut at the end of the cell: the Fund column (164 px, so that Decision and Note fit
  at 1500 px) can be widened by dragging. The export keeps the printed name and its wording
  ("region corrected by hand").
- "Source" opens the report PDF at the page of the position. Streamlit serves files only from
  the folder static/ (enableStaticServing in .streamlit/config.toml), so the app copies the PDFs
  of data/raw/operf and data/raw/wsib there when the server starts (publish_reports). The copies
  are git-ignored, and anyone who can reach the app can open them: these reports are public.

## Extraction
- OPERF is read by Claude (src/extract.py), WSIB by a parser (src/wsib.py): its table is regular
  enough for code, and the printed subtotals prove that no row is lost. Both return Position
  records, and the checks below run on those records.
- pdfplumber keeps each table row on one text line, with asterisks and "n.m." preserved.
  Page text (not images) is sent to Claude.
- Prompt extract_v1, model claude-sonnet-5-5.
- 22 reports, Q1 2021 to Q2 2026: 387 to 454 positions per report (9,417 in total).
- Tokens per report: ~40,000 to 46,000 input and ~44,000 to 56,000 output
  (output varies between runs).
- Cost (computed from the recorded tokens at list prices, eval/cost_latency.py):
  $0.52 to $0.65 per report, $13.14 for the 22 quarters. Output tokens are about 85% of
  the cost. Duration was not recorded. A re-extraction run by mistake (~$0.60) is not
  included.
- Full extraction takes a while (one API call per page, pages in sequence); results are cached
  in data/interim/ so the database can be rebuilt without new API calls.

### Why Claude extracts OPERF while code parses WSIB
- The Claude extraction of OPERF was chosen first (November 2026), before 22 quarters had shown
  that the OPERF table format is stable. The WSIB parser came later (2026-12-13), for a table
  that was regular from the start and prints subtotals that prove no row is lost.
- The checks make the Claude extraction safe: every row is validated, then checked against the
  printed TVPI, the row count of the page text and the report totals. 0 rows rejected and 0 row
  count mismatches in the 22 reports.
- Code could parse OPERF too: in the audit of 2026-12-15, a regular expression reproduced 7,878
  of 7,880 parsed rows exactly (the 2 misses were errors of the expression).
- In production: one parser per stable format, with the model as a fallback for a new or changed
  layout, and the same checks on both.
 
## Quality checks (src/checks.py)
- 0 rejected rows in the 22 reports.
- Row count: rows starting with a vintage (optionally after "*" or "#") in the page text
  must match the extracted rows.
- TVPI: rounding-aware check (amounts rounded to 0.1, TVPI to 0.01). If it fails, the row
  is still accepted when the implied recallable ROC R is between 0 and
  min(contributed, distributed) (2021 methodology, see Footnotes).
  - A fixed 0.02 tolerance flagged 32 rows in 2024-2026, all rounding effects: very small
    contributed amounts (e.g. GGV Discovery IV Asia, 0.8) or very high TVPIs (e.g. Union
    Square Ventures 2004, 13.82x, same gap in all 10 reports).
  - Known false positives: 4 rows in Q1 2021 with a TVPI close to 1 (Blackstone Energy
    Partners II, CVC Capital Partners VII, Roark Capital Partners IV, TPG Partners VIII).
    Near 1, a 0.005 rounding of TVPI moves the implied R by several millions, so R slightly
    exceeds distributions. Kept as to_review.
- Report totals (check_totals): the rows must sum to each printed total, within what rounding
  can explain.
  - OPERF (amounts printed to $0.1M): 4 standard deviations of the sum of n independent
    rounding errors, 4 * 0.029 * sqrt(n), about $2.3M for 400 rows. The 22 reports match their
    portfolio total, with gaps of at most $1.2M. A mismatch prints a warning.
  - WSIB (printed to the dollar): the worst case, $0.50 per summed row. Every subtotal and total of the 4 reports read matches, gaps of at most $9. Any
    failed check stops the build before the database is touched.
- contributed_above_commitment is informational: common and normal in private equity.
- In Q1 2024 to Q2 2026: 51 rows to review, all with a negative NAV.
 
## OPERF monthly allocation reports
- Not stored in the repository. One row per quarter end is copied by hand into
  config/allocation.csv, with the source URL on each row
  (lp = OPERF).
- Units: thousands of USD for market values, percent for weights.
- Private equity policy:
  - until September 2021: target 17.5%, range 13.5% to 21.5%;
  - from December 2021: target 20.0%, upper bound 27.5%. The lower bound is 15% in
    2022 to June 2023, 17.5% from September 2023 to September 2025, 15% from
    December 2025 (as read in the reports).
  - A new 19% target was adopted in September 2026, after the period.
- Private equity was above its upper bound from March to September 2021 (24.1% to 26.4%
  vs 21.5%), in June 2022 (28.0%) and from June 2023 to September 2024 (27.8% to 28.6%),
  then declined to 23.1% in June 2026.
- build_db stops if a report date has no row in config/allocation.csv, instead of
  silently using the previous quarter.

## WSIB allocation
- One row per quarter end in config/allocation.csv (lp = WSIB), copied by hand like OPERF's.
- Actual: "CTF - Allocation & Historical", p.4 of the quarterly report,
  https://www.sib.wa.gov/docs/reports/quarterly/qrMMDDYY.pdf. 26.9% at June 30, 2026. Page 2
  shows 24.6%, but for all retirement funds together, not the CTF that the policy covers.
- Target and range: Board policy 2.10.050, p.2 (target_source), adopted and effective
  December 18, 2025. The URL has no date: a revision may replace the document.
  - Long-term target 23%, range 18% to 28%.
  - Year-end targets, with a range of 5 points each side: 27.0% (2026), 26.0% (2027), 24.5%
    (2028), 23.0% (2029). "For asset allocation monitoring purposes" the first applies from
    adoption, each later one from the start of its year.
- The row holds the target in force at its date: 27.0%, range 22% to 32%. The fall to 23% is in
  the note column, for display only, never in the score. The quarterly report's own chart
  still shows the long-term range (18% to 28%).
- The target changes every January, so build_db also requires a WSIB row for every OPERF report
  later than the first WSIB report, even if no newer WSIB report is loaded.
 
## Fund classification
- Each fund (fund_key from the `fund_latest` view) is classified once from its name and
  vintage by Claude (prompt classify_v2, batches of 50). Results are cached in
  data/interim/fund_profiles__classify_v2__claude-sonnet-5-5.json. The cache is
  incremental: only new fund_keys are sent to the model, with prompt classify_v3, which
  adds region latin_america. The cache file keeps its name.
- On the 454 funds of 2024-2026: 276 high, 161 medium, 17 low confidence. The model
  flagged no fund as evergreen.
- Manual review, in data/eval/fund_profiles_corrections.csv (`fund_key,field,value`),
  applied on top of the model output. The raw output is never edited. Reviewed:
  - all low-confidence funds;
  - all non-direct vehicle types;
  - all funds with region "other".
  Funds with a NAV below $1M in the latest report were skipped (nothing left to sell),
  as were the 40 funds of data/eval/classification_eval_funds.csv (kept blind for evaluation).
  Result: 15 funds corrected in this review; 30 in total after the series, evaluation and
  latin_america corrections below (as printed by build_db).
- Findings:
  - The 5 funds that classify_v2 put in region "other" are all Latin American (Advent
    Latin American VI C, VII and VIII, Exxel Capital Partners V and VI). They were set to
    latin_america through the corrections file.
  - A fund program and its co-investment vehicles must be in different series
    (Pathway Private Equity Fund III-B vs the III-Co tranches), otherwise the co-investments
    count as successor funds in the re-up signal.
  - Several tranches of the same program share one series number with different vintages
    (Pathway III-Co Series A to G).
  - Evergreen funds have no successor funds: Public Pension Capital and General Atlantic
    (one of the manager's open-ended accounts, the largest position). Set through the
    corrections file.
  - Some names hide the real fund: NOAL is Novalpina Capital Partners I (see above).
  - The boundary between global and north_america is not defined in the prompt; most
    region disagreements in the evaluation come from it. A definition would need a new
    prompt version.
- Classification evaluation (eval/classification_eval.py): the 40 blind funds were
  labelled by hand from public sources before looking at the model output. "?" marks an
  unknown field (4 regions). Accuracy on the raw classify_v2 output: strategy 38/40,
  vehicle type 38/40, region 32/36. High confidence: 25/25 fully correct; medium: 8/15.
  - The corrections for KKR North America XI and KKR Millennium change only the series
    (not evaluated). The corrections for Sherpa Healthcare Fund I and II and TPG Healthcare
    Partners I and II were made after labelling, from the evaluation's own findings.
    Accuracy is computed on the raw model output, so it is unaffected (checked by
    re-running the evaluation).
 
### Funds only WSIB holds (prompt classify_v4)
- `python -m scripts.classify_other_lp`: 323 funds, 7 calls, $0.65. The script stops before a call
  whose worst case would pass --max-cost. Raw answers are in
  data/interim/fund_profiles__classify_v4__claude-sonnet-5-5.json.
- classify_v4 also receives the known (manager, series) pairs, so that a successor fund gets the
  same series name in both LPs, and the WSIB section as a hint for the strategy.
- 194 high, 105 medium, 24 low confidence. 37 answers are flagged for review, 14 of them with a
  NAV of $1M or more (data/eval/other_lp_profiles_review.csv, rewritten by each run).
- Evaluation on 20 blind-labelled funds, raw output (eval/results/classification_eval_wsib.md):
  strategy 19/20, vehicle type 19/19, region 18/20, evergreen 20/20. High confidence: 14/14
  fully correct; medium: 3/6. No low-confidence fund was drawn.
- Policy: Oceania (Australia, New Zealand) is region asia, as is usual in private equity. The
  prompt does not define it, so the model answered other for BGH Capital Fund I and II. Fund II
  is labelled asia by hand and counts as a disagreement in the evaluation (raw output). Both
  funds are set to asia in fund_profiles_corrections.csv. A prompt version that defines
  Oceania should say asia.

- Manual corrections (14 funds), made after the blind labels, from the raw answers; the
  evaluation uses the raw output:
  - Renamed programs, which would give a false "no successor": Warburg Pincus Global Growth, 14
    and 15 follow Private Equity XII; China-Southeast Asia II follows China; FountainVest Capital
    Partners III and IV follow China Growth Capital I and II.
  - BGH Capital Fund I and II: region asia (policy above).
  - Evergreen Park Investment Fund ($7.0B, the largest WSIB-only position): see below.
  - PSG V and VI, PSG Europe II and III, and Providence Strategic Growth Europe (PSG Europe I):
    manager PSG, not Providence Equity Partners. PSG (Providence Strategic Growth) is a separate
    firm, so the "PSG" filter found nothing and "Providence" also returned PSG funds.
    "Providence Strategic Growth" is an alias of PSG in config/manager_aliases.csv. Series and
    scores are unchanged (checked on all 432 Q2 2026 positions).
- Evergreen Park is an open-ended vehicle managed by Fisher Lynch Capital, with WSIB as its only
  LP. It buys mid-market buyout and growth funds, mainly on the secondary market: WSIB is itself a
  secondary buyer. Set to secondaries, buyout, evergreen. Its score is 0 (5 years old, and an
  evergreen fund has no successor signal).

### Scoring several LPs (score_lps in src/tools.py, `python -m scripts.score`)
- Same formula for each LP, with its own successor funds: score = 0.5 x age signal + 0.5 x no
  successor. A fund both LPs hold can have a successor in one portfolio only (5 of the 60 shared
  candidates in Q2 2026).
- The allocation is not in the score (removed on 2026-12-16, audit finding 3). It multiplied the
  score by 0.5 to 1 with the LP's private equity allocation above target. It is the same for every
  fund of an LP at one date, so the evaluation on past sales, which ranks funds within one date,
  could not test it; yet it decided the merged ranking (WSIB, at its target, was capped at 0.50).
  Each LP's allocation and target stay as context: on its line in the app and the export, and in
  the agent's input.
- Removing it changed no order within one LP at any of the 22 report dates. score_eval gives the
  same ranks, percentiles and p-value; only 7 printed scores changed (at the other dates OPERF was
  at or above the top of its range, a multiplier of 1).
- Q2 2026: 209 OPERF and 223 WSIB candidates; 28 positions have the top score of 1.0 (16 WSIB,
  12 OPERF), ordered by NAV, larger first.
- Known limitation: a co-investment vehicle has no successor by construction, because the next
  main fund is not one. Example: Silver Lake III SL SPV-2 shows "no successor" although WSIB
  also holds Silver Lake VI and VII.
- The score was only evaluated on OPERF's past sales. WSIB does not mark sold funds, so its
  ranking cannot be evaluated the same way.

## Mandates and filters
- Regions: north_america, europe, asia, latin_america, global, other. "other" is for funds
  with no dedicated region (none today). The mandate parser never outputs "other": a new
  mandate containing it is rejected in code. Regions outside the vocabulary (Africa,
  Middle East) and countries (China) are reported as unsupported.
- Exclusions (exclude_regions, exclude_strategies, exclude_vehicle_types, from prompt
  mandate_v3) are applied by the code, literally: only funds labelled with the excluded
  value are removed. Each fund has a single region label, so a "global" fund is kept for
  "outside North America" even though it may invest partly there; the interface says so.
  The OPERF reports give no geographic breakdown per fund. With look-through data
  (portfolio holdings or a commercial database), mandates could set exposure limits as
  a share of NAV instead.
- Not in the data: sectors, and the secondary discount (a negotiated price, absent from LP
  reports). They are reported as not applied.
- Managers (include_managers, exclude_managers, from prompt mandate_v5). The model copies the
  buyer's words; the code matches them to a stored manager (src/manager_filter.py):
  1. the same name once normalized (accents, case, "The", legal suffixes, "and" or "&");
  2. config/manager_aliases.csv: the manager it means, none, or several;
  3. the same leading words: the stored name starts with the buyer's words ("Warburg"), or only
     generic words differ ("Rhône Partners" for Rhône Capital).
  - Applied only when it gives one manager. Several: ambiguous, not applied when asked for, all
    excluded when ruled out. None: reported as not applied. If no manager asked for is matched,
    the run stops: it never falls back to the other managers.
  - Checked on the 199 stored names: each one matches itself only, and so do all their shortened
    forms but "General", "New", "Oak" and "Oak Hill" (ambiguous), and "Capital", "Equity" and
    "Equity Group" (nothing). A single common word still matches when only one stored manager
    starts with it ("Green": Green Mountain Partners), and so does another firm whose name
    differs by a generic word. The alias file can stop a known case: "none" for another firm
    (Olympus Capital, Boston Capital, Phoenix Capital), several names for an ambiguous one
    (Morgan). The app and the export show the buyer's words next to the manager, to spot others.
- Funds (include_funds, from prompt mandate_v6), matched in the same spirit (src/fund_filter.py)
  against every name printed in the reports of both LPs:
  1. the same name once normalized; 2. the same name without generic words (Fund, Partners,
  Capital...): "Rhone V" for Rhône Partners V.
  - Several funds: ambiguous, not applied. None: the funds with all the buyer's words are
    suggested, never applied ("Bridgepoint VI": Bridgepoint Europe VI or its Sidecar).
  - A name without a number is the first fund, but a buyer can mean the family ("KKR Asian
    Fund"): ambiguous when other funds of the series contain it. "KKR Asian Fund I" is the first.
  - Managers and funds add up; the other criteria then apply to all of them. The app says for each
    LP why a fund is not ranked (not held, marked sold, NAV below $1M, ruled out).
  - Checked on the 963 printed names of the 778 funds: 912 find only their fund, the 51 names of
    first funds are ambiguous with their family, and none finds another fund only.
  - Ruling out a fund by name is not supported.
- TVPI (tvpi_min, tvpi_max): on the computed TVPI, rounded to two decimals as it is shown, bounds
  included. A position without paid-in capital never passes.
- "Globally", "worldwide" and "any region" set no region filter (mandate_v5). "Global funds" keeps
  the region label global.
 
## Known limitations
Analyst notes (agent_v6, then agent_v7 from 2026-12-19). The ranking, the table and the export are
computed by the code and are not concerned. Checks: eval/results/answer_check_*.md
(python -m eval.answer_check).
- Haiku still cites the fund reports for the private equity allocation, which they do not give
  (5 times in 16 answers), and can make wrong statements about ranks or other funds (3 of 16
  answers). None of these errors was found in the 31 Sonnet answers. Sonnet is the default.
- answer_check proves that a figure, date or cited page is in the data given to the model, not
  that it is quoted under the right label: a NAV quoted as distributions would pass. "0 errors"
  below means every figure exists in the data, not that every figure is right. It cannot judge
  a comparison or a statement about several funds either: it only lists them. The hand check
  searched for such statements by keyword; not every sentence was read.
- agent_v6 was written from the errors of agent_v5 on the same 18 mandates, with one run per
  batch: the results on new mandates can be worse.
- Batch after the allocation was removed from the score (2026-12-16; the 18 mandates of
  data/eval/mandates.jsonl, Sonnet, both LPs, agent_v6, mandate_v7; data/runs_batch_nopressure.db;
  eval/results/answer_check_batch_2026-12-16.md and cost_latency.md): 17 answers, 629 figures,
  112 citations. The one flag is wrong: a passage on Evergreen Park (WSIB) cites page 3 of the
  OPERF report for OPERF's Fisher Lynch co-investment funds, which are on that page. The 3
  sentences to read deny an LP decision, as agent_v6 asks. No answer gives the allocation as a
  reason for a score, although agent_v6 still says the score uses it; one calls it context. WSIB
  holds 18 of the 49 top-3 positions. $1.08, $0.060 per run. Compared with the batch of
  answer_check_agent_v6.md, the mandate prompt also changed (mandate_v7).
- agent_v7 batch (2026-12-19; same 18 mandates, Sonnet, both LPs, mandate_v7;
  data/runs_batch_agent_v7.db; eval/results/answer_check_batch_2026-12-19.md and
  cost_latency.md): 17 answers, 685 figures, 122 citations, 0 errors. 11 to read: 8 sentences on
  an LP decision (7 deny one; one explains a score of 0.0 by "the signal for no re-up", naming the
  signal) and 3 rank numbers. No answer mentions the allocation or the target. One loose heading:
  "5. KSL Capital Partners V" numbers the paragraph, not the rank (6 and 7). $1.08, $0.060 per run.
  One run per batch: the changes from the 2026-12-16 batch are within run-to-run variation.
- Since agent_v7 the notes rarely mention the allocation: no answer of the 2026-12-19 batch does,
  against 4 sentences (all as context) with agent_v6 on 2026-12-16. Each LP's allocation stays on
  its line in the app and the export.
- Held-out test (5 new mandates, Sonnet, both LPs; data/eval/README.md): only 2 of the 5 reached the
  ranking, so it says little about the notes. In those 2 answers, no certain error in 91 figures
  and 18 citations; one loose sentence ("WSIB's 2026 target is expected to fall by 2029": the
  2026 target does not change, the later ones are lower).
- The notes can still group funds ("20 or more years old") instead of giving each fund's figure.
  answer_check lists such statements to read; it cannot judge them.
- The notes can say an LP "holds" a fund that OPERF marked sold. The manager history gives
  first_sold_as_of; the table and the export show the sale ("OPERF sold").

Mandates (mandate_v7, the last version before the held-out set),
eval/results/mandate_eval_*_mandate_v7_*.md:
- Sonnet: 51 of 52 mandates fully correct. Haiku: 50 of 52. One run per mandate and model, and
  results vary between runs: on "Tail-end positions: funds older than 10 years" Haiku also
  reported "tail-end" as unsupported with mandate_v4, v5 and v6, not with v7.
- A mandate that is only a fund name with no number or generic word ("NOAL") is read as a manager
  by both models. The manager is reported as not found and nothing is ranked. "NOAL fund" was not
  tested.
- Haiku copied "All KKR Asian funds" with "All": the code then reports an unknown fund instead of
  listing the funds of the family. Nothing is ranked in either case.
- These are development cases: the prompt was written from some of them. Its examples "nothing
  from TPG", "global buyout funds" and "any region" are close to three of them, and the two
  sentences added in mandate_v7 come from two failures of mandate_v6 (mandates 8 and 9 of
  mandates_v6.jsonl).
- Held-out test of mandate_v7 (data/eval/mandates_heldout_v7.jsonl, 10 mandates written by the
  user after the prompt was frozen): Sonnet 9 of 10, Haiku 10 of 10. Sonnet read "which fund in
  taiwan" as regions: asia (and Taiwan as unsupported), so the run would rank Asian funds instead
  of stopping. The prompt sends a country to unsupported_criteria only in the rule on exclusions.
- Full runs of held-out mandates 1 to 4 (Sonnet, both LPs, data/runs_heldout_v7.db,
  eval/results/answer_check_heldout_v7.md): answer_check flags 1 of 108 figures and none of 20
  citations. The flag is wrong: "NAV of -$0.4M" (TowerBrook Investors VII, WSIB p. 4: -0.446735)
  is in the data; the check now reads a minus sign before a figure, and gives 0 flags on these
  runs. The 4 answers were read, not every sentence checked by hand. One answer copies WSIB
  figures with six decimals ("$41.463075M"): the tools now give the agent amounts in $M to one
  decimal, as in the table.
- "Tail-end" alone is not a criterion: the buyer must give an age or a vintage.
- The structure of a mandate is near the limit of what the API compiles ("Schema is too complex").
  Every field is required in the schema sent to it (src/schemas.py); 17 optional fields were
  refused. A new filter can reach the limit again: try one call before an evaluation.

Ranking:
- The score has no allocation term: no evaluation can test one (it is constant for an LP at a
  date). A buyer who expects an LP above its target to sell more must read the LP lines.
- The score saturates. The age signal is 1 from 12 years and the no-successor signal is 0 or 1,
  so every fund of 12 years or more without a successor scores 1.0: 28 positions in Q2 2026 (16
  WSIB, 12 OPERF), which the score cannot tell apart.
- Equal scores are ordered by NAV, largest first. NAV is a tie-break, not a tested sale signal:
  among tied funds, the order says nothing about which is likelier to sell. The app and the
  export say so when the funds shown include equal scores.
- OPERF restated the vintage of 78 funds between reports, often by one year. In a run dated in the
  past, the score uses the vintage of that report, but the table and the mandate filter use the
  latest one.

Other limitations are noted in their section: "HIPEP" in the fund matching, co-investment vehicles
and the untested WSIB ranking in the scoring of several LPs.

## Open questions
- [x] Do commitments of EUR-denominated funds change across quarters with the exchange rate?
  No, at least for NOAL: the commitment of a EUR 200M fund is reported as $232.9M in
  Q1 2021 and in all 2024-2026 reports. It is converted once and then kept fixed.
  Contributed, distributed and NAV do move with the exchange rate. A non-round USD
  commitment is a hint of a non-USD fund.
- [ ] Allocation lower bound: confirm the 15% / 17.5% changes in June and September 2023
  (no effect on the score, which uses only the target and the upper bound).