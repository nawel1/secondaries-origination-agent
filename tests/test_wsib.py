from datetime import date
from pathlib import Path

import pytest

from scripts.build_db import read_wsib
from src.checks import check_position, check_totals, count_fund_rows
from src.schemas import ReportPage
from src.wsib import WSIB_ROW_RE, extract_wsib

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "wsib"
HEAD = """Washington State Investment Board
Performance Summary By Strategy (Base)
As of June 30, 2026
Investment Name Initial In D v a e te s tment Co C m a m pi
"""
FOOT = "\nHamilton Lane | 2-1"
# Section heading with hidden text, a fund without date, negative amounts, a section that
# continues on the next page, "Situation" / "Situations", cents and "> 100%".
PAGE_2 = HEAD + """Growth Equity Contributions Unfunded - Local Adjusted Market Value Distributions
Alpha Fund II, L.P. 8/27/2012 10,000,000 8,000,000 2,000,000 6,000,000 10,000,000 16,000,000 2.0x 8,000,000 12.98%
Beta Fund N/A 5,000,000 - 5,000,000 - - - N/A - N/A""" + FOOT
PAGE_3 = HEAD + """Gamma 2018, L.P. 2/24/2026 4,000,000 1,000,000 3,000,000 (500,000) - (500,000) -0.5x (1,500,000) (21.04%)
Subtotal Growth Equity 19,000,000 9,000,000 10,000,000 5,500,000 10,000,000 15,500,000 1.7x 6,500,000 10.00%
Special Situation
Delta X, L.P. 10/6/2025 1,000,000 1,000,000 0 4,000,000 - 4,000,000 4.0x 3,000,000 > 100%
Subtotal Special Situations 1,000,000 1,000,000 - 4,000,000 - 4,000,000 4.0x 3,000,000.40 99.00%
Total Portfolio $20,000,000 $10,000,000 $10,000,000 $9,500,000 $10,000,000 $19,500,000 2.0x $9,500,000 13.13%
(1) Capital distributed includes recallable returns of capital.""" + FOOT


def _pages(page_2: str = PAGE_2, page_3: str = PAGE_3) -> list[ReportPage]:
    texts = ["OVERVIEW BY STRATEGY\nThere is a quarter lag", page_2, page_3]
    return [ReportPage(source_file="wsib_2026Q2.pdf", page_number=i, text=text,
                       as_of=date(2026, 6, 30) if i > 1 else None)
            for i, text in enumerate(texts, 1)]


def test_wsib_rows_become_positions_in_millions():
    positions, totals = extract_wsib(_pages())
    alpha, beta, gamma, delta = positions

    assert (alpha.lp, alpha.fund_name, alpha.vintage) == ("WSIB", "Alpha Fund II, L.P.", None)
    assert alpha.initial_investment_date == date(2012, 8, 27)
    assert (alpha.commitment_musd, alpha.contributed_musd, alpha.unfunded_musd) == (10, 8, 2)
    assert (alpha.nav_musd, alpha.distributed_musd, alpha.tvpi_reported) == (6, 10, 2.0)
    assert (alpha.source_file, alpha.source_page) == ("wsib_2026Q2.pdf", 2)

    assert (beta.initial_investment_date, beta.tvpi_reported, beta.irr_reported_pct) == (None,) * 3
    assert (gamma.nav_musd, gamma.tvpi_reported, gamma.irr_reported_pct) == (-0.5, -0.5, -21.04)
    assert [p.section for p in positions] == ["Growth Equity"] * 3 + ["Special Situation"]
    assert (delta.irr_reported_pct, delta.note) == (None, "IRR printed as > 100%")
    assert [t.section for t in totals] == ["Growth Equity", "Special Situation", None]


@pytest.mark.parametrize(("old", "new", "message"), [
    ("Beta Fund N/A 5,000,000 -", "Beta Fund N/A 5,000,000", "line not recognized: Beta Fund"),
    ("16,000,000 2.0x", "17,000,000 2.0x", "does not add up: Alpha Fund II"),
    ("Growth Equity Contributions", "Timber Contributions", "line not recognized: Timber"),
])
def test_wsib_unexpected_content_raises(old, new, message):
    assert old in PAGE_2
    with pytest.raises(ValueError, match=message):
        extract_wsib(_pages(page_2=PAGE_2.replace(old, new)))


def test_wsib_missing_subtotal_raises():
    page_3 = "\n".join(x for x in PAGE_3.splitlines() if not x.startswith("Subtotal Special"))
    with pytest.raises(ValueError, match="one subtotal per section"):
        extract_wsib(_pages(page_3=page_3))


def test_wsib_row_count_does_not_depend_on_the_parser():
    broken = PAGE_2.replace("Beta Fund N/A 5,000,000 -", "Beta Fund N/A 5,000,000 ?")
    assert count_fund_rows(_pages()[1], WSIB_ROW_RE) == 2
    assert count_fund_rows(_pages(page_2=broken)[1], WSIB_ROW_RE) == 2
    assert count_fund_rows(_pages()[2], WSIB_ROW_RE) == 2  # subtotals and total not counted


def test_totals_tolerance_follows_the_number_of_rows():
    positions, totals = extract_wsib(_pages())
    assert check_totals(positions, totals) == []
    # Growth Equity has 3 rows: tolerance (3 + 1) * $0.50 = $2.
    growth = totals[0].model_copy(update={"nav_musd": totals[0].nav_musd + 1.9e-6})
    assert check_totals(positions, [growth]) == []
    growth = totals[0].model_copy(update={"nav_musd": totals[0].nav_musd + 2.1e-6})
    [message] = check_totals(positions, [growth])
    assert message.startswith("Growth Equity nav_musd: rows sum to 5.5")


def test_totals_miss_a_lost_row():
    positions, totals = extract_wsib(_pages())
    messages = check_totals(positions[1:], totals)
    assert {m.split()[0] for m in messages} == {"Growth", "portfolio"}


def test_wsib_multiple_is_checked_at_one_decimal_without_recallable_capital():
    alpha = extract_wsib(_pages())[0][0]
    assert check_position(alpha) == []
    assert check_position(alpha.model_copy(update={"tvpi_reported": 2.05})) == []
    # OPERF would accept 2.3 as net of recallable capital; WSIB does not report it that way.
    assert check_position(alpha.model_copy(update={"tvpi_reported": 2.3})) == ["tvpi_mismatch"]


# 2025Q4 has cents in two subtotals and an IRR printed as "> 100%".
@pytest.mark.parametrize(("quarter", "n_funds"), [("2025Q4", 471), ("2026Q2", 481)])
def test_real_wsib_reports_pass_every_check(quarter, n_funds):
    _, positions = read_wsib(RAW_DIR / f"wsib_{quarter}.pdf")
    assert len(positions) == n_funds


def test_read_wsib_reports_every_failed_check(monkeypatch):
    pages = [p.model_copy(update={"source_file": "wsib_2026Q1.pdf"}) for p in _pages(
        page_3=PAGE_3.replace("Subtotal Growth Equity 19,000,000", "Subtotal Growth Equity 20,000,000"))]
    monkeypatch.setattr("scripts.build_db.read_pages", lambda path: pages)
    with pytest.raises(ValueError) as e:
        read_wsib(Path("wsib_2026Q1.pdf"))
    assert "Growth Equity commitment_musd" in str(e.value)
    assert "p.2: as_of_mismatch" in str(e.value)
