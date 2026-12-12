import sqlite3
from datetime import UTC, date, datetime

import pytest

from src.agent import AgentRun, AgentStep
from src.runs import (
    RUNS_TABLE,
    SCHEMA,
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
    save_validation(conn, "r1", "usv 2014", "shortlist", "first look")
    save_validation(conn, "r1", "usv 2014", "reject", "too small")
    save_validation(conn, "r1", "advent international gpe x", "undecided")

    validations = get_validations(conn, "r1")
    assert validations["usv 2014"]["decision"] == "reject"
    assert validations["usv 2014"]["note"] == "too small"
    assert validations["advent international gpe x"]["note"] == ""
    assert conn.execute("SELECT COUNT(*) FROM validations").fetchone()[0] == 2


def test_validation_unknown_decision_raises(conn):
    with pytest.raises(ValueError, match="decision"):
        save_validation(conn, "r1", "usv 2014", "maybe")


def test_no_criteria_status_round_trip(conn):
    run = _run("nc", datetime(2026, 7, 1, tzinfo=UTC), status="no_criteria", steps=[],
               n_model_calls=0, as_of=None, answer="No criterion of this mandate can be applied.")
    save_run(conn, run)
    assert load_run(conn, "nc") == run


OLD_RUNS_TABLE = RUNS_TABLE.format(name="runs", statuses="'ok', 'max_steps', 'error'")


def test_migration_keeps_runs_steps_and_validations(tmp_path):
    path = tmp_path / "runs.db"
    old = sqlite3.connect(path)
    old.executescript(OLD_RUNS_TABLE + SCHEMA.split(";", 1)[1])  # runs.db before no_criteria
    save_run(old, _run("a", datetime(2026, 7, 1, tzinfo=UTC)))
    save_run(old, _run("b", datetime(2026, 7, 2, tzinfo=UTC)))
    save_validation(old, "a", "fund x", "shortlist", "good")
    save_validation(old, "b", "fund y", "reject")
    with pytest.raises(sqlite3.IntegrityError):
        save_run(old, _run("nc", datetime(2026, 7, 3, tzinfo=UTC), status="no_criteria"))
    old.close()

    conn = init_runs_db(path)
    assert "'no_criteria'" in conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'runs'").fetchone()[0]
    assert [r["run_id"] for r in list_runs(conn)] == ["b", "a"]
    assert len(load_run(conn, "a").steps) == 2
    assert get_validations(conn, "a")["fund x"]["decision"] == "shortlist"
    assert get_validations(conn, "b")["fund y"]["decision"] == "reject"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    save_run(conn, _run("nc", datetime(2026, 7, 3, tzinfo=UTC), status="no_criteria"))
    conn.close()

    # A second open does not rebuild again.
    conn = init_runs_db(path)
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 3
    conn.close()
