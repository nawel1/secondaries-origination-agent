"""The example runs shipped with the repository open with the current code (no API call)."""

import json
from datetime import date
from pathlib import Path

import pytest

from src.agent import AGENT_PROMPT_PATH, MANDATE_PROMPT_PATH
from src.db import connect_readonly
from src.report import (
    coverage,
    criteria,
    export_markdown,
    lp_lines,
    name_details,
    ranked_table,
    shortlist_rows,
)
from src.runs import list_runs, load_run

EXAMPLES = Path("data/example_runs.db")
MANDATES = Path("data/example_mandates.jsonl")


@pytest.fixture
def examples():
    conn = connect_readonly(EXAMPLES)
    yield conn
    conn.close()


def test_examples_are_the_listed_mandates_and_stay_small(examples):
    texts = [json.loads(line)["text"] for line in MANDATES.read_text(encoding="utf-8").splitlines()]
    assert sorted(r["mandate_text"] for r in list_runs(examples)) == sorted(texts)
    assert EXAMPLES.stat().st_size < 500_000


@pytest.mark.parametrize("index", range(5))
def test_every_example_opens_with_the_current_code(examples, index):
    run = load_run(examples, list_runs(examples)[index]["run_id"])
    assert (run.status, run.as_of, run.model) == ("ok", date(2026, 6, 30), "claude-sonnet-5-5")
    assert (run.mandate_prompt, run.agent_prompt) == (
        MANDATE_PROMPT_PATH.stem, AGENT_PROMPT_PATH.stem)
    rows = ranked_table(run)
    assert rows and run.answer
    assert coverage(run).startswith("Top ")
    assert lp_lines(run)
    applied, _ = criteria(run.mandate, name_details(run))
    assert applied
    table = shortlist_rows(rows, {})
    assert [r["#"] for r in table] == list(range(1, len(rows) + 1))
    assert "## Shortlisted funds" in export_markdown(run, {})
