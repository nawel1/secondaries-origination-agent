"""Shared test builders."""

from datetime import date

from src.schemas import Position

REPORT_DATE = date(2026, 6, 30)
SOURCE_FILE = "operf_pe_2026Q2.pdf"


def make_position(**overrides) -> Position:
    """Build a Position with common fields (Advent GPE X), applying overrides."""
    fields = {
        "fund_name": "Advent International GPE X",
        "vintage": 2022,
        "commitment_musd": 200.0,
        "contributed_musd": 139.6,
        "distributed_musd": 2.1,
        "nav_musd": 246.5,
        "tvpi_reported": 1.78,
        "irr_reported_pct": 29.0,
        "as_of": REPORT_DATE,
        "source_file": SOURCE_FILE,
        "source_page": 1,
    }
    fields.update(overrides)
    return Position(**fields)
