"""Data quality checks: flag suspicious rows, never reject them."""

import re
from datetime import date
from pathlib import Path

from src.schemas import Position, ReportPage

TVPI_TOLERANCE = 0.02
# A fund row starts with an optional asterisk, then a 4-digit vintage and a space.
FUND_ROW_RE = re.compile(r"^\*?\s*\d{4}\s", re.MULTILINE)
QUARTER_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}


def check_position(position: Position) -> list[str]:
    """Return the flags for one position (empty list if nothing is suspicious)."""
    flags: list[str] = []
    if position.tvpi_reported is not None and position.contributed_musd != 0:
        tvpi_calculated = (
            position.distributed_musd + position.nav_musd
        ) / position.contributed_musd
        if abs(position.tvpi_reported - tvpi_calculated) > TVPI_TOLERANCE:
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
