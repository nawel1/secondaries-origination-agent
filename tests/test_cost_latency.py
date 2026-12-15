import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx2  # the HTTP client used by the anthropic SDK
import pytest
from anthropic import APIConnectionError

from eval import run_mandate_batch
from eval.cost_latency import (
    extraction_report,
    load_runs,
    model_stats,
    parse_since,
    render_markdown,
)
from eval.run_mandate_batch import run_batch
from src.agent import AgentRun, AgentStep
from src.db import connect_readonly, create_schema, insert_allocation
from src.runs import init_runs_db, save_run
from src.schemas import Mandate

PRICED = "priced-model"
UNPRICED = "unpriced-model"


def _run(run_id, model, status="ok", duration=1.0, cost=0.01, started="2026-12-01T10:00:00",
         n_steps=0, tokens=(1000, 100), calls=2):
    return AgentRun(
        run_id=run_id, started_at=datetime.fromisoformat(started).replace(tzinfo=UTC),
        model=model, mandate_text="m", status=status,
        error="APIError: boom" if status == "error" else None,
        steps=[AgentStep(name="search_positions", input={}, output={}, duration_s=0.1)
               for _ in range(n_steps)],
        n_model_calls=calls, input_tokens=tokens[0], output_tokens=tokens[1],
        cost_usd=cost, duration_s=duration,
    )


@pytest.fixture
def runs_db(tmp_path):
    """Read-only runs database with the given runs."""
    def make(runs):
        path = tmp_path / "runs.db"
        w = init_runs_db(path)
        for run in runs:
            save_run(w, run)
        w.close()
        return connect_readonly(path)
    return make


def test_percentiles_nearest_rank(runs_db):
    durations = [5.0, 1.0, 3.0, 2.0, 4.0]
    conn = runs_db([_run(f"r{i}", PRICED, duration=d, cost=d / 100)
                    for i, d in enumerate(durations)])
    s = model_stats(load_runs(conn))[PRICED]
    # n=5: p50 = 3rd value, p95 = 5th value.
    assert (s["latency_p50"], s["latency_p95"]) == (3.0, 5.0)
    assert (s["cost_p50"], s["cost_p95"]) == (0.03, 0.05)
    assert s["cost_mean"] == pytest.approx(0.03)
    assert "(n=5)" in render_markdown({PRICED: s}, {"rows": [], "missing": []})


def test_cost_per_successful_run_counts_failed_runs(runs_db):
    conn = runs_db([
        _run("a", PRICED, cost=0.04, n_steps=3, tokens=(1000, 100), calls=3),
        _run("b", PRICED, cost=0.02, n_steps=1, tokens=(3000, 300), calls=1),
        _run("c", PRICED, status="error", cost=0.03, tokens=(2000, 200), calls=0),
    ])
    s = model_stats(load_runs(conn))[PRICED]
    assert s["n"] == 3
    assert s["status"] == {"ok": 2, "max_steps": 0, "error": 1, "no_criteria": 0}
    assert s["cost_per_ok"] == pytest.approx(0.09 / 2)  # failed run's cost included
    assert s["cost_mean"] == pytest.approx(0.03)
    assert (s["input_tokens_mean"], s["output_tokens_mean"]) == (2000, 200)
    assert (s["model_calls_mean"], s["tool_calls_mean"]) == (4 / 3, 4 / 3)


def test_no_ok_run_gives_no_cost_per_successful_run(runs_db):
    conn = runs_db([_run("a", PRICED, status="error")])
    assert model_stats(load_runs(conn))[PRICED]["cost_per_ok"] is None


def test_since_filter(runs_db):
    conn = runs_db([
        _run("old", PRICED, started="2026-12-01T09:59:59"),
        _run("new", PRICED, started="2026-12-01T10:00:00"),
        _run("newer", UNPRICED, cost=None, started="2026-12-02T08:00:00"),
    ])
    assert [r["run_id"] for r in load_runs(conn)] == ["old", "new", "newer"]
    since = parse_since("2026-12-01T10:00:00")  # no zone: read as UTC
    assert [r["run_id"] for r in load_runs(conn, since)] == ["new", "newer"]
    # A zone-aware bound: 11:00+01:00 is 10:00 UTC.
    assert [r["run_id"] for r in load_runs(conn, parse_since("2026-12-01T11:00:00+01:00"))] \
        == ["new", "newer"]
    assert "Runs started at or after 2026-12-01T10:00:00+00:00" in render_markdown(
        model_stats(load_runs(conn, since)), {"rows": [], "missing": []}, since)


