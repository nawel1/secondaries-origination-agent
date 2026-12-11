import json
import sqlite3
from datetime import date

import pytest
from pydantic import ValidationError

from src.db import (
    connect_readonly,
    create_schema,
    insert_allocation,
    insert_fund_profile,
    insert_position,
    insert_source_page,
)
from src.schemas import FundProfile, Mandate, ReportPage
from src.tools import (
    TOOLS,
    get_manager_history,
    get_source_page,
    run_tool,
    score_positions,
    search_positions,
)
from tests.helpers import make_position

Q1, Q2 = date(2026, 3, 31), date(2026, 6, 30)
Q2_FILE = "operf_pe_2026Q2.pdf"

# fund_name, vintage, nav, sold, manager, series, strategy, region
FUNDS = [
    ("Advent International GPE VIII", 2016, 300.0, False, "Advent International",
     "Advent International GPE", "buyout", "global"),
    ("Advent International GPE X", 2022, 246.5, False, "Advent International",
     "Advent International GPE", "buyout", "global"),
    ("USV 2014", 2014, 50.0, False, "Union Square Ventures", "Union Square Ventures",
     "venture", "north_america"),
    ("O'Brien Fund I", 2015, 10.0, False, "O'Brien Capital", "O'Brien Fund", "credit", "europe"),
    ("Sold Fund", 2010, 20.0, True, "Sold Manager", "Sold Fund", "buyout", "global"),
    ("Tiny Fund", 2012, 0.5, False, "Tiny Manager", "Tiny Fund", "buyout", "global"),
    ("Orchid Asia VI", 2015, 30.0, True, "Orchid Asia Group Management", "Orchid Asia",
     "buyout", "asia"),
]


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "test.db"
    w = sqlite3.connect(path)
    create_schema(w)
    insert_position(w, make_position(fund_name="Advent International GPE X", as_of=Q1,
                                     nav_musd=200.0, source_file="operf_pe_2026Q1.pdf"), [])
    for name, vintage, nav, sold, manager, series, strategy, region in FUNDS:
        p = make_position(fund_name=name, vintage=vintage, nav_musd=nav, sold_secondary=sold)
        insert_position(w, p, [])
        key = name.lower()
        insert_fund_profile(
            w,
            FundProfile(fund_key=key, manager=manager, series=series, strategy=strategy,
                        vehicle_type="direct", region=region, is_evergreen=False,
                        confidence="high"),
            ["series"] if key == "usv 2014" else [],
        )
    insert_source_page(w, ReportPage(source_file=Q2_FILE, page_number=1, as_of=Q2,
                                     text="As of June 30, 2026\n2022 Advent ..."), 6, 6)
    insert_allocation(w, {"as_of": "2026-06-30", "actual_pct": 23.1, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    w.commit()
    w.close()
    ro = connect_readonly(path)
    yield ro
    ro.close()


def _keys(result: dict) -> list[str]:
    return [p["fund_key"] for p in result["positions"]]


def test_readonly_connection_rejects_writes(conn):
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("DELETE FROM positions")


def test_search_positions_latest_report_excludes_sold_and_small(conn):
    result = search_positions(conn, Mandate())
    assert result["as_of"] == "2026-06-30"
    assert _keys(result) == [
        "advent international gpe viii", "advent international gpe x", "usv 2014", "o'brien fund i"
    ]
    assert (result["total"], result["truncated"]) == (4, False)
    first = result["positions"][0]
    assert first["manager"] == "Advent International"
    assert first["is_evergreen"] is False
    assert first["tvpi_computed"] == round((2.1 + 300.0) / 139.6, 2)
    assert (first["source_file"], first["source_page"]) == (Q2_FILE, 1)
    assert "tvpi_reported" not in first
    corrected = {p["fund_key"]: p["corrected_fields"] for p in result["positions"]}
    assert corrected["usv 2014"] == ["series"]
    assert corrected["advent international gpe viii"] == []


def test_search_positions_applies_mandate_filters(conn):
    mandate = Mandate(strategies=["buyout", "venture"], vintage_min=2014, nav_max_musd=260)
    assert _keys(search_positions(conn, mandate)) == ["advent international gpe x", "usv 2014"]
    assert _keys(search_positions(conn, Mandate(regions=["europe"]))) == ["o'brien fund i"]
    assert _keys(search_positions(conn, Mandate(vehicle_types=["secondaries"]))) == []


def test_search_positions_older_report(conn):
    result = search_positions(conn, Mandate(), as_of=Q1)
    assert [p["nav_musd"] for p in result["positions"]] == [200.0]


def test_search_positions_limit_and_truncated(conn):
    result = search_positions(conn, Mandate(), limit=2)
    assert len(result["positions"]) == 2
    assert (result["total"], result["truncated"]) == (4, True)


def test_score_positions_returns_requested_funds_sorted(conn):
    scores = score_positions(conn, ["advent international gpe x", "advent international gpe viii"])
    assert [s.fund_key for s in scores] == [
        "advent international gpe viii", "advent international gpe x"
    ]
    # GPE VIII has a later fund of its series (GPE X) in the report
    assert scores[0].non_reup_signal == 0.0


def test_score_positions_non_candidate_raises(conn):
    with pytest.raises(ValueError, match="sold fund"):
        score_positions(conn, ["sold fund"])


def test_get_manager_history_case_insensitive(conn):
    result = get_manager_history(conn, "advent INTERNATIONAL")
    assert result["similar_managers"] == []
    history = result["funds"]
    assert [h["fund_key"] for h in history] == [
        "advent international gpe viii", "advent international gpe x"
    ]
    assert history[1]["latest_nav_musd"] == 246.5  # Q2, not Q1
    assert history[1]["latest_as_of"] == "2026-06-30"
    assert history[1]["first_sold_as_of"] is None


def test_get_manager_history_unknown_manager_returns_empty(conn):
    assert get_manager_history(conn, "Nobody Capital") == {
        "manager": "Nobody Capital", "funds": [], "similar_managers": []
    }


def test_get_manager_history_suggests_similar_managers(conn):
    result = get_manager_history(conn, "Orchid Asia")
    assert result["funds"] == []
    assert result["similar_managers"] == ["Orchid Asia Group Management"]


def test_get_manager_history_like_wildcards_match_literally(conn):
    # "%" would match every manager if it were not escaped
    assert get_manager_history(conn, "% Capital")["similar_managers"] == []


def test_get_source_page(conn):
    page = get_source_page(conn, Q2_FILE, 1)
    assert page["text"].startswith("As of June 30, 2026")


def test_get_source_page_unknown_raises(conn):
    with pytest.raises(ValueError, match="not found"):
        get_source_page(conn, Q2_FILE, 99)


def test_quotes_in_values_do_not_break_queries(conn):
    assert [h["fund_key"] for h in get_manager_history(conn, "o'brien capital")["funds"]] == [
        "o'brien fund i"
    ]
    assert get_manager_history(conn, "x' OR '1'='1")["funds"] == []
    assert get_manager_history(conn, "o'brien partners")["similar_managers"] == ["O'Brien Capital"]
    assert [s.fund_key for s in score_positions(conn, ["o'brien fund i"])] == ["o'brien fund i"]
    with pytest.raises(ValueError, match="not candidates"):
        score_positions(conn, ["o'brien' OR 1=1 --"])
    with pytest.raises(ValueError, match="not found"):
        get_source_page(conn, "o'brien.pdf", 1)


def test_run_tool_rejects_strategy_outside_vocabulary(conn):
    with pytest.raises(ValidationError):
        run_tool(conn, "search_positions", {"mandate": {"strategies": ["real_estate"]}})


def test_run_tool_unknown_tool_raises(conn):
    with pytest.raises(ValueError, match="unknown tool"):
        run_tool(conn, "drop_tables", {})


def test_run_tool_results_are_json_serializable(conn):
    calls = [
        ("search_positions", {"mandate": {}, "as_of": "2026-06-30", "limit": 2}),
        ("score_positions", {"fund_keys": ["usv 2014"]}),
        ("get_manager_history", {"manager": "Union Square Ventures"}),
        ("get_source_page", {"source_file": Q2_FILE, "page_number": 1}),
    ]
    for name, tool_input in calls:
        json.dumps(run_tool(conn, name, tool_input))


def test_tool_definitions_have_name_description_schema():
    assert [t["name"] for t in TOOLS] == [
        "search_positions", "score_positions", "get_manager_history", "get_source_page"
    ]
    for tool in TOOLS:
        assert tool["description"]
        assert tool["input_schema"]["type"] == "object"


def test_search_positions_limit_counts_candidates_only(tmp_path):
    # The three largest positions by NAV are sold: limit must still return 2 candidates.
    path = tmp_path / "sold_on_top.db"
    w = sqlite3.connect(path)
    create_schema(w)
    for i, (nav, sold) in enumerate(
        [(900.0, True), (800.0, True), (700.0, True), (30.0, False), (20.0, False), (10.0, False)]
    ):
        insert_position(w, make_position(fund_name=f"Fund {i}", nav_musd=nav, sold_secondary=sold), [])
    w.commit()
    w.close()

    with connect_readonly(path) as ro:
        result = search_positions(ro, Mandate(), limit=2)
    assert [p["nav_musd"] for p in result["positions"]] == [30.0, 20.0]
    assert (result["total"], result["truncated"]) == (3, True)


# Ages at 2026-06-30: GPE VIII 10, GPE X 4, USV 2014 12, O'Brien 11.


def test_search_positions_age_min_only(conn):
    result = search_positions(conn, Mandate(age_min_years=11))
    assert _keys(result) == ["usv 2014", "o'brien fund i"]


def test_search_positions_age_max_only(conn):
    result = search_positions(conn, Mandate(age_max_years=10))
    assert _keys(result) == ["advent international gpe viii", "advent international gpe x"]


def test_search_positions_age_min_and_max(conn):
    result = search_positions(conn, Mandate(age_min_years=5, age_max_years=11))
    assert _keys(result) == ["advent international gpe viii", "o'brien fund i"]


def test_search_positions_age_combined_with_vintage_range(conn):
    # age <= 11 -> vintage >= 2015; vintage_max 2015 -> only the 2015 fund
    result = search_positions(conn, Mandate(age_max_years=11, vintage_max=2015))
    assert _keys(result) == ["o'brien fund i"]


def test_search_positions_age_depends_on_report_date(tmp_path):
    path = tmp_path / "two_years.db"
    w = sqlite3.connect(path)
    create_schema(w)
    for as_of in [date(2025, 6, 30), date(2026, 6, 30)]:
        for name, vintage in [("Fund 2015", 2015), ("Fund 2016", 2016)]:
            insert_position(w, make_position(fund_name=name, vintage=vintage, as_of=as_of), [])
    w.commit()
    w.close()

    mandate = Mandate(age_min_years=10)
    with connect_readonly(path) as ro:
        in_2025 = search_positions(ro, mandate, as_of=date(2025, 6, 30))
        in_2026 = search_positions(ro, mandate, as_of=date(2026, 6, 30))
    assert _keys(in_2025) == ["fund 2015"]
    assert sorted(_keys(in_2026)) == ["fund 2015", "fund 2016"]
