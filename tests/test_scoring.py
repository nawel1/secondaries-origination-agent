from datetime import date

import pytest

from src.schemas import FundProfile
from src.scoring import (
    age_signal,
    allocation_pressure,
    is_candidate,
    latest_allocation,
    non_reup_signal,
    score_funds,
)

AS_OF = date(2026, 6, 30)
ALLOCATION = [
    {"as_of": date(2025, 12, 31), "actual_pct": 28.4, "target_pct": 20.0, "range_high_pct": 27.5},
    {"as_of": date(2026, 6, 30), "actual_pct": 23.75, "target_pct": 20.0, "range_high_pct": 27.5},
]


def _profile(
    fund_key: str, series: str, is_evergreen: bool = False, vehicle_type: str = "direct"
) -> FundProfile:
    return FundProfile(
        fund_key=fund_key,
        manager="Manager",
        series=series,
        strategy="buyout",
        vehicle_type=vehicle_type,
        region="global",
        is_evergreen=is_evergreen,
        confidence="high",
    )


def _pos(fund_key: str, vintage: int, nav: float = 100.0, sold: bool = False) -> dict:
    return {
        "fund_key": fund_key,
        "fund_name": fund_key.title(),
        "vintage": vintage,
        "nav_musd": nav,
        "sold_secondary": sold,
    }


# Signals


@pytest.mark.parametrize(("age", "expected"),
                         [(0, 0.0), (5, 0.0), (8, 3 / 7), (12, 1.0), (20, 1.0)])
def test_age_signal_bounds(age, expected):
    assert age_signal(age) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("actual", "expected"), [(18.0, 0.0), (20.0, 0.0), (23.75, 0.5), (27.5, 1.0), (30.0, 1.0)]
)
def test_allocation_pressure_bounds(actual, expected):
    row = {"actual_pct": actual, "target_pct": 20.0, "range_high_pct": 27.5}
    assert allocation_pressure(row) == pytest.approx(expected)


def test_non_reup_signal_cases():
    assert non_reup_signal(10, is_evergreen=True, later_fund=False) == 0.0
    assert non_reup_signal(4, is_evergreen=False, later_fund=False) == 0.0
    assert non_reup_signal(10, is_evergreen=False, later_fund=True) == 0.0
    assert non_reup_signal(10, is_evergreen=False, later_fund=False) == 1.0


def test_latest_allocation_uses_last_row_on_or_before_date():
    assert latest_allocation(ALLOCATION, date(2026, 3, 31))["actual_pct"] == 28.4
    assert latest_allocation(ALLOCATION, AS_OF)["actual_pct"] == 23.75


def test_no_allocation_row_raises():
    with pytest.raises(ValueError):
        latest_allocation(ALLOCATION, date(2024, 6, 30))


# score_funds


def test_later_fund_in_series_turns_non_reup_off_even_if_sold():
    profiles = {"gpe ix": _profile("gpe ix", "GPE"), "gpe x": _profile("gpe x", "GPE")}
    positions = [_pos("gpe ix", 2016), _pos("gpe x", 2022, sold=True)]
    [s] = score_funds(AS_OF, positions, profiles, ALLOCATION)
    assert s.fund_key == "gpe ix"
    assert s.non_reup_signal == 0.0


def test_later_co_investment_in_series_is_not_a_successor():
    profiles = {
        "aep iv": _profile("aep iv", "AEP"),
        "aep iv co-invest": _profile("aep iv co-invest", "AEP", vehicle_type="co_investment"),
    }
    positions = [_pos("aep iv", 2016), _pos("aep iv co-invest", 2018)]
    scores = {s.fund_key: s for s in score_funds(AS_OF, positions, profiles, ALLOCATION)}
    assert scores["aep iv"].non_reup_signal == 1.0


def test_candidates_exclude_small_nav_and_sold():
    profiles = {k: _profile(k, k) for k in ["a", "b", "c"]}
    positions = [_pos("a", 2015), _pos("b", 2015, nav=0.9), _pos("c", 2015, sold=True)]
    assert [s.fund_key for s in score_funds(AS_OF, positions, profiles, ALLOCATION)] == ["a"]


def test_scores_sorted_descending_with_combination():
    profiles = {
        "old": _profile("old", "Old"),
        "mid": _profile("mid", "Mid"),
        "young": _profile("young", "Young"),
        "evergreen": _profile("evergreen", "Evergreen", is_evergreen=True),
    }
    positions = [_pos("young", 2023), _pos("old", 2012), _pos("evergreen", 2012), _pos("mid", 2018)]
    scores = score_funds(AS_OF, positions, profiles, ALLOCATION)

    assert [s.fund_key for s in scores] == ["old", "mid", "evergreen", "young"]
    # old: (0.5 * 1 + 0.5 * 1) * (0.5 + 0.5 * 0.5)
    assert scores[0].score == pytest.approx(0.75)
    assert scores[0].allocation_pressure == pytest.approx(0.5)
    assert scores[-1].score == 0.0


def test_reasons_present():
    profiles = {"old": _profile("old", "Old"), "ever": _profile("ever", "Ever", is_evergreen=True)}
    scores = score_funds(AS_OF, [_pos("old", 2012), _pos("ever", 2012)], profiles, ALLOCATION)
    by_key = {s.fund_key: s.reasons for s in scores}
    assert by_key["old"] == [
        "14 years old",
        "no successor fund of the series in the portfolio",
        "PE allocation 23.8% vs 20.0% target",
    ]
    assert "evergreen fund" in by_key["ever"]


def test_is_candidate():
    assert is_candidate({"nav_musd": 1.0, "sold_secondary": False})
    assert not is_candidate({"nav_musd": 0.99, "sold_secondary": False})
    assert not is_candidate({"nav_musd": 100.0, "sold_secondary": True})


def test_fund_without_vintage_is_a_successor_but_never_ranked():
    # Another LP has committed to the next fund and invested nothing yet.
    positions = [_pos("fund iv", 2012), _pos("fund v", None, nav=0.0), _pos("undated", None)]
    profiles = {k: _profile(k, "Fund") for k in ("fund iv", "fund v")}
    profiles["undated"] = _profile("undated", "Other")
    [score] = score_funds(AS_OF, positions, profiles, ALLOCATION)
    assert (score.fund_key, score.non_reup_signal) == ("fund iv", 0.0)
