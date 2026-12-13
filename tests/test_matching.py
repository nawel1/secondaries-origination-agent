import json
import sqlite3
from types import SimpleNamespace

import pytest

from scripts import match_funds
from scripts.build_db import load_fund_matches
from src.db import (
    create_schema,
    insert_fund_profile,
    insert_other_lp_position,
    insert_position,
)
from src.matching import (
    OperfFund,
    decide_matches,
    match_batch,
    match_by_name,
    match_line,
    read_corrections,
    same_name,
)
from src.schemas import FundMatch, FundMatches, FundProfile
from tests.helpers import make_position

EMPTY = {"calls": [], "matches": []}


def _fund(name: str, vintage: int, manager: str = "Acme Capital", evergreen: bool = False,
          *old_names: str) -> OperfFund:
    return OperfFund(name.lower(), name, vintage, manager, evergreen,
                     frozenset({name, *old_names}))


@pytest.mark.parametrize(("a", "b", "same"), [
    ("Acme Fund VIII-B, L.P.", "Acme Fund VIIIb", True),
    ("Acme Fund VII-B, L.P.", "Acme Fund VII C", False),
    ("Acme Fund VII-B, L.P.", "Acme Fund VII", False),
    ("Acme Sixth Fund", "Sixth Acme Fund", True),
    ("The Eighth Acme Fund", "Acme Fund VIII", True),
    ("Rhone Partners V, L.P.", "Rhône Partners V", True),
    ("Acme Int'l II SCSp", "ACME International II", True),
    ("Acme Fund 9 Limited Partnership", "Acme Fund IX", True),
    ("Acme Fund XX, LP.", "Acme Fund 20", True),
    ("Acme Fund V, L.P. - Secondary Purchase", "Acme Fund V", True),
    ("Acme Fund V, L.P. (Secondary Purchase)", "Acme Fund V", True),
    ("Acme Fund V, L.P. - WSIB Secondary", "Acme Fund V", True),
    ("Acme Fund V, L.P. - Second Commitment", "Acme Fund V", True),
    ("Acme Fund V, L.P. - Co-Investment", "Acme Fund V", False),
    ("Acme Fund V USD, L.P.", "Acme Fund V", False),
    ("Acme Fund IV", "Acme Fund VI", False),
])
def test_same_name(a, b, same):
    assert same_name(a, b) is same


@pytest.mark.parametrize(("day", "accepted"), [
    ("2014-12-31", False), ("2015-01-01", True), ("2017-12-31", True), ("2018-01-01", False),
    (None, True),
])
def test_identical_name_needs_a_plausible_date(day, accepted):
    fund = _fund("Acme Fund V", 2015)
    match = match_by_name("Acme Fund V, L.P.", day, [fund])
    assert match.fund_key == ("acme fund v" if accepted else None)
    assert match.candidates == ([] if accepted else [fund])  # never dropped silently


@pytest.mark.parametrize("label", ["- Secondary Purchase", "(Secondary Purchase)",
                                   "- WSIB Secondary"])
def test_purchase_date_never_excludes_a_fund(label):
    funds = [_fund("Acme Fund V", 2005), _fund("Acme Fund VI-A", 2006)]
    assert match_by_name(f"Acme Fund V, L.P. {label}", "2020-12-31", funds).fund_key
    assert match_by_name(f"Acme Fund VI, L.P. {label}", "2020-12-31", funds).candidates == funds[1:]


def test_evergreen_fund_has_no_window():
    funds = [_fund("Acme Capital", 2014, evergreen=True)]
    assert match_by_name("Acme Capital, LLC", "2026-04-28", funds).fund_key == "acme capital"


def test_old_name_of_a_renamed_fund_matches():
    funds = [_fund("New Name V", 2015, "Acme Capital", False, "Acme Fund V")]
    assert match_by_name("Acme Fund V, L.P.", "2015-05-01", funds).fund_key == "new name v"


def test_two_funds_with_the_same_name_are_left_to_claude():
    funds = [_fund("Acme Fund V", 2015), _fund("Acme Fund 5", 2016)]
    match = match_by_name("Acme Fund V, L.P.", "2016-05-01", funds)
    assert (match.fund_key, match.candidates) == (None, funds)


@pytest.mark.parametrize(("name", "day", "proposed"), [
    ("Acme Growth Fund II, L.P.", "2011-01-01", ["acme fund ii"]),
    ("Acme Growth Fund III, L.P.", "2011-01-01", []),  # other number
    ("Acme Growth Fund II, L.P.", "2016-01-01", []),  # other time
    ("Zeta Fund II, L.P.", "2011-01-01", []),  # other manager
    ("Acme, L.P.", "2009-01-01", ["acme special (euro 2 annex fund)"]),  # no number = first
    ("TWCP, L.P.", "2000-01-27", ["thomas weisel capital partners"]),  # initials
])
def test_candidates(name, day, proposed):
    funds = [_fund("Acme Fund II", 2010), _fund("Acme Special (Euro 2 Annex Fund)", 2009),
             _fund("Thomas Weisel Capital Partners", 1999, "Thomas Weisel Partners")]
    match = match_by_name(name, day, funds)
    assert match.fund_key is None
    assert [f.fund_key for f in match.candidates] == proposed


