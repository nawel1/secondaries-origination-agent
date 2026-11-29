# Secondaries Origination Agent

An origination agent for LP-led secondaries, built on the public quarterly private equity
portfolio reports of the Oregon Public Employees Retirement Fund (OPERF).
The full specification is in docs/; notes on the source data are in docs/data_notes.md.

## Stack
Python 3.12, anthropic, pydantic, pdfplumber, SQLite, Streamlit, pytest, ruff.

## Rules
- The LLM extracts and explains. Code computes (TVPI, DPI, score). Never let the LLM do arithmetic.
- Every extracted value keeps its source file and page number.
- Amounts are in millions of USD; amount fields use the _musd suffix.
- Never reject a row because contributed > commitment: flag it only.
- A row marked with an asterisk (*) is a fund sold on the secondary market: set sold_secondary = true.
- "NM" / "n.m." means not meaningful: store TVPI and IRR as null.
- IRR is never used in the score.
- Every calculation function has a pytest test.
- Prompts live in prompts/, one file per version (e.g. extract_v1.md).
- The API key comes only from the ANTHROPIC_API_KEY environment variable. Never hard-code it.

## Style
- Code, names, comments and docs in English. Keep comments short.
- Explain each change before applying it.
- Work in small steps: one function or one module at a time.