from types import SimpleNamespace

import pytest

from scripts import classify_other_lp
from scripts.classify_other_lp import (
    classify_missing,
    find_doubts,
    read_cache,
    review_rows,
)
from src.classify import other_lp_message
from src.schemas import ClassifiedFunds, FundProfile

FUNDS = [{"fund_key": f"wsib: fund {i}", "fund_name": f"Fund {i}", "vintage": 2015,
          "section": "Growth Equity", "nav_musd": 10.0} for i in range(3)]
OPERF_SERIES = {("KKR", "KKR Asian Fund")}


def _profile(fund_key: str, **extra) -> dict:
    return FundProfile(**{
        "fund_key": fund_key, "manager": "M", "series": f"Series {fund_key[-1]}",
        "strategy": "growth", "vehicle_type": "direct", "region": "global",
        "is_evergreen": False, "confidence": "high", **extra}).model_dump()


class FakeClient:
    """Answers every fund of the message; keeps the messages and options it got."""

    def __init__(self, output_tokens: int = 1000):
        self.sent, self.options, self.tokens = [], {}, output_tokens
        self.messages = SimpleNamespace(parse=self._parse)

    def with_options(self, **options):
        self.options = options
        return self

    def _parse(self, **kwargs):
        message = kwargs["messages"][0]["content"]
        self.sent.append(message)
        keys = [line.split(" | ")[0] for line in
                message.split("Funds to classify:\n")[1].splitlines()]
        return SimpleNamespace(
            parsed_output=ClassifiedFunds(funds=[FundProfile(**_profile(k)) for k in keys]),
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=1000, output_tokens=self.tokens))


@pytest.fixture
def client(monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(classify_other_lp, "make_client", lambda: fake)
    monkeypatch.setattr(classify_other_lp, "BATCH_SIZE", 1)
    return fake


def test_message_lists_known_series_then_funds():
    text = other_lp_message([("KKR", "KKR Asian Fund")],
                            [{**FUNDS[0], "vintage": None}])
    assert text == ("Known series:\nKKR | KKR Asian Fund\n\nFunds to classify:\n"
                    "wsib: fund 0 | Fund 0 | unknown | Growth Equity")


def test_each_batch_sees_the_series_of_the_previous_ones_and_is_cached(client, tmp_path):
    path = tmp_path / "cache.json"
    cache = classify_missing(FUNDS, OPERF_SERIES, path, max_cost=1.0)
    assert [p["fund_key"] for p in cache["profiles"]] == [f["fund_key"] for f in FUNDS]
    assert read_cache(path) == cache
    assert "KKR | KKR Asian Fund" in client.sent[0] and "Series 0" not in client.sent[0]
    assert "M | Series 0\nM | Series 1\n" in client.sent[2]
    assert client.options["max_retries"] == 0  # a retry could be billed and not counted

    classify_missing(FUNDS, OPERF_SERIES, path, max_cost=1.0)
    assert len(client.sent) == 3  # everything is cached


def test_stops_before_a_call_that_could_exceed_the_limit(client, tmp_path):
    client.tokens = 15_000  # $0.152 per call; the worst case of the next one is about $0.17
    path = tmp_path / "cache.json"
    cache = classify_missing(FUNDS, OPERF_SERIES, path, max_cost=0.40)
    assert len(client.sent) == 2
    assert sum(c["cost_usd"] for c in cache["calls"]) <= 0.40
    classify_missing(FUNDS, OPERF_SERIES, path, max_cost=0.40)  # earlier calls still count
    assert len(client.sent) == 2


def test_doubts():
    fund = FUNDS[0]
    assert find_doubts(fund, _profile("wsib: fund 0"), OPERF_SERIES) == []
    profile = _profile("wsib: fund 0", strategy="buyout", confidence="low", is_evergreen=True,
                       manager="KKR & Co.", series="KKR Asian Fund")
    assert find_doubts(fund, profile, OPERF_SERIES) == [
        "low confidence", "section suggests growth", "evergreen",
        "series also written 'KKR Asian Fund' (KKR)"]
    co_invest = {**fund, "section": "Co-Investment"}
    assert find_doubts(co_invest, _profile("wsib: fund 0"), set()) == [
        "section suggests co_investment"]


def test_review_puts_rankable_doubts_first():
    funds = [{**FUNDS[0], "nav_musd": 0.0}, {**FUNDS[1], "nav_musd": 90.0}, FUNDS[2]]
    profiles = [_profile("wsib: fund 0", confidence="low"), _profile("wsib: fund 1"),
                _profile("wsib: fund 2", confidence="low")]
    rows = review_rows(funds, profiles, set())
    assert [r["fund_name"] for r in rows] == ["Fund 2", "Fund 0", "Fund 1"]
