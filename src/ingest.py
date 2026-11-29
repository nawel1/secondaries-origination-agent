"""Read quarterly report PDFs into pages of text."""

import re
from datetime import date, datetime
from pathlib import Path

import pdfplumber

from src.schemas import ReportPage

AS_OF_RE = re.compile(r"As of\s+([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", re.IGNORECASE)


def parse_as_of(text: str) -> date | None:
    """Return the date from 'As of <Month> <day>, <year>', or None if not found."""
    match = AS_OF_RE.search(text)
    if match is None:
        return None
    month, day, year = match.groups()
    try:
        return datetime.strptime(f"{month} {day} {year}", "%B %d %Y").date()
    except ValueError:
        return None


def read_pages(pdf_path: Path) -> list[ReportPage]:
    """Return one ReportPage per PDF page; pages without text are kept with ""."""
    pages: list[ReportPage] = []
    with pdfplumber.open(pdf_path) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            pages.append(
                ReportPage(
                    source_file=pdf_path.name,
                    page_number=number,
                    as_of=parse_as_of(text),
                    text=text,
                )
            )
    return pages
