# Secondaries Origination Agent

Origination agent for LP-led secondaries, built on the public quarterly private equity
reports of the Oregon Public Employees Retirement Fund (OPERF). A second LP, the Washington
State Investment Board (WSIB), can be ranked too, alone or with OPERF. Source data
notes: docs/data_notes.md.

## Stack
Python 3.11 on Windows (PowerShell), anthropic, pydantic, pdfplumber, SQLite, Streamlit,
pytest, ruff. Run scripts as modules from the repo root: `python -m scripts.run_agent`.
requirements.txt holds what the app needs, requirements-dev.txt the development tools (pytest,
ruff); CI installs both. The Dockerfile installs only requirements.txt, builds portfolio.db from
data/interim with the API blocked, and keeps runs.db on a volume (RUNS_DB=/app/runs/runs.db).

## Architecture
PDF -> extraction -> checks -> data/portfolio.db -> classification (+ corrections)
-> rule-based score -> agent -> Streamlit UI with human validation.
One extraction function per source, both returning Position records: Claude for OPERF
(src/extract.py), a parser for WSIB (src/wsib.py). The checks run on those records.
OPERF rows go to the positions table; WSIB rows to other_lp_positions, then added up by fund
in other_lp_funds (src/other_lp.py). score_lps (src/tools.py) scores each LP on its own
successor funds; its allocation is context, never part of the score. A run ranks both LPs by
default, in the app, the command line
(scripts/run_agent.py) and the batch (eval/run_mandate_batch.py); `--lp OPERF` for OPERF only.
A position is an LP and a fund: decisions in runs.db are keyed by run, LP and fund.
fund_matches links each WSIB fund to its OPERF fund (src/matching.py): manual corrections,
then identical names in code, then Claude among the candidates the code proposes.
The model parses the mandate (mandate_v7). Code then matches the names it copied: managers
(src/manager_filter.py, with config/manager_aliases.csv for other names of a firm) and fund
names (src/fund_filter.py); an unknown or ambiguous name is reported, never guessed, and a
mandate whose names all fail stops instead of searching everything. Managers and funds add up;
the other criteria then apply. Code ranks every candidate (score_positions) and passes the
ranking to the model (agent_v7), whose only tool is get_manager_history. Runs, decisions and the
two prompt versions of each run are stored in data/runs.db.
eval/answer_check.py checks the analyst notes of saved runs: every figure, date and cited page
must be in the data given to the model (presence, not the label it is quoted under); comparisons
and group statements are listed to read.
Prompts in use: extract_v1, classify_v3 (new funds only; current profiles come from
classify_v2), classify_v4 (funds only WSIB holds), match_v1, mandate_v7, agent_v7.

## Rules
- The LLM extracts, classifies and explains. Code computes and ranks. The model may
  normalize a format (parentheses, "bn"), never compute a value (TVPI, age -> vintage,
  the complement of an exclusion).
- Rules that must always hold go in code with a test, not only in a prompt.
- Table, summary and export figures come from tool results. The analyst notes are the
  model's text: every figure in them must come from the ranking or a tool result, with
  its page when there is one.
- Every extracted value keeps its source file and page. The allocation has a source URL
  in config/allocation.csv instead. Amounts in millions of USD (_musd).
- Raw data is never rewritten. Manual fixes go in data/eval/fund_profiles_corrections.csv
  and data/eval/fund_matches_corrections.csv, renames in config/fund_aliases.csv, other names
  of a manager in config/manager_aliases.csv. The agent's tools open portfolio.db read-only.
- Adding an OPERF quarter: put the PDF in data/raw/operf/, add its OPERF and WSIB rows to
  config/allocation.csv (target in force at that date), then build_db, classify_funds,
  build_db. Adding a WSIB report: put the PDF in data/raw/wsib/, add it to WSIB_PATHS in
  scripts/build_db.py, then build_db. In both cases, if build_db warns about funds to match:
  match_funds, build_db. If it then warns about funds to classify: classify_other_lp, build_db.
- A prompt that has been used is never edited: create a new version in prompts/.
- After any change to a schema sent to the API (e.g. a new Mandate field), make one real API
  call before an evaluation or a run: the API can refuse a schema ("Schema is too complex").
  Every Mandate field is required in the schema sent, for that reason.
- IRR is never used in the score. Use the computed TVPI, never the printed one.
- The API key comes only from ANTHROPIC_API_KEY. No API calls in tests.
- Never commit *.db, .env or lessons.md.

## Workflow
- Propose a plan and wait for approval before changing code.
- Small steps, minimal code, no new dependency without asking.
- Code, names and docs in English; short comments.
- After a change: pytest and ruff.