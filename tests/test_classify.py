from types import SimpleNamespace

import pytest

from src.classify import classify_batch
from src.schemas import ClassifiedFunds, FundProfile

PROMPT = "Classify funds."
LINES = [
    "advent international gpe x | Advent International GPE X | 2022",
    "usv 2019 | USV 2019 | 2019",
]
PROFILES = [
    FundProfile(
        fund_key="advent international gpe x",
        manager="Advent International",
        series="Advent International GPE",
        series_number=10,
        strategy="buyout",
        vehicle_type="direct",
        region="global",
        is_evergreen=False,
        confidence="high",
    ),
    FundProfile(
        fund_key="usv 2019",
        manager="Union Square Ventures",
        series="Union Square Ventures",
        strategy="venture",
        vehicle_type="direct",
        region="north_america",
        is_evergreen=False,
        confidence="high",
    ),
]


class FakeClient:
    """Stands in for Anthropic(); messages.parse returns a fixed result."""

    def __init__(self, parsed_output: ClassifiedFunds | None):
        response = SimpleNamespace(parsed_output=parsed_output, stop_reason="end_turn")
        self.messages = SimpleNamespace(parse=lambda **kwargs: response)


def test_classify_batch_returns_profiles():
    client = FakeClient(ClassifiedFunds(funds=PROFILES))
    assert classify_batch(LINES, client, PROMPT, "test-model") == PROFILES


def test_classify_batch_missing_fund_key_raises():
    client = FakeClient(ClassifiedFunds(funds=PROFILES[:1]))
    with pytest.raises(ValueError, match="usv 2019"):
        classify_batch(LINES, client, PROMPT, "test-model")


def test_classify_batch_without_parsed_output_raises():
    with pytest.raises(ValueError):
        classify_batch(LINES, FakeClient(None), PROMPT, "test-model")


def test_reconcile_keeps_drops_and_lists_missing():
    from scripts.classify_funds import reconcile

    kept, n_dropped, missing = reconcile(PROFILES, ["usv 2019", "new fund i"])
    assert [p.fund_key for p in kept] == ["usv 2019"]
    assert n_dropped == 1
    assert missing == ["new fund i"]