def test_model_with_no_price_shows_na(runs_db):
    conn = runs_db([_run("a", UNPRICED, cost=None), _run("b", PRICED, cost=0.01)])
    stats = model_stats(load_runs(conn))
    s = stats[UNPRICED]
    assert s["cost_mean"] is s["cost_p50"] is s["cost_p95"] is s["cost_per_ok"] is None
    assert s["latency_p50"] == 1.0  # latency still reported
    report = render_markdown(stats, {"rows": [], "missing": []})
    assert "Cost per run mean / p50 / p95: n/a / n/a / n/a (n=1)" in report
    assert "Cost per successful run: n/a (1 ok of 1)" in report
    assert "Cost per successful run: $0.0100 (1 ok of 1)" in report


def _operf(tmp_path, rows):
    path = tmp_path / "portfolio.db"
    w = sqlite3.connect(path)
    create_schema(w)
    w.executemany("INSERT INTO extraction_runs VALUES (?, ?, ?, ?, ?, ?)", rows)
    insert_allocation(w, {"as_of": "2026-06-30", "actual_pct": 23.1, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    w.commit()
    w.close()
    return connect_readonly(path)


def test_extraction_cost_computed_and_missing_columns_named(tmp_path):
    conn = _operf(tmp_path, [
        ("b.pdf", PRICED, "extract_v1", 2_000_000, 100_000, "2026-12-11T10:00:00Z"),
        ("a.pdf", PRICED, "extract_v1", 1_000_000, 0, "2026-12-11T09:00:00Z"),
    ])
    ext = extraction_report(conn, prices={PRICED: (2.0, 10.0)})
    assert ext["missing"] == ["cost_usd", "duration_s"]
    assert [(r["source_file"], r["cost_usd"]) for r in ext["rows"]] == [("a.pdf", 2.0),
                                                                     ("b.pdf", 5.0)]
    report = render_markdown({}, ext)
    assert "Columns not recorded: cost_usd, duration_s." in report
    assert "| **Total (2 rows)** | | | 3000000 | 100000 | $7.0000 | n/a |" in report


def test_extraction_with_unpriced_model_has_no_total_cost(tmp_path):
    conn = _operf(tmp_path, [("a.pdf", UNPRICED, "extract_v1", 10, 1, "2026-12-11T09:00:00Z")])
    report = render_markdown({}, extraction_report(conn, prices={}))
    assert "| **Total (1 rows)** | | | 10 | 1 | n/a | n/a |" in report


def test_batch_saves_failed_run_and_goes_on(tmp_path):
    """First mandate: the API fails; second: the run ends normally. Both runs are saved."""
    mandate = Mandate(strategies=["buyout"])
    parsed = SimpleNamespace(parsed_output=mandate, stop_reason="end_turn",
                             usage=SimpleNamespace(input_tokens=100, output_tokens=10))
    calls = {"n": 0}

    def parse(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise APIConnectionError(request=httpx2.Request("POST", "https://example.test"))
        return parsed

    # No position in this database: the second run ends before any other model call.
    client = SimpleNamespace(messages=SimpleNamespace(parse=parse))

    operf = _operf(tmp_path, [])
    runs_conn = init_runs_db(tmp_path / "runs.db")
    cases = [{"id": 1, "text": "first"}, {"id": 2, "text": "second"}]
    runs = run_batch(cases, client, operf, runs_conn, PRICED,
                     as_of=datetime(2026, 6, 30).date())
    assert [r.status for r in runs] == ["error", "ok"]
    saved = {r["mandate_text"]: r["status"] for r in load_runs(runs_conn)}
    assert saved == {"first": "error", "second": "ok"}


def test_no_criteria_counted_but_not_a_successful_run(runs_db):
    conn = runs_db([_run("a", PRICED, cost=0.04),
                    _run("b", PRICED, status="no_criteria", cost=0.002, calls=0)])
    s = model_stats(load_runs(conn))[PRICED]
    assert s["status"] == {"ok": 1, "max_steps": 0, "error": 0, "no_criteria": 1}
    assert s["cost_per_ok"] == pytest.approx(0.042)  # its cost counts, not as a success
    report = render_markdown({PRICED: s}, {"rows": [], "missing": []})
    assert "Runs: 2 (ok 1, max_steps 0, error 0, no_criteria 1)" in report


def _ranked(run_id, started, tool_input, **kwargs):
    run = _run(run_id, PRICED, started=started, **kwargs)
    run.steps = [AgentStep(name="score_positions", input=tool_input, output={}, duration_s=0.1)]
    return run


def test_runs_are_grouped_by_model_and_lps(runs_db):
    both = {"lps": ["OPERF", "WSIB"]}
    conn = runs_db([
        _ranked("old", "2026-12-01T09:00:00", {}, cost=0.01),  # saved before WSIB was ranked
        _ranked("a", "2026-12-01T10:00:00", both, cost=0.05),
        _run("b", PRICED, status="no_criteria", started="2026-12-01T10:01:00", cost=0.01),
        _ranked("c", "2026-12-01T10:02:00", both, cost=0.06),
    ])
    stats = model_stats(load_runs(conn))
    assert {k: s["n"] for k, s in stats.items()} == {
        f"{PRICED} (OPERF)": 1, f"{PRICED} (OPERF + WSIB)": 3}
    assert stats[f"{PRICED} (OPERF + WSIB)"]["cost_mean"] == pytest.approx(0.04)


def test_heading_names_the_prompt_recorded_or_given(runs_db):
    conn = runs_db([
        _ranked("a", "2026-12-01T10:00:00", {"lps": ["OPERF", "WSIB"]}),  # prompt not recorded
        _ranked("b", "2026-12-01T11:00:00", {"lps": ["OPERF"], "agent_prompt": "agent_v6"}),
        _run("c", PRICED, status="no_criteria", started="2026-12-01T11:01:00"),
    ])
    stats = model_stats(load_runs(conn, agent_prompt="agent_v5"))
    assert {k: s["n"] for k, s in stats.items()} == {
        f"{PRICED}, agent_v5 (OPERF + WSIB)": 1, f"{PRICED}, agent_v6 (OPERF)": 2}
    report = render_markdown(stats, {"rows": [], "missing": []})
    assert f"### {PRICED}, agent_v5 (OPERF + WSIB)" in report
    assert "All runs." not in report
    assert "WSIB reports are parsed by code (src/wsib.py): no model cost." in report


def test_report_names_the_runs_database():
    report = render_markdown({}, {"rows": [], "missing": []}, runs_db=Path("data/other.db"))
    assert "## Agent runs (data/other.db)" in report


def test_batch_options_reach_the_agent_and_the_chosen_database(tmp_path, monkeypatch):
    seen = []

    def fake_agent(text, client, conn, model, as_of, lps):
        seen.append((text, model, lps))
        return _ranked(f"r{len(seen)}", "2026-12-01T10:00:00", {"lps": lps})

    cases = tmp_path / "cases.jsonl"
    cases.write_text('{"id": 1, "text": "first"}', encoding="utf-8")
    _operf(tmp_path, []).close()
    default = tmp_path / "default.db"
    monkeypatch.setattr(run_mandate_batch, "run_agent", fake_agent)
    monkeypatch.setattr(run_mandate_batch, "make_client", lambda: None)
    monkeypatch.setattr(run_mandate_batch, "DB_PATH", tmp_path / "portfolio.db")
    monkeypatch.setattr(run_mandate_batch, "RUNS_DB_PATH", default)
    chosen = tmp_path / "batch.db"
    monkeypatch.setattr("sys.argv", ["x", "--model", PRICED, "--input", str(cases),
                                     "--lp", "OPERF", "WSIB", "--runs-db", str(chosen)])
    run_mandate_batch.main()
    assert seen == [("first", PRICED, ["OPERF", "WSIB"])]
    assert len(load_runs(connect_readonly(chosen))) == 1
    assert not default.exists()
    # Without --lp, the batch ranks both LPs; --lp OPERF for OPERF only.
    for args, lps in (([], ["OPERF", "WSIB"]), (["--lp", "OPERF"], ["OPERF"])):
        monkeypatch.setattr("sys.argv", ["x", "--model", PRICED, "--input", str(cases),
                                         "--runs-db", str(chosen), *args])
        run_mandate_batch.main()
        assert seen[-1] == ("first", PRICED, lps)


def test_heading_uses_the_prompt_saved_with_the_run(runs_db):
    run = _ranked("a", "2026-12-01T10:00:00", {"lps": ["OPERF"]})
    conn = runs_db([run.model_copy(update={"agent_prompt": "agent_v6"})])
    assert list(model_stats(load_runs(conn, agent_prompt="agent_v5"))) == [
        f"{PRICED}, agent_v6 (OPERF)"]