def test_match_line_says_when_the_date_is_a_purchase_date():
    line = match_line("Acme V - WSIB Secondary", "2020-12-31", [_fund("Acme V-A", 2005)])
    assert line == ("Acme V - WSIB Secondary | purchase date: 2020-12-31\n"
                    "  - acme v-a | Acme V-A | 2005 | Acme Capital")
    assert match_line("Acme V", None, []) == "Acme V | first investment: none yet\n  (no candidate)"


def _answer(name="Acme Fund V-B, L.P.", key="acme fund v", kind="parallel_vehicle") -> FundMatch:
    return FundMatch(fund_name=name, fund_key=key, match_type=kind, confidence="high", reason="r")


def _client(*matches: FundMatch) -> SimpleNamespace:
    response = SimpleNamespace(parsed_output=FundMatches(matches=list(matches)),
                               stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5))
    return SimpleNamespace(messages=SimpleNamespace(parse=lambda **kwargs: response))


def test_match_batch_rejects_an_invented_fund_or_a_missing_answer():
    funds = [("Acme Fund V-B, L.P.", "2015-01-01", [_fund("Acme Fund V", 2015)])]
    assert match_batch(funds, _client(_answer()), "p")[0] == [_answer()]
    with pytest.raises(ValueError, match="not proposed"):
        match_batch(funds, _client(_answer(key="acme fund vi")), "p")
    with pytest.raises(ValueError, match="do not match the input"):
        match_batch(funds, _client(), "p")


def test_match_type_goes_with_the_fund():
    with pytest.raises(ValueError, match="both set or both null"):
        _answer(key=None)


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    create_schema(conn)
    insert_position(conn, make_position(fund_name="Acme Fund V", vintage=2015), [])
    insert_fund_profile(conn, FundProfile(
        fund_key="acme fund v", manager="Acme", series="Acme Fund", series_number=5,
        strategy="buyout", vehicle_type="direct", region="europe", is_evergreen=False,
        confidence="high"), [])
    for name in ("Acme Fund V, L.P.", "Acme Fund V-B, L.P.", "Zeta I"):
        insert_other_lp_position(conn, make_position(
            lp="WSIB", fund_name=name, vintage=None, initial_investment_date="2015-06-01"))
    return conn


def _corrections(tmp_path, *lines: str):
    path = tmp_path / "corrections.csv"
    path.write_text("\n".join(["lp,fund_name,fund_key,match_type,note", *lines]), encoding="utf-8")
    return path


def test_claude_is_asked_once_and_the_correction_wins(tmp_path, monkeypatch):
    conn, cache_path = _db(), tmp_path / "cache.json"
    decided, pending = decide_matches(conn, EMPTY, None)
    assert {r["fund_name"]: (r["fund_key"], r["method"]) for r in decided} == {
        "Acme Fund V, L.P.": ("acme fund v", "code"), "Zeta I": (None, "code")}
    assert [p[1] for p in pending] == ["Acme Fund V-B, L.P."]

    monkeypatch.setattr(match_funds, "make_client", lambda: _client(_answer()))
    cache = match_funds.match_and_cache(pending, cache_path)
    assert cache == json.loads(cache_path.read_text(encoding="utf-8"))
    decided, pending = decide_matches(conn, cache, None)
    assert pending == []
    assert [r["match_type"] for r in decided if r["method"] == "claude"] == ["parallel_vehicle"]

    load_fund_matches(conn, cache_path, _corrections(
        tmp_path, 'WSIB,"Acme Fund V-B, L.P.",none,,checked', 'WSIB,Zeta I,acme fund v,same,'))
    rows = {r["fund_name"]: (r["fund_key"], r["match_type"], r["method"])
            for r in conn.execute("SELECT * FROM fund_matches")}
    assert rows == {"Acme Fund V, L.P.": ("acme fund v", "same", "code"),
                    "Acme Fund V-B, L.P.": (None, None, "manual"),
                    "Zeta I": ("acme fund v", "same", "manual")}


def test_answer_given_with_other_candidates_is_not_reused():
    answer = {"lp": "WSIB", "fund_name": "Acme Fund V-B, L.P.", "candidates": ["old key"]}
    assert len(decide_matches(_db(), {"calls": [], "matches": [answer]}, None)[1]) == 1


def test_build_leaves_out_undecided_funds_and_warns(tmp_path, capsys):
    conn = _db()
    load_fund_matches(conn, tmp_path / "no_cache.json", _corrections(tmp_path))
    assert conn.execute("SELECT COUNT(*) FROM fund_matches").fetchone()[0] == 2
    assert "WARNING 1 funds to match" in capsys.readouterr().out


@pytest.mark.parametrize("line", [
    "WSIB,Unknown,acme,same,", "WSIB,Zeta I,unknown,same,", "WSIB,Zeta I,acme,,",
    "WSIB,Zeta I,none,same,", "WSIB,Zeta I,,,",
])
def test_invalid_correction_raises(tmp_path, line):
    with pytest.raises(ValueError, match="unknown or duplicate"):
        read_corrections(_corrections(tmp_path, line), {("WSIB", "Zeta I")}, {"acme"})


def test_dry_run_calls_nothing(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["match_funds", "--dry-run"])
    monkeypatch.setattr(match_funds, "connect_readonly", lambda path: _db())
    monkeypatch.setattr(match_funds, "make_client", lambda: pytest.fail("API client requested"))
    monkeypatch.setattr(match_funds, "read_cache", lambda path: EMPTY)
    match_funds.main()
    assert "1 funds to send" in capsys.readouterr().out
