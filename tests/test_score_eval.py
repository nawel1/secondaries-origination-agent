import sqlite3
from datetime import date

import pytest

from eval.score_eval import (
    VARIANTS,
    _p,
    evaluate,
    percentile,
    permutation_p_value,
    render_markdown,
)
from src.db import (
    connect_readonly,
    create_schema,
    insert_allocation,
    insert_fund_profile,
    insert_position,
)
from src.schemas import FundProfile
from tests.helpers import make_position

Q1, Q2 = date(2026, 3, 31), date(2026, 6, 30)

# (fund_name, vintage, [(as_of, nav, sold), ...])
FUNDS = [
    ("Old Fund", 2010, [(Q1, 100.0, False), (Q2, 0.0, True)]),    # sold at Q2, top at Q1
    ("Young Fund", 2022, [(Q1, 200.0, False), (Q2, 210.0, False)]),
    ("Mid Fund", 2016, [(Q1, 50.0, False), (Q2, 55.0, False)]),
    ("Tiny Fund", 2012, [(Q1, 0.5, False), (Q2, 0.0, True)]),      # sold, NAV < 1 at Q1
    ("New Fund", 2015, [(Q2, 0.0, True)]),                         # sold, absent at Q1
    ("Early Sale", 2008, [(Q1, 0.0, True), (Q2, 0.0, True)]),      # sold at first report
]


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "portfolio.db"
    w = sqlite3.connect(path)
    create_schema(w)
    for name, vintage, rows in FUNDS:
        for as_of, nav, sold in rows:
            insert_position(w, make_position(fund_name=name, vintage=vintage, as_of=as_of,
                                             nav_musd=nav, sold_secondary=sold), [])
        insert_fund_profile(
            w,
            FundProfile(fund_key=name.lower(), manager=name, series=name, strategy="buyout",
                        vehicle_type="direct", region="global", is_evergreen=False,
                        confidence="high"),
            [],
        )
    insert_allocation(w, {"as_of": "2026-03-31", "actual_pct": 23.1, "target_pct": 20.0,
                          "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"})
    w.commit()
    w.close()
    ro = connect_readonly(path)
    yield ro
    ro.close()


def test_percentile_bounds():
    assert percentile(1, 10) == 0.0
    assert percentile(10, 10) == 1.0
    assert percentile(1, 1) == 0.0


def test_positive_at_the_top_has_percentile_zero(conn):
    [d] = evaluate(conn)  # the sale at the first report is not a decision
    assert (d["prev"], d["decision"]) == (Q1, Q2)
    assert d["n_candidates"] == 3
    [p] = d["positives"]
    assert p["fund_key"] == "old fund"
    assert (p["score_rank"], p["score_pct"]) == (1, 0.0)
    assert (p["oldest_rank"], p["oldest_pct"]) == (1, 0.0)


def test_non_candidate_sales_are_excluded_and_listed(conn):
    [d] = evaluate(conn)
    assert {e["fund_key"]: e["reason"] for e in d["excluded"]} == {
        "new fund": "not in report at P",
        "tiny fund": "NAV 0.5 < 1.0",
    }
    md = render_markdown([d], permutation_p_value([d], n_shuffles=100), 100)
    assert "- Tiny Fund: NAV 0.5 < 1.0" in md
    assert "1 decisions, 1 sold candidates (2 other sales excluded)" in md


def test_permutation_p_value_is_reproducible_with_seed():
    decisions = [
        {"n_candidates": 20, "positives": [{"score_pct": 0.1}, {"score_pct": 0.3}]},
        {"n_candidates": 8, "positives": [{"score_pct": 0.0}]},
        {"n_candidates": 5, "positives": []},
    ]
    p1 = permutation_p_value(decisions, n_shuffles=2000, seed=7)
    p2 = permutation_p_value(decisions, n_shuffles=2000, seed=7)
    assert p1 == p2
    assert 0.0 < p1 < 0.2  # pooled mean 13% vs 50% expected


def test_permutation_p_value_without_positives_is_none():
    assert permutation_p_value([{"n_candidates": 5, "positives": []}]) is None


def test_ablation_ranks_each_sold_fund_by_every_variant(conn):
    [d] = evaluate(conn)
    [p] = d["positives"]
    assert set(p["pct"]) == set(VARIANTS)
    assert p["pct"]["Full score"] == p["score_pct"]
    assert p["pct"]["Oldest first"] == p["oldest_pct"]
    assert p["pct"]["NAV only"] == 0.5  # NAV 100 between 200 and 50
    assert p["manager"] == "Old Fund"
    md = render_markdown([d], 0.5, 100, permutation_p_value([d], n_shuffles=100, by_manager=True))
    for heading in ("## Signal ablation", "## What this evaluation cannot show",
                    "## Score constants"):
        assert heading in md
    assert "| NAV only | 50% | 50% |" in md
    assert "commit cc2d0de on 2026-12-04" in md
    assert "1 sold funds at 1 of the 1 sale dates, from 1 managers" in md


def test_one_weight_per_manager_counts_a_manager_once():
    # One manager sold three funds at the top; another sold one fund at the bottom.
    many = [{"score_pct": 0.0, "manager": "A"} for _ in range(3)]
    decisions = [{"n_candidates": 100, "positives": [*many, {"score_pct": 1.0, "manager": "B"}]}]
    pooled = permutation_p_value(decisions, n_shuffles=2000)  # mean 25%
    by_manager = permutation_p_value(decisions, n_shuffles=2000, by_manager=True)  # mean 50%
    assert pooled < 0.05 < by_manager


def test_a_p_value_of_zero_is_shown_as_a_bound():
    assert _p(0.0, 10_000) == "< 0.0001"
    assert _p(0.0002, 10_000) == "0.0002"
