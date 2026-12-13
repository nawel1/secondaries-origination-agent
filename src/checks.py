"""Data quality checks, the same for every source: they only read Position records."""

import re
from datetime import date
from math import sqrt
from pathlib import Path

from src.schemas import Position, PrintedTotal, ReportPage

# A fund row starts with an optional "*" (sold) or "#" marker, then a 4-digit vintage and a space.
FUND_ROW_RE = re.compile(r"^[*#]?\s*\d{4}\s", re.MULTILINE)
QUARTER_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
# Half of the last printed digit: amounts in $M, then the multiple.
ROUNDING = {"OPERF": 0.05, "WSIB": 0.5e-6}  # printed to $0.1M and to $1
TVPI_ROUNDING = {"OPERF": 0.005, "WSIB": 0.05}
TOTAL_FIELDS = ("commitment_musd", "contributed_musd", "distributed_musd", "nav_musd",
                "unfunded_musd")


def tvpi_range(position: Position) -> tuple[float, float]:
    """Lowest and highest TVPI compatible with the rounded amounts."""
    value = position.distributed_musd + position.nav_musd
    rounding, tvpi_rounding = ROUNDING[position.lp], TVPI_ROUNDING[position.lp]
    low = (value - 2 * rounding) / (position.contributed_musd + rounding)
    high = (value + 2 * rounding) / (position.contributed_musd - rounding)
    return low - tvpi_rounding, high + tvpi_rounding


def implied_roc(position: Position) -> float:
    """Recallable return of capital R implied by TVPI = (D - R + NAV) / (C - R)."""
    tvpi = position.tvpi_reported
    return (
        position.contributed_musd * tvpi - position.distributed_musd - position.nav_musd
    ) / (tvpi - 1)


def roc_explains_tvpi(position: Position) -> bool:
    """True if a plausible R (0 to min(C, D), with rounding) explains the reported TVPI.

    Only OPERF computes its multiple net of recallable capital.
    """
    if position.lp != "OPERF" or position.tvpi_reported == 1:
        return False
    roc = implied_roc(position)
    limit = min(position.contributed_musd, position.distributed_musd)
    return -ROUNDING[position.lp] <= roc <= limit + ROUNDING[position.lp]


def check_position(position: Position) -> list[str]:
    """Return the flags for one position (empty list if nothing is suspicious)."""
    flags: list[str] = []
    if position.tvpi_reported is not None and position.contributed_musd > ROUNDING[position.lp]:
        low, high = tvpi_range(position)
        in_range = low <= position.tvpi_reported <= high
        if not in_range and not roc_explains_tvpi(position):
            flags.append("tvpi_mismatch")
    if position.nav_musd < 0:
        flags.append("negative_nav")
    if position.contributed_musd > position.commitment_musd:
        flags.append("contributed_above_commitment")
    return flags


def total_tolerance(lp: str, n_rows: int) -> float:
    """Largest gap, in $M, that rounding can explain between a printed total and its rows."""
    n = n_rows + 1  # the total is rounded too
    worst_case = n * ROUNDING[lp]
    if lp == "WSIB":  # printed to the dollar: the worst case is already negligible
        return worst_case
    # Independent errors, uniform in +/-ROUNDING: 4 standard deviations of their sum.
    return min(worst_case, 4 * ROUNDING[lp] / sqrt(3) * sqrt(n))


def check_totals(positions: list[Position], totals: list[PrintedTotal]) -> list[str]:
    """One message per printed total that the sum of its rows misses."""
    messages = []
    for total in totals:
        rows = [p for p in positions if total.section in (None, p.section)]
        tolerance = total_tolerance(rows[0].lp, len(rows)) if rows else 0
        for field in TOTAL_FIELDS:
            printed = getattr(total, field)
            if printed is None:
                continue
            summed = sum(getattr(p, field) for p in rows)
            if abs(summed - printed) > tolerance:
                messages.append(f"{total.section or 'portfolio'} {field}: rows sum to "
                                f"{summed:,.6f}, printed {printed:,.6f}")
    return messages


def count_fund_rows(page: ReportPage, row_re: re.Pattern = FUND_ROW_RE) -> int:
    """Count fund rows in the raw page text."""
    return len(row_re.findall(page.text))


def expected_as_of(source_file: str) -> date:
    """Quarter-end date from a file name like operf_pe_2026Q2.pdf."""
    period = Path(source_file).stem.split("_")[-1]  # "2026Q2"
    year, quarter = int(period[:4]), int(period[5])  # 2026, 2
    month, day = QUARTER_END[quarter]
    return date(year, month, day)
