from datetime import UTC, date, datetime

import pytest

from src.agent import AgentRun, AgentStep
from src.runs import (
    get_validations,
    init_runs_db,
    list_runs,
    load_run,
    save_run,
    save_validation,
)
from src.schemas import Mandate


def _run(run_id: str, started_at: datetime, **overrides) -> AgentRun:
    fields = {
        "run_id": run_id,
        "started_at": started_at,
        "model": "test-model",
        "mandate_text": "Buyout funds older than 10 years",
        "mandate": Mandate(strategies=["buyout"], age_min_years=10,
                           unsupported_criteria=["healthcare"]),
        "as_of": date(2026, 6, 30),
        "answer": "Two funds.",
        "steps": [
            AgentStep(name="search_positions", input={"mandate": {}},
                      output={"total": 2, "positions": []}, duration_s=0.01),
            AgentStep(name="get_source_page", input={"source_file": "x.pdf", "page_number": 1},
                      error="ValueError: page not found", duration_s=0.02),
        ],
        "n_model_calls": 3,
        "input_tokens": 1000,
        "output_tokens": 200,
        "cost_usd": 0.004,
        "duration_s": 5.5,
    }
    return AgentRun(**{**fields, **overrides})


@pytest.fixture
def conn(tmp_path):
    c = init_runs_db(tmp_path / "runs.db")
    yield c
    c.close()


def test_load_run_round_trip(conn):
    run = _run("r1", datetime(2026, 12, 1, 10, 0, tzinfo=UTC))
    save_run(conn, run)
    assert load_run(conn, "r1") == run


def test_load_run_without_mandate_round_trip(conn):
    run = _run("r2", datetime(2026, 12, 1, tzinfo=UTC), mandate=None, as_of=None,
               status="error", error="APIConnectionError: Connection error.", steps=[])
    save_run(conn, run)
    assert load_run(conn, "r2") == run


def test_load_run_unknown_raises(conn):
    with pytest.raises(ValueError, match="run not found"):
        load_run(conn, "missing")


def test_list_runs_newest_first(conn):
    save_run(conn, _run("old", datetime(2026, 12, 1, tzinfo=UTC)))
    save_run(conn, _run("new", datetime(2026, 12, 3, tzinfo=UTC)))
    save_run(conn, _run("mid", datetime(2026, 12, 2, tzinfo=UTC)))
    runs = list_runs(conn)
    assert [r["run_id"] for r in runs] == ["new", "mid", "old"]
    assert set(runs[0]) == {"run_id", "started_at", "mandate_text", "status", "cost_usd"}


def test_validation_upsert_replaces_decision(conn):
    save_run(conn, _run("r1", datetime(2026, 12, 1, tzinfo=UTC)))
    save_validation(conn, "r1", "OPERF", "usv 2014", "shortlist", "first look")
    save_validation(conn, "r1", "OPERF", "usv 2014", "reject", "too small")
    save_validation(conn, "r1", "OPERF", "advent international gpe x", "undecided")

    validations = get_validations(conn, "r1")
    assert validations["OPERF", "usv 2014"]["decision"] == "reject"
    assert validations["OPERF", "usv 2014"]["note"] == "too small"
    assert validations["OPERF", "advent international gpe x"]["note"] == ""
    assert conn.execute("SELECT COUNT(*) FROM validations").fetchone()[0] == 2


def test_same_fund_at_two_lps_keeps_two_decisions(conn):
    save_run(conn, _run("r1", datetime(2026, 12, 1, tzinfo=UTC)))
    save_validation(conn, "r1", "OPERF", "kkr asian fund iii", "shortlist", "OPERF note")
    save_validation(conn, "r1", "WSIB", "kkr asian fund iii", "reject")
    validations = get_validations(conn, "r1")
    assert validations["OPERF", "kkr asian fund iii"]["decision"] == "shortlist"
    assert validations["WSIB", "kkr asian fund iii"]["decision"] == "reject"


def test_validation_unknown_decision_raises(conn):
    with pytest.raises(ValueError, match="decision"):
        save_validation(conn, "r1", "OPERF", "usv 2014", "maybe")


def test_no_criteria_status_round_trip(conn):
    run = _run("nc", datetime(2026, 7, 1, tzinfo=UTC), status="no_criteria", steps=[],
               n_model_calls=0, as_of=None, answer="No criterion of this mandate can be applied.")
    save_run(conn, run)
    assert load_run(conn, "nc") == run


def test_prompt_columns_are_added_to_an_older_database_without_losing_rows(tmp_path):
    path = tmp_path / "old.db"
    conn = init_runs_db(path)
    save_run(conn, _run("old", datetime(2026, 12, 1, tzinfo=UTC)))
    save_validation(conn, "old", "OPERF", "usv 2014", "shortlist", "note")
    for column in ("mandate_prompt", "agent_prompt"):
        conn.execute(f"ALTER TABLE runs DROP COLUMN {column}")
    conn.commit()
    conn.close()

    for _ in range(2):  # opening it again changes nothing
        conn = init_runs_db(path)
        assert load_run(conn, "old") == _run("old", datetime(2026, 12, 1, tzinfo=UTC))
        assert get_validations(conn, "old")["OPERF", "usv 2014"]["note"] == "note"
    save_run(conn, _run("new", datetime(2026, 12, 2, tzinfo=UTC), mandate_prompt="mandate_v5",
                        agent_prompt="agent_v6"))
    assert load_run(conn, "new").mandate_prompt == "mandate_v5"
