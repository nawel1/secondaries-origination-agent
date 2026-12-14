"""Read quarterly report PDFs into pages of text."""

import re
import shutil
from datetime import date, datetime
from pathlib import Path

import pdfplumber

from src.schemas import ReportPage

REPORT_DIRS = ("operf", "wsib")  # folders of data/raw, and prefix of their file names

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


def publish_reports(raw_dir: Path, static_dir: Path) -> int:
    """Copy the new or changed report PDFs to the folder Streamlit serves; returns how many.

    Copies, not links: Streamlit refuses links that lead out of its static folder.
    """
    n_copied = 0
    for source in (path for d in REPORT_DIRS for path in sorted((raw_dir / d).glob("*.pdf"))):
        target = static_dir / source.parent.name / source.name
        if target.exists() and target.stat().st_size == source.stat().st_size \
                and target.stat().st_mtime >= source.stat().st_mtime:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        n_copied += 1
    return n_copied
