import copy
import json
import sqlite3
from datetime import date
from types import SimpleNamespace

import httpx2  # the HTTP client used by the anthropic SDK
import pytest
from anthropic import APIConnectionError

from src.agent import FILTER_FIELDS, has_applicable_criteria, parse_mandate, run_agent
from src.db import connect_readonly, create_schema, insert_fund_profile, insert_position
from src.runs import init_runs_db, save_run
from src.schemas import FundProfile, Mandate
from tests.helpers import make_position

MODEL = "test-model"
PRICES = {MODEL: (3.0, 15.0)}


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
    path = tmp_path / "operf.db"
    w = sqlite3.connect(path)
    create_schema(w)
    insert_position(w, make_position(fund_name="Advent International GPE X"), [])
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


def test_tool_call_then_final_answer(conn):
    client = FakeClient(Mandate(strategies=["buyout"]), [
        _response([_tool_use("search_positions", {"mandate": {"strategies": ["buyout"]}})],
                  "tool_use"),
        _response([_text("One match: Advent International GPE X.")], "end_turn"),
    ])
    run = _run(client, conn)

    assert (run.status, run.answer) == ("ok", "One match: Advent International GPE X.")
    assert run.n_model_calls == 2
    [step] = run.steps
    assert step.name == "search_positions"
    assert step.error is None
    assert step.output["total"] == 1
    first_user = client.create_calls[0]["messages"][0]["content"]
    assert "2026-06-30" in first_user
    [result] = _tool_results(client.create_calls[1])
    assert result["tool_use_id"] == "t1"
    assert "is_error" not in result
    assert json.loads(result["content"])["total"] == 1


def test_tool_error_is_returned_as_is_error_then_final_answer(conn):
    client = FakeClient(Mandate(strategies=["buyout"]), [
        _response([_tool_use("get_source_page", {"source_file": "x.pdf", "page_number": 1})],
                  "tool_use"),
        _response([_text("The page could not be found.")], "end_turn"),
    ])
    run = _run(client, conn)

    assert run.status == "ok"
    assert "not found" in run.steps[0].error
    [result] = _tool_results(client.create_calls[1])
    assert result["is_error"] is True
    assert "not found" in result["content"]


def test_max_steps_reached(conn):
    tool_call = [_tool_use("search_positions", {"mandate": {"strategies": ["buyout"]}})]
    client = FakeClient(Mandate(strategies=["buyout"]), [_response(tool_call, "tool_use") for _ in range(3)])
    run = _run(client, conn, max_steps=3)

    assert run.status == "max_steps"
    assert run.n_model_calls == 3
    assert len(run.steps) == 2  # tools of the last call are not run


def test_tokens_and_cost_summed_over_parse_and_calls(conn):
    client = FakeClient(Mandate(strategies=["buyout"]), [
        _response([_tool_use("search_positions", {"mandate": {"strategies": ["buyout"]}})], "tool_use", (200, 20)),
        _response([_text("Done.")], "end_turn", (300, 30)),
    ], parse_usage=(100, 10))
    run = _run(client, conn)

    assert (run.input_tokens, run.output_tokens) == (600, 60)
    assert run.cost_usd == pytest.approx((600 * 3.0 + 60 * 15.0) / 1_000_000)


def test_no_match_mandate_ends_ok(conn):
    client = FakeClient(Mandate(strategies=["venture"]), [
        _response([_tool_use("search_positions", {"mandate": {"strategies": ["venture"]}})],
                  "tool_use"),
        _response([_text("No fund matches this mandate.")], "end_turn"),
    ])
    run = _run(client, conn)

    assert run.status == "ok"
    assert run.steps[0].output["total"] == 0
    assert run.answer == "No fund matches this mandate."


def test_api_error_gives_status_error(conn):
    error = APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
    run = _run(FakeClient(Mandate(strategies=["buyout"]), [error]), conn)

    assert run.status == "error"
    assert "APIConnectionError" in run.error
    assert (run.input_tokens, run.output_tokens) == (100, 10)  # the parse still counts


