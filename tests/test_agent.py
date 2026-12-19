import copy
import hashlib
import json
import re
import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx2  # the HTTP client used by the anthropic SDK
import pytest
from anthropic import APIConnectionError

from src.agent import (
    AGENT_PROMPT_PATH,
    FILTER_FIELDS,
    MANDATE_PROMPT_PATH,
    NO_CANDIDATE_ANSWER,
    has_applicable_criteria,
    parse_mandate,
    run_agent,
)
from src.db import (
    connect_readonly,
    create_schema,
    insert_allocation,
    insert_fund_profile,
    insert_position,
)
from src.extract import load_prompt
from src.report import export_markdown, ranked_table
from src.runs import init_runs_db, load_run, save_run
from src.schemas import FundProfile, Mandate
from tests.helpers import make_position

MODEL = "test-model"
PRICES = {MODEL: (3.0, 15.0)}
Q1 = date(2026, 3, 31)
BUYOUT = Mandate(strategies=["buyout"])
HISTORY = {"manager": "Advent International"}


def _usage(i: int, o: int) -> SimpleNamespace:
    return SimpleNamespace(input_tokens=i, output_tokens=o)


def _tool_use(name: str, tool_input: dict, id_: str = "t1") -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=tool_input)


def _text(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def _response(content: list, stop_reason: str, usage=(200, 20)) -> SimpleNamespace:
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=_usage(*usage))


