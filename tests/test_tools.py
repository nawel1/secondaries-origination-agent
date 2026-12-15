import sqlite3
from datetime import date

import pytest
from pydantic import ValidationError

from scripts.build_db import load_other_lp_funds
from src.db import (
    connect_readonly,
    create_schema,
    insert_allocation,
    insert_fund_match,
    insert_fund_profile,
    insert_other_lp_position,
    insert_position,
)
from src.fund_filter import read_funds
from src.schemas import FundProfile, Mandate
from src.scoring import is_candidate
from src.tools import (
    ALL_LPS,
    MANAGER_HISTORY_TOOL,
    ManagerHistoryInput,
    _matching_rows,
    _round_money,
    _tvpi_fits,
    get_manager_history,
    score_lps,
    score_positions,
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
    insert_allocation(w, {"as_of": "2026-06-30", "actual_pct": 23.1, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    w.commit()
    w.close()
    ro = connect_readonly(path)
    yield ro
    ro.close()


def _candidates(conn, mandate: Mandate, as_of: date = Q2) -> list[str]:
    """Candidates kept by the mandate filter, largest NAV first."""
    return [r["fund_key"] for r in _matching_rows(conn, mandate, as_of) if is_candidate(r)]


def test_readonly_connection_rejects_writes(conn):
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("DELETE FROM positions")


def test_filter_without_criteria_keeps_every_position_of_the_report(conn):
    assert len(_matching_rows(conn, Mandate(), Q2)) == 7  # sold and small ones included
    assert _candidates(conn, Mandate()) == [
        "advent international gpe viii", "advent international gpe x", "usv 2014", "o'brien fund i"
    ]


def test_filter_applies_every_criterion(conn):
    mandate = Mandate(strategies=["buyout", "venture"], vintage_min=2014, nav_max_musd=260)
    assert _candidates(conn, mandate) == ["advent international gpe x", "usv 2014"]
    assert _candidates(conn, Mandate(regions=["europe"])) == ["o'brien fund i"]
    assert _candidates(conn, Mandate(vehicle_types=["secondaries"])) == []


def test_filter_exclusions_remove_only_the_named_value(conn):
    viii, x, usv, obrien = _candidates(conn, Mandate())
    # GPE VIII and X are "global": kept when another region is excluded.
    assert _candidates(conn, Mandate(exclude_regions=["north_america"])) == [viii, x, obrien]
    assert _candidates(conn, Mandate(exclude_regions=["north_america", "global"])) == [obrien]
    assert _candidates(conn, Mandate(exclude_strategies=["venture", "credit"])) == [viii, x]
    assert _candidates(conn, Mandate(exclude_vehicle_types=["direct"])) == []
    assert _candidates(conn, Mandate(exclude_vehicle_types=["secondaries"])) == [
        viii, x, usv, obrien]


def test_filter_exclusion_combined_with_included_values(conn):
    mandate = Mandate(strategies=["buyout", "credit"], exclude_regions=["europe"], vintage_min=2020)
    assert _candidates(conn, mandate) == ["advent international gpe x"]


def test_filter_latin_america_included_and_excluded(tmp_path):
    path = tmp_path / "latam.db"
    w = sqlite3.connect(path)
    create_schema(w)
    for name, region in [("Latam Fund", "latin_america"), ("Global Fund", "global")]:
        insert_position(w, make_position(fund_name=name), [])
        insert_fund_profile(
            w,
            FundProfile(fund_key=name.lower(), manager="M", series=name, strategy="buyout",
                        vehicle_type="direct", region=region, is_evergreen=False,
                        confidence="high"),
            ["region"],
        )
    w.commit()
    w.close()
    with connect_readonly(path) as ro:
        assert _candidates(ro, Mandate(regions=["latin_america"])) == ["latam fund"]
        assert _candidates(ro, Mandate(exclude_regions=["latin_america"])) == ["global fund"]


def test_filter_older_report(conn):
    assert [r["nav_musd"] for r in _matching_rows(conn, Mandate(), Q1)] == [200.0]


def _ranked(result: dict) -> list[str]:
    return [f["fund_key"] for f in result["funds"]]


def test_score_positions_ranks_candidates_with_details(conn):
    result = score_positions(conn, Mandate(strategies=["buyout"]))
    # Sold Fund, Tiny Fund and Orchid Asia VI match the filters but are not candidates.
    assert (result["as_of"], result["total_matched"], result["total_candidates"]) == (
        "2026-06-30", 5, 2
    )
    assert _ranked(result) == ["advent international gpe viii", "advent international gpe x"]
    top = result["funds"][0]
    assert top["manager"] == "Advent International"
    assert top["tvpi_computed"] == round((2.1 + 300.0) / 139.6, 2)
    assert (top["source_file"], top["source_page"]) == (Q2_FILE, 1)
    assert top["reasons"][0] == "10 years old"
    assert top["is_evergreen"] is False
    assert "tvpi_reported" not in top and "sold_secondary" not in top


def test_score_positions_returns_corrected_fields(conn):
    corrected = {f["fund_key"]: f["corrected_fields"]
                 for f in score_positions(conn, Mandate())["funds"]}
    assert corrected["usv 2014"] == ["series"]
    assert corrected["advent international gpe viii"] == []


def test_score_positions_no_match(conn):
    result = score_positions(conn, Mandate(vehicle_types=["secondaries"]))
    assert (result["total_matched"], result["total_candidates"], result["funds"]) == (0, 0, [])


def test_score_positions_successor_outside_the_filters_still_counts(conn):
    # vintage_max excludes GPE X (2022), the successor of GPE VIII.
    [fund] = score_positions(conn, Mandate(strategies=["buyout"], vintage_max=2018))["funds"]
    assert fund["fund_key"] == "advent international gpe viii"
    assert fund["non_reup_signal"] == 0.0


def test_score_positions_totals_do_not_depend_on_top_n(conn):
    everything = _ranked(score_positions(conn, Mandate()))
    assert len(everything) == 4  # fewer candidates than the default top_n
    result = score_positions(conn, Mandate(), top_n=1)
    assert _ranked(result) == everything[:1]
    assert result["total_candidates"] == 4


@pytest.fixture
def big_conn(tmp_path):
    """60 recent funds with a larger NAV than the only old fund, plus a tie on score."""
    path = tmp_path / "big.db"
    w = sqlite3.connect(path)
    create_schema(w)
    funds = [(f"Recent {i:02d}", 2024, 100.0 + i) for i in range(60)]
    funds += [("Old Fund", 2010, 2.0), ("Tie B", 2018, 50.0), ("Tie A", 2018, 50.0),
              ("Tie C", 2018, 60.0)]
    for name, vintage, nav in funds:
        insert_position(w, make_position(fund_name=name, vintage=vintage, nav_musd=nav), [])
        insert_fund_profile(
            w,
            FundProfile(fund_key=name.lower(), manager=f"{name} Manager", series=name,
                        strategy="buyout", vehicle_type="direct", region="global",
                        is_evergreen=False, confidence="high"),
            [],
        )
    insert_allocation(w, {"as_of": "2026-06-30", "actual_pct": 23.1, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    w.commit()
    w.close()
    ro = connect_readonly(path)
    yield ro
    ro.close()


def test_best_fund_is_ranked_first_among_all_candidates(big_conn):
    mandate = Mandate(strategies=["buyout"])
    assert _candidates(big_conn, mandate)[-1] == "old fund"  # smallest NAV of 64

    result = score_positions(big_conn, mandate)
    assert result["total_candidates"] == 64
    assert len(result["funds"]) == 10
    top = result["funds"][0]
    assert (top["fund_key"], top["manager"], top["source_page"]) == (
        "old fund", "Old Fund Manager", 1
    )


def test_score_ties_sorted_by_nav_then_fund_key(big_conn):
    funds = score_positions(big_conn, Mandate(), top_n=4)["funds"]
    assert [f["fund_key"] for f in funds] == ["old fund", "tie c", "tie a", "tie b"]
    assert len({f["score"] for f in funds[1:]}) == 1


@pytest.mark.parametrize("mandate", [
    Mandate(),
    Mandate(strategies=["buyout", "venture"], vintage_min=2014, nav_max_musd=260),
    Mandate(regions=["europe"]),
    Mandate(age_min_years=10, age_max_years=12),
    Mandate(nav_min_musd=0.1, vintage_max=2015),
    Mandate(vehicle_types=["secondaries"]),
    Mandate(exclude_regions=["north_america"], exclude_strategies=["credit"]),
])
def test_every_matching_candidate_is_ranked(conn, mandate):
    result = score_positions(conn, mandate, top_n=50)
    assert set(_ranked(result)) == set(_candidates(conn, mandate))
    assert result["total_candidates"] == len(result["funds"])


def test_get_manager_history_case_insensitive(conn):
    result = get_manager_history(conn, "advent INTERNATIONAL")
    assert result["similar_managers"] == []
    history = result["funds"]
    assert [h["fund_key"] for h in history] == [
        "advent international gpe viii", "advent international gpe x"
    ]
    assert history[1]["latest_nav_musd"] == 246.5  # Q2, not Q1
    assert history[1]["latest_as_of"] == "2026-06-30"
    assert (history[1]["source_file"], history[1]["source_page"]) == (Q2_FILE, 1)
    assert history[1]["first_sold_as_of"] is None


def test_get_manager_history_never_reads_a_later_report(conn):
    [fund] = get_manager_history(conn, "Advent International", as_of=Q1)["funds"]  # no GPE VIII
    assert (fund["fund_name"], fund["latest_nav_musd"]) == ("Advent International GPE X", 200.0)
    assert (fund["latest_as_of"], fund["source_file"]) == ("2026-03-31", "operf_pe_2026Q1.pdf")
    # Funds first reported at Q2 are unknown at Q1, sales and manager names included.
    assert get_manager_history(conn, "Orchid Asia", as_of=Q1)["similar_managers"] == []
    assert get_manager_history(conn, "Sold Manager", as_of=Q1)["funds"] == []
    assert get_manager_history(conn, "Sold Manager")["funds"][0]["first_sold_as_of"] == "2026-06-30"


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


def test_quotes_in_values_do_not_break_queries(conn):
    assert [h["fund_key"] for h in get_manager_history(conn, "o'brien capital")["funds"]] == [
        "o'brien fund i"
    ]
    assert get_manager_history(conn, "x' OR '1'='1")["funds"] == []
    assert get_manager_history(conn, "o'brien partners")["similar_managers"] == ["O'Brien Capital"]


def test_manager_history_tool_definition():
    assert MANAGER_HISTORY_TOOL["name"] == get_manager_history.__name__
    assert MANAGER_HISTORY_TOOL["input_schema"]["required"] == ["manager"]
    with pytest.raises(ValidationError):
        ManagerHistoryInput(manager="")


# Ages at 2026-06-30: GPE VIII 10, GPE X 4, USV 2014 12, O'Brien 11.


def test_filter_age_min_only(conn):
    assert _candidates(conn, Mandate(age_min_years=11)) == ["usv 2014", "o'brien fund i"]


def test_filter_age_max_only(conn):
    assert _candidates(conn, Mandate(age_max_years=10)) == [
        "advent international gpe viii", "advent international gpe x"
    ]


def test_filter_age_min_and_max(conn):
    assert _candidates(conn, Mandate(age_min_years=5, age_max_years=11)) == [
        "advent international gpe viii", "o'brien fund i"
    ]


def test_filter_age_combined_with_vintage_range(conn):
    # age <= 11 -> vintage >= 2015; vintage_max 2015 -> only the 2015 fund
    assert _candidates(conn, Mandate(age_max_years=11, vintage_max=2015)) == ["o'brien fund i"]


def test_filter_age_depends_on_report_date(tmp_path):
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
        assert _candidates(ro, mandate, date(2025, 6, 30)) == ["fund 2015"]
        assert _candidates(ro, mandate, date(2026, 6, 30)) == ["fund 2015", "fund 2016"]


# Every LP

SHARED, WSIB_ONLY = "advent international gpe viii", "wsib: advent international gpe ix"


@pytest.fixture
def two_lps(conn, tmp_path):
    """The same portfolio, plus WSIB at Q2: GPE VIII, which OPERF also holds, and a fund of its
    own. WSIB does not hold GPE X, the successor of GPE VIII for OPERF."""
    path = tmp_path / "two.db"
    w = sqlite3.connect(path)
    conn.backup(w)
    for name, key, nav in (("Advent International GPE VIII-B, L.P.", SHARED, 70.0),
                           ("Old Alone Fund, L.P.", None, 40.0)):
        insert_other_lp_position(w, make_position(
            lp="WSIB", fund_name=name, vintage=None, nav_musd=nav, source_file="wsib.pdf",
            initial_investment_date=date(2010, 5, 1)))
        insert_fund_match(w, {"lp": "WSIB", "fund_name": name, "fund_key": key,
                              "match_type": "parallel_vehicle" if key else None,
                              "confidence": None, "method": "code", "reason": None})
    insert_fund_profile(w, FundProfile(
        fund_key="wsib: old alone fund", manager="Alone Partners", series="Old Alone Fund",
        strategy="buyout", vehicle_type="direct", region="global", is_evergreen=False,
        confidence="high"), [])
    insert_allocation(w, {"lp": "WSIB", "as_of": "2026-06-30", "actual_pct": 26.9,
                          "target_pct": 27.0, "range_low_pct": 22.0, "range_high_pct": 32.0,
                          "source": "test"})
    load_other_lp_funds(w)
    w.commit()
    w.close()
    ro = connect_readonly(path)
    yield ro
    ro.close()


def test_each_lp_is_scored_with_its_own_successors_and_no_allocation(two_lps):
    scores = {(lp, s.fund_key): s for lp, s in score_lps(two_lps, Q2)}
    operf, wsib = scores[("OPERF", SHARED)], scores[("WSIB", SHARED)]
    assert (operf.non_reup_signal, wsib.non_reup_signal) == (0.0, 1.0)
    assert (operf.vintage, wsib.vintage) == (2016, 2016)  # OPERF's vintage, not 2010
    assert (operf.nav_musd, wsib.nav_musd) == (300.0, 70.0)
    assert not any("allocation" in r for s in scores.values() for r in s.reasons)
    alone = scores[("WSIB", "wsib: old alone fund")]
    assert (alone.vintage, alone.score) == (2010, 1.0)  # both signals full
    # The allocation stays as context for each LP, given to the agent with the ranking.
    context = {lp["lp"]: lp for lp in score_positions(two_lps, Mandate())["lps"]}
    assert (context["OPERF"]["pe_allocation_pct"], context["WSIB"]["pe_allocation_pct"]) == (
        23.1, 26.9)


def test_merged_ranking_compares_the_fund_signals_only(two_lps):
    """OPERF is above its target and WSIB is not: that no longer moves either LP up or down."""
    merged = score_lps(two_lps, Q2)
    assert [s.score for _, s in merged] == sorted((s.score for _, s in merged), reverse=True)
    for _, s in merged:
        assert s.score == pytest.approx(0.5 * s.age_signal + 0.5 * s.non_reup_signal)


def test_other_lps_never_change_the_operf_ranking(conn, two_lps):
    before, merged = score_lps(conn, Q2), score_lps(two_lps, Q2)
    assert [s for lp, s in merged if lp == "OPERF"] == [s for _, s in before]
    assert len(merged) == len(before) + 2
    assert [s.score for _, s in merged] == sorted((s.score for _, s in merged), reverse=True)
    # Without a choice of LPs, both are ranked, as in the app.
    assert score_positions(two_lps, Mandate()) == score_positions(two_lps, Mandate(), lps=BOTH)
    assert score_positions(two_lps, Mandate(), lps=("OPERF",))["funds"] == (
        score_positions(conn, Mandate())["funds"])


def test_no_other_lp_before_its_first_report(two_lps, tmp_path):
    path = tmp_path / "q1.db"
    w = sqlite3.connect(path)
    two_lps.backup(w)
    insert_allocation(w, {"as_of": "2026-03-31", "actual_pct": 24.7, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    assert {lp for lp, _ in score_lps(w, Q1)} == {"OPERF"}


BOTH = ("OPERF", "WSIB")


def test_score_positions_of_both_lps(two_lps):
    result = score_positions(two_lps, Mandate(strategies=["buyout"]), lps=BOTH)
    shared = {f["lp"]: f for f in result["funds"] if f["fund_key"] == SHARED}
    assert (shared["OPERF"]["nav_musd"], shared["WSIB"]["nav_musd"]) == (300.0, 70.0)
    assert shared["WSIB"]["manager"] == "Advent International"  # OPERF's profile
    assert (shared["WSIB"]["source_file"], shared["WSIB"]["source_page"]) == ("wsib.pdf", 1)
    alone = next(f for f in result["funds"] if f["fund_key"] == "wsib: old alone fund")
    assert (alone["vintage"], alone["vintage_source"]) == (2010, "first_investment")
    assert alone["tvpi_computed"] == 0.3  # (2.1 + 40) / 139.6

    operf, wsib = result["lps"]
    assert operf["candidates"] + wsib["candidates"] == result["total_candidates"]
    assert wsib == {"lp": "WSIB", "report_date": "2026-06-30", "candidates": 2,
                    "pe_allocation_pct": 26.9, "pe_target_pct": 27.0, "pe_target_note": None}


def test_score_positions_of_one_lp_applies_the_mandate_to_its_positions(two_lps):
    result = score_positions(two_lps, Mandate(nav_min_musd=50.0), lps=("WSIB",))
    assert [(f["lp"], f["fund_key"]) for f in result["funds"]] == [("WSIB", SHARED)]
    old = score_positions(two_lps, Mandate(age_min_years=15), lps=("WSIB",))
    assert [f["fund_key"] for f in old["funds"]] == ["wsib: old alone fund"]


def test_lp_without_a_report_yet_is_named_and_not_ranked(two_lps, tmp_path):
    w = sqlite3.connect(tmp_path / "q1.db")
    w.row_factory = sqlite3.Row
    two_lps.backup(w)
    insert_allocation(w, {"as_of": "2026-03-31", "actual_pct": 24.7, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    result = score_positions(w, Mandate(), Q1, lps=BOTH)
    assert {f["lp"] for f in result["funds"]} == {"OPERF"}
    assert result["lps"][1] == {"lp": "WSIB", "report_date": None}
    history = get_manager_history(w, "Advent International", BOTH, Q1)
    assert {f["lp"] for f in history["funds"]} == {"OPERF"}


def test_position_made_of_several_rows_keeps_every_page():
    from src.tools import _with_source_page
    assert _with_source_page({"source_pages": "[3]"}) == {"source_page": 3}
    assert _with_source_page({"source_pages": "[2, 3]"}) == {"source_page": "2, 3"}


def test_manager_history_names_the_lp_of_each_fund(two_lps):
    history = get_manager_history(two_lps, "advent international", BOTH)["funds"]
    assert [(f["lp"], f["fund_key"]) for f in history] == [
        ("OPERF", SHARED), ("OPERF", "advent international gpe x"), ("WSIB", SHARED)]
    assert (history[2]["latest_nav_musd"], history[2]["source_page"]) == (70.0, 1)
    assert "first_sold_as_of" not in history[2]  # WSIB does not report it
    assert get_manager_history(two_lps, "advent international") == (
        get_manager_history(two_lps, "advent international", BOTH))  # both LPs by default
    assert {f["lp"] for f in get_manager_history(
        two_lps, "Advent International", ("OPERF",))["funds"]} == {"OPERF"}


def test_similar_managers_come_from_the_chosen_lps(two_lps):
    assert get_manager_history(two_lps, "Alone", ("OPERF",))["similar_managers"] == []
    assert get_manager_history(two_lps, "Alone")["similar_managers"] == ["Alone Partners"]
    assert get_manager_history(two_lps, "Orchid Asia", ("WSIB",))["similar_managers"] == []


# Managers and TVPI


@pytest.mark.parametrize("lps", [("OPERF",), ("WSIB",), BOTH])
def test_manager_filter_on_each_lp(two_lps, lps):
    asked = score_positions(two_lps, Mandate(include_managers=["Advent International"]), lps=lps)
    assert {f["manager"] for f in asked["funds"]} == {"Advent International"}
    assert asked["manager_candidates"] == {"Advent International": asked["total_candidates"]}
    ruled_out = score_positions(two_lps, Mandate(exclude_managers=["Advent International"]),
                                lps=lps)
    assert "Advent International" not in {f["manager"] for f in ruled_out["funds"]}
    everything = score_positions(two_lps, Mandate(), lps=lps)
    assert (asked["total_candidates"] + ruled_out["total_candidates"]
            == everything["total_candidates"])
    assert "manager_candidates" not in everything


def test_successor_hidden_by_the_tvpi_filter_still_counts(conn):
    # GPE X is the successor of GPE VIII for the score, whatever its own TVPI.
    [fund] = score_positions(conn, Mandate(include_managers=["Advent International"],
                                           tvpi_min=2.0))["funds"]
    assert (fund["fund_key"], fund["non_reup_signal"]) == ("advent international gpe viii", 0.0)


@pytest.mark.parametrize(("bounds", "kept"), [
    ({"tvpi_min": 1.5}, True), ({"tvpi_max": 1.5}, True),  # shown as 1.50x: bounds included
    ({"tvpi_min": 1.51}, False), ({"tvpi_max": 1.49}, False),
    ({"tvpi_min": 1.2, "tvpi_max": 2.0}, True), ({}, True),
])
def test_tvpi_filter_uses_the_rounded_computed_tvpi(bounds, kept):
    row = {"contributed_musd": 100.0, "distributed_musd": 50.0, "nav_musd": 99.6}  # 1.496
    assert _tvpi_fits(row, Mandate(**bounds)) is kept


def test_position_without_paid_in_capital_never_passes_a_tvpi_filter():
    row = {"contributed_musd": 0.0, "distributed_musd": 0.0, "nav_musd": 5.0}
    assert _tvpi_fits(row, Mandate())
    assert not _tvpi_fits(row, Mandate(tvpi_max=3.0))


def test_tvpi_bounds_must_be_in_order():
    with pytest.raises(ValidationError, match="tvpi_min is greater"):
        Mandate(tvpi_min=2.0, tvpi_max=1.0)


# Funds


def test_fund_filter_on_both_lps_keeps_the_score(two_lps):
    result = score_positions(two_lps, Mandate(include_funds=[SHARED]), lps=BOTH)
    assert [(f["lp"], f["fund_key"]) for f in result["funds"]] == [
        ("WSIB", SHARED), ("OPERF", SHARED)]  # by score
    assert result["fund_status"] == {SHARED: {"OPERF": "candidate", "WSIB": "candidate"}}
    everything = {(f["lp"], f["fund_key"]): f["score"]
                  for f in score_positions(two_lps, Mandate(), lps=BOTH)["funds"]}
    for fund in result["funds"]:  # the successor outside the filter still counts
        assert fund["score"] == everything[fund["lp"], SHARED]


def test_managers_and_funds_add_up_then_the_other_criteria_apply(two_lps):
    both = Mandate(include_managers=["Union Square Ventures"], include_funds=[SHARED])
    found = {f["fund_key"] for f in score_positions(two_lps, both)["funds"]}
    assert found == {"usv 2014", SHARED}
    buyout = both.model_copy(update={"strategies": ["buyout"]})
    result = score_positions(two_lps, buyout)
    assert {f["fund_key"] for f in result["funds"]} == {SHARED}
    assert result["manager_candidates"] == {"Union Square Ventures": 0}


@pytest.mark.parametrize(("key", "extra", "status"), [
    ("wsib: old alone fund", {}, {"OPERF": "not held", "WSIB": "candidate"}),
    ("sold fund", {}, {"OPERF": "marked sold", "WSIB": "not held"}),
    ("tiny fund", {}, {"OPERF": "NAV below $1M", "WSIB": "not held"}),
    (SHARED, {"nav_min_musd": 100.0},
     {"OPERF": "candidate", "WSIB": "ruled out by another criterion"}),
])
def test_fund_status_says_why_a_fund_is_not_ranked(two_lps, key, extra, status):
    result = score_positions(two_lps, Mandate(include_funds=[key], **extra), lps=BOTH)
    assert result["fund_status"] == {key: status}


def test_fund_status_of_an_lp_without_a_report(two_lps, tmp_path):
    w = sqlite3.connect(tmp_path / "q1.db")
    w.row_factory = sqlite3.Row
    two_lps.backup(w)
    insert_allocation(w, {"as_of": "2026-03-31", "actual_pct": 24.7, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    result = score_positions(w, Mandate(include_funds=[SHARED]), Q1, lps=BOTH)
    assert result["fund_status"] == {SHARED: {"OPERF": "not held", "WSIB": "no report yet"}}


def test_stored_names_of_a_fund_at_both_lps(two_lps):
    fund = read_funds(two_lps)[SHARED]
    assert fund.name == "Advent International GPE VIII"
    assert "Advent International GPE VIII-B, L.P." in fund.names


def test_money_is_rounded_to_one_decimal_for_the_agent(conn):
    fund = {"lp": "OPERF", "nav_musd": 41.463075, "commitment_musd": 25.0, "vintage": 2015,
            "tvpi_computed": 1.76, "score": 0.656}
    assert _round_money(fund) == {**fund, "nav_musd": 41.5}
    result = score_positions(conn, Mandate())
    history = get_manager_history(conn, "Advent International")["funds"]
    for f in result["funds"] + history:
        for key, value in f.items():
            if key.endswith("_musd") and value is not None:
                assert value == round(value, 1), (key, value)


def test_both_lps_without_any_wsib_report_rank_operf(conn):
    """The default is both LPs: a database without WSIB rows still ranks OPERF."""
    both = score_positions(conn, Mandate(), lps=ALL_LPS)
    assert both["funds"] == score_positions(conn, Mandate())["funds"]
    assert both["lps"][1] == {"lp": "WSIB", "report_date": None}
