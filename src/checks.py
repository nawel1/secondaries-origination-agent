"""Data quality checks: flag suspicious rows, never reject them."""

import re
from datetime import date
from pathlib import Path

from src.schemas import Position, ReportPage

# A fund row starts with an optional "*" (sold) or "#" marker, then a 4-digit vintage and a space.
FUND_ROW_RE = re.compile(r"^[*#]?\s*\d{4}\s", re.MULTILINE)
QUARTER_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
ROUNDING = 0.05  # amounts are rounded to 0.1
TVPI_ROUNDING = 0.005  # TVPI is rounded to 0.01


def tvpi_range(position: Position) -> tuple[float, float]:
    """Lowest and highest TVPI compatible with the rounded amounts."""
    value = position.distributed_musd + position.nav_musd
    low = (value - 2 * ROUNDING) / (position.contributed_musd + ROUNDING)
    high = (value + 2 * ROUNDING) / (position.contributed_musd - ROUNDING)
    return low - TVPI_ROUNDING, high + TVPI_ROUNDING


def implied_roc(position: Position) -> float:
    """Recallable return of capital R implied by TVPI = (D - R + NAV) / (C - R)."""
    tvpi = position.tvpi_reported
    return (
        position.contributed_musd * tvpi - position.distributed_musd - position.nav_musd
    ) / (tvpi - 1)


def roc_explains_tvpi(position: Position) -> bool:
    """True if a plausible R (0 to min(C, D), with rounding) explains the reported TVPI."""
    if position.tvpi_reported == 1:
        return False
    roc = implied_roc(position)
    limit = min(position.contributed_musd, position.distributed_musd)
    return -ROUNDING <= roc <= limit + ROUNDING


def check_position(position: Position) -> list[str]:
    """Return the flags for one position (empty list if nothing is suspicious)."""
    flags: list[str] = []
    if position.tvpi_reported is not None and position.contributed_musd > ROUNDING:
        low, high = tvpi_range(position)
        in_range = low <= position.tvpi_reported <= high
        if not in_range and not roc_explains_tvpi(position):
            flags.append("tvpi_mismatch")
    if position.nav_musd < 0:
        flags.append("negative_nav")
    if position.contributed_musd > position.commitment_musd:
        flags.append("contributed_above_commitment")
    return flags


def count_fund_rows(page: ReportPage) -> int:
    """Count fund rows in the raw page text."""
    return len(FUND_ROW_RE.findall(page.text))


def expected_as_of(source_file: str) -> date:
    """Quarter-end date from a file name like operf_pe_2026Q2.pdf."""
    period = Path(source_file).stem.split("_")[-1]  # "2026Q2"
    year, quarter = int(period[:4]), int(period[5])  # 2026, 2
    month, day = QUARTER_END[quarter]
    return date(year, month, day)