def test_runs_are_saved_including_failed_ones(conn, tmp_path):
    ok = _run(FakeClient(Mandate(strategies=["buyout"]), [
        _response([_tool_use("search_positions", {"mandate": {"strategies": ["buyout"]}})], "tool_use"),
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
    assert [(r[0], r[1]) for r in steps] == [(ok.run_id, "search_positions")]
    assert json.loads(steps[0][2])["total"] == 1


def test_runs_db_refuses_operf_db(tmp_path):
    with pytest.raises(ValueError):
        init_runs_db(tmp_path / "operf.db")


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
    assert "Exclusions" in calls[1]["system"]  # default is mandate_v2


# One valid value per filter field; a new Mandate field fails here until it is added.
FILTER_VALUES = {
    "vintage_min": 2010, "vintage_max": 2015, "age_min_years": 5, "age_max_years": 10,
    "nav_min_musd": 1.0, "nav_max_musd": 50.0, "strategies": ["buyout"],
    "vehicle_types": ["direct"], "regions": ["global"],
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


PARSED = Mandate(strategies=["buyout", "growth"], vintage_min=2015,
                 unsupported_criteria=["no healthcare"])


def _call_with(conn, tool: str, mandate: dict):
    """Run one tool call for PARSED; returns (step, tool_result sent to the model)."""
    client = FakeClient(PARSED, [
        _response([_tool_use(tool, {"mandate": mandate})], "tool_use"),
        _response([_text("Done.")], "end_turn"),
    ])
    run = _run(client, conn)
    assert run.status == "ok"  # the loop goes on after the error
    [step] = run.steps
    [result] = _tool_results(client.create_calls[1])
    return step, result


@pytest.mark.parametrize("tool", ["search_positions", "score_positions"])
@pytest.mark.parametrize("changed", [
    {},  # every filter dropped
    {"strategies": ["buyout", "growth"]},  # vintage dropped
    {"strategies": ["buyout"], "vintage_min": 2015},  # narrowed
    {"strategies": ["buyout", "growth"], "vintage_min": 2010},  # widened
    {"strategies": ["buyout", "growth"], "vintage_min": 2015, "regions": ["asia"]},  # added
])
def test_changed_mandate_is_rejected_without_running_the_tool(conn, monkeypatch, tool, changed):
    monkeypatch.setattr("src.agent.run_tool", lambda *args: pytest.fail("the tool was run"))
    step, result = _call_with(conn, tool, changed)
    assert result["is_error"] is True
    assert "The mandate must not be changed: use the parsed criteria as given." in result["content"]
    assert step.error == result["content"]
    assert step.output is None


@pytest.mark.parametrize("same", [
    PARSED.model_dump(),
    # List order, omitted nulls and the unsupported criteria do not change the filters.
    {"strategies": ["growth", "buyout"], "vintage_min": 2015},
])
def test_unchanged_mandate_runs_the_tool(conn, monkeypatch, same):
    monkeypatch.setattr("src.agent.run_tool", lambda *args: {"ran": True})
    step, result = _call_with(conn, "score_positions", same)
    assert step.error is None and "is_error" not in result
    assert step.output == {"ran": True}


@pytest.mark.parametrize("tool", ["search_positions", "score_positions"])
def test_run_as_of_wins(conn, monkeypatch, tool):
    """The run is at Q1, not the latest report: another date is rejected, a missing one filled."""
    ran = []
    monkeypatch.setattr("src.agent.run_tool", lambda conn, name, args: ran.append(args["as_of"]))
    mandate = {"strategies": ["buyout"]}
    calls = [{"mandate": mandate, "as_of": "2026-06-30"}, {"mandate": mandate},
             {"mandate": mandate, "as_of": "2026-03-31"}]
    client = FakeClient(Mandate(**mandate), [
        *(_response([_tool_use(tool, call)], "tool_use") for call in calls),
        _response([_text("Done.")], "end_turn"),
    ])
    run = _run(client, conn, as_of=date(2026, 3, 31))

    [rejected] = _tool_results(client.create_calls[1])
    assert rejected["is_error"] is True
    assert "The report date must not be changed: use as_of 2026-03-31." in rejected["content"]
    assert [s.error is None for s in run.steps] == [False, True, True]
    assert ran == ["2026-03-31", "2026-03-31"]