class FakeClient:
    """messages.parse returns the mandate; messages.create returns scripted responses."""

    def __init__(self, mandate: Mandate, responses: list, parse_usage=(100, 10)):
        self.responses = list(responses)
        self.create_calls: list[dict] = []
        parsed = SimpleNamespace(parsed_output=mandate, stop_reason="end_turn",
                                 usage=_usage(*parse_usage))
        self.messages = SimpleNamespace(parse=lambda **kwargs: parsed, create=self._create)

    def _create(self, **kwargs):
        self.create_calls.append(copy.deepcopy(kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "portfolio.db"
    w = sqlite3.connect(path)
    create_schema(w)
    insert_position(w, make_position(fund_name="Advent International GPE X"), [])
    insert_position(w, make_position(fund_name="Advent International GPE X", as_of=Q1,
                                     nav_musd=200.0, source_file="operf_pe_2026Q1.pdf"), [])
    for as_of in ("2026-03-31", "2026-06-30"):
        insert_allocation(w, {"as_of": as_of, "actual_pct": 23.1, "target_pct": 20.0,
                              "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    insert_fund_profile(
        w,
        FundProfile(fund_key="advent international gpe x", manager="Advent International",
                    series="Advent International GPE", strategy="buyout", vehicle_type="direct",
                    region="global", is_evergreen=False, confidence="high"),
        [],
    )
    w.commit()
    w.close()
    ro = connect_readonly(path)
    yield ro
    ro.close()


def _run(client, conn, **kwargs):
    return run_agent("Buyout funds, any vintage", client, conn, model=MODEL, prices=PRICES,
                     **kwargs)


def _tool_results(create_call: dict) -> list[dict]:
    """tool_result blocks sent in the last user message of a create call."""
    return create_call["messages"][-1]["content"]


def test_code_ranks_then_the_model_comments(conn):
    client = FakeClient(BUYOUT, [
        _response([_tool_use("get_manager_history", HISTORY)], "tool_use"),
        _response([_text("One match: Advent International GPE X.")], "end_turn"),
    ])
    run = _run(client, conn)

    assert (run.status, run.answer) == ("ok", "One match: Advent International GPE X.")
    assert run.n_model_calls == 2
    ranking, history = run.steps
    assert (ranking.name, ranking.error) == ("score_positions", None)
    assert ranking.input == {"mandate": BUYOUT.model_dump(), "as_of": "2026-06-30", "top_n": 10,
                             "lps": ["OPERF", "WSIB"]}  # both LPs by default
    assert ranking.output["total_candidates"] == 1
    assert history.name == "get_manager_history"

    # The model gets the ranking in its first message, and a single tool.
    call = client.create_calls[0]
    assert json.dumps(ranking.output) in call["messages"][0]["content"]
    assert [t["name"] for t in call["tools"]] == ["get_manager_history"]
    assert call["system"] == load_prompt(Path("prompts/agent_v7.md"))
    [result] = _tool_results(client.create_calls[1])
    assert result["tool_use_id"] == "t1"
    assert "is_error" not in result
    assert json.loads(result["content"]) == history.output


def test_ranking_uses_the_report_date_of_the_run(conn):
    run = _run(FakeClient(BUYOUT, [_response([_text("Done.")], "end_turn")]), conn, as_of=Q1)
    [ranking] = run.steps
    assert ranking.input["as_of"] == ranking.output["as_of"] == "2026-03-31"
    assert ranking.output["funds"][0]["nav_musd"] == 200.0  # not the latest report


def test_ranking_error_ends_the_run_before_any_model_call(conn):
    # No allocation on or before this date: score_positions raises.
    client = FakeClient(BUYOUT, [])
    run = _run(client, conn, as_of=date(2025, 12, 31))
    assert run.status == "error"
    assert "no allocation row" in run.error
    assert run.steps[0].error == run.error
    assert client.create_calls == []
    assert (run.input_tokens, run.output_tokens) == (100, 10)  # the parse still counts


def test_mandate_with_only_an_exclusion_is_ranked(conn):
    client = FakeClient(Mandate(exclude_regions=["asia"]),
                        [_response([_text("Done.")], "end_turn")])
    run = _run(client, conn)
    assert run.status == "ok"
    assert run.steps[0].output["total_candidates"] == 1


@pytest.mark.parametrize("field", ["regions", "exclude_regions"])
def test_parsed_region_other_ends_the_run_as_error(conn, field):
    client = FakeClient(Mandate(strategies=["buyout"], **{field: ["other"]}), [])
    run = _run(client, conn)
    assert run.status == "error"
    assert 'mandate parsed with region "other"' in run.error
    assert (run.steps, client.create_calls) == ([], [])


def test_parsed_strategy_other_is_accepted(conn):
    run = _run(FakeClient(Mandate(strategies=["other"]), []), conn)
    assert run.status == "ok"


def test_table_and_export_read_the_ranking_step(conn):
    run = _run(FakeClient(BUYOUT, [_response([_text("Done.")], "end_turn")]), conn)
    [row] = ranked_table(run)
    assert (row["rank"], row["fund_key"]) == (1, "advent international gpe x")
    saved = {("OPERF", "advent international gpe x"): {"decision": "shortlist", "note": "call"}}
    assert ("| 1 | Advent International GPE X | OPERF | Advent International |"
            in export_markdown(run, saved))


@pytest.mark.parametrize(("tool", "tool_input", "message"), [
    ("get_manager_history", {"manager": ""}, "ValidationError"),
    ("score_positions", {"mandate": {}}, "unknown tool"),  # the model cannot rank
])
def test_tool_error_is_returned_as_is_error_then_final_answer(conn, tool, tool_input, message):
    client = FakeClient(BUYOUT, [
        _response([_tool_use(tool, tool_input)], "tool_use"),
        _response([_text("Done.")], "end_turn"),
    ])
    run = _run(client, conn)

    assert run.status == "ok"
    assert message in run.steps[1].error
    [result] = _tool_results(client.create_calls[1])
    assert result["is_error"] is True
    assert message in result["content"]
    assert len(ranked_table(run)) == 1  # the ranking of the code still stands


def test_max_steps_reached(conn):
    tool_call = [_tool_use("get_manager_history", HISTORY)]
    client = FakeClient(BUYOUT, [_response(tool_call, "tool_use") for _ in range(3)])
    run = _run(client, conn, max_steps=3)

    assert run.status == "max_steps"
    assert run.n_model_calls == 3
    assert len(run.steps) == 3  # ranking + 2: tools of the last call are not run


def test_tokens_and_cost_summed_over_parse_and_calls(conn):
    client = FakeClient(Mandate(strategies=["buyout"]), [
        _response([_tool_use("get_manager_history", HISTORY)], "tool_use", (200, 20)),
        _response([_text("Done.")], "end_turn", (300, 30)),
    ], parse_usage=(100, 10))
    run = _run(client, conn)

    assert (run.input_tokens, run.output_tokens) == (600, 60)
    assert run.cost_usd == pytest.approx((600 * 3.0 + 60 * 15.0) / 1_000_000)


def test_no_matching_candidate_ends_ok_without_a_model_call(conn):
    client = FakeClient(Mandate(strategies=["venture"]), [])
    run = _run(client, conn)

    assert run.status == "ok"
    assert run.answer == NO_CANDIDATE_ANSWER
    assert run.steps[0].output["total_candidates"] == 0
    assert (client.create_calls, run.n_model_calls) == ([], 0)
    assert run.cost_usd == pytest.approx(450 / 1_000_000)  # parsing only


def test_api_error_gives_status_error(conn):
    error = APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
    run = _run(FakeClient(Mandate(strategies=["buyout"]), [error]), conn)

    assert run.status == "error"
    assert "APIConnectionError" in run.error
    assert (run.input_tokens, run.output_tokens) == (100, 10)  # the parse still counts


def test_runs_are_saved_including_failed_ones(conn, tmp_path):
    ok = _run(FakeClient(Mandate(strategies=["buyout"]), [
        _response([_text("Done.")], "end_turn"),
    ]), conn)
    failed = _run(FakeClient(Mandate(strategies=["buyout"]), [
        APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
    ]), conn)

    runs_conn = init_runs_db(tmp_path / "runs.db")
    save_run(runs_conn, ok)
    save_run(runs_conn, failed)

    rows = dict(runs_conn.execute("SELECT run_id, status FROM runs").fetchall())
    assert rows == {ok.run_id: "ok", failed.run_id: "error"}
    steps = runs_conn.execute("SELECT run_id, name, output FROM run_steps").fetchall()
    assert {(r[0], r[1]) for r in steps} == {
        (ok.run_id, "score_positions"), (failed.run_id, "score_positions")
    }
    assert json.loads(steps[0][2])["total_candidates"] == 1


def test_runs_db_refuses_portfolio_db(tmp_path):
    with pytest.raises(ValueError):
        init_runs_db(tmp_path / "portfolio.db")


def test_parse_mandate_uses_the_given_prompt(tmp_path):
    prompt = tmp_path / "mandate_test.md"
    prompt.write_text("Test mandate prompt.", encoding="utf-8")
    calls = []
    parsed = SimpleNamespace(parsed_output=Mandate(), stop_reason="end_turn", usage=_usage(1, 1))
    client = SimpleNamespace(messages=SimpleNamespace(
        parse=lambda **kwargs: calls.append(kwargs) or parsed))

    parse_mandate("Buyout funds", client, MODEL, prompt)
    parse_mandate("Buyout funds", client, MODEL)

    assert calls[0]["system"] == "Test mandate prompt."
    assert calls[1]["system"].startswith("# Role")
    assert "latin_america" in calls[1]["system"]  # default is mandate_v7


# One valid value per filter field; a new Mandate field fails here until it is added.
FILTER_VALUES = {
    "vintage_min": 2010, "vintage_max": 2015, "age_min_years": 5, "age_max_years": 10,
    "nav_min_musd": 1.0, "nav_max_musd": 50.0, "tvpi_min": 1.5, "tvpi_max": 2.0,
    "include_managers": ["KKR"], "exclude_managers": ["TPG"], "include_funds": ["TPG Growth V"],
    "strategies": ["buyout"],
    "vehicle_types": ["direct"], "regions": ["global"], "exclude_strategies": ["venture"],
    "exclude_vehicle_types": ["secondaries"], "exclude_regions": ["asia"],
}


def test_filter_fields_derived_from_mandate():
    assert set(FILTER_FIELDS) == set(FILTER_VALUES)


def test_no_applicable_criteria():
    assert not has_applicable_criteria(Mandate())
    assert not has_applicable_criteria(Mandate(unsupported_criteria=["managers KKR or Apollo"]))


@pytest.mark.parametrize("field", FILTER_FIELDS)
def test_each_filter_field_alone_is_applicable(field):
    assert has_applicable_criteria(Mandate(**{field: FILTER_VALUES[field]}))


def test_no_criteria_stops_before_the_tool_loop(conn):
    mandate = Mandate(unsupported_criteria=["managers KKR or Apollo"])
    client = FakeClient(mandate, [], parse_usage=(100, 10))
    run = _run(client, conn)

    assert run.status == "no_criteria"
    assert client.create_calls == []
    assert run.n_model_calls == 0
    assert run.steps == []
    assert run.answer.startswith("No criterion of this mandate can be applied by this tool")
    assert "- managers KKR or Apollo" in run.answer
    # Parsing cost is still recorded: (100 * 3 + 10 * 15) / 1e6.
    assert (run.input_tokens, run.output_tokens) == (100, 10)
    assert run.cost_usd == pytest.approx(450 / 1_000_000)


def test_chosen_lps_reach_the_ranking_and_the_manager_history(conn, monkeypatch):
    seen = []
    monkeypatch.setattr("src.agent.get_manager_history",
                        lambda conn, manager, lps, as_of: seen.append((lps, as_of)) or {})
    client = FakeClient(BUYOUT, [
        _response([_tool_use("get_manager_history", HISTORY)], "tool_use"),
        _response([_text("Done.")], "end_turn"),
    ])
    run = _run(client, conn, lps=("OPERF",))
    assert run.steps[0].input["lps"] == ["OPERF"]
    assert run.steps[0].output["funds"][0]["lp"] == "OPERF"
    assert seen == [(("OPERF",), date(2026, 6, 30))]


def test_no_report_of_the_chosen_lp_ends_the_run_before_any_call(conn, monkeypatch):
    monkeypatch.setattr("src.agent.lp_reports", lambda conn, as_of: {"OPERF": as_of, "WSIB": None})
    client = FakeClient(BUYOUT, [])
    run = _run(client, conn, lps=("WSIB",))
    assert (run.status, run.steps, run.input_tokens) == ("ok", [], 0)
    assert run.answer == "No report of WSIB on or before 2026-06-30: nothing to rank."


# Managers


def _parsed(**fields) -> FakeClient:
    return FakeClient(Mandate(**fields), [_response([_text("Done.")], "end_turn")])


def test_managers_are_matched_before_the_ranking(conn):
    run = _run(_parsed(include_managers=["Advent", "EQT"]), conn)
    assert run.status == "ok"
    assert run.mandate.include_managers == ["Advent International"]
    assert run.mandate.unsupported_criteria == [
        'manager "EQT": no fund of this manager in the data']
    [ranking] = run.steps
    assert ranking.input["managers_asked"] == {"Advent International": "Advent"}
    assert ranking.output["manager_candidates"] == {"Advent International": 1}
    md = export_markdown(run, {})
    assert "- Managers: Advent International (asked: Advent; 1 candidate)" in md
    assert '- manager "EQT": no fund of this manager in the data' in md


@pytest.mark.parametrize("other", [{}, {"strategies": ["buyout"]}])
def test_unknown_managers_only_never_widen_the_search(conn, other):
    client = FakeClient(Mandate(include_managers=["EQT", "Triton"], **other), [])
    run = _run(client, conn)
    assert (run.status, run.steps, client.create_calls) == ("no_criteria", [], [])
    assert run.answer.startswith("None of the managers or funds asked for could be matched")
    assert run.answer.count("EQT") == run.answer.count("Triton") == 1


def test_excluding_only_an_unknown_manager_is_not_a_criterion(conn):
    run = _run(FakeClient(Mandate(exclude_managers=["EQT"]), []), conn)
    assert run.status == "no_criteria"
    assert 'excluded manager "EQT"' in run.answer


def test_no_candidate_answer_names_the_managers(conn):
    run = _run(_parsed(include_managers=["Advent"], vintage_max=1990), conn)
    assert run.answer == NO_CANDIDATE_ANSWER + " Managers: Advent International."


# Funds


GPE_X = "advent international gpe x"


def test_funds_are_matched_before_the_ranking(conn):
    client = _parsed(include_funds=["Advent International GPE X", "BCP VII"])
    run = _run(client, conn)
    assert run.status == "ok"
    assert run.mandate.include_funds == [GPE_X]
    assert run.mandate.unsupported_criteria == ['fund "BCP VII": no fund of this name in the data']
    [ranking] = run.steps
    assert ranking.output["fund_status"] == {GPE_X: {"OPERF": "candidate",
                                                     "WSIB": "no report yet"}}
    # The model reads the name of the fund, not its key.
    message = client.create_calls[0]["messages"][0]["content"]
    assert '"include_funds": [\n    "Advent International GPE X"\n  ]' in message


def test_unknown_funds_only_never_widen_the_search(conn):
    client = FakeClient(Mandate(include_funds=["BCP VII"], strategies=["buyout"]), [])
    run = _run(client, conn)
    assert (run.status, run.steps, client.create_calls) == ("no_criteria", [], [])
    assert 'fund "BCP VII"' in run.answer


def test_an_unknown_manager_does_not_stop_a_known_fund(conn):
    parsed = _parsed(include_managers=["EQT"], include_funds=["Advent International GPE X"])
    run = _run(parsed, conn)
    assert (run.status, run.mandate.include_managers) == ("ok", [])
    assert run.steps[0].output["total_candidates"] == 1


def test_no_candidate_answer_says_what_each_lp_holds(conn):
    run = _run(_parsed(include_funds=["Advent International GPE X"], vintage_max=1990), conn)
    assert run.answer == (NO_CANDIDATE_ANSWER + " Advent International GPE X "
                          "(OPERF: ruled out by another criterion, WSIB: no report yet).")


# Prompt versions


@pytest.mark.parametrize("mandate", [BUYOUT, Mandate()])  # ranked, and stopped before it
def test_each_run_records_both_prompts(conn, tmp_path, mandate):
    run = _run(FakeClient(mandate, [_response([_text("Done.")], "end_turn")]), conn)
    runs_conn = init_runs_db(tmp_path / "runs.db")
    save_run(runs_conn, run)
    saved = load_run(runs_conn, run.run_id)
    assert saved.mandate_prompt == MANDATE_PROMPT_PATH.stem == "mandate_v7"
    assert saved.agent_prompt == AGENT_PROMPT_PATH.stem


@pytest.mark.parametrize(("name", "digest"), [
    ("mandate_v5", "9d6f53c216f7696334cfb0104009cb0335a898dc34023f81d6acfd453290f2ad"),
    ("mandate_v6", "281c2627415177d834ab987002e0ad18f795693f128d6c25f07aa32e03615f7b"),
    ("mandate_v7", "54ab1412f5337079e9e419e1eb73b99481f3e72246931967ba13f3da12e7bee2"),
    ("agent_v6", "12fda6cdbc6dafd02840dab9163aaebeec740c1b63af17ac3be8617db059292f"),
    ("agent_v7", "056ab0b4bc5d40d7f408de7441a41cef4f0f0e2227eaf2ec0d6f3d771b08685e"),
])
def test_used_prompt_is_unchanged(name, digest):
    text = load_prompt(Path(f"prompts/{name}.md")).replace("\r\n", "\n")
    assert hashlib.sha256(text.encode()).hexdigest() == digest


@pytest.mark.parametrize("name", ["mandate_v6", "mandate_v7"])
def test_examples_are_not_in_the_test_mandates(name):
    prompt = load_prompt(Path(f"prompts/{name}.md"))
    assert "include_funds" in prompt
    assert not re.search(r"Silver Lake|Rh[oô]ne|Vista|KKR|BCP|NOAL|General Atlantic|Francisco"
                         r"|Cinven (?:Fund )?VI|latest", prompt)


def test_mandate_v4_is_unchanged_and_v5_keeps_its_examples_apart_from_the_test_mandates():
    v4 = load_prompt(Path("prompts/mandate_v4.md")).replace("\r\n", "\n")
    assert hashlib.sha256(v4.encode()).hexdigest() == (
        "479ab462eb89cd27421c4c5c1c7a19624e051b1eeb5cf9d73cdd2c6090a1f02e")
    v5 = load_prompt(Path("prompts/mandate_v5.md"))
    assert "exclude_managers" in v5
    assert '"nothing from TPG" -> exclude_managers: TPG' in v5  # asked for, close to case 9
    assert not re.search(r"KKR|Apollo|Warburg|Rh[oô]ne|Affinity|Carlyle|\bOak\b", v5)


def test_agent_v7_keeps_the_allocation_out_of_the_score():
    """Since 2026-12-16 the score has no allocation term: agent_v6 still said it had one."""
    v6, v7 = (load_prompt(Path(f"prompts/{n}.md")) for n in ("agent_v6", "agent_v7"))
    assert "uses only that LP's\n  allocation and portfolio" in v6.replace("\r\n", "\n")
    assert "allocation and portfolio" not in v7
    assert "never present them as a\n  reason for a score or a rank" in v7.replace("\r\n", "\n")
