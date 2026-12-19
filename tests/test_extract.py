from datetime import date
from types import SimpleNamespace

import pytest

from src.extract import (
    MAX_TOKENS,
    extract_page_with_usage,
    has_api_key,
    make_client,
    operf_totals,
)
from src.schemas import ExtractedPage, PositionRow, ReportPage

PROMPT = "Extract fund rows."

ROWS = [
    PositionRow(
        fund_name="Advent International GPE X",
        vintage=2022,
        commitment_musd=200.0,
        contributed_musd=139.6,
        distributed_musd=2.1,
        nav_musd=246.5,
        tvpi_reported=1.78,
        irr_reported_pct=29.0,
    ),
    PositionRow(
        fund_name="BDCM Opportunity Fund",
        vintage=2001,
        commitment_musd=50.0,
        contributed_musd=115.2,
        distributed_musd=167.8,
        nav_musd=-3.5,
        tvpi_reported=1.43,
        irr_reported_pct=19.8,
    ),
]


class FakeMessages:
    """Stands in for client.messages; records calls, returns a fixed page."""

    def __init__(self, result: ExtractedPage):
        self.result = result
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            parsed_output=self.result,
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=1200, output_tokens=300),
        )


class FakeClient:
    def __init__(self, result: ExtractedPage):
        self.messages = FakeMessages(result)


def _page(as_of: date | None = date(2026, 6, 30)) -> ReportPage:
    return ReportPage(
        source_file="operf_pe_2026Q2.pdf", page_number=3, as_of=as_of, text="rows..."
    )


def test_extract_page_returns_one_position_per_row():
    client = FakeClient(ExtractedPage(positions=ROWS))
    positions, _, _ = extract_page_with_usage(_page(), client, PROMPT, model="test-model")
    assert len(positions) == 2
    assert [p.fund_name for p in positions] == [r.fund_name for r in ROWS]


def test_extract_page_copies_source_fields_from_page():
    page = _page()
    client = FakeClient(ExtractedPage(positions=ROWS))
    positions, _, _ = extract_page_with_usage(page, client, PROMPT)
    for p in positions:
        assert p.as_of == page.as_of
        assert p.source_file == page.source_file
        assert p.source_page == page.page_number


def test_extract_page_sends_expected_request():
    client = FakeClient(ExtractedPage(positions=ROWS))
    extract_page_with_usage(_page(), client, PROMPT, model="test-model")
    (call,) = client.messages.calls
    assert call["output_format"] is ExtractedPage
    assert call["system"] == PROMPT
    assert call["max_tokens"] == MAX_TOKENS
    assert call["model"] == "test-model"
    assert call["messages"] == [{"role": "user", "content": "rows..."}]


def test_extract_page_without_as_of_raises():
    client = FakeClient(ExtractedPage(positions=ROWS))
    with pytest.raises(ValueError):
        extract_page_with_usage(_page(as_of=None), client, PROMPT)
    assert client.messages.calls == []


def test_extract_page_with_usage_returns_response_usage():
    client = FakeClient(ExtractedPage(positions=ROWS))
    positions, _, usage = extract_page_with_usage(_page(), client, PROMPT)
    assert len(positions) == 2
    assert usage.input_tokens == 1200
    assert usage.output_tokens == 300


def test_extract_page_with_usage_rejects_invalid_row_keeps_valid():
    bad_row = ROWS[0].model_copy(update={"fund_name": "Future Fund", "vintage": 2035})
    client = FakeClient(ExtractedPage(positions=[ROWS[1], bad_row]))
    positions, rejected, _ = extract_page_with_usage(_page(), client, PROMPT)
    assert [p.fund_name for p in positions] == ["BDCM Opportunity Fund"]
    assert len(rejected) == 1
    assert rejected[0]["row"]["fund_name"] == "Future Fund"
    assert "vintage" in rejected[0]["error"]


def test_make_client_sets_retries_and_timeout(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")  # no request is made
    client = make_client()
    assert client.max_retries == 3
    assert client.timeout == 60.0


@pytest.mark.parametrize("line", [
    "Total $65,787.1 $66,293.2 $82,791.3 $24,732.4 1.62x 15.1%",
    "Totals: Total $65,787.1 $66,293.2 $82,791.3 $24,732.4 1.62x 15.1%",
])
def test_operf_portfolio_total(line):
    page = _page().model_copy(update={"text": f"2020 Fund A $1.0\n{line}\n* Fund sold"})
    [total] = operf_totals([_page(), page])
    assert (total.section, total.commitment_musd, total.nav_musd) == (None, 65787.1, 24732.4)


def test_has_api_key_reads_the_environment_and_a_dotenv_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert not has_api_key(tmp_path / "missing.env")
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=test-key\n", encoding="utf-8")
    assert has_api_key(env)
    monkeypatch.delenv("ANTHROPIC_API_KEY")  # load_dotenv set it: undo
